"""Index persistants : valeur JSON canonique -> offsets en octets."""

import json
import os
from typing import Any

from . import metrics


def key(value: Any) -> str:
    """Égalité JSON stricte, indépendante de l'ordre des clés d'objet."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def same_json(left: Any, right: Any) -> bool:
    return key(left) == key(right)


def index_path(table: str, field: str) -> str:
    return f"{table}.{field}.idx"


def index_fields(table: str) -> list[str]:
    folder = os.path.dirname(table) or "."
    prefix = os.path.basename(table) + "."
    if not os.path.isdir(folder):
        return []
    fields = []
    for name in os.listdir(folder):
        if name.startswith(prefix) and name.endswith(".idx"):
            field = name[len(prefix):-len(".idx")]
            if ".jsonl." not in field:
                fields.append(field)
    return sorted(fields)


def create_index(table: str, field: str) -> None:
    """Construit un index pour un fichier physique, sans modifier la table."""
    offsets: dict[str, list[int]] = {}
    if os.path.exists(table):
        with open(table, "rb") as source:
            while line := source.readline():
                offset = source.tell() - len(line)
                doc = json.loads(line)
                if field in doc:
                    offsets.setdefault(key(doc[field]), []).append(offset)
    save_index(table, field, offsets)


def drop_index(table: str, field: str) -> None:
    path = index_path(table, field)
    if os.path.exists(path):
        os.remove(path)
        sync_directory(path)


def load_index(table: str, field: str) -> dict[str, list[int]]:
    with open(index_path(table, field), "rb") as source:
        data = source.read()
    metrics.count_index(data)
    # Compatibilité avec les index créés avant la normalisation des objets.
    normalized: dict[str, list[int]] = {}
    for raw_key, positions in json.loads(data).items():
        normalized.setdefault(key(json.loads(raw_key)), []).extend(positions)
    for positions in normalized.values():
        positions.sort()
    return normalized


def save_index(table: str, field: str, offsets: dict[str, list[int]]) -> None:
    path = index_path(table, field)
    with open(path + ".tmp", "w", encoding="utf-8") as output:
        json.dump(offsets, output, ensure_ascii=False)
        output.flush()
        os.fsync(output.fileno())
    os.replace(path + ".tmp", path)
    sync_directory(path)


def rebuild_indexes(table: str) -> None:
    for field in index_fields(table):
        create_index(table, field)


def sync_directory(path: str) -> None:
    directory = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
