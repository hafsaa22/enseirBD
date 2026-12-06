"""Partitionnement local par hachage stable de l'identifiant."""

import hashlib
import json
import os
import uuid
from contextlib import ExitStack
from typing import Any

from . import indexes


def partition_info(table: str) -> dict[str, Any] | None:
    manifest = table + ".partitions.json"
    if not os.path.exists(manifest):
        return None
    with open(manifest, encoding="utf-8") as source:
        return json.load(source)


def partition_file(table: str, number: int, info: dict[str, Any] | None = None) -> str:
    generation = (info or {}).get("generation")
    if generation:
        return f"{table}.{generation}.part-{number:02d}.jsonl"
    return f"{table}.part-{number:02d}.jsonl"


def partition_number(value: Any, count: int) -> int:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], "big") % count


def partition_path(table: str, value: Any, info: dict[str, Any]) -> str:
    return partition_file(table, partition_number(value, info["count"]), info)


def data_files(table: str) -> list[str]:
    info = partition_info(table)
    if info is None:
        return [table]
    return [partition_file(table, number, info) for number in range(info["count"])]


def partition_table(table: str, count: int = 8, replace: bool = False,
                    source: str | None = None) -> None:
    """Publie une nouvelle génération après écriture et indexation complètes.

    Par défaut, une reconstruction part des partitions actives. `source=table`
    signifie qu'un import a explicitement remplacé le fichier d'origine.
    """
    if count < 2:
        raise ValueError("Il faut au moins deux partitions")
    previous = partition_info(table)
    if not os.path.exists(table) and previous is None:
        raise FileNotFoundError(table)
    if previous and not replace:
        raise ValueError("Table déjà partitionnée ; utiliser replace=True pour repartitionner")
    if source is not None and (previous is None or source != table):
        raise ValueError("source=table est réservé au remplacement d'une table partitionnée")

    active_files = data_files(table)
    fields = indexes.index_fields(active_files[0])
    inputs = [source] if source is not None else active_files
    info: dict[str, Any] = {"key": "_id", "count": count}
    if previous is not None:
        info["generation"] = uuid.uuid4().hex
    paths = [partition_file(table, number, info) for number in range(count)]

    with ExitStack() as stack:
        outputs = [stack.enter_context(open(path + ".tmp", "wb")) for path in paths]
        for input_path in inputs:
            with open(input_path, "rb") as input_file:
                for line in input_file:
                    doc = json.loads(line)
                    outputs[partition_number(doc["_id"], count)].write(line)
        for output in outputs:
            output.flush()
            os.fsync(output.fileno())
    for path in paths:
        os.replace(path + ".tmp", path)
    indexes.sync_directory(table)
    for path in paths:
        for field in fields:
            indexes.create_index(path, field)

    manifest = table + ".partitions.json"
    with open(manifest + ".tmp", "w", encoding="utf-8") as output:
        json.dump(info, output)
        output.flush()
        os.fsync(output.fileno())
    os.replace(manifest + ".tmp", manifest)
    indexes.sync_directory(manifest)
