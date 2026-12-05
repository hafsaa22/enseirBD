import pytest
from fastapi.testclient import TestClient

from api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return TestClient(app)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_crud(client, tmp_path):
    assert client.post("/posts/docs", json={"_id": 1, "Title": "hello"}).status_code == 201
    assert (tmp_path / "posts.jsonl").exists()
    assert client.get("/posts/docs/1").json() == {"_id": 1, "Title": "hello"}

    assert client.patch("/posts/docs/1", json={"Title": "bye"}).status_code == 200
    assert client.get("/posts/docs/1").json()["Title"] == "bye"

    assert client.delete("/posts/docs/1").status_code == 200
    assert client.get("/posts/docs/1").status_code == 404


def test_errors(client):
    client.post("/posts/docs", json={"_id": 1})
    assert client.post("/posts/docs", json={"_id": 1}).status_code == 409
    assert client.get("/posts/docs/2").status_code == 404
    assert client.patch("/posts/docs/2", json={"a": 1}).status_code == 404
    assert client.delete("/posts/docs/2").status_code == 404
    assert client.get("/..%2Fsecret/docs/1").status_code in (400, 404)


def test_find_and_index(client):
    for i in range(20):
        client.post("/posts/docs", json={"_id": i, "OwnerUserId": i % 4})

    r = client.get("/posts/find", params={"field": "OwnerUserId", "value": 3}).json()
    assert len(r["docs"]) == 5
    assert r["stats"]["lines_read"] == 20

    assert client.post("/posts/indexes/OwnerUserId").status_code == 201
    assert client.get("/posts/indexes").json() == {"indexes": ["OwnerUserId"]}
    r = client.get("/posts/find", params={"field": "OwnerUserId", "value": 3}).json()
    assert len(r["docs"]) == 5
    assert r["stats"]["lines_read"] == 5
