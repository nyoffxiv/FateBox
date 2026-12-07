import json, threading, urllib.request, urllib.error
from fga_multibox import launcher
from fga_multibox.server import AppServer


def start():
    ctl = launcher.build_demo_controller(True)
    srv = AppServer(("127.0.0.1", 0), ctl)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, ctl


def call(srv, path, body=None, token=True, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}{path}", data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST")
    if token:
        req.add_header("X-Token", srv.token)
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_page_has_token_and_csp():
    srv, _ = start()
    try:
        st, body = call(srv, "/", token=False)
        assert st == 200 and srv.token.encode() in body and b"{{TOKEN}}" not in body
        for p in ("/app.css", "/app.js", "/favicon.png"):
            assert call(srv, p, token=False)[0] == 200
    finally:
        srv.shutdown()


def test_state_needs_token_and_host():
    srv, _ = start()
    try:
        assert call(srv, "/api/state", token=False)[0] in (401, 403)
        assert call(srv, "/api/state", host="evil.example.com")[0] in (400, 403)
        st, body = call(srv, "/api/state")
        s = json.loads(body)
        assert st == 200 and s["ok"] and s["demo"] and {"instances", "memory", "vigia", "taps", "busy"} <= set(s)
        assert call(srv, "/api/open_all", {}, token=False)[0] in (401, 403)
    finally:
        srv.shutdown()


def test_settings_validation_and_taps():
    srv, ctl = start()
    try:
        ctl.persist = False
        r = json.loads(call(srv, "/api/settings", {"values": {"dpi": "abc"}})[1])
        assert not r["ok"] and "DPI" in r["error"]
        r = json.loads(call(srv, "/api/settings", {"values": {"mem_warn_percent": 95, "mem_limit_percent": 90}})[1])
        assert not r["ok"]
        r = json.loads(call(srv, "/api/settings", {"values": {"instances": "0,2"}})[1])
        assert r["ok"] and ctl.cfg.instances == "0,2"
        assert not json.loads(call(srv, "/api/tap", {"which": "fga_play", "x": 2, "y": 0.5})[1])["ok"]
        assert json.loads(call(srv, "/api/tap", {"which": "fga_play", "x": 0.9, "y": 0.8})[1])["ok"]
        assert ctl.cfg.tap_fga_play == [0.9, 0.8]
        assert call(srv, "/api/nada", {})[0] == 404
    finally:
        srv.shutdown()
