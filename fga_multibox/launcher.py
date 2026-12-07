"""Abre o programa: sobe o servidor local e mostra a janela (como um aplicativo, sem barra de endereço)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from typing import List, Optional

from . import errorlog, updater
from .config import APP_DIR, Config
from .controller import Controller
from .demo import DemoLD
from .server import AppServer
from .sysinfo import MemInfo

DEFAULT_PORT = 8765
PORT_RANGE = 10
IDLE_EXIT_S = 600  # sem janela aberta e com o vigia desligado, o programa se encerra sozinho depois disso
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_browser() -> Optional[str]:
    """Procura o Chrome ou o Edge (os dois abrem 'como aplicativo'), nessa ordem."""
    paths: List[str] = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        base = os.environ.get(env)
        if base:
            paths.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
        base = os.environ.get(env)
        if base:
            paths.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for path in paths:
        if os.path.isfile(path):
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def open_window(url: str) -> None:
    exe = find_browser()
    if exe:
        profile = str(APP_DIR / "browser-profile")
        try:
            subprocess.Popen(
                [exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1280,860",
                 "--no-first-run", "--no-default-browser-check"],
                creationflags=NO_WINDOW,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)


def find_running_instance(first_port: int, count: int) -> Optional[str]:
    """Se o programa já está aberto, devolve o endereço dele (para só mostrar a janela de novo)."""
    for port in range(first_port, first_port + count):
        url = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(f"{url}/ping", timeout=0.6) as resp:
                if json.loads(resp.read()).get("app") == "fga-multibox":
                    return url
        except Exception:
            continue
    return None


def make_server(controller: Controller, first_port: int, count: int = PORT_RANGE) -> AppServer:
    last_error: Optional[OSError] = None
    for port in range(first_port, first_port + count):
        try:
            return AppServer(("127.0.0.1", port), controller)
        except OSError as exc:
            last_error = exc
    raise RuntimeError(f"Não consegui abrir uma porta local: {last_error}")


def build_demo_controller(fast: bool) -> Controller:
    ld = DemoLD(5)
    cfg = Config()
    if fast:  # tempos curtos para ver o vigia agindo em segundos
        cfg.check_interval_s, cfg.freeze_minutes, cfg.fate_load_wait_s = 5, 0, 3
        cfg.confirm_checks, cfg.launch_delay_s = 1, 1

    def memory() -> MemInfo:
        running = sum(1 for inst in ld.list_instances() if inst.running)
        return MemInfo(percent=24 + 9 * running, total_mb=16384, avail_mb=int(16384 * (1 - (24 + 9 * running) / 100)))

    return Controller(cfg=cfg, ld_factory=lambda d, p, s: ld, memory_fn=memory, persist=False,
                      settle_s=1 if fast else 3, demo=True)


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return True  # fora do Windows (ou sem como saber): não tenta elevar


def _relaunch_as_admin(argv: List[str]) -> bool:
    """O console do LDPlayer exige administrador (erro 740). Reabre o programa pedindo essa permissão."""
    try:
        import ctypes
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, subprocess.list2cmdline(argv)
        else:
            exe, params = sys.executable, subprocess.list2cmdline(["-m", "fga_multibox", *argv])
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)  # type: ignore[attr-defined]
        return rc > 32
    except Exception:
        return False


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(prog="fga_multibox", description="FGA Multibox")
    ap.add_argument("--demo", action="store_true", help="usa instâncias de mentira, só para ver a interface")
    ap.add_argument("--demo-fast", action="store_true", help="como --demo, com tempos curtos")
    ap.add_argument("--no-window", action="store_true", help="não abre a janela (só o servidor)")
    ap.add_argument("--after-update", action="store_true", help="uso interno: reaberto depois de uma atualização")
    ap.add_argument("--demo-update", action="store_true", help="na demonstração, finge que há uma atualização")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args(argv)
    demo = args.demo or args.demo_fast

    if os.name == "nt" and not demo and not _is_admin():
        if _relaunch_as_admin(list(sys.argv[1:] if argv is None else argv)):
            return  # a cópia com permissão assume daqui
        # se a pessoa recusar a permissão, o programa abre mesmo assim e explica o erro na tela

    if args.after_update:  # espera a cópia antiga fechar, senão ela "sequestraria" a janela
        for _ in range(40):
            if not find_running_instance(args.port, PORT_RANGE):
                break
            time.sleep(0.5)
    updater.cleanup_old()
    if not demo:
        errorlog.setup()
        errorlog.install_hooks()

    if not demo:
        existing = find_running_instance(args.port, PORT_RANGE)
        if existing:  # já está aberto: só traz a janela de volta
            if not args.no_window:
                open_window(existing)
            return

    controller = build_demo_controller(args.demo_fast) if demo else Controller()
    server = make_server(controller, args.port, 1 if demo else PORT_RANGE)
    controller.on_shutdown = server.shutdown
    try:
        controller.refresh()  # já mostra as instâncias do LDPlayer ao abrir
    except Exception:
        pass  # sem LDPlayer: a tela principal explica o que fazer

    if demo and args.demo_update:
        controller.update.update(available=True, version="9.9.9", page="https://github.com/nyoffxiv/FateBox/releases/latest",
                                 notes="Demonstração: ir até a quest mais rápido e correções.")
    elif not demo and controller.cfg.auto_check_updates:
        controller.check_update(False)

    def watch_idle() -> None:
        while True:
            time.sleep(30)
            watching = controller.watchdog is not None and controller.watchdog.is_running()
            if not watching and time.time() - controller.last_seen > IDLE_EXIT_S:
                server.shutdown()
                return

    if not demo:
        threading.Thread(target=watch_idle, daemon=True).start()
    if not args.no_window:
        open_window(f"http://127.0.0.1:{server.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if controller.watchdog:
            controller.watchdog.stop()
        server.server_close()
