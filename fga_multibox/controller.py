"""O cérebro do programa: guarda a configuração, comanda o LDPlayer e o vigia.

A interface (a página em fga_multibox/web) só mostra o estado e chama estas ações.
Tudo que demora roda em segundo plano; a interface consulta `state()` a cada segundo.
"""
from __future__ import annotations

import base64
import collections
import dataclasses
import logging
import threading
import time
from logging.handlers import RotatingFileHandler
from typing import Any, Callable, Deque, Dict, List, Optional

from .config import LOG_PATH, PACKAGES, Config, parse_instances
from .ldplayer import Instance, LDError, LDPlayer, find_ld_dir
from .navigator import NavError, go_to_quest
from . import __version__, errorlog, updater
from .notify import Notifier
from . import quests as quest_db
from .opener import open_instances
from .sysinfo import MemInfo, classify, memory_status
from .watchdog import STATUS_LABELS, Watchdog

TAP_ATTRS = {"fga_play": "tap_fga_play", "resume": "tap_resume"}
TONES = {"ok": "ok", "checking": "warn", "recovering": "warn", "waiting": "warn",
         "problem": "bad", "gave_up": "bad", "idle": "idle", "stopped": "idle"}


class ActionError(Exception):
    """Erro 'esperado', com uma mensagem pronta para mostrar à pessoa."""


def _spec(group: str, key: str, kind: str, label: str, help: str = "", **extra: Any) -> Dict[str, Any]:
    return {"group": group, "key": key, "kind": kind, "label": label, "help": help, **extra}


SPECS: List[Dict[str, Any]] = [
    _spec("Geral", "instances", "str", "Instâncias a usar",
          "Os números das instâncias do LDPlayer. 0-4 são cinco instâncias; 1,2,4 escolhe só essas."),
    _spec("Geral", "ldplayer_dir", "dir", "Pasta do LDPlayer",
          "Onde o LDPlayer está instalado. O programa costuma achar sozinho."),
    _spec("Geral", "server", "choice", "Servidor do Fate", "Qual versão do jogo é usada.", options=list(PACKAGES)),
    _spec("Geral", "auto_check_updates", "bool", "Procurar atualizações ao abrir",
          "Avisa no painel quando houver uma versão nova no GitHub. Nunca atualiza sozinho."),
    _spec("Geral", "package", "str", "Pacote do jogo (opcional)", "Só preencha se o seu servidor for diferente dos acima."),

    _spec("Instâncias leves", "resolution_w", "int", "Largura da tela", "960 é o que ela já usa.", min=320),
    _spec("Instâncias leves", "resolution_h", "int", "Altura da tela", "540 combina com 960.", min=240),
    _spec("Instâncias leves", "dpi", "int", "DPI", "160 deixa tudo leve.", min=72),
    _spec("Instâncias leves", "cpu", "int", "Núcleos do processador", "2 por instância é o ideal para várias abertas.", min=1),
    _spec("Instâncias leves", "memory_mb", "int", "Memória (MB)", "2048 MB = 2 GB por instância.", min=512),
    _spec("Instâncias leves", "fps", "int", "FPS máximo", "30 basta para o FGA.", min=1),
    _spec("Instâncias leves", "mute_audio", "bool", "Emulador mudo", "Desliga o som das instâncias."),

    _spec("Memória do computador", "mem_warn_percent", "int", "Avisar acima de (% em uso)",
          "O medidor fica amarelo a partir daqui.", min=50),
    _spec("Memória do computador", "mem_limit_percent", "int", "Parar de abrir instâncias acima de (%)",
          "Ao abrir tudo, o programa para antes de passar disso.", min=50),

    _spec("Vigia automático", "check_interval_s", "int", "Conferir a cada (segundos)", "", min=10),
    _spec("Vigia automático", "freeze_minutes", "int", "Considerar travada após (minutos com a tela parada)", "", min=1),
    _spec("Vigia automático", "fate_load_wait_s", "int", "Esperar depois de abrir o Fate (segundos)",
          "Tempo para o jogo carregar antes de apertar o play do FGA.", min=10),
    _spec("Vigia automático", "confirm_checks", "int", "Falhas seguidas antes de agir",
          "Evita agir por um engano de uma checagem só.", min=1),
    _spec("Vigia automático", "escalate_after", "int", "Reaberturas do Fate antes de reiniciar o emulador", "", min=1),
    _spec("Vigia automático", "give_up_after", "int", "Reinícios do emulador antes de desistir",
          "Depois disso ele para de mexer e te avisa.", min=1),
    _spec("Vigia automático", "window_minutes", "int", "Janela de contagem (minutos)",
          "As tentativas mais antigas que isso deixam de contar.", min=5),
    _spec("Vigia automático", "press_fga_after_restart", "bool", "Apertar o play do FGA depois de reabrir", ""),
    _spec("Vigia automático", "act_on_idle_instances", "bool", "Agir também onde o Fate já estava fechado",
          "Desligado: o vigia só cuida do que já viu funcionando."),

    _spec("Abertura das instâncias", "launch_delay_s", "int", "Intervalo entre aberturas (segundos)",
          "Abrir devagar evita travar o computador.", min=0),
    _spec("Abertura das instâncias", "boot_timeout_s", "int", "Tempo máximo de boot (segundos)", "", min=30),
    _spec("Abertura das instâncias", "adb_base_port", "int", "Porta ADB da instância 0",
          "Quase sempre 5554. Mude só se o Diagnóstico pedir.", min=1),

    _spec("Avisos", "notify_windows", "bool", "Notificação do Windows",
          "Mostra um aviso no canto da tela do computador quando uma janela travar, voltar ou precisar de você."),
    _spec("Avisos", "telegram_token", "str", "Telegram: token do bot", "", secret=True),
    _spec("Avisos", "telegram_chat_id", "str", "Telegram: chat id"),
    _spec("Avisos", "discord_webhook", "str", "Discord: endereço do webhook"),
]
SPEC_BY_KEY = {s["key"]: s for s in SPECS}


class Controller:
    def __init__(
        self,
        cfg: Optional[Config] = None,
        ld_factory: Optional[Callable[[str, int, int], Any]] = None,
        memory_fn: Callable[[], Optional[MemInfo]] = memory_status,
        persist: bool = True,
        settle_s: float = 8,
        demo: bool = False,
    ):
        self.cfg = cfg if cfg is not None else Config.load()
        if not self.cfg.ldplayer_dir and not demo:
            self.cfg.ldplayer_dir = find_ld_dir()
        self.persist = persist
        self.settle_s = settle_s
        self.demo = demo
        self.memory_fn = memory_fn
        self.ld_factory = ld_factory or (lambda d, p, s: LDPlayer(d, p, s))
        self.notifier = Notifier(self.cfg)
        self.update: Dict[str, Any] = {"available": False, "checking": False, "version": "", "notes": "", "page": "", "error": ""}
        self._update_check = updater.check
        self._update_apply = updater.download_and_apply
        self.watchdog: Optional[Watchdog] = None
        self.listed: List[Instance] = []
        self.last_seen = time.time()
        self.on_shutdown: Optional[Callable[[], None]] = None

        self._ld_obj: Any = None
        self._ld_key: Any = None
        self._lock = threading.RLock()
        self._busy: Dict[str, int] = {}
        self._logbuf: Deque[Dict[str, Any]] = collections.deque(maxlen=500)
        self._log_id = 0
        self._toasts: List[Dict[str, str]] = []
        self._setup_file_log()
        self.log("Pronto.")

    # ------------------------------------------------------------------ registro e avisos na tela
    def _setup_file_log(self) -> None:
        if self.demo:
            return
        logger = logging.getLogger("fga")
        if logger.handlers:
            return
        try:
            handler = RotatingFileHandler(LOG_PATH, maxBytes=500_000, backupCount=2, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            logger.setLevel(logging.INFO)
            logger.addHandler(handler)
        except OSError:
            pass

    @staticmethod
    def _tone(msg: str) -> str:
        low = msg.lower()
        if any(w in low for w in ("erro", "falhou", "desisti", "problema")):
            return "bad"
        if any(w in low for w in ("atenção", "memória alta", "parei", "aviso")):
            return "warn"
        if any(w in low for w in ("recuperada", "de volta", "salv", "todas abertas", "criados", "pronto", "aplicad")):
            return "ok"
        return "info"

    def log(self, msg: str) -> None:
        logging.getLogger("fga").info(msg)
        with self._lock:
            self._log_id += 1
            self._logbuf.append({"id": self._log_id, "t": time.strftime("%H:%M:%S"),
                                 "msg": msg, "tone": self._tone(msg)})

    def toast(self, kind: str, title: str, text: str = "") -> None:
        with self._lock:
            self._toasts.append({"kind": kind, "title": title, "text": text})

    def bg(self, name: str, fn: Callable[[], None]) -> None:
        def runner() -> None:
            with self._lock:
                self._busy[name] = self._busy.get(name, 0) + 1
            try:
                fn()
            except (LDError, ActionError) as exc:
                self.log(f"Erro ({name}): {exc}")
                errorlog.record(name, message=str(exc))
                self.toast("error", "Não deu certo", str(exc))
            except Exception as exc:  # não deixa a thread morrer calada
                self.log(f"Erro inesperado ({name}): {exc!r}")
                errorlog.record(name, exc)
                self.toast("error", "Algo deu errado dentro do programa",
                           "Gere o relatório em Configurações > Ajuda e mande para quem montou o programa.")
            finally:
                with self._lock:
                    self._busy[name] -= 1
                    if self._busy[name] <= 0:
                        del self._busy[name]

        threading.Thread(target=runner, name=name, daemon=True).start()

    # ------------------------------------------------------------------ utilidades
    def _save(self) -> None:
        if not self.persist:
            return
        try:
            self.cfg.save()
        except OSError as exc:
            self.log(f"Não consegui salvar as configurações: {exc}")

    def _backend(self) -> Any:
        key = (self.cfg.ldplayer_dir.strip(), self.cfg.adb_base_port, self.cfg.adb_port_step)
        if self._ld_obj is None or self._ld_key != key:
            self._ld_obj = self.ld_factory(*key)
            self._ld_key = key
        try:
            self._ld_obj.check()
        except LDError as exc:
            raise ActionError(str(exc)) from None
        return self._ld_obj

    def _indices(self) -> List[int]:
        try:
            return parse_instances(self.cfg.instances)
        except ValueError as exc:
            raise ActionError(str(exc)) from None

    def _names(self) -> Dict[int, str]:
        return {inst.index: inst.name for inst in self.listed}

    def _index(self, value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ActionError("Escolha uma instância primeiro.") from None

    def _watchdog_running(self) -> bool:
        return bool(self.watchdog and self.watchdog.is_running())

    # ------------------------------------------------------------------ estado para a tela
    def _ld_status(self) -> Dict[str, Any]:
        try:
            self._backend()
            return {"ok": True, "error": ""}
        except ActionError as exc:
            return {"ok": False, "error": str(exc)}

    def state(self, since: int = 0) -> Dict[str, Any]:
        self.last_seen = time.time()
        rows: List[Dict[str, Any]] = []
        wd_on = self._watchdog_running()
        if wd_on and self.watchdog is not None:
            for s in self.watchdog.snapshot():
                rows.append({"index": s["index"], "name": s["name"], "status": s["status"],
                             "tone": TONES.get(s["status"], "idle"), "label": STATUS_LABELS.get(s["status"], s["status"]),
                             "detail": s["detail"], "uptime_s": s["uptime_s"], "restarts": s["restarts"]})
        else:
            for inst in self.listed:
                status = "ok" if inst.running else "idle"
                rows.append({"index": inst.index, "name": inst.name, "status": status, "tone": TONES[status],
                             "label": "Aberta" if inst.running else "Fechada", "detail": "",
                             "uptime_s": None, "restarts": 0, "open": inst.running})

        memory = None
        info = self.memory_fn()
        if info is not None:
            memory = {"percent": info.percent, "used_gb": round(info.used_mb / 1024, 1),
                      "total_gb": round(info.total_mb / 1024, 1),
                      "level": classify(info.percent, self.cfg.mem_warn_percent, self.cfg.mem_limit_percent)}

        with self._lock:
            log = [e for e in self._logbuf if e["id"] > since]
            toasts, self._toasts = self._toasts, []
            busy = sorted(self._busy)
        return {
            "ok": True, "demo": self.demo, "theme": self.cfg.theme,
            "instances": rows, "memory": memory, "log": log, "toasts": toasts, "busy": busy,
            "vigia": {"on": wd_on, "only_warn": self.cfg.only_warn},
            "taps": {"fga_play": bool(self.cfg.tap_fga_play), "resume": bool(self.cfg.tap_resume)},
            "ld": self._ld_status(),
            "version": __version__, "update": {k: v for k, v in self.update.items() if not k.startswith("_")},
            "can_freeze": hasattr(self._ld_obj, "freeze"),
        }

    # ------------------------------------------------------------------ configurações
    def get_settings(self) -> Dict[str, Any]:
        return {"ok": True, "values": {s["key"]: getattr(self.cfg, s["key"]) for s in SPECS}, "specs": SPECS}

    def save_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        new = dataclasses.replace(self.cfg)
        for key, raw in (values or {}).items():
            spec = SPEC_BY_KEY.get(key)
            if spec is None:
                continue
            label = spec["label"]
            if spec["kind"] == "int":
                try:
                    value: Any = int(str(raw).strip())
                except ValueError:
                    return {"ok": False, "error": f"'{label}' precisa ser um número inteiro."}
                if value < spec.get("min", 0):
                    return {"ok": False, "error": f"'{label}' não pode ser menor que {spec['min']}."}
            elif spec["kind"] == "bool":
                value = bool(raw)
            elif spec["kind"] == "choice":
                if raw not in spec["options"]:
                    return {"ok": False, "error": f"Escolha uma opção válida em '{label}'."}
                value = raw
            else:
                value = str(raw).strip()
            setattr(new, key, value)
        try:
            parse_instances(new.instances)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not (new.mem_warn_percent < new.mem_limit_percent <= 99):
            return {"ok": False, "error": "Na memória, o 'avisar acima de' precisa ser menor que o 'parar de abrir "
                                          "acima de', e o limite não pode passar de 99."}
        for f in dataclasses.fields(Config):  # copia no mesmo objeto, para o vigia enxergar as mudanças
            setattr(self.cfg, f.name, getattr(new, f.name))
        self._save()
        self.log("Configurações salvas.")
        return {"ok": True}

    def set_theme(self, theme: str) -> Dict[str, Any]:
        if theme in ("dark", "light"):
            self.cfg.theme = theme
            self._save()
        return {"ok": True}

    def set_only_warn(self, value: bool) -> Dict[str, Any]:
        self.cfg.only_warn = bool(value)
        self._save()
        self.log("Modo só avisar ligado: o vigia só observa e avisa." if value
                 else "Modo só avisar desligado: o vigia volta a consertar sozinho.")
        return {"ok": True}

    # ------------------------------------------------------------------ instâncias
    def refresh(self) -> Dict[str, Any]:
        ld = self._backend()

        def work() -> None:
            self.listed = ld.list_instances()
            self.log(f"{len(self.listed)} instância(s) encontrada(s) no LDPlayer.")

        self.bg("listar", work)
        return {"ok": True}

    def open_all(self) -> Dict[str, Any]:
        indices, ld, cfg = self._indices(), self._backend(), self.cfg

        def work() -> None:
            self.log(f"Abrindo {len(indices)} instância(s), com {cfg.launch_delay_s} s entre cada uma "
                     f"(paro se a memória passar de {cfg.mem_limit_percent}%).")
            opened, stopped_at = open_instances(ld, indices, cfg, self.memory_fn, self.log, time.sleep)
            if opened:
                time.sleep(self.settle_s)
                try:
                    ld.sort_windows()
                except LDError:
                    pass
            self.listed = ld.list_instances()
            if stopped_at is None:
                self.log("Todas abertas.")
            else:
                self.toast("warn", "Memória alta",
                           f"Parei de abrir antes da instância {stopped_at}, porque a memória do computador "
                           f"passou de {cfg.mem_limit_percent}%. Feche programas ou use menos instâncias.")

        self.bg("abrir-todas", work)
        return {"ok": True}

    def close_all(self) -> Dict[str, Any]:
        indices, ld = self._indices(), self._backend()
        if self._watchdog_running():
            raise ActionError("Desligue o vigia antes de fechar as instâncias, senão ele abre tudo de novo.")

        def work() -> None:
            for i in indices:
                if ld.is_running(i):
                    ld.quit(i)
                    self.log(f"Instância {i}: fechando.")
            self.listed = ld.list_instances()

        self.bg("fechar-todas", work)
        return {"ok": True}

    def arrange(self) -> Dict[str, Any]:
        ld = self._backend()
        self.bg("organizar", ld.sort_windows)
        return {"ok": True}

    def create_clones(self, master: Any, count: Any) -> Dict[str, Any]:
        ld = self._backend()
        master_i = self._index(master)
        try:
            n_clones = int(count)
        except (TypeError, ValueError):
            raise ActionError("Diga quantos clones criar.") from None
        if not 1 <= n_clones <= 20:
            raise ActionError("Crie entre 1 e 20 clones por vez.")

        def work() -> None:
            existing = {inst.name for inst in ld.list_instances()}
            n = 1
            for _ in range(n_clones):
                while f"FGA-{n}" in existing:
                    n += 1
                name = f"FGA-{n}"
                self.log(f"Clonando a instância {master_i} em '{name}' (pode demorar)...")
                ld.copy(name, master_i)
                existing.add(name)
            self.listed = ld.list_instances()
            self.log("Clones criados. Entre em cada um e troque a conta do Fate.")

        self.bg("clonar", work)
        return {"ok": True}

    def apply_light(self) -> Dict[str, Any]:
        ld, cfg = self._backend(), self.cfg
        indices = self._indices()

        def work() -> None:
            running = [i for i in indices if ld.is_running(i)]
            if running:
                self.toast("warn", "Feche as instâncias antes",
                           f"As instâncias {', '.join(map(str, running))} estão abertas. O LDPlayer só aceita "
                           f"essas mudanças com a instância fechada.")
                return
            for i in indices:
                ld.modify(i, cfg.resolution_w, cfg.resolution_h, cfg.dpi, cfg.cpu, cfg.memory_mb)
                self.log(f"Instância {i}: configuração aplicada.")
            ld.global_setting(cfg.fps, not cfg.mute_audio)
            self.log(f"FPS {cfg.fps} e áudio {'mudo' if cfg.mute_audio else 'ligado'} aplicados.")
            self.toast("ok", "Configuração leve aplicada", f"{len(indices)} instância(s) ajustada(s).")

        self.bg("aplicar-config", work)
        return {"ok": True}

    # ------------------------------------------------------------------ vigia
    def _make_watchdog(self, ld: Any) -> Watchdog:
        return Watchdog(ld, self.cfg, self.notifier, log=self.log)

    def set_vigia(self, on: bool) -> Dict[str, Any]:
        if not on:
            if self.watchdog:
                self.watchdog.stop()
                self.log("Parando o vigia...")
            return {"ok": True}
        if self._watchdog_running():
            return {"ok": True}
        indices, ld = self._indices(), self._backend()
        if not self.listed:
            try:
                self.listed = ld.list_instances()
            except LDError:
                pass
        self.watchdog = self._make_watchdog(ld)
        self.watchdog.start(indices, self._names())
        if self.cfg.only_warn:
            self.log("Modo só avisar ligado: o vigia só observa e avisa.")
        if not self.cfg.tap_fga_play and self.cfg.press_fga_after_restart:
            self.log("Atenção: o botão do FGA ainda não foi marcado, então o vigia não vai conseguir ligar o FGA.")
        return {"ok": True}

    def test_recovery(self, index: Any) -> Dict[str, Any]:
        i = self._index(index)
        ld = self._backend()
        wd = self.watchdog or self._make_watchdog(ld)
        self.watchdog = wd
        self.bg("teste-recuperacao", lambda: wd.force_recovery(i, 1))
        return {"ok": True}

    def reset_instance(self, index: Any) -> Dict[str, Any]:
        i = self._index(index)
        if self.watchdog:
            self.watchdog.reset_instance(i)
            self.log(f"Instância {i}: o vigia vai voltar a cuidar dela.")
        return {"ok": True}

    def diagnose(self, index: Any) -> Dict[str, Any]:
        i = self._index(index)
        ld = self._backend()
        lines = ld.diagnose(i, self.cfg.resolved_package())
        self.log(f"--- Diagnóstico da instância {i} ---")
        for line in lines:
            self.log(line)
        return {"ok": True, "lines": lines}

    # ------------------------------------------------------------------ avisos
    def notify_test(self) -> Dict[str, Any]:
        if not self.notifier.configured():
            raise ActionError("Ligue a notificação do Windows ou preencha o Telegram/Discord e salve antes de testar.")
        results = self.notifier.send("✅ Teste do FGA Multibox: os avisos estão funcionando.", wait=True)
        out = [{"channel": ch, "ok": ok} for ch, ok in results]
        for r in out:
            self.log(f"Aviso de teste no {r['channel']}: {'enviado' if r['ok'] else 'FALHOU (confira os dados)'}")
        return {"ok": True, "results": out}

    # ------------------------------------------------------------------ marcar o botão do FGA
    def screenshot(self, index: Any) -> Dict[str, Any]:
        i = self._index(index)
        png = self._backend().screenshot_png(i)
        if not png:
            raise ActionError("Não consegui capturar a tela dessa instância. Ela está aberta? "
                              "Rode o Diagnóstico para ver o que falta.")
        return {"ok": True, "png": base64.b64encode(png).decode("ascii"),
                "taps": {k: getattr(self.cfg, a) for k, a in TAP_ATTRS.items()}}

    def set_tap(self, which: str, x: Any, y: Any) -> Dict[str, Any]:
        attr = TAP_ATTRS.get(which)
        try:
            fx, fy = float(x), float(y)
        except (TypeError, ValueError):
            raise ActionError("Clique em cima do botão na imagem primeiro.") from None
        if attr is None or not (0 <= fx <= 1 and 0 <= fy <= 1):
            raise ActionError("Ponto inválido.")
        setattr(self.cfg, attr, [round(fx, 4), round(fy, 4)])
        self._save()
        self.log("Botão do FGA marcado." if which == "fga_play" else "Botão de retomar marcado.")
        return {"ok": True}

    def clear_tap(self, which: str) -> Dict[str, Any]:
        attr = TAP_ATTRS.get(which)
        if attr is None:
            raise ActionError("Ponto inválido.")
        setattr(self.cfg, attr, None)
        self._save()
        return {"ok": True}

    def test_tap(self, index: Any, which: str) -> Dict[str, Any]:
        i = self._index(index)
        attr = TAP_ATTRS.get(which)
        saved = getattr(self.cfg, attr) if attr else None
        if not saved:
            raise ActionError("Salve o ponto antes de testar.")
        self._backend().tap_fraction(i, saved[0], saved[1])
        return {"ok": True}

    # ------------------------------------------------------------------ relatório de erros
    def make_report(self) -> Dict[str, Any]:
        st = self.state(0)
        rows = ["#%s %s (%s)" % (r["index"], r["name"], r["label"]) for r in st["instances"]]
        summary = ["Instâncias: " + (", ".join(rows) or "nenhuma listada"),
                   f"Vigia ligado: {st['vigia']['on']} (só avisar: {st['vigia']['only_warn']})",
                   f"Ocupado com: {', '.join(st['busy']) or 'nada'}",
                   f"LDPlayer: {'ok' if st['ld']['ok'] else st['ld'].get('error')}",
                   f"Pasta do LDPlayer: {self.cfg.ldplayer_dir or '(automática)'}",
                   f"Servidor/pacote: {self.cfg.server} / {self.cfg.resolved_package()}"]
        if st["memory"]:
            summary.append(f"Memória: {st['memory']['percent']}% ({st['memory']['used_gb']} de {st['memory']['total_gb']} GB)")
        with self._lock:
            activity = [f"{e['t']} {e['msg']}" for e in self._logbuf]
        path = errorlog.build_report(self.cfg, summary, activity)
        shown = errorlog.reveal(path)
        self.log(f"Relatório gerado: {path.name}")
        return {"ok": True, "path": str(path), "folder": str(path.parent), "revealed": shown}

    # ------------------------------------------------------------------ atualização
    def check_update(self, manual: bool = False) -> Dict[str, Any]:
        if self.update.get("checking"):
            return {"ok": True}
        self.update.update(checking=True, error="")

        def work() -> None:
            try:
                info = self._update_check()
                self.update.update(available=bool(info["available"]), version=info["version"], notes=info["notes"],
                                   page=info["page"], error="", _info=info)
                if manual and info.get("pending"):
                    self.toast("warn", f"A versão {info['version']} ainda não está pronta",
                               "Ela foi publicada no GitHub, mas sem o arquivo do programa. Se o GitHub ainda está "
                               "gerando, tente de novo em alguns minutos. Se não, confira a aba Actions do repositório.")
                elif manual and not info["available"]:
                    self.toast("ok", "Tudo em dia", f"Você já está na versão mais nova ({__version__}).")
            except updater.UpdateError as exc:
                self.update["error"] = str(exc) if manual else ""
                if manual:
                    self.toast("error", "Não consegui verificar", str(exc))
            finally:
                self.update["checking"] = False

        threading.Thread(target=work, name="update-check", daemon=True).start()
        return {"ok": True}

    def apply_update(self) -> Dict[str, Any]:
        info = self.update.get("_info")
        if not info or not info.get("available"):
            raise ActionError("Não há atualização para instalar.")
        if self._watchdog_running():
            raise ActionError("Desligue o vigia antes de atualizar.")
        if self._busy:
            raise ActionError("Espere o programa terminar o que está fazendo e tente de novo.")

        def work() -> None:
            try:
                self._update_apply(info, self.log)
            except updater.UpdateError as exc:
                raise ActionError(str(exc)) from None
            self.toast("ok", "Atualizado", "O programa vai reabrir sozinho.")
            time.sleep(1.0)
            if self.on_shutdown:
                self.on_shutdown()

        self.bg("atualizar", work)
        return {"ok": True}

    # ------------------------------------------------------------------ ir até a quest
    def quest_catalog(self) -> Dict[str, Any]:
        points = []
        for pid, (label, _x, _y, where) in quest_db.POINTS.items():
            x, y = quest_db.point(pid, self.cfg.nav_points)
            points.append({"id": pid, "label": label, "where": where, "x": x, "y": y,
                           "custom": pid in (self.cfg.nav_points or {})})
        return {"ok": True, "sections": quest_db.QUESTS, "points": points,
                "choice": {"section": self.cfg.nav_section, "world": self.cfg.nav_world, "quest": self.cfg.nav_quest}}

    def nav_go(self, index: Any, section: str, world: str, quest: str) -> Dict[str, Any]:
        try:
            quest_db.find(section, world, quest)
        except KeyError:
            raise ActionError("Escolha a seção, o mundo e a quest.") from None
        ld, cfg = self._backend(), self.cfg
        if index in (None, "", "all"):
            targets = [i.index for i in self.listed if i.running and i.index in self._indices()]
        else:
            targets = [self._index(index)]
        if not targets:
            raise ActionError("Nenhuma janela aberta para mandar até a quest.")
        if self._watchdog_running():
            raise ActionError("Desligue o vigia antes de navegar, senão ele pode estranhar a tela mudando.")
        cfg.nav_section, cfg.nav_world, cfg.nav_quest = section, world, quest
        self._save()
        for i in targets:
            def work(i: int = i) -> None:
                try:
                    go_to_quest(ld, i, cfg, section, world, quest, self.log, press_fga=True)
                except NavError as exc:
                    self.log(f"Erro (quest): {exc}")
                    self.toast("error", "Não cheguei na quest", str(exc))
            self.bg(f"quest-{i}", work)
        return {"ok": True, "count": len(targets)}

    def nav_set_point(self, pid: str, x: Any, y: Any) -> Dict[str, Any]:
        if pid not in quest_db.POINTS:
            raise ActionError("Ponto desconhecido.")
        try:
            fx, fy = float(x), float(y)
        except (TypeError, ValueError):
            raise ActionError("Clique na imagem primeiro.") from None
        if not (0 <= fx <= 1 and 0 <= fy <= 1):
            raise ActionError("Ponto inválido.")
        self.cfg.nav_points = {**(self.cfg.nav_points or {}), pid: [round(fx, 4), round(fy, 4)]}
        self._save()
        return {"ok": True}

    def nav_reset_point(self, pid: str) -> Dict[str, Any]:
        pts = dict(self.cfg.nav_points or {})
        pts.pop(pid, None)
        self.cfg.nav_points = pts
        self._save()
        return {"ok": True}

    def nav_test_point(self, index: Any, pid: str) -> Dict[str, Any]:
        if pid not in quest_db.POINTS:
            raise ActionError("Ponto desconhecido.")
        x, y = quest_db.point(pid, self.cfg.nav_points)
        self._backend().tap_fraction(self._index(index), x, y)
        return {"ok": True}

    # ------------------------------------------------------------------ demonstração e saída
    def demo_freeze(self, index: Any) -> Dict[str, Any]:
        ld = self._ld_obj
        if not hasattr(ld, "freeze"):
            raise ActionError("Só existe no modo demonstração.")
        ld.freeze(self._index(index))
        return {"ok": True}

    def shutdown(self) -> Dict[str, Any]:
        if self.watchdog:
            self.watchdog.stop()
        if self.on_shutdown:
            threading.Thread(target=self.on_shutdown, daemon=True).start()
        return {"ok": True}
