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

from fastapi import Body, FastAPI, HTTPException

import db
import stats

app = FastAPI(title="minidb")

# Un seul worker uvicorn : ce verrou empêche deux écritures en même temps.
write_lock = threading.Lock()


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


@app.get("/health")
def health():
    return {"status": "ok"}


# ------------------------------- CRUD ------------------------------------- #
@app.post("/{table}/docs", status_code=201)
def create(table: str, doc: dict = Body(...)):
    path = table_path(table)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with write_lock:
        try:
            return {"_id": db.create(path, doc)}
        except ValueError as e:
            raise HTTPException(409, str(e))


@app.get("/{table}/docs/{_id}")
def read(table: str, _id: str):
    doc = db.read(table_path(table), parse(_id))
    if doc is None:
        raise HTTPException(404, "document introuvable")
    return doc


@app.patch("/{table}/docs/{_id}")
def update(table: str, _id: str, changes: dict = Body(...)):
    with write_lock:
        if not db.update(table_path(table), parse(_id), changes):
            raise HTTPException(404, "document introuvable")
    return {"updated": True}


@app.delete("/{table}/docs/{_id}")
def delete(table: str, _id: str):
    with write_lock:
        if not db.delete(table_path(table), parse(_id)):
            raise HTTPException(404, "document introuvable")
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
