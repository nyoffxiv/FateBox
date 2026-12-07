"""Controle do LDPlayer: console (abrir, fechar, configurar) e ADB (olhar a tela e tocar)."""
from __future__ import annotations

import hashlib
import os
import struct
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

COMMON_DIRS = [
    r"C:\LDPlayer\LDPlayer9",
    r"C:\LDPlayer\LDPlayer4.0",
    r"D:\LDPlayer\LDPlayer9",
    r"E:\LDPlayer\LDPlayer9",
    r"C:\Program Files\LDPlayer\LDPlayer9",
    r"C:\Program Files (x86)\LDPlayer\LDPlayer9",
]


class LDError(Exception):
    """Problema ao falar com o LDPlayer (pasta errada, comando recusado...)."""


@dataclass
class Instance:
    index: int
    name: str
    running: bool


def _console_exe(ld_dir: str) -> str:
    for name in ("dnconsole.exe", "ldconsole.exe"):
        path = os.path.join(ld_dir, name)
        if os.path.isfile(path):
            return path
    return ""


def _drive_dirs() -> List[str]:
    """As mesmas pastas comuns em todos os discos (C:, D:, E:...), pois muita gente instala fora do C:."""
    if os.name != "nt":
        return []
    dirs: List[str] = []
    for letter in "CDEFGHIJ":
        root = f"{letter}:\\"
        if not os.path.isdir(root):
            continue
        for rel in ("LDPlayer\\LDPlayer9", "LDPlayer\\LDPlayer4.0", "LDPlayer9", "Program Files\\LDPlayer\\LDPlayer9",
                    "Program Files (x86)\\LDPlayer\\LDPlayer9", "Games\\LDPlayer\\LDPlayer9", "Jogos\\LDPlayer\\LDPlayer9"):
            dirs.append(root + rel)
    return dirs


def find_ld_dir() -> str:
    for d in [*COMMON_DIRS, *_drive_dirs()]:
        if _console_exe(d):
            return d
    return ""


def _run(cmd: List[str], timeout: float) -> Tuple[int, bytes, bytes]:
    try:
        cp = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired:
        return -1, b"", b"timeout"
    except OSError as exc:
        return -2, b"", str(exc).encode("utf-8", "replace")


def parse_list2(text: str) -> List[Instance]:
    """Linhas do `list2`: indice,nome,hwnd_topo,hwnd_bind,android_iniciado,pid,pid_vbox."""
    out: List[Instance] = []
    for line in text.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        try:
            index = int(parts[0])
        except ValueError:
            continue
        started = len(parts) > 4 and parts[4].strip() == "1"
        pid = 0
        if len(parts) > 5:
            try:
                pid = int(parts[5])
            except ValueError:
                pid = 0
        out.append(Instance(index=index, name=parts[1].strip(), running=started or pid > 0))
    return out


def _is_adb_failure(rc: int, err: bytes) -> bool:
    if rc in (-1, -2):
        return True
    low = err.lower()
    return any(tok in low for tok in (b"error:", b"device offline", b"no devices", b"unauthorized"))


class LDPlayer:
    """Implementa o 'backend' que o vigia usa."""

    def __init__(self, ld_dir: str, base_port: int = 5554, step: int = 2):
        self.ld_dir = ld_dir
        self.base_port = base_port
        self.step = step
        self._serials: Dict[int, str] = {}
        self._sizes: Dict[int, Tuple[int, int]] = {}

    # ---------- caminhos ----------
    @property
    def console(self) -> str:
        return _console_exe(self.ld_dir)

    @property
    def adb(self) -> str:
        return os.path.join(self.ld_dir, "adb.exe")

    def check(self) -> None:
        if not self.ld_dir or not os.path.isdir(self.ld_dir):
            raise LDError("Pasta do LDPlayer não encontrada. Ajuste em Configurações > Pasta do LDPlayer.")
        if not self.console:
            raise LDError("Não achei dnconsole.exe nem ldconsole.exe na pasta do LDPlayer.")
        if not os.path.isfile(self.adb):
            raise LDError("Não achei o adb.exe na pasta do LDPlayer.")

    # ---------- console ----------
    def _console(self, *args: str, timeout: float = 60) -> str:
        exe = self.console
        if not exe:
            raise LDError("Console do LDPlayer não encontrado.")
        rc, out, err = _run([exe, *args], timeout)
        text = out.decode("utf-8", "replace")
        if rc < 0:
            if "740" in err.decode("utf-8", "replace"):
                raise LDError("O LDPlayer precisa de permissão de administrador. Feche o FGA Multibox e abra de novo, "
                              "aceitando o aviso do Windows (\"Sim\").")
            raise LDError(f"Comando '{args[0]}' falhou: {err.decode('utf-8', 'replace') or 'sem resposta'}")
        return text

    def list_instances(self) -> List[Instance]:
        return parse_list2(self._console("list2", timeout=20))

    def is_running(self, index: int) -> bool:
        try:
            text = self._console("isrunning", "--index", str(index), timeout=15)
        except LDError:
            return False
        return text.strip().lower().startswith("running")

    def launch(self, index: int) -> None:
        self._console("launch", "--index", str(index), timeout=30)

    def quit(self, index: int) -> None:
        self._console("quit", "--index", str(index), timeout=30)
        self._serials.pop(index, None)

    def copy(self, new_name: str, from_index: int) -> None:
        self._console("copy", "--name", new_name, "--from", str(from_index), timeout=300)

    def modify(self, index: int, width: int, height: int, dpi: int, cpu: int, memory_mb: int) -> None:
        self._console(
            "modify", "--index", str(index),
            "--resolution", f"{width},{height},{dpi}",
            "--cpu", str(cpu), "--memory", str(memory_mb),
            timeout=30,
        )

    def global_setting(self, fps: int, audio: bool) -> None:
        self._console("globalsetting", "--fps", str(fps), "--audio", "1" if audio else "0", timeout=30)

    def sort_windows(self) -> None:
        self._console("sortWnd", timeout=30)

    # ---------- ADB ----------
    def _devices(self) -> set:
        rc, out, _ = _run([self.adb, "devices"], 10)
        devs = set()
        for line in out.decode("utf-8", "replace").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                devs.add(parts[0])
        return devs

    def serial(self, index: int) -> str:
        cached = self._serials.get(index)
        if cached:
            return cached
        candidates = [
            f"emulator-{self.base_port + self.step * index}",
            f"127.0.0.1:{self.base_port + 1 + self.step * index}",
        ]
        devs = self._devices()
        for cand in candidates:
            if cand in devs:
                self._serials[index] = cand
                return cand
        return candidates[0]

    def _adb(self, index: int, args: List[str], timeout: float = 15) -> Tuple[int, bytes, bytes]:
        return _run([self.adb, "-s", self.serial(index), *args], timeout)

    def shell(self, index: int, command: str, timeout: float = 15) -> Optional[str]:
        """Roda um comando no Android. Devolve None se o próprio ADB falhou."""
        rc, out, err = self._adb(index, ["shell", command], timeout)
        if _is_adb_failure(rc, err):
            return None
        return out.decode("utf-8", "replace")

    def adb_alive(self, index: int) -> bool:
        out = self.shell(index, "echo ok", timeout=10)
        alive = out is not None and "ok" in out
        if not alive:
            self._serials.pop(index, None)
        return alive

    def boot_completed(self, index: int) -> bool:
        out = self.shell(index, "getprop sys.boot_completed", timeout=10)
        return out is not None and out.strip() == "1"

    def fate_running(self, index: int, package: str) -> bool:
        out = self.shell(index, f"pidof {package}")
        if out is None:
            return False
        low = out.lower()
        if "not found" in low or "inaccessible" in low:
            out = self.shell(index, f"ps -A | grep {package}") or self.shell(index, f"ps | grep {package}") or ""
            return package in out
        return any(tok.isdigit() for tok in out.split())

    def fate_foreground(self, index: int, package: str) -> bool:
        out = self.shell(index, "dumpsys window | grep mCurrentFocus")
        return out is not None and package in out

    def force_stop(self, index: int, package: str) -> None:
        self.shell(index, f"am force-stop {package}")

    def start_app(self, index: int, package: str) -> None:
        self.shell(index, f"monkey -p {package} -c android.intent.category.LAUNCHER 1")

    def screen_hash(self, index: int) -> Optional[str]:
        """Captura crua da tela e devolve um hash dela (qualquer mudança muda o hash)."""
        rc, out, err = self._adb(index, ["exec-out", "screencap"], timeout=20)
        if rc != 0 or len(out) < 16:
            return None
        width, height = struct.unpack("<II", out[:8])
        if not (0 < width < 10000 and 0 < height < 10000):
            return None
        self._sizes[index] = (width, height)
        return hashlib.md5(out[16:]).hexdigest()

    def screenshot_png(self, index: int) -> Optional[bytes]:
        rc, out, err = self._adb(index, ["exec-out", "screencap", "-p"], timeout=20)
        if rc != 0 or not out.startswith(b"\x89PNG"):
            return None
        if len(out) >= 24:
            width, height = struct.unpack(">II", out[16:24])
            self._sizes[index] = (width, height)
        return out

    def tap_fraction(self, index: int, fx: float, fy: float) -> None:
        size = self._sizes.get(index)
        if size is None:
            self.screen_hash(index)
            size = self._sizes.get(index)
        if size is None:
            raise LDError("Não consegui descobrir o tamanho da tela dessa instância.")
        x = max(0, min(size[0] - 1, int(fx * size[0])))
        y = max(0, min(size[1] - 1, int(fy * size[1])))
        self.shell(index, f"input tap {x} {y}")

    def swipe_fraction(self, index: int, fx1: float, fy1: float, fx2: float, fy2: float, ms: int = 400) -> None:
        size = self._sizes.get(index)
        if size is None:
            self.screen_hash(index)
            size = self._sizes.get(index)
        if size is None:
            raise LDError("Não consegui descobrir o tamanho da tela dessa instância.")

        def clamp(f: float, n: int) -> int:
            return max(0, min(n - 1, int(f * n)))

        self.shell(index, f"input swipe {clamp(fx1, size[0])} {clamp(fy1, size[1])} "
                          f"{clamp(fx2, size[0])} {clamp(fy2, size[1])} {int(ms)}")

    # ---------- diagnóstico ----------
    def diagnose(self, index: int, package: str) -> List[str]:
        lines: List[str] = []
        try:
            self.check()
            lines.append(f"OK  Console: {os.path.basename(self.console)} / adb.exe encontrados em {self.ld_dir}")
        except LDError as exc:
            return [f"ERRO  {exc}"]
        running = self.is_running(index)
        lines.append(f"{'OK ' if running else 'ERRO'}  Instância {index} {'aberta' if running else 'fechada (abra antes de testar)'}")
        if not running:
            return lines
        serial = self.serial(index)
        devs = sorted(self._devices())
        lines.append(f"INFO  Serial usado: {serial} | dispositivos no ADB: {', '.join(devs) or 'nenhum'}")
        alive = self.adb_alive(index)
        lines.append(f"{'OK ' if alive else 'ERRO'}  ADB responde: {'sim' if alive else 'não'}")
        if not alive:
            lines.append("INFO  Se o ADB não aparece, no LDPlayer abra Configurações > Outras configurações > Depuração ADB e escolha 'Abrir conexão local'.")
            return lines
        boot = self.boot_completed(index)
        lines.append(f"{'OK ' if boot else 'ERRO'}  Android terminou de iniciar: {'sim' if boot else 'não'}")
        fr = self.fate_running(index, package)
        lines.append(f"INFO  Fate ({package}) rodando: {'sim' if fr else 'não'}")
        if fr:
            fg = self.fate_foreground(index, package)
            lines.append(f"INFO  Fate em primeiro plano: {'sim' if fg else 'não'}")
        h = self.screen_hash(index)
        size = self._sizes.get(index)
        if h and size:
            lines.append(f"OK  Captura de tela funcionando ({size[0]}x{size[1]})")
        else:
            lines.append("ERRO  Não consegui capturar a tela")
        return lines
