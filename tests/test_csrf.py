from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings


def client(tmp_path):
    return TestClient(create_app(Settings(db_path=str(tmp_path / "t.db"))), follow_redirects=False)


def test_cross_site_rejected(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/instances/new", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_mismatched_origin_rejected(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/instances/new", headers={"Origin": "http://evil.example"}).status_code == 403


def test_same_origin_allowed(tmp_path):
    with client(tmp_path) as c:
        r = c.post("/instances/new", headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"})
        assert r.status_code != 403


def test_no_headers_allowed(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/instances/new").status_code != 403


def test_get_with_cross_site_allowed(tmp_path):
    with client(tmp_path) as c:
        assert c.get("/healthz", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200
