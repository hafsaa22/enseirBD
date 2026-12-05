"""Journal local et échanges HTTP entre réplicas indépendants."""

import json
import os
import threading
import time

import httpx


class Replica:
    def __init__(self, data_dir, peers):
        self.log_path = os.path.join(data_dir, "replication.jsonl")
        self.applied_path = os.path.join(data_dir, "replication.applied")
        self.peers = [peer.rstrip("/") for peer in peers if peer.strip()]
        self.seen = {event["event_id"] for event in self.events()}
        if os.path.exists(self.applied_path):
            with open(self.applied_path, encoding="utf-8") as source:
                self.applied = set(source.read().splitlines())
        else:
            self.applied = set()

    def events(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, encoding="utf-8") as source:
            return [json.loads(line) for line in source]

    def record(self, event):
        """Écrit l'opération sur disque avant son application à la table."""
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False) + "\n")
            output.flush()
            os.fsync(output.fileno())
        self.seen.add(event["event_id"])

    def mark_applied(self, event_id):
        with open(self.applied_path, "a", encoding="utf-8") as output:
            output.write(event_id + "\n")
            output.flush()
            os.fsync(output.fileno())
        self.applied.add(event_id)

    def broadcast(self, event):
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

    def sync_once(self, receive):
        """Récupère les opérations absentes depuis chaque pair disponible."""
        for peer in self.peers:
            try:
                response = httpx.get(peer + "/internal/events", timeout=5.0)
                response.raise_for_status()
                events = response.json()["events"]
            except (httpx.HTTPError, ValueError, KeyError):
                continue
            for event in events:
                if event.get("event_id") not in self.seen:
                    try:
                        receive(event)
                    except (ValueError, KeyError):
                        # Une opération dépendante sera retentée au prochain tour.
                        continue

    def start_sync(self, receive):
        def loop():
            while True:
                self.sync_once(receive)
                time.sleep(2.0)

        threading.Thread(target=loop, daemon=True, name="replication-sync").start()
