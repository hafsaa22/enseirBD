"""CRUD JSON Lines sur une table logique, éventuellement partitionnée."""

import json
import os
import uuid
from collections.abc import Callable
from typing import Any

from . import indexes, metrics, partitions

Document = dict[str, Any]
DocumentId = str | int


def validate_id(value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("_id doit être une chaîne ou un entier")


def create(table: str, doc: Document) -> DocumentId:
    doc = dict(doc)
    doc.setdefault("_id", uuid.uuid4().hex)
    validate_id(doc["_id"])
    info = partitions.partition_info(table)
    if info:
        return create(partitions.partition_path(table, doc["_id"], info), doc)
    if _exists(table, doc["_id"]):
        raise ValueError(f"_id déjà présent : {doc['_id']}")

    offset = os.path.getsize(table) if os.path.exists(table) else 0
    with open(table, "ab") as output:
        output.write((json.dumps(doc, ensure_ascii=False) + "\n").encode("utf-8"))
        output.flush()
        os.fsync(output.fileno())
    indexes.sync_directory(table)
    for field in indexes.index_fields(table):
        if field in doc:
            positions = indexes.load_index(table, field)
            positions.setdefault(indexes.key(doc[field]), []).append(offset)
            indexes.save_index(table, field, positions)
    return doc["_id"]


def read(table: str, document_id: DocumentId) -> Document | None:
    validate_id(document_id)
    info = partitions.partition_info(table)
    if info:
        return read(partitions.partition_path(table, document_id, info), document_id)
    if "_id" in indexes.index_fields(table):
        docs = find(table, "_id", document_id)
        return docs[0] if docs else None

    metrics.reset()
    if not os.path.exists(table):
        return None
    with open(table, "rb") as source:
        for line in source:
            metrics.count(line)
            doc = json.loads(line)
            if indexes.same_json(doc["_id"], document_id):
                return doc
    return None


def find(table: str, field: str, value: Any, *, use_index: bool = True,
         _reset: bool = True) -> list[Document]:
    if _reset:
        metrics.reset()
    info = partitions.partition_info(table)
    if info:
        paths = ([partitions.partition_path(table, value, info)]
                 if field == info["key"] else partitions.data_files(table))
        return [doc for path in paths
                for doc in find(path, field, value, use_index=use_index, _reset=False)]
    if not os.path.exists(table):
        return []

    if use_index and field in indexes.index_fields(table):
        positions = indexes.load_index(table, field).get(indexes.key(value), [])
        docs = []
        with open(table, "rb") as source:
            for offset in positions:
                source.seek(offset)
                line = source.readline()
                metrics.count(line)
                docs.append(json.loads(line))
        return docs

    docs = []
    with open(table, "rb") as source:
        for line in source:
            metrics.count(line)
            doc = json.loads(line)
            if field in doc and indexes.same_json(doc[field], value):
                docs.append(doc)
    return docs


def update(table: str, document_id: DocumentId, changes: Document) -> bool:
    validate_id(document_id)
    info = partitions.partition_info(table)
    if info:
        return update(partitions.partition_path(table, document_id, info), document_id, changes)
    return _rewrite(table, document_id,
                    lambda doc: {**doc, **changes, "_id": document_id})


def delete(table: str, document_id: DocumentId) -> bool:
    validate_id(document_id)
    info = partitions.partition_info(table)
    if info:
        return delete(partitions.partition_path(table, document_id, info), document_id)
    return _rewrite(table, document_id, lambda _doc: None)


def _rewrite(table: str, document_id: DocumentId,
             change: Callable[[Document], Document | None]) -> bool:
    if not os.path.exists(table):
        return False
    found = False
    temporary = table + ".tmp"
    with open(table, "rb") as source, open(temporary, "wb") as output:
        for line in source:
            doc = json.loads(line)
            if indexes.same_json(doc["_id"], document_id):
                found = True
                updated = change(doc)
                if updated is None:
                    continue
                line = (json.dumps(updated, ensure_ascii=False) + "\n").encode("utf-8")
            output.write(line)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, table)
    indexes.sync_directory(table)
    if found:
        indexes.rebuild_indexes(table)
    return found


def _exists(table: str, document_id: DocumentId) -> bool:
    if not os.path.exists(table):
        return False
    if "_id" in indexes.index_fields(table):
        return indexes.key(document_id) in indexes.load_index(table, "_id")
    with open(table, "rb") as source:
        return any(indexes.same_json(json.loads(line)["_id"], document_id)
                   for line in source)


def create_index(table: str, field: str) -> None:
    for path in partitions.data_files(table):
        indexes.create_index(path, field)


def drop_index(table: str, field: str) -> None:
    for path in partitions.data_files(table):
        indexes.drop_index(path, field)


def index_fields(table: str) -> list[str]:
    return indexes.index_fields(partitions.data_files(table)[0])


def rebuild_indexes(table: str) -> None:
    for path in partitions.data_files(table):
        indexes.rebuild_indexes(path)
