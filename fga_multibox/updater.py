"""Atualização pelo GitHub Releases (só biblioteca padrão).

Fluxo: consulta a última Release de REPO; se for mais nova, baixa o .exe anexado, confere o SHA-256,
renomeia o .exe em uso para .old (o Windows permite), põe o novo no lugar e reabre o programa.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from . import __version__

REPO = "nyoffxiv/FateBox"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
UA = {"User-Agent": "fga-multibox-updater", "Accept": "application/vnd.github+json"}


class UpdateError(Exception):
    """Falha com mensagem pronta para a pessoa."""


def parse_version(text: str) -> Tuple[int, ...]:
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", text or "")
    if not m:
        raise ValueError(f"versão inválida: {text!r}")
    return tuple(int(p) for p in m.group(1).split("."))


def is_newer(remote: str, local: str = __version__) -> bool:
    try:
        a, b = parse_version(remote), parse_version(local)
    except ValueError:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _get(url: str, timeout: float = 15) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def parse_release(data: Dict[str, Any], local: str = __version__) -> Dict[str, Any]:
    """Transforma a resposta da API numa descrição simples (sem rede)."""
    tag = str(data.get("tag_name", ""))
    info: Dict[str, Any] = {"available": False, "pending": False, "version": tag.lstrip("vV"),
                            "notes": str(data.get("body") or "")[:1500],
                            "page": data.get("html_url") or RELEASES_PAGE, "url": None, "sha256": None}
    if not tag or not is_newer(tag, local) or data.get("draft") or data.get("prerelease"):
        return info
    assets = data.get("assets") or []
    exe = next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")), None)
    if exe is None:
        info["pending"] = True  # a versão existe, mas o .exe ainda não foi anexado (o GitHub pode estar gerando)
        return info
    url = str(exe.get("browser_download_url", ""))
    if not url.startswith(DOWNLOAD_PREFIX):
        return info
    sha: Optional[str] = None
    sum_asset = next((a for a in assets if str(a.get("name", "")).lower() == str(exe["name"]).lower() + ".sha256"), None)
    if sum_asset and str(sum_asset.get("browser_download_url", "")).startswith(DOWNLOAD_PREFIX):
        info["sha_url"] = sum_asset["browser_download_url"]
    digest = str(exe.get("digest") or "")
    if digest.startswith("sha256:"):
        sha = digest[7:].lower()
    info.update(available=True, url=url, sha256=sha)
    return info


def check(local: str = __version__, fetch: Callable[[str], bytes] = _get) -> Dict[str, Any]:
    try:
        data = json.loads(fetch(API_LATEST))
    except Exception as exc:
        raise UpdateError("Não consegui consultar o GitHub agora (sem internet ou o site está fora do ar).") from exc
    info = parse_release(data, local)
    if info.get("available") and not info.get("sha256") and info.get("sha_url"):
        try:
            m = re.search(r"\b[0-9a-fA-F]{64}\b", fetch(info["sha_url"]).decode("utf-8", "replace"))
            info["sha256"] = m.group(0).lower() if m else None
        except Exception:
            info["sha256"] = None
    return info


def can_self_update() -> bool:
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


def swap_files(current: Path, new: Path) -> Path:
    """Renomeia o programa em uso para .old e põe o novo no lugar. Desfaz se algo falhar."""
    old = current.with_name(current.name + ".old")
    if old.exists():
        old.unlink()
    current.rename(old)
    try:
        new.rename(current)
    except OSError:
        old.rename(current)
        raise
    return old


def cleanup_old() -> None:
    if not getattr(sys, "frozen", False):
        return
    exe = Path(sys.executable)
    for p in (exe.with_name(exe.name + ".old"), exe.with_name(exe.stem + ".new" + exe.suffix)):
        try:
            p.unlink()
        except OSError:
            pass


def download_and_apply(info: Dict[str, Any], log: Callable[[str], None],
                       download: Optional[Callable[[str, Path], None]] = None) -> None:
    if not can_self_update():
        raise UpdateError("A atualização automática só funciona no programa .exe. "
                          f"Baixe a versão nova em {info.get('page') or RELEASES_PAGE}")
    if not info.get("sha256"):
        raise UpdateError("Essa versão não tem o código de conferência (SHA-256). Por segurança, não vou instalar.")
    exe = Path(sys.executable).resolve()
    new = exe.with_name(exe.stem + ".new" + exe.suffix)

    def fetch_file(url: str, dest: Path) -> None:
        h = hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r, open(dest, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)

    log(f"Baixando a versão {info['version']}...")
    try:
        (download or fetch_file)(info["url"], new)
    except Exception as exc:
        raise UpdateError("O download falhou. Tente de novo mais tarde.") from exc
    digest = hashlib.sha256(new.read_bytes()).hexdigest()
    if digest != info["sha256"]:
        new.unlink(missing_ok=True)
        raise UpdateError("O arquivo baixado não bate com o código de conferência. Não instalei nada.")
    try:
        swap_files(exe, new)
    except OSError as exc:
        new.unlink(missing_ok=True)
        raise UpdateError("Não consegui trocar o programa (a pasta pode estar protegida). "
                          "Baixe a versão nova manualmente.") from exc
    log("Atualizado. Reabrindo o programa...")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(exe), "--after-update"], cwd=str(exe.parent), close_fds=True, creationflags=flags)
