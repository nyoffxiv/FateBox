"""Avisos por Telegram e Discord (só biblioteca padrão)."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import urllib.parse
import urllib.request
from typing import Any, List, Tuple


def _post(url: str, data: bytes, headers: dict, timeout: float) -> bool:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return 200 <= resp.status < 300


def send_telegram(token: str, chat_id: str, text: str, timeout: float = 10) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    try:
        return _post(url, data, {"Content-Type": "application/x-www-form-urlencoded"}, timeout)
    except Exception:
        return False


def send_discord(webhook: str, text: str, timeout: float = 10) -> bool:
    data = json.dumps({"content": text[:1900]}).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "fga-multibox/1.0"}
    try:
        return _post(webhook, data, headers, timeout)
    except Exception:
        return False


_TOAST_PS = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode($env:FGA_TITLE)) | Out-Null
$t.Item(1).AppendChild($x.CreateTextNode($env:FGA_BODY)) | Out-Null
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def send_windows(title: str, body: str, timeout: float = 15) -> bool:
    """Notificação do Windows (canto da tela), via PowerShell. Sem dependências extras."""
    if os.name != "nt":
        return False
    env = dict(os.environ, FGA_TITLE=title, FGA_BODY=body)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _TOAST_PS],
                           env=env, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except Exception:
        return False


class Notifier:
    """Lê as credenciais do Config na hora de enviar, então mudanças valem na hora."""

    def __init__(self, cfg: Any):
        self.cfg = cfg

    def configured(self) -> bool:
        c = self.cfg
        windows = bool(getattr(c, "notify_windows", False)) and os.name == "nt"
        return bool((c.telegram_token and c.telegram_chat_id) or c.discord_webhook or windows)

    def send(self, text: str, wait: bool = False) -> List[Tuple[str, bool]]:
        """Envia para os canais configurados. Sem `wait`, envia em segundo plano."""
        if wait:
            return self._send_all(text)
        threading.Thread(target=self._send_all, args=(text,), daemon=True).start()
        return []

    def _send_all(self, text: str) -> List[Tuple[str, bool]]:
        c = self.cfg
        results: List[Tuple[str, bool]] = []
        if getattr(c, "notify_windows", False) and os.name == "nt":
            results.append(("Windows", send_windows("FGA Multibox", text)))
        if c.telegram_token and c.telegram_chat_id:
            results.append(("Telegram", send_telegram(c.telegram_token.strip(), c.telegram_chat_id.strip(), text)))
        if c.discord_webhook:
            results.append(("Discord", send_discord(c.discord_webhook.strip(), text)))
        return results
