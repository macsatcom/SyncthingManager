import pytest

import app.main as m


def test_main_refuses_without_password(monkeypatch):
    monkeypatch.delenv("SM_PASSWORD", raising=False)
    monkeypatch.setattr(m.uvicorn, "run", lambda *a, **k: pytest.fail("uvicorn started"))
    with pytest.raises(SystemExit, match="SM_PASSWORD"):
        m.main()


def test_main_passes_settings_to_uvicorn(monkeypatch, tmp_path):
    for k, v in {"SM_PASSWORD": "pw", "SM_HOST": "127.0.0.1", "SM_PORT": "9999", "SM_LOG_LEVEL": "WARNING",
                 "SM_FORWARDED_ALLOW_IPS": "10.0.0.1", "SM_DB_PATH": str(tmp_path / "d" / "x.db")}.items():
        monkeypatch.setenv(k, v)
    seen = {}
    monkeypatch.setattr(m.uvicorn, "run", lambda app, **k: seen.update(k))
    m.main()
    assert seen["host"] == "127.0.0.1" and seen["port"] == 9999
    assert seen["proxy_headers"] is True and seen["forwarded_allow_ips"] == "10.0.0.1"
    assert seen["log_level"] == "warning"
    assert (tmp_path / "d").is_dir()


def test_main_quiets_httpx_request_logs(monkeypatch, tmp_path):
    import logging
    monkeypatch.setenv("SM_PASSWORD", "pw")
    monkeypatch.setenv("SM_DB_PATH", str(tmp_path / "x.db"))
    monkeypatch.setattr(m.uvicorn, "run", lambda app, **k: None)
    m.main()
    assert logging.getLogger("httpx").level == logging.WARNING
