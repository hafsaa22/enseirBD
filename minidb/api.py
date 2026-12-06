"""Interface HTTP du moteur de documents."""

import json
import os
import re
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException

from . import metrics, service, storage

_service: service.DatabaseService | None = None
_configuration: tuple | None = None


def get_service() -> service.DatabaseService:
    global _service, _configuration
    configuration = (
        os.environ.get("DATA_DIR", "data"),
        tuple(filter(None, os.environ.get("PEERS", "").split(","))),
        os.environ.get("NODE_NAME"),
        os.environ.get("WRITE_NODE"),
    )
    if _configuration != configuration:
        _service = service.DatabaseService(*configuration)
        _configuration = configuration
    assert _service is not None
    return _service


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_service().start()
    yield


app = FastAPI(title="minidb", lifespan=lifespan)


def parse(value: str, value_type: str | None = None):
    try:
        if value_type == "string":
            return value
        if value_type == "int":
            return int(value)
        if value_type == "float":
            return float(value)
        if value_type == "bool":
            if value not in ("true", "false"):
                raise ValueError(value)
            return value == "true"
        if value_type == "json":
            return json.loads(value)
        if value_type is not None:
            raise HTTPException(400, "type de valeur invalide")
        return int(value)
    except ValueError:
        if value_type is not None:
            raise HTTPException(400, "valeur incompatible avec son type")
        return value


def parse_id(value: str, id_type: str | None = None) -> str | int:
    if id_type not in (None, "string", "int"):
        raise HTTPException(400, "id_type doit être string ou int")
    return parse(value, id_type)


def table_path(table: str) -> str:
    try:
        return get_service().table_path(table)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


def check_field(field: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", field):
        raise HTTPException(400, "nom de champ invalide")
    return field


def write_error(error: ValueError) -> HTTPException:
    if isinstance(error, service.DocumentExistsError):
        return HTTPException(409, str(error))
    if isinstance(error, service.DocumentMissingError):
        return HTTPException(404, str(error))
    if isinstance(error, (service.ReadOnlyReplicaError,
                          service.NoReplicaAcknowledgementError)):
        return HTTPException(503, str(error))
    return HTTPException(400, str(error))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/internal/events")
def replication_events():
    return {"events": get_service().replica.events()}


@app.post("/internal/replicate")
def replicate(event: dict = Body(...)):
    try:
        get_service().receive_event(event)
    except (ValueError, KeyError) as error:
        raise HTTPException(409, str(error)) from error
    return {"received": True}


@app.post("/{table}/docs", status_code=201)
def create(table: str, doc: dict = Body(...)):
    table_path(table)
    try:
        return {"_id": get_service().create_document(table, doc)}
    except ValueError as error:
        raise write_error(error) from error


@app.get("/{table}/docs/{_id}")
def read(table: str, _id: str, id_type: str | None = None):
    doc = storage.read(table_path(table), parse_id(_id, id_type))
    if doc is None:
        raise HTTPException(404, "document introuvable")
    return doc


@app.patch("/{table}/docs/{_id}")
def update(table: str, _id: str, changes: dict = Body(...),
           id_type: str | None = None):
    table_path(table)
    try:
        get_service().update_document(table, parse_id(_id, id_type), changes)
    except ValueError as error:
        raise write_error(error) from error
    return {"updated": True}


@app.delete("/{table}/docs/{_id}")
def delete(table: str, _id: str, id_type: str | None = None):
    table_path(table)
    try:
        get_service().delete_document(table, parse_id(_id, id_type))
    except ValueError as error:
        raise write_error(error) from error
    return {"deleted": True}


@app.get("/{table}/find")
def find(table: str, field: str, value: str, value_type: str | None = None):
    docs = storage.find(table_path(table), field, parse(value, value_type))
    return {"docs": docs, "stats": metrics.report()}


@app.get("/{table}/indexes")
def list_indexes(table: str):
    return {"indexes": storage.index_fields(table_path(table))}


@app.post("/{table}/indexes/{field}", status_code=201)
def create_index(table: str, field: str):
    path = table_path(table)
    check_field(field)
    if not os.path.exists(path):
        raise HTTPException(404, "table introuvable")
    with get_service().write_lock:
        storage.create_index(path, field)
    return {"index": field}


@app.delete("/{table}/indexes/{field}")
def drop_index(table: str, field: str):
    check_field(field)
    with get_service().write_lock:
        storage.drop_index(table_path(table), field)
    return {"dropped": field}
