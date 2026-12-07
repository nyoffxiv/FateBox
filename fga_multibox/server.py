"""Servidor local: entrega a interface (HTML) e responde às ações. Só aceita o próprio computador.

Proteções: escuta apenas em 127.0.0.1; confere o cabeçalho Host (contra "DNS rebinding"); e toda ação
exige um código secreto, gerado a cada abertura e embutido só na página que o próprio programa entrega.
Assim, outro site aberto no navegador não consegue mandar o programa abrir ou fechar nada.
"""
from __future__ import annotations

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Tuple
from urllib.parse import parse_qs, urlparse

from . import errorlog
from .controller import ActionError, Controller

WEB_DIR = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.png": ("favicon.png", "image/png"),
}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")

# nome da rota -> como chamar o controlador com o corpo (JSON) recebido
ROUTES: Dict[str, Callable[[Controller, Dict[str, Any]], Dict[str, Any]]] = {
    "refresh": lambda c, b: c.refresh(),
    "open_all": lambda c, b: c.open_all(),
    "close_all": lambda c, b: c.close_all(),
    "arrange": lambda c, b: c.arrange(),
    "clones": lambda c, b: c.create_clones(b.get("master"), b.get("count")),
    "apply_light": lambda c, b: c.apply_light(),
    "vigia": lambda c, b: c.set_vigia(bool(b.get("on"))),
    "only_warn": lambda c, b: c.set_only_warn(bool(b.get("value"))),
    "test_recovery": lambda c, b: c.test_recovery(b.get("index")),
    "reset": lambda c, b: c.reset_instance(b.get("index")),
    "diagnose": lambda c, b: c.diagnose(b.get("index")),
    "notify_test": lambda c, b: c.notify_test(),
    "screenshot": lambda c, b: c.screenshot(b.get("index")),
    "tap": lambda c, b: c.set_tap(b.get("which"), b.get("x"), b.get("y")),
    "tap_clear": lambda c, b: c.clear_tap(b.get("which")),
    "test_tap": lambda c, b: c.test_tap(b.get("index"), b.get("which")),
    "quests": lambda c, b: c.quest_catalog(),
    "nav_go": lambda c, b: c.nav_go(b.get("index"), b.get("section"), b.get("world"), b.get("quest")),
    "nav_point": lambda c, b: c.nav_set_point(b.get("id"), b.get("x"), b.get("y")),
    "nav_point_reset": lambda c, b: c.nav_reset_point(b.get("id")),
    "nav_test_point": lambda c, b: c.nav_test_point(b.get("index"), b.get("id")),
    "check_update": lambda c, b: c.check_update(True),
    "apply_update": lambda c, b: c.apply_update(),
    "report": lambda c, b: c.make_report(),
    "settings": lambda c, b: c.save_settings(b.get("values") or {}),
    "theme": lambda c, b: c.set_theme(b.get("theme")),
    "demo_freeze": lambda c, b: c.demo_freeze(b.get("index")),
    "shutdown": lambda c, b: c.shutdown(),
}


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # no Windows, reaproveitar a porta deixaria outro programa "sequestrá-la"

    def __init__(self, address: Tuple[str, int], controller: Controller):
        super().__init__(address, Handler)
        self.controller = controller
        self.token = secrets.token_urlsafe(24)
        self.port = self.server_address[1]


class Handler(BaseHTTPRequestHandler):
    server: AppServer  # type: ignore[assignment]
    server_version = "FGAMultibox"

    def log_message(self, *args: Any) -> None:  # silencioso
        return None

    # ---- respostas
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: Dict[str, Any], status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    # ---- proteção
    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}")

    def _token_ok(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-Token", ""), self.server.token)

    # ---- GET
    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json({"ok": False, "error": "Host não permitido."}, 403)
        url = urlparse(self.path)
        if url.path == "/ping":
            return self._json({"ok": True, "app": "fga-multibox"})
        if url.path in STATIC:
            name, ctype = STATIC[url.path]
            try:
                data = (WEB_DIR / name).read_bytes()
            except OSError:
                return self._json({"ok": False, "error": "Arquivo da interface não encontrado."}, 404)
            if name == "index.html":
                data = data.replace(b"{{TOKEN}}", self.server.token.encode("ascii"))
            return self._send(200, data, ctype)
        if url.path.startswith("/api/"):
            if not self._token_ok():
                return self._json({"ok": False, "error": "Sem permissão."}, 403)
            c = self.server.controller
            if url.path == "/api/state":
                try:
                    since = int(parse_qs(url.query).get("since", ["0"])[0])
                except ValueError:
                    since = 0
                return self._json(c.state(since))
            if url.path == "/api/settings":
                return self._json(c.get_settings())
        self._json({"ok": False, "error": "Não encontrado."}, 404)

    # ---- POST
    def do_POST(self) -> None:
        if not self._host_ok():
            return self._json({"ok": False, "error": "Host não permitido."}, 403)
        if not self._token_ok():
            return self._json({"ok": False, "error": "Sem permissão."}, 403)
        route = urlparse(self.path).path
        if not route.startswith("/api/") or route[5:] not in ROUTES:
            return self._json({"ok": False, "error": "Ação desconhecida."}, 404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length > 1_000_000:
            return self._json({"ok": False, "error": "Pedido grande demais."}, 413)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json({"ok": False, "error": "Pedido inválido."}, 400)
        controller = self.server.controller
        controller.last_seen = __import__("time").time()
        try:
            self._json(ROUTES[route[5:]](controller, body))
        except ActionError as exc:
            self._json({"ok": False, "error": str(exc)})
        except Exception as exc:  # erro de verdade: registra e avisa sem derrubar o programa
            controller.log(f"Erro inesperado em '{route[5:]}': {exc!r}")
            errorlog.record(f"rota {route[5:]}", exc)
            self._json({"ok": False, "error": "Algo deu errado dentro do programa. Veja o registro."}, 500)
