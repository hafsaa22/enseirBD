import pytest
from fastapi.testclient import TestClient

from minidb import api
from minidb.api import app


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


def test_numeric_string_id_and_typed_find(client):
    assert client.post("/posts/docs", json={"_id": 42, "v": "integer"}).status_code == 201
    assert client.post("/posts/docs", json={"_id": "42", "v": "string"}).status_code == 201
    assert client.get("/posts/docs/42").json()["v"] == "integer"
    assert client.get("/posts/docs/42?id_type=string").json()["v"] == "string"
    assert client.patch("/posts/docs/42?id_type=string", json={"v": "changed"}).status_code == 200
    assert client.post("/posts/indexes/_id").status_code == 201
    result = client.get("/posts/find", params={"field": "_id", "value": "42",
                                                "value_type": "string"}).json()
    assert [doc["v"] for doc in result["docs"]] == ["changed"]
    assert client.delete("/posts/docs/42?id_type=string").status_code == 200
    assert client.get("/posts/docs/42?id_type=string").status_code == 404
    assert client.get("/posts/docs/42").status_code == 200
    assert client.post("/posts/docs", json={"_id": True}).status_code == 400
    assert client.get("/posts/docs/42?id_type=unknown").status_code == 400


def test_single_writer_mode(client, monkeypatch):
    monkeypatch.setenv("PEERS", "http://peer.invalid")
    monkeypatch.setenv("WRITE_NODE", "node1")
    monkeypatch.setenv("NODE_NAME", "node2")
    assert client.post("/posts/docs", json={"_id": 1}).status_code == 503
    assert client.patch("/posts/docs/1", json={"v": 2}).status_code == 503
    assert client.delete("/posts/docs/1").status_code == 503

    monkeypatch.setenv("NODE_NAME", "node1")
    monkeypatch.setattr(api.get_service().replica, "broadcast", lambda _event: 1)
    assert client.post("/posts/docs", json={"_id": 1}).status_code == 201
    monkeypatch.setenv("NODE_NAME", "node2")
    assert client.get("/posts/docs/1").status_code == 200


def test_json_query_parameter_covers_json_types(client):
    for document_id, value in [(1, 1.5), (2, True), (3, {"a": 1})]:
        assert client.post("/posts/docs", json={"_id": document_id, "value": value}).status_code == 201
    assert client.post("/posts/indexes/value").status_code == 201
    for raw, expected_id in [("1.5", 1), ("true", 2), ('{"a":1}', 3)]:
        response = client.get("/posts/find", params={"field": "value", "value": raw,
                                                      "value_type": "json"})
        assert [doc["_id"] for doc in response.json()["docs"]] == [expected_id]
    assert client.get("/posts/find", params={"field": "value", "value": "{",
                                             "value_type": "json"}).status_code == 400
    assert client.get("/posts/find", params={"field": "value", "value": "true",
                                             "value_type": "bool"}).status_code == 400
