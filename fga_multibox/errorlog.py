"""Registro de erros com detalhes (para achar o que deu errado) e relatório em .zip para mandar a quem ajuda."""
from __future__ import annotations

import dataclasses
import logging
import os
import platform
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import __version__
from .config import APP_DIR, LOG_PATH

ERROR_LOG_PATH = APP_DIR / "fga-multibox-erros.log"
REPORT_DIR = APP_DIR / "relatorios"
SECRET_FIELDS = ("telegram_token", "telegram_chat_id", "discord_webhook")

_log = logging.getLogger("fga.errors")
_log.addHandler(logging.NullHandler())
_log.propagate = False
_ready = False


def setup(path: Path = ERROR_LOG_PATH) -> bool:
    """Liga o arquivo de erros (1 MB, 3 cópias). Sem isso, record() não grava nada."""
    global _ready
    if _ready:
        return True
    try:
        h = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return False
    h.setFormatter(logging.Formatter("%(asctime)s [v" + __version__ + "] %(message)s"))
    _log.setLevel(logging.INFO)
    _log.addHandler(h)
    _ready = True
    return True


def record(where: str, exc: Optional[BaseException] = None, message: str = "") -> None:
    """Anota um erro. Com `exc`, grava também o trecho do código onde ele aconteceu."""
    try:
        if exc is not None and exc.__traceback__ is not None:
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            _log.error("%s: %s\n%s", where, message or repr(exc), tb.rstrip())
        else:
            _log.error("%s: %s", where, message or (repr(exc) if exc else "erro"))
    except Exception:
        pass


def install_hooks() -> None:
    """Erros que ninguém tratou (no programa ou em qualquer thread) também vão para o arquivo."""
    prev = sys.excepthook

    def hook(etype: Any, value: BaseException, tb: Any) -> None:
        record("erro não tratado", value)
        prev(etype, value, tb)

    sys.excepthook = hook

    def thread_hook(args: Any) -> None:
        if args.exc_value is not None:
            record(f"erro não tratado na thread {getattr(args.thread, 'name', '?')}", args.exc_value)

    threading.excepthook = thread_hook


def sanitized_config(cfg: Any) -> Dict[str, Any]:
    data = dataclasses.asdict(cfg)
    for k in SECRET_FIELDS:
        if data.get(k):
            data[k] = "***"
    return data


def _redact(text: str, secrets: Iterable[str]) -> str:
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "***")
    return text


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def build_report(cfg: Any, summary: List[str], activity: List[str], out_dir: Path = REPORT_DIR,
                 log_path: Path = LOG_PATH, error_path: Path = ERROR_LOG_PATH) -> Path:
    """Cria relatorio-AAAAMMDD-HHMMSS.zip com o resumo, a atividade, os registros e a configuração sem segredos."""
    out_dir.mkdir(parents=True, exist_ok=True)
    secrets = [str(getattr(cfg, k, "") or "") for k in SECRET_FIELDS]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"relatorio-{stamp}.zip"
    head = [f"FGA Multibox {__version__}", time.strftime("Gerado em %d/%m/%Y %H:%M:%S"),
            f"Windows/sistema: {platform.platform()}", f"Python: {platform.python_version()} (exe: {bool(getattr(sys, 'frozen', False))})"]
    files = {
        "resumo.txt": "\n".join(head + [""] + summary),
        "atividade.txt": "\n".join(activity),
        "config-sem-segredos.json": __import__("json").dumps(sanitized_config(cfg), indent=2, ensure_ascii=False),
        "fga-multibox.log": _read(log_path),
        "fga-multibox-erros.log": _read(error_path),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, _redact(content, secrets))
    # guarda só os 10 relatórios mais recentes
    old = sorted(out_dir.glob("relatorio-*.zip"))[:-10]
    for p in old:
        try:
            p.unlink()
        except OSError:
            pass
    return path


def reveal(path: Path) -> bool:
    """Abre o Explorer com o arquivo selecionado (só no Windows)."""
    if os.name != "nt":
        return False
    try:
        subprocess.Popen(["explorer", "/select,", str(path)])
        return True
    except OSError:
        return False
