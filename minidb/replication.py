"""Journal local et échanges HTTP entre réplicas indépendants."""

import json
import os
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from . import indexes

Event = dict[str, Any]


class Replica:
    def __init__(self, data_dir: str, peers: Iterable[str]):
        self.data_dir = data_dir
        self.log_path = os.path.join(data_dir, "replication.jsonl")
        self.applied_path = os.path.join(data_dir, "replication.applied")
        self.peers = [peer.rstrip("/") for peer in peers if peer.strip()]
        self._discard_partial_tail(self.log_path)
        self._discard_partial_tail(self.applied_path)
        events = self.events()
        self.seen = {event["event_id"] for event in events}
        if os.path.exists(self.applied_path):
            with open(self.applied_path, encoding="utf-8") as source:
                self.applied = set(source.read().splitlines())
        else:
            self.applied = set()
        self.next_sequence = max(
            (event.get("sequence", 0) for event in events), default=0
        ) + 1
        self.applied_sequence = max(
            (event.get("sequence", 0) for event in events if event["event_id"] in self.applied),
            default=0,
        )

    def events(self) -> list[Event]:
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, "rb") as source:
            return [json.loads(line) for line in source if line.endswith(b"\n")]

    @staticmethod
    def _discard_partial_tail(path: str) -> None:
        """Une ligne incomplète n'a pas été confirmée par fsync."""
        if not os.path.exists(path):
            return
        with open(path, "rb+") as file:
            data = file.read()
            if data and not data.endswith(b"\n"):
                file.truncate(data.rfind(b"\n") + 1)
                file.flush()
                os.fsync(file.fileno())

    @staticmethod
    def _append_line(path: str, line: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new_file = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as output:
            output.write(line + "\n")
            output.flush()
            os.fsync(output.fileno())
        if new_file:
            indexes.sync_directory(path)

    def record(self, event: Event) -> None:
        """Écrit l'opération sur disque avant son application à la table."""
        self._append_line(self.log_path, json.dumps(event, ensure_ascii=False))
        self.seen.add(event["event_id"])
        if "sequence" in event:
            self.next_sequence = max(self.next_sequence, event["sequence"] + 1)

    def mark_applied(self, event_id: str, sequence: int | None = None) -> None:
        self._append_line(self.applied_path, event_id)
        self.applied.add(event_id)
        if sequence is not None:
            self.applied_sequence = max(self.applied_sequence, sequence)

    def broadcast(self, event: Event) -> int:
        acknowledged = 0
        for peer in self.peers:
            try:
                response = httpx.post(
                    peer + "/internal/replicate", json=event, timeout=2.0
                )
                response.raise_for_status()
                acknowledged += 1
            except httpx.HTTPError:
                continue
        return acknowledged

    def sync_once(self, receive: Callable[[Event], None]) -> None:
        """Récupère les opérations absentes depuis chaque pair disponible."""
        for peer in self.peers:
            try:
                response = httpx.get(peer + "/internal/events", timeout=5.0)
                response.raise_for_status()
                events = response.json()["events"]
            except (httpx.HTTPError, ValueError, KeyError):
                continue
            for event in events:
                if event.get("event_id") not in self.applied:
                    try:
                        receive(event)
                    except (ValueError, KeyError):
                        # Une opération dépendante sera retentée au prochain tour.
                        continue

    def start_sync(self, receive: Callable[[Event], None]) -> None:
        def loop():
            while True:
                self.sync_once(receive)
                time.sleep(2.0)

        threading.Thread(target=loop, daemon=True, name="replication-sync").start()
