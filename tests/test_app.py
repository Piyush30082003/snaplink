import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_redis


@pytest.fixture
def client():
    fake = fakeredis.FakeRedis(decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: fake
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health(client):
    assert client.get("/healthz").json()["status"] == "ok"


def test_ready(client):
    assert client.get("/readyz").status_code == 200


def test_create_and_follow(client):
    code = client.post("/links", json={"url": "https://example.com/a"}).json()["code"]
    res = client.get(f"/{code}", follow_redirects=False)
    assert res.status_code == 307
    assert res.headers["location"] == "https://example.com/a"


def test_rejects_bad_url(client):
    assert client.post("/links", json={"url": "javascript:alert(1)"}).status_code == 422


def test_unknown_code(client):
    assert client.get("/nope").status_code == 404


def test_metrics(client):
    client.get("/healthz")
    assert "http_requests_total" in client.get("/metrics").text
