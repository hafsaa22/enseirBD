"""Vérifie la réplication entre trois vrais processus HTTP."""

import os
import socket
import subprocess
import sys
import time

import httpx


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
        environment["PEERS"] = ",".join(
            url for number, url in enumerate(urls) if number != index
        )
        environment["NO_PROXY"] = "*"
        log = open(tmp_path / f"node{index}.log", "a")
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api:app", "--host", "127.0.0.1",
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
        assert client.patch(urls[1] + "/posts/docs/1", json={"Title": "A2"}).status_code == 200

        start(2)
        wait_until(lambda: client.get(urls[2] + "/posts/docs/2").status_code == 200)
        wait_until(lambda: client.get(urls[2] + "/posts/docs/1").json().get("Title") == "A2")

        assert client.delete(urls[2] + "/posts/docs/1").status_code == 200
        for index in range(3):
            wait_until(lambda index=index: client.get(urls[index] + "/posts/docs/1").status_code == 404)
            assert client.get(urls[index] + "/posts/docs/2").json()["Title"] == "B"
    finally:
        client.close()
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
