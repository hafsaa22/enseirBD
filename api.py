"""Étape 4 : API REST de la base (FastAPI).

Expose les fonctions de db.py sur le réseau pour que d'autres instances
(étape 5) ou un client puissent les appeler.

Les tables sont stockées dans le dossier DATA_DIR (par défaut "data") :
la table "posts" correspond au fichier DATA_DIR/posts.jsonl.

Lancement : uvicorn api:app --host 0.0.0.0 --port 8000
"""

import os
import re
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException

import db
import replication
import stats

@asynccontextmanager
async def lifespan(_app):
    start_replication()
    yield


app = FastAPI(title="minidb", lifespan=lifespan)

# Un seul worker uvicorn : ce verrou empêche deux écritures en même temps.
write_lock = threading.Lock()
_replica = None
_replica_config = None


def table_path(table):
    """Chemin du fichier de la table, en refusant les noms dangereux (../)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", table):
        raise HTTPException(400, "nom de table invalide")
    return os.path.join(os.environ.get("DATA_DIR", "data"), f"{table}.jsonl")


def parse(value):
    """Les valeurs de l'URL sont du texte : "42" -> 42, "abc" -> "abc"."""
    try:
        return int(value)
    except ValueError:
        return value


def get_replica():
    global _replica, _replica_config
    data_dir = os.environ.get("DATA_DIR", "data")
    peers = tuple(filter(None, os.environ.get("PEERS", "").split(",")))
    config = (data_dir, peers)
    if _replica_config != config:
        _replica = replication.Replica(data_dir, peers)
        _replica_config = config
    return _replica


def apply_event(event):
    path = table_path(event["table"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    operation = event["operation"]
    if operation == "create":
        doc = event["doc"]
        existing = db.read(path, doc["_id"])
        if existing is None:
            db.create(path, doc)
        elif existing != doc:
            raise ValueError(f"_id déjà présent : {doc['_id']}")
    elif operation == "update":
        if not db.update(path, event["_id"], event["changes"]):
            raise ValueError("document introuvable pour update")
    elif operation == "delete":
        db.delete(path, event["_id"])
    else:
        raise ValueError("opération inconnue")


def receive_event(event):
    with write_lock:
        replica = get_replica()
        if event["event_id"] in replica.seen:
            return
        path = table_path(event["table"])
        operation = event["operation"]
        if operation == "create":
            existing = db.read(path, event["doc"]["_id"])
            if existing is not None and existing != event["doc"]:
                raise ValueError("_id déjà présent")
        elif operation in ("update", "delete"):
            if db.read(path, event["_id"]) is None:
                raise ValueError("document manquant ; réessayer après synchronisation")
        else:
            raise ValueError("opération inconnue")
        replica.record(event)
        apply_event(event)
        replica.mark_applied(event["event_id"])


def start_replication():
    replica = get_replica()
    with write_lock:
        for event in replica.events():
            if event["event_id"] not in replica.applied:
                apply_event(event)
                replica.mark_applied(event["event_id"])
    if replica.peers:
        replica.start_sync(receive_event)


@app.get("/internal/events")
def replication_events():
    return {"events": get_replica().events()}


@app.post("/internal/replicate")
def replicate(event: dict = Body(...)):
    try:
        receive_event(event)
    except (ValueError, KeyError) as error:
        raise HTTPException(409, str(error))
    return {"received": True}


def replicate_write(event):
    replica = get_replica()
    acknowledged = replica.broadcast(event)
    if replica.peers and acknowledged == 0:
        raise HTTPException(
            503, "écriture locale enregistrée, aucun autre réplica n'a confirmé"
        )


@app.get("/health")
def health():
    return {"status": "ok"}


# ------------------------------- CRUD ------------------------------------- #
@app.post("/{table}/docs", status_code=201)
def create(table: str, doc: dict = Body(...)):
    path = table_path(table)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with write_lock:
        doc = dict(doc)
        doc.setdefault("_id", uuid.uuid4().hex)
        if db.read(path, doc["_id"]) is not None:
            raise HTTPException(409, f"_id déjà présent : {doc['_id']}")
        event = {"event_id": uuid.uuid4().hex, "table": table,
                 "operation": "create", "doc": doc}
        get_replica().record(event)
        apply_event(event)
        get_replica().mark_applied(event["event_id"])
    replicate_write(event)
    return {"_id": doc["_id"]}


@app.get("/{table}/docs/{_id}")
def read(table: str, _id: str):
    doc = db.read(table_path(table), parse(_id))
    if doc is None:
        raise HTTPException(404, "document introuvable")
    return doc


@app.patch("/{table}/docs/{_id}")
def update(table: str, _id: str, changes: dict = Body(...)):
    with write_lock:
        if db.read(table_path(table), parse(_id)) is None:
            raise HTTPException(404, "document introuvable")
        event = {"event_id": uuid.uuid4().hex, "table": table,
                 "operation": "update", "_id": parse(_id), "changes": changes}
        get_replica().record(event)
        apply_event(event)
        get_replica().mark_applied(event["event_id"])
    replicate_write(event)
    return {"updated": True}


@app.delete("/{table}/docs/{_id}")
def delete(table: str, _id: str):
    with write_lock:
        if db.read(table_path(table), parse(_id)) is None:
            raise HTTPException(404, "document introuvable")
        event = {"event_id": uuid.uuid4().hex, "table": table,
                 "operation": "delete", "_id": parse(_id)}
        get_replica().record(event)
        apply_event(event)
        get_replica().mark_applied(event["event_id"])
    replicate_write(event)
    return {"deleted": True}


@app.get("/{table}/find")
def find(table: str, field: str, value: str):
    docs = db.find(table_path(table), field, parse(value))
    return {"docs": docs, "stats": stats.report()}


# ------------------------------- Index ------------------------------------ #
@app.get("/{table}/indexes")
def list_indexes(table: str):
    return {"indexes": db.index_fields(table_path(table))}


@app.post("/{table}/indexes/{field}", status_code=201)
def create_index(table: str, field: str):
    with write_lock:
        db.create_index(table_path(table), field)
    return {"index": field}


@app.delete("/{table}/indexes/{field}")
def drop_index(table: str, field: str):
    with write_lock:
        db.drop_index(table_path(table), field)
    return {"dropped": field}
