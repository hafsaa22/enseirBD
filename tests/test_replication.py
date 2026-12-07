"""Vérifie la réplication entre trois vrais processus HTTP."""

import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

from minidb import api
from minidb import storage
from minidb import replication


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until(check, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise AssertionError("condition non atteinte avant le délai")


def test_replication_and_recovery(tmp_path):
    ports = [free_port() for _ in range(3)]
    urls = [f"http://127.0.0.1:{port}" for port in ports]
    processes = {}
    client = httpx.Client(timeout=3, trust_env=False)

    def start(index):
        environment = os.environ.copy()
        environment["DATA_DIR"] = str(tmp_path / f"node{index}")
        environment["NODE_NAME"] = f"node{index}"
        environment["WRITE_NODE"] = "node0"
        environment["PEERS"] = ",".join(
            url for number, url in enumerate(urls) if number != index
        )
        environment["NO_PROXY"] = "*"
        log = open(tmp_path / f"node{index}.log", "a")
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "minidb.api:app", "--host", "127.0.0.1",
             "--port", str(ports[index]), "--workers", "1"],
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        log.close()
        processes[index] = process
        wait_until(lambda: client.get(urls[index] + "/health").status_code == 200)

    try:
        for index in range(3):
            start(index)

        assert client.post(urls[0] + "/posts/docs", json={"_id": 1, "Title": "A"}).status_code == 201
        for index in (1, 2):
            wait_until(lambda index=index: client.get(urls[index] + "/posts/docs/1").status_code == 200)

        processes[2].terminate()
        processes[2].wait(timeout=5)
        assert client.post(urls[0] + "/posts/docs", json={"_id": 2, "Title": "B"}).status_code == 201
        assert client.patch(urls[1] + "/posts/docs/1", json={"Title": "A2"}).status_code == 503
        assert client.patch(urls[0] + "/posts/docs/1", json={"Title": "A2"}).status_code == 200

        start(2)
        wait_until(lambda: client.get(urls[2] + "/posts/docs/2").status_code == 200)
        wait_until(lambda: client.get(urls[2] + "/posts/docs/1").json().get("Title") == "A2")

        assert client.delete(urls[2] + "/posts/docs/1").status_code == 503
        assert client.delete(urls[0] + "/posts/docs/1").status_code == 200
        for index in range(3):
            wait_until(lambda index=index: client.get(urls[index] + "/posts/docs/1").status_code == 404)
            assert client.get(urls[index] + "/posts/docs/2").json()["Title"] == "B"
    finally:
        client.close()
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def test_replay_repairs_stale_index_after_interruption(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PEERS", raising=False)
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1})
    storage.create_index(table, "_id")
    event = {"event_id": "event-2", "table": "posts", "operation": "create",
             "doc": {"_id": 2}}
    replica = api.get_service().replica
    replica.record(event)
    # La table a été écrite, puis le processus s'est arrêté avant l'index.
    with open(table, "ab") as output:
        output.write(b'{"_id": 2}\n')

    api.get_service().start()

    assert storage.read(table, 2) == {"_id": 2}
    assert "event-2" in replica.applied


def test_recorded_but_unapplied_event_can_be_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PEERS", raising=False)
    event = {"event_id": "pending", "table": "posts", "operation": "create",
             "doc": {"_id": 1}}
    replica = api.get_service().replica
    replica.record(event)

    api.get_service().receive_event(event)

    assert storage.read(str(tmp_path / "posts.jsonl"), 1) == {"_id": 1}
    assert "pending" in replica.applied
    assert len(replica.events()) == 1


def test_replica_discards_incomplete_log_tail(tmp_path):
    journal = tmp_path / "replication.jsonl"
    journal.write_bytes(b'{"event_id": "complete"}\n{"event_id":')
    replica = replication.Replica(str(tmp_path), [])
    assert [event["event_id"] for event in replica.events()] == ["complete"]
    assert journal.read_bytes() == b'{"event_id": "complete"}\n'


def test_single_writer_events_wait_for_missing_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NODE_NAME", "node2")
    monkeypatch.setenv("WRITE_NODE", "node1")
    monkeypatch.setenv("PEERS", "http://peer.invalid")
    first = {"event_id": "one", "writer": "node1", "sequence": 1,
             "table": "posts", "operation": "create", "doc": {"_id": 1, "v": 1}}
    second = {"event_id": "two", "writer": "node1", "sequence": 2,
              "table": "posts", "operation": "update", "_id": 1,
              "changes": {"v": 2}}

    with pytest.raises(ValueError, match="hors séquence"):
        api.get_service().receive_event(second)
    assert api.get_service().replica.events() == []
    api.get_service().receive_event(first)
    api.get_service().receive_event(second)

    assert storage.read(str(tmp_path / "posts.jsonl"), 1)["v"] == 2
    assert api.get_service().replica.applied_sequence == 2


def test_replica_rejects_create_with_different_json_type(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PEERS", raising=False)
    monkeypatch.delenv("WRITE_NODE", raising=False)
    storage.create(str(tmp_path / "posts.jsonl"), {"_id": 1, "v": 1})
    event = {"event_id": "conflict", "table": "posts", "operation": "create",
             "doc": {"_id": 1, "v": 1.0}}
    with pytest.raises(ValueError, match="_id déjà présent"):
        api.get_service().receive_event(event)
    assert api.get_service().replica.events() == []
