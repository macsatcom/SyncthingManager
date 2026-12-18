from fastapi.testclient import TestClient

from app.auth import check_token, make_token, safe_next
from app.main import create_app
from app.settings import Settings

ORIGIN = {"Origin": "http://testserver"}


def client(tmp_path, password="pw", **kw):
    s = Settings(db_path=str(tmp_path / "t.db"), password=password, **kw)
    return TestClient(create_app(s), follow_redirects=False)


def login(c, pw="pw", next="/"):
    return c.post("/login", data={"password": pw, "next": next}, headers=ORIGIN)


def test_token_roundtrip():
    k = b"k" * 32
    t = make_token(k, 1000, 1)
    assert check_token(k, t, 1000 + 3599)
    assert not check_token(k, t, 1000 + 3601)
    assert not check_token(b"x" * 32, t, 1000)
    assert not check_token(k, "garbage", 1000)
    assert not check_token(k, None, 1000)


def test_safe_next():
    assert safe_next("/x?a=1") == "/x?a=1"
    for bad in ("//evil.com", "/\\evil", "http://evil", None, ""):
        assert safe_next(bad) == "/"


def test_unauthenticated_page_redirects(tmp_path):
    with client(tmp_path) as c:
        r = c.get("/instances")
        assert r.status_code == 303
        assert r.headers["location"] == "/login?next=/instances"


def test_htmx_unauthenticated_gets_401(tmp_path):
    with client(tmp_path) as c:
        r = c.get("/errors/badge", headers={"HX-Request": "true"})
        assert r.status_code == 401
        assert r.headers["HX-Redirect"] == "/login"


def test_healthz_and_static_public(tmp_path):
    with client(tmp_path) as c:
        assert c.get("/healthz").status_code == 200
        assert c.get("/static/app.css").status_code == 200


def test_login_page_renders(tmp_path):
    with client(tmp_path) as c:
        r = c.get("/login")
        assert r.status_code == 200 and 'type="password"' in r.text


def test_login_wrong_password(tmp_path):
    with client(tmp_path) as c:
        r = login(c, "nope")
        assert r.status_code == 200
        assert "Wrong password" in r.text
        assert "sm_session" not in r.headers.get("set-cookie", "")


def test_login_success_sets_cookie_and_redirects(tmp_path):
    with client(tmp_path) as c:
        r = login(c, next="/pending")
        assert r.status_code == 303 and r.headers["location"] == "/pending"
        assert c.get("/instances").status_code == 200


def test_login_rejects_open_redirect(tmp_path):
    with client(tmp_path) as c:
        assert login(c, next="//evil.com").headers["location"] == "/"


def test_logout_clears_session(tmp_path):
    with client(tmp_path) as c:
        login(c)
        assert c.post("/logout", headers=ORIGIN).status_code == 303
        r = c.get("/instances")
        assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_throttle(tmp_path):
    with client(tmp_path) as c:
        for _ in range(5):
            assert login(c, "nope").status_code == 200
        assert login(c).status_code == 429


def test_auth_disabled_when_no_password(tmp_path):
    with client(tmp_path, password=None) as c:
        assert c.get("/instances").status_code == 200


def test_cookie_flags(tmp_path):
    with client(tmp_path) as c:
        sc = login(c).headers["set-cookie"]
        assert "HttpOnly" in sc and "samesite=lax" in sc.lower() and "Secure" not in sc
    with client(tmp_path, cookie_secure=True) as c:
        assert "Secure" in login(c).headers["set-cookie"]


def test_healthz_reports_version(tmp_path):
    from app import __version__
    with client(tmp_path) as c:
        assert c.get("/healthz").json() == {"ok": True, "version": __version__}


def test_throttle_attempt_atomic_under_concurrency():
    from concurrent.futures import ThreadPoolExecutor
    from app.auth import LoginThrottle
    t = LoginThrottle()
    with ThreadPoolExecutor(40) as ex:
        allowed = list(ex.map(lambda _: t.attempt("1.2.3.4", 1000.0), range(40)))
    assert allowed.count(True) == 5


def test_throttle_success_does_not_consume_budget():
    from app.auth import LoginThrottle
    t = LoginThrottle()
    for _ in range(10):
        assert t.attempt("ip", 1000.0)
        t.reset("ip")


def test_throttle_prunes_idle_ips():
    from app.auth import LoginThrottle
    t = LoginThrottle()
    t.attempt("a", 0.0)
    t.attempt("b", 1000.0)
    assert "a" not in t._fails


def test_events_js_reloads_when_stream_closed():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "app/static/events.js").read_text()
    assert "es.onerror" in js and "EventSource.CLOSED" in js
