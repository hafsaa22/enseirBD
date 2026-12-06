"""Importe Posts.xml dans DATA_DIR/posts.jsonl."""

import json
import os
import sys
import time
import xml.etree.ElementTree as ET

from minidb import indexes, metrics, partitions, storage

TABLE = os.path.join(os.environ.get("DATA_DIR", "data"), "posts.jsonl")


def clean(attributes):
    """Convertit les attributs d'une ligne XML en document JSON."""
    doc = {}
    for key, value in attributes.items():
        if value.lstrip("-").isdigit():
            value = int(value)
        doc[key] = value
    doc["_id"] = doc["Id"]
    return doc


def main(source):
    os.makedirs(os.path.dirname(TABLE), exist_ok=True)
    temporary_table = TABLE + ".tmp"
    count = 0
    last_id = None
    seen_ids = set()

    try:
        context = ET.iterparse(source, events=("start", "end"))
        _, root = next(context)
        with open(temporary_table, "w", encoding="utf-8") as output:
            for event, element in context:
                if event != "end" or element.tag != "row":
                    continue
                doc = clean(element.attrib)
                if doc["_id"] in seen_ids:
                    raise ValueError(f"_id déjà présent : {doc['_id']}")
                seen_ids.add(doc["_id"])
                output.write(json.dumps(doc, ensure_ascii=False) + "\n")
                count += 1
                last_id = doc["_id"]
                root.clear()
            output.flush()
            os.fsync(output.fileno())

        os.replace(temporary_table, TABLE)
        indexes.sync_directory(TABLE)
        # La table a été réécrite sans passer par db.create : on remet à jour
        # les partitions éventuelles et les index associés.
        info = partitions.partition_info(TABLE)
        if info:
            partitions.partition_table(TABLE, info["count"], replace=True, source=TABLE)
        else:
            storage.rebuild_indexes(TABLE)
    except Exception:
        if os.path.exists(temporary_table):
            os.remove(temporary_table)
        raise

    print(f"{count} documents écrits dans {TABLE} ({os.path.getsize(TABLE)} octets)")
    if last_id is not None:
        start = time.perf_counter()
        storage.read(TABLE, last_id)
        elapsed = time.perf_counter() - start
        print(f"read({last_id}) : {metrics.report()} en {elapsed * 1000:.1f} ms")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage : python -m scripts.import_posts <chemin/vers/Posts.xml>")
    main(sys.argv[1])
