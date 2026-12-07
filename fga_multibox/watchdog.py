"""O vigia: confere cada instância e recupera o que travou.

Fica separado da interface e do LDPlayer de propósito. O "backend" é qualquer objeto com os
métodos usados aqui (is_running, adb_alive, fate_running, fate_foreground, screen_hash,
force_stop, start_app, tap_fraction, launch, quit, boot_completed), então a lógica toda
pode ser testada com um emulador falso.

Regras principais:
  * Uma instância só é "armada" depois que o vigia a vê saudável pelo menos uma vez
    (Fate aberto, em primeiro plano). Instâncias que já estavam paradas não são mexidas,
    a menos que você ligue "agir também em instâncias onde o Fate estava fechado".
  * Falhas precisam se repetir `confirm_checks` vezes seguidas antes de qualquer ação.
  * Recuperação em dois níveis: (1) fechar e reabrir o Fate, (2) reiniciar o emulador.
  * Se o nível 1 já foi tentado `escalate_after` vezes na janela de tempo, sobe para o 2.
    Se o nível 2 já foi tentado `give_up_after` vezes, o vigia desiste daquela instância
    e avisa você, em vez de ficar reiniciando para sempre.
  * Só uma instância é recuperada por vez, para não sobrecarregar o PC.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from . import errorlog

STATUS_LABELS = {
    "idle": "Parada",
    "waiting": "Aguardando",
    "checking": "Conferindo",
    "ok": "OK",
    "recovering": "Recuperando",
    "problem": "Com problema",
    "gave_up": "Desisti (precisa de você)",
    "stopped": "Interrompida",
}


@dataclass
class InstanceState:
    index: int
    name: str = ""
    status: str = "idle"
    detail: str = ""
    armed: bool = False
    up_since: Optional[float] = None
    last_hash: Optional[str] = None
    last_change: float = 0.0
    adb_fail: int = 0
    proc_fail: int = 0
    fg_fail: int = 0
    l1: List[float] = field(default_factory=list)
    l2: List[float] = field(default_factory=list)
    restarts: int = 0
    last_warn: float = -1e9


class Watchdog:
    def __init__(
        self,
        backend: Any,
        cfg: Any,
        notifier: Any = None,
        log: Optional[Callable[[str], None]] = None,
        on_update: Optional[Callable[[InstanceState], None]] = None,
        now: Callable[[], float] = time.monotonic,
        sleep: Optional[Callable[[float], Any]] = None,
    ):
        self.backend = backend
        self.cfg = cfg
        self.notifier = notifier
        self.log = log or (lambda msg: None)
        self.on_update = on_update or (lambda st: None)
        self.now = now
        self._sleep_fn = sleep
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._recover_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.states: Dict[int, InstanceState] = {}

    # ------------------------------------------------------------------ controle
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self, indices: List[int], names: Optional[Dict[int, str]] = None) -> None:
        if self._thread is not None and self._thread.is_alive():
            if self._stop.is_set():
                self._thread.join(timeout=10)
            if self._thread.is_alive():
                return
        names = names or {}
        with self._lock:
            self.states = {i: InstanceState(index=i, name=names.get(i, "")) for i in indices}
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="vigia", daemon=True)
        self._thread.start()
        self.log(f"Vigia iniciado para {len(indices)} instância(s).")

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            now = self.now()
            rows = []
            for st in self.states.values():
                rows.append(
                    {
                        "index": st.index,
                        "name": st.name,
                        "status": st.status,
                        "detail": st.detail,
                        "uptime_s": (now - st.up_since) if st.up_since is not None else None,
                        "restarts": st.restarts,
                    }
                )
        return sorted(rows, key=lambda r: r["index"])

    def reset_instance(self, index: int) -> None:
        """Tira uma instância do estado 'desisti' e zera as contagens."""
        with self._lock:
            st = self.states.get(index)
            if st is None:
                return
            st.l1.clear()
            st.l2.clear()
            st.adb_fail = st.proc_fail = st.fg_fail = 0
            st.last_hash = None
            st.last_change = self.now()
        self._set(st, "checking", "reiniciada manualmente")

    # ------------------------------------------------------------------ utilidades
    def _sleep(self, seconds: float) -> bool:
        """Dorme `seconds`. Devolve True se pediram para parar."""
        if self._sleep_fn is not None:
            self._sleep_fn(seconds)
            return self._stop.is_set()
        return self._stop.wait(seconds)

    def _wait_for(self, cond: Callable[[], bool], timeout: float, step: float = 3) -> bool:
        deadline = self.now() + timeout
        while True:
            try:
                if cond():
                    return True
            except Exception:
                pass
            if self.now() >= deadline:
                return False
            if self._sleep(step):
                return False

    def _label(self, st: InstanceState) -> str:
        return f"#{st.index} {st.name}".strip()

    def _set(self, st: InstanceState, status: str, detail: str = "") -> None:
        with self._lock:
            changed = (st.status, st.detail) != (status, detail)
            st.status, st.detail = status, detail
        if changed:
            self.on_update(st)

    def _notify(self, text: str) -> None:
        if self.notifier is not None:
            try:
                self.notifier.send(text)
            except Exception as exc:
                self.log(f"Falha ao enviar aviso: {exc!r}")

    def _may_act(self, st: InstanceState) -> bool:
        return st.armed or bool(self.cfg.act_on_idle_instances)

    # ------------------------------------------------------------------ laço
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:
                self.log(f"Erro no vigia: {exc!r}")
                errorlog.record("vigia", exc)
            if self._sleep(max(5, int(self.cfg.check_interval_s))):
                break
        self.log("Vigia parado.")

    def tick(self) -> None:
        for index in list(self.states):
            if self._stop.is_set():
                return
            st = self.states[index]
            try:
                self._check(st)
            except Exception as exc:
                self.log(f"[{self._label(st)}] erro na checagem: {exc!r}")
                errorlog.record(f"vigia/{self._label(st)}", exc)

    def _strike(self, st: InstanceState, attr: str, reason: str, level: int) -> None:
        """Conta uma falha seguida; só age quando atinge `confirm_checks`."""
        need = max(1, int(self.cfg.confirm_checks))
        n = getattr(st, attr) + 1
        setattr(st, attr, n)
        if n < need:
            self._set(st, "checking", f"{reason} ({n}/{need})")
        elif self._may_act(st):
            self._recover(st, level, reason)
        else:
            self._set(st, "waiting", f"{reason} (vigia aguarda você abrir o jogo)")

    def _check(self, st: InstanceState) -> None:
        cfg, b, i = self.cfg, self.backend, st.index
        if st.status == "gave_up":
            return
        now = self.now()

        # 1) o emulador está aberto?
        if not b.is_running(i):
            st.up_since = None
            st.last_hash = None
            if self._may_act(st):
                self._recover(st, 2, "emulador fechado")
            else:
                self._set(st, "idle", "emulador fechado")
            return
        if st.up_since is None:
            st.up_since = now

        # 2) o ADB responde?
        if not b.adb_alive(i):
            self._strike(st, "adb_fail", "sem resposta do ADB", 2)
            return
        st.adb_fail = 0

        # 3) o Fate está rodando e em primeiro plano?
        package = cfg.resolved_package()
        if not b.fate_running(i, package):
            self._strike(st, "proc_fail", "Fate fechado", 1)
            return
        st.proc_fail = 0
        if not b.fate_foreground(i, package):
            self._strike(st, "fg_fail", "Fate fora de primeiro plano", 1)
            return
        st.fg_fail = 0
        st.armed = True

        # 4) a tela está mudando?
        digest = b.screen_hash(i)
        if digest is None:
            self._strike(st, "adb_fail", "não consegui capturar a tela", 2)
            return
        st.adb_fail = 0
        if digest != st.last_hash:
            st.last_hash = digest
            st.last_change = now
            self._set(st, "ok", "")
            return
        idle = now - st.last_change
        if idle >= cfg.freeze_minutes * 60:
            self._recover(st, 1, f"tela parada há {int(idle // 60)} min")
        else:
            self._set(st, "ok", f"tela parada há {int(idle)} s")

    # ------------------------------------------------------------------ recuperação
    def _recover(self, st: InstanceState, level: int, reason: str) -> None:
        cfg = self.cfg
        label = self._label(st)
        with self._recover_lock:
            now = self.now()
            cutoff = now - cfg.window_minutes * 60
            st.l1 = [t for t in st.l1 if t >= cutoff]
            st.l2 = [t for t in st.l2 if t >= cutoff]

            if level == 1 and len(st.l1) >= cfg.escalate_after:
                level = 2
                reason += " (reabrir o jogo não resolveu)"
            if level == 2 and len(st.l2) >= cfg.give_up_after:
                self._set(st, "gave_up", reason)
                self.log(f"[{label}] desisti: {reason}")
                self._notify(
                    f"🛑 {label}: {reason}. Já reiniciei várias vezes na última hora, "
                    f"parei de mexer nessa instância. Ela precisa de você."
                )
                return

            if cfg.only_warn:
                self._set(st, "problem", reason)
                if now - st.last_warn >= 600:
                    st.last_warn = now
                    self.log(f"[{label}] {reason} (modo só avisar: nada foi feito)")
                    self._notify(f"⚠️ {label}: {reason}. (modo só avisar: não fiz nada)")
                return

            (st.l1 if level == 1 else st.l2).append(now)
            st.restarts += 1
            what = "o Fate" if level == 1 else "o emulador"
            self._set(st, "recovering", f"{reason}: reiniciando {what}")
            self.log(f"[{label}] {reason}: reiniciando {what}")
            self._notify(f"⚠️ {label}: {reason}. Reiniciando {what}.")

            ok = self._do_level2(st) if level == 2 else self._do_level1(st)
            self._after_recovery(st, ok, label)

    def _after_recovery(self, st: InstanceState, ok: bool, label: str) -> None:
        end = self.now()
        st.last_change = end
        st.last_hash = None
        st.adb_fail = st.proc_fail = st.fg_fail = 0
        if self._stop.is_set():
            self._set(st, "stopped", "interrompida durante a recuperação")
            return
        if ok:
            st.up_since = end
            self._set(st, "ok", "recuperada")
            self.log(f"[{label}] recuperada")
            self._notify(f"✅ {label}: de volta.")
        else:
            self._set(st, "problem", "a recuperação falhou")
            self.log(f"[{label}] a recuperação falhou")
            errorlog.record("recuperação", message=f"{label}: a recuperação falhou")
            self._notify(f"❌ {label}: a recuperação falhou, vou tentar de novo na próxima checagem.")

    def _do_level1(self, st: InstanceState) -> bool:
        """Fecha só o Fate (o FGA e a acessibilidade continuam vivos), reabre e aperta o play do FGA."""
        cfg, b, i = self.cfg, self.backend, st.index
        package = cfg.resolved_package()
        b.force_stop(i, package)
        if self._sleep(3):
            return False
        b.start_app(i, package)
        opened = self._wait_for(lambda: b.fate_running(i, package) and b.fate_foreground(i, package), 60, 3)
        if not opened:
            self.log(f"[{self._label(st)}] o Fate não abriu")
            return False
        if self._sleep(cfg.fate_load_wait_s):
            return False
        return self._post_launch_taps(st)

    def _post_launch_taps(self, st: InstanceState) -> bool:
        cfg, b, i = self.cfg, self.backend, st.index
        if cfg.tap_resume:
            b.tap_fraction(i, cfg.tap_resume[0], cfg.tap_resume[1])
            if self._sleep(5):
                return False
        if cfg.press_fga_after_restart:
            if cfg.tap_fga_play:
                b.tap_fraction(i, cfg.tap_fga_play[0], cfg.tap_fga_play[1])
                if self._sleep(3):
                    return False
            else:
                self.log(f"[{self._label(st)}] sem ponto do play do FGA calibrado: o FGA não foi acionado")
        return True

    def _do_level2(self, st: InstanceState) -> bool:
        """Fecha o emulador, abre de novo, espera o Android e então refaz o nível 1."""
        cfg, b, i = self.cfg, self.backend, st.index
        b.quit(i)
        self._wait_for(lambda: not b.is_running(i), 60, 2)
        if self._sleep(5):
            return False
        b.launch(i)
        booted = self._wait_for(
            lambda: b.is_running(i) and b.adb_alive(i) and b.boot_completed(i),
            cfg.boot_timeout_s,
            5,
        )
        if not booted:
            self.log(f"[{self._label(st)}] o emulador não terminou de iniciar a tempo")
            return False
        if self._sleep(10):
            return False
        return self._do_level1(st)

    def force_recovery(self, index: int, level: int = 1) -> bool:
        """Roda a recuperação agora, sem as travas do vigia (usado pelo botão 'Testar recuperação')."""
        with self._lock:
            st = self.states.get(index)
            if st is None:
                st = self.states.setdefault(index, InstanceState(index=index))
        label = self._label(st)
        with self._recover_lock:
            self._set(st, "recovering", "teste manual")
            self.log(f"[{label}] teste manual de recuperação (nível {level})")
            ok = self._do_level2(st) if level == 2 else self._do_level1(st)
            self._after_recovery(st, ok, label)
        return ok
