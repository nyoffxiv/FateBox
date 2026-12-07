import json, zipfile
from fga_multibox import errorlog
from fga_multibox.config import Config


def test_record_writes_traceback(tmp_path):
    log = tmp_path / "erros.log"
    errorlog._ready = False
    for h in list(errorlog._log.handlers):
        errorlog._log.removeHandler(h)
    assert errorlog.setup(log)
    try:
        {}["x"]
    except KeyError as exc:
        errorlog.record("teste", exc)
    errorlog.record("curto", message="algo simples")
    for h in errorlog._log.handlers:
        h.flush()
    text = log.read_text(encoding="utf-8")
    assert "KeyError" in text and "Traceback" in text and "curto: algo simples" in text
    for h in list(errorlog._log.handlers):
        errorlog._log.removeHandler(h)
    errorlog._ready = False


def test_report_has_files_and_hides_secrets(tmp_path):
    cfg = Config(telegram_token="123456:SEGREDO-TOKEN", telegram_chat_id="987654321", discord_webhook="https://discord.com/api/webhooks/1/abcdef")
    logp, errp = tmp_path / "a.log", tmp_path / "e.log"
    logp.write_text("enviei para 123456:SEGREDO-TOKEN ok")
    errp.write_text("erro com https://discord.com/api/webhooks/1/abcdef")
    path = errorlog.build_report(cfg, ["Vigia ligado: False"], ["10:00 Pronto."], tmp_path / "rel", logp, errp)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        assert {"resumo.txt", "atividade.txt", "config-sem-segredos.json", "fga-multibox.log", "fga-multibox-erros.log"} <= names
        everything = " ".join(z.read(n).decode("utf-8") for n in names)
        assert "SEGREDO-TOKEN" not in everything and "987654321" not in everything and "abcdef" not in everything
        assert json.loads(z.read("config-sem-segredos.json"))["telegram_token"] == "***"
        assert "Vigia ligado" in z.read("resumo.txt").decode()


def test_keeps_only_last_10_reports(tmp_path):
    d = tmp_path / "rel"; d.mkdir()
    for i in range(12):
        (d / f"relatorio-2026010{i:02d}-000000.zip").write_bytes(b"x")
    errorlog.build_report(Config(), [], [], d, tmp_path / "n.log", tmp_path / "n2.log")
    assert len(list(d.glob("relatorio-*.zip"))) == 10
