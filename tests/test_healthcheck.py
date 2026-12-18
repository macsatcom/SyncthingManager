from app.healthcheck import url


def test_url_defaults_to_loopback():
    assert url({}) == "http://127.0.0.1:8400/healthz"
    assert url({"SM_HOST": "0.0.0.0", "SM_PORT": "9"}) == "http://127.0.0.1:9/healthz"


def test_url_uses_specific_bind_address():
    assert url({"SM_HOST": "192.168.1.10", "SM_PORT": "8400"}) == "http://192.168.1.10:8400/healthz"
    assert url({"SM_HOST": "::"}) == "http://[::1]:8400/healthz"
    assert url({"SM_HOST": "fd00::5"}) == "http://[fd00::5]:8400/healthz"
