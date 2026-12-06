"""Mesure les lectures sur une copie de la table Stack Exchange."""

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from time import perf_counter

from minidb import metrics, partitions, storage


def measure(table: str, field: str, value, *, use_index: bool = True) -> dict:
    start = perf_counter()
    docs = storage.find(table, field, value, use_index=use_index)
    elapsed_ms = round((perf_counter() - start) * 1000, 1)
    return {"documents": len(docs), **metrics.report(), "elapsed_ms": elapsed_ms}


def compare(source: Path, partition_count: int = 8) -> dict:
    if partition_count < 2:
        raise ValueError("Il faut au moins deux partitions")
    with tempfile.TemporaryDirectory(prefix="minidb-benchmark-") as temporary:
        table = str(Path(temporary) / "posts.jsonl")
        shutil.copyfile(source, table)
        line = b""
        with open(table, "rb") as input_file:
            for line in input_file:
                pass
        if not line:
            raise ValueError("Table vide")
        last = json.loads(line)
        document_id = last["_id"]
        post_type = last["PostTypeId"]

        results = {"source": str(source), "document_id": document_id,
                   "partition_count": partition_count}
        results["id_scan"] = measure(table, "_id", document_id, use_index=False)
        storage.create_index(table, "_id")
        results["id_index"] = measure(table, "_id", document_id)
        storage.drop_index(table, "_id")
        results["type_scan"] = measure(table, "PostTypeId", post_type,
                                       use_index=False)
        partitions.partition_table(table, count=partition_count)
        results["id_partition"] = measure(table, "_id", document_id,
                                          use_index=False)
        results["type_partition"] = measure(table, "PostTypeId", post_type,
                                            use_index=False)
        if (results["id_scan"]["documents"] != results["id_index"]["documents"]
                or results["id_scan"]["documents"] != results["id_partition"]["documents"]
                or results["type_scan"]["documents"] != results["type_partition"]["documents"]):
            raise AssertionError("Les variantes de lecture ne renvoient pas le même nombre de documents")
        return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", type=Path, default=Path("data/posts.jsonl"))
    parser.add_argument("--partitions", type=int, default=8)
    arguments = parser.parse_args()
    print(json.dumps(compare(arguments.table, arguments.partitions), indent=2))


if __name__ == "__main__":
    main()
