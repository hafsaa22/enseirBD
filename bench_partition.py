"""Compare les lectures sans et avec partitionnement, sans utiliser les index.

Usage : python bench_partition.py   (après python load_data.py ...)
"""

import json
import time

import db
import stats

TABLE = "data/posts.jsonl"


def scan_original(field, value):
    """Parcourt la photographie de la table avant partitionnement."""
    stats.reset()
    docs = []
    with open(TABLE, "rb") as source:
        for line in source:
            stats.count(line)
            doc = json.loads(line)
            if doc.get(field) == value:
                docs.append(doc)
    return docs


def measure(operation):
    start = time.perf_counter()
    docs = operation()
    elapsed = (time.perf_counter() - start) * 1000
    result = stats.report()
    return docs, f"{result['lines_read']:>6} lignes | {result['bytes_read']:>11,} octets | {elapsed:7.1f} ms"


def main():
    with open(TABLE, "rb") as source:
        for line in source:
            pass
    last = json.loads(line)

    if not db.partition_info(TABLE):
        db.partition_table(TABLE, count=8)

    for field in ("_id", "PostTypeId"):
        value = last[field]
        original, before = measure(lambda: scan_original(field, value))
        partitioned, after = measure(
            lambda: db.find(TABLE, field, value, use_index=False)
        )
        print(f"\n{field} = {value} ({len(partitioned)} documents)")
        print("  sans partitionnement :", before)
        print("  avec partitionnement :", after)
        if {doc["_id"]: doc for doc in original} != {
            doc["_id"]: doc for doc in partitioned
        }:
            print("  Attention : la table d'origine est une photographie ancienne.")


if __name__ == "__main__":
    main()
