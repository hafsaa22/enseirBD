"""Charge les posts Stack Exchange (posts.json) dans la table data/posts.jsonl.

Usage : python load_data.py <chemin/vers/posts.json>
"""

import json
import os
import sys
import time

import db
import stats

TABLE = "data/posts.jsonl"


def clean(post):
    """{"@Id": "3", "@Score": "29", ...} -> {"_id": 3, "Id": 3, "Score": 29, ...}"""
    doc = {}
    for key, value in post.items():
        key = key.lstrip("@")
        if isinstance(value, str) and value.lstrip("-").isdigit():
            value = int(value)
        doc[key] = value
    doc["_id"] = doc["Id"]
    return doc


def main(source):
    with open(source, encoding="utf-8") as f:
        posts = json.load(f)

    os.makedirs("data", exist_ok=True)
    if os.path.exists(TABLE):
        os.remove(TABLE)

    for post in posts:
        db.create(TABLE, clean(post))
    print(f"{len(posts)} documents écrits dans {TABLE} ({os.path.getsize(TABLE)} octets)")

    # Mesure de référence : retrouver le dernier document (pire cas).
    last_id = clean(posts[-1])["_id"]
    start = time.perf_counter()
    db.read(TABLE, last_id)
    elapsed = time.perf_counter() - start
    print(f"read({last_id}) : {stats.report()} en {elapsed * 1000:.1f} ms")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage : python load_data.py <chemin/vers/posts.json>")
    main(sys.argv[1])
