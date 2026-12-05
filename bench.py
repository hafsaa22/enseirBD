"""Étape 2 : compare une recherche avec et sans index.

Usage : python bench.py   (après python load_data.py ...)
"""

import json
import time

import db
import stats

TABLE = "data/posts.jsonl"


def measure(field, value):
    start = time.perf_counter()
    docs = db.find(TABLE, field, value)
    elapsed = (time.perf_counter() - start) * 1000
    r = stats.report()
    return (
        f"{len(docs):>4} docs | {r['lines_read']:>6} lignes | "
        f"{r['bytes_read']:>11,} o table | {r['index_bytes_read']:>10,} o index | {elapsed:7.1f} ms"
    )


def main():
    # Le dernier document du fichier = pire cas pour un parcours complet.
    with open(TABLE, "rb") as f:
        for line in f:
            pass
    last = json.loads(line)
    cases = [("_id", last["_id"]), ("OwnerUserId", last.get("OwnerUserId"))]

    for field, value in cases:
        print(f"\nfind({field} = {value})")
        db.drop_index(TABLE, field)
        print("  sans index :", measure(field, value))
        start = time.perf_counter()
        db.create_index(TABLE, field)
        print(f"  (création de l'index : {(time.perf_counter() - start) * 1000:.0f} ms)")
        print("  avec index :", measure(field, value))


if __name__ == "__main__":
    main()
