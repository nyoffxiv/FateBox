import hashlib
from pathlib import Path

import pytest
from fga_multibox import updater
from fga_multibox.updater import UpdateError, is_newer, parse_release, swap_files

P = updater.DOWNLOAD_PREFIX


def release(tag="v1.4.0", **kw):
    d = {"tag_name": tag, "body": "Novidades\nmais", "html_url": "https://github.com/x", "draft": False, "prerelease": False,
         "assets": [{"name": "FGA-Multibox.exe", "browser_download_url": P + tag + "/FGA-Multibox.exe", "digest": "sha256:" + "ab" * 32},
                    {"name": "FGA-Multibox.exe.sha256", "browser_download_url": P + tag + "/FGA-Multibox.exe.sha256"}]}
    d.update(kw)
    return d


def test_version_compare():
    assert is_newer("v1.3.1", "1.3.0") and is_newer("1.10", "1.9") and is_newer("2", "1.9.9")
    assert not is_newer("v1.3.0", "1.3.0") and not is_newer("1.2.9", "1.3.0") and not is_newer("lixo", "1.3.0")


def test_parse_release_available_and_not():
    info = parse_release(release(), "1.3.0")
    assert info["available"] and info["version"] == "1.4.0" and info["sha256"] == "ab" * 32
    assert not parse_release(release("v1.3.0"), "1.3.0")["available"]
    assert not parse_release(release(prerelease=True), "1.3.0")["available"]
    assert not parse_release(release(draft=True), "1.3.0")["available"]


def test_refuses_download_from_other_host():
    r = release()
    r["assets"][0]["browser_download_url"] = "https://evil.example.com/FGA-Multibox.exe"
    assert not parse_release(r, "1.3.0")["available"]


def test_check_reads_sha_file_when_no_digest():
    r = release()
    del r["assets"][0]["digest"]
    sha = "cd" * 32

    def fetch(url):
        import json
        return json.dumps(r).encode() if url == updater.API_LATEST else f"{sha}  FGA-Multibox.exe\n".encode()

    assert updater.check("1.3.0", fetch)["sha256"] == sha


def test_check_network_failure_is_friendly():
    def boom(url):
        raise OSError("sem rede")
    with pytest.raises(UpdateError):
        updater.check("1.3.0", boom)


def test_swap_files_and_rollback(tmp_path: Path):
    cur, new = tmp_path / "app.exe", tmp_path / "app.new.exe"
    cur.write_text("velho"); new.write_text("novo")
    old = swap_files(cur, new)
    assert cur.read_text() == "novo" and old.read_text() == "velho" and not new.exists()
    # segunda troca apaga o .old anterior
    new.write_text("novissimo")
    swap_files(cur, new)
    assert cur.read_text() == "novissimo"
    # sem o arquivo novo: desfaz e mantém o programa
    cur2 = tmp_path / "b.exe"; cur2.write_text("fica")
    with pytest.raises(OSError):
        swap_files(cur2, tmp_path / "nao-existe.exe")
    assert cur2.read_text() == "fica"


def test_apply_refuses_without_checksum_or_outside_exe():
    with pytest.raises(UpdateError):
        updater.download_and_apply({"version": "9", "url": P + "x", "sha256": None, "page": ""}, print)


def _setup(monkeypatch, tmp_path):
    exe = tmp_path / "FGA Multibox.exe"
    exe.write_text("velho")
    monkeypatch.setattr(updater, "can_self_update", lambda: True)
    monkeypatch.setattr(updater.sys, "executable", str(exe))
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda *a, **k: started.append(a))
    return exe, started


def test_apply_rejects_wrong_checksum(monkeypatch, tmp_path):
    exe, started = _setup(monkeypatch, tmp_path)
    info = {"version": "9", "url": P + "x", "sha256": hashlib.sha256(b"certo").hexdigest(), "page": ""}
    with pytest.raises(UpdateError):
        updater.download_and_apply(info, print, download=lambda u, d: d.write_bytes(b"adulterado"))
    assert exe.read_text() == "velho" and not started and not (tmp_path / "FGA Multibox.new.exe").exists()


def test_apply_installs_and_restarts(monkeypatch, tmp_path):
    exe, started = _setup(monkeypatch, tmp_path)
    info = {"version": "9", "url": P + "x", "sha256": hashlib.sha256(b"novo").hexdigest(), "page": ""}
    updater.download_and_apply(info, print, download=lambda u, d: d.write_bytes(b"novo"))
    assert exe.read_bytes() == b"novo" and (tmp_path / "FGA Multibox.exe.old").exists() and started


def test_release_without_exe_is_pending_not_up_to_date():
    r = release()
    r["assets"] = []
    info = parse_release(r, "1.3.0")
    assert not info["available"] and info["pending"]
    assert not parse_release(release("v1.3.0"), "1.3.0")["pending"]
