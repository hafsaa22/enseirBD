"""Orchestration des écritures, du journal et de la reprise."""

import os
import re
import threading
import uuid
from typing import Any

from . import indexes, replication, storage


class DocumentExistsError(ValueError):
    pass


class DocumentMissingError(ValueError):
    pass


class WriteUnavailableError(ValueError):
    pass


class DatabaseService:
    def __init__(self, data_dir: str, peers: tuple[str, ...] = (),
                 node_name: str | None = None, writer: str | None = None):
        if peers and (not node_name or not writer):
            raise ValueError("NODE_NAME et WRITE_NODE sont requis en cluster")
        self.data_dir = data_dir
        self.node_name = node_name
        self.writer = writer
        self.replica = replication.Replica(data_dir, peers)
        self.write_lock = threading.Lock()

    def table_path(self, table: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", table):
            raise ValueError("nom de table invalide")
        return os.path.join(self.data_dir, f"{table}.jsonl")

    def require_writer(self) -> None:
        if self.replica.peers and self.node_name != self.writer:
            raise WriteUnavailableError(f"écritures réservées à {self.writer}")

    def start(self) -> None:
        """Répare les index avant de rejouer les événements non confirmés."""
        with self.write_lock:
            if os.path.isdir(self.data_dir):
                for name in os.listdir(self.data_dir):
                    if ".jsonl." in name and name.endswith(".idx"):
                        table_name, field = name.rsplit(".jsonl.", 1)
                        physical_table = os.path.join(self.data_dir, table_name + ".jsonl")
                        indexes.create_index(physical_table, field[:-4])
            for event in self.replica.events():
                if event["event_id"] not in self.replica.applied:
                    self._apply(event)
                    self.replica.mark_applied(event["event_id"], event.get("sequence"))
        if self.replica.peers:
            self.replica.start_sync(self.receive_event)

    def _apply(self, event: dict[str, Any]) -> None:
        path = self.table_path(event["table"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        operation = event["operation"]
        if operation == "create":
            doc = event["doc"]
            existing = storage.read(path, doc["_id"])
            if existing is None:
                storage.create(path, doc)
            elif not indexes.same_json(existing, doc):
                raise DocumentExistsError(f"_id déjà présent : {doc['_id']}")
        elif operation == "update":
            if not storage.update(path, event["_id"], event["changes"]):
                raise DocumentMissingError("document introuvable pour update")
        elif operation == "delete":
            storage.delete(path, event["_id"])
        else:
            raise ValueError("opération inconnue")

    def _check_order(self, event: dict[str, Any]) -> None:
        if not self.replica.peers:
            return
        sequence = event.get("sequence")
        if (event.get("writer") != self.writer or isinstance(sequence, bool)
                or not isinstance(sequence, int)):
            raise ValueError("événement sans écrivain ou séquence valide")
        if sequence != self.replica.applied_sequence + 1:
            raise ValueError("événement hors séquence ; synchronisation nécessaire")

    def receive_event(self, event: dict[str, Any]) -> None:
        with self.write_lock:
            event_id = event["event_id"]
            if event_id in self.replica.applied:
                return
            self._check_order(event)
            if event_id not in self.replica.seen:
                # Refuser une opération invalide avant son inscription durable.
                path = self.table_path(event["table"])
                operation = event["operation"]
                if operation == "create":
                    doc = event["doc"]
                    storage.validate_id(doc["_id"])
                    existing = storage.read(path, doc["_id"])
                    if existing is not None and not indexes.same_json(existing, doc):
                        raise DocumentExistsError("_id déjà présent")
                elif operation in ("update", "delete"):
                    if storage.read(path, event["_id"]) is None:
                        raise DocumentMissingError("document manquant ; réessayer après synchronisation")
                else:
                    raise ValueError("opération inconnue")
                self.replica.record(event)
            self._apply(event)
            self.replica.mark_applied(event_id, event.get("sequence"))

    def _write(self, event: dict[str, Any]) -> None:
        """Appelé sous le verrou ; un 503 peut suivre une écriture locale durable."""
        if self.replica.peers:
            event["writer"] = self.writer
            event["sequence"] = self.replica.next_sequence
        self.replica.record(event)
        self._apply(event)
        self.replica.mark_applied(event["event_id"], event.get("sequence"))
        if self.replica.peers and self.replica.broadcast(event) == 0:
            raise WriteUnavailableError(
                "écriture locale enregistrée, aucun autre réplica n'a confirmé"
            )

    def create_document(self, table: str, doc: dict[str, Any]) -> str | int:
        path = self.table_path(table)
        self.require_writer()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with self.write_lock:
            doc = dict(doc)
            doc.setdefault("_id", uuid.uuid4().hex)
            storage.validate_id(doc["_id"])
            if storage.read(path, doc["_id"]) is not None:
                raise DocumentExistsError(f"_id déjà présent : {doc['_id']}")
            self._write({"event_id": uuid.uuid4().hex, "table": table,
                         "operation": "create", "doc": doc})
            return doc["_id"]

    def update_document(self, table: str, document_id: str | int,
                        changes: dict[str, Any]) -> None:
        path = self.table_path(table)
        self.require_writer()
        with self.write_lock:
            if storage.read(path, document_id) is None:
                raise DocumentMissingError("document introuvable")
            self._write({"event_id": uuid.uuid4().hex, "table": table,
                         "operation": "update", "_id": document_id, "changes": changes})

    def delete_document(self, table: str, document_id: str | int) -> None:
        path = self.table_path(table)
        self.require_writer()
        with self.write_lock:
            if storage.read(path, document_id) is None:
                raise DocumentMissingError("document introuvable")
            self._write({"event_id": uuid.uuid4().hex, "table": table,
                         "operation": "delete", "_id": document_id})
