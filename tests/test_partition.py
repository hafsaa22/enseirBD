import os

import pytest

from minidb import storage
from minidb import partitions
from minidb import indexes
from scripts import import_posts
from minidb import metrics


def test_partition_routes_key_and_scans_other_fields(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(80):
        storage.create(table, {"_id": i, "PostTypeId": i % 2})

    partitions.partition_table(table, count=8)
    assert partitions.partition_info(table) == {"key": "_id", "count": 8}
    assert sum(os.path.getsize(partitions.partition_file(table, i)) for i in range(8)) == os.path.getsize(table)

    assert storage.find(table, "_id", 79) == [{"_id": 79, "PostTypeId": 1}]
    key_lines = metrics.report()["lines_read"]
    assert 0 < key_lines < 80

    assert len(storage.find(table, "PostTypeId", 1)) == 40
    assert metrics.report()["lines_read"] == 80


def test_partition_crud_and_indexes(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(20):
        storage.create(table, {"_id": i, "PostTypeId": i % 2})
    storage.create_index(table, "PostTypeId")
    partitions.partition_table(table, count=4)

    assert storage.index_fields(table) == ["PostTypeId"]
    assert len(storage.find(table, "PostTypeId", 1)) == 10
    storage.create(table, {"_id": 100, "PostTypeId": 1})
    assert storage.read(table, 100)["PostTypeId"] == 1
    with pytest.raises(ValueError, match="_id déjà présent"):
        storage.create(table, {"_id": 100})
    assert storage.update(table, 100, {"PostTypeId": 0})
    assert 100 not in {doc["_id"] for doc in storage.find(table, "PostTypeId", 1)}
    assert 100 in {doc["_id"] for doc in storage.find(table, "PostTypeId", 0)}
    assert storage.delete(table, 100)
    assert storage.read(table, 100) is None
    storage.drop_index(table, "PostTypeId")
    assert storage.index_fields(table) == []


def test_partition_cannot_overwrite_new_writes(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1})
    partitions.partition_table(table, count=2)
    storage.create(table, {"_id": 2})
    with pytest.raises(ValueError, match="déjà partitionnée"):
        partitions.partition_table(table, count=2)
    assert storage.read(table, 2) == {"_id": 2}


def test_xml_reimport_refreshes_partitions_and_indexes(tmp_path, monkeypatch):
    table = str(tmp_path / "posts.jsonl")
    source = tmp_path / "Posts.xml"
    monkeypatch.setattr(import_posts, "TABLE", table)
    source.write_text('<posts><row Id="1" PostTypeId="1" /></posts>')
    import_posts.main(str(source))
    storage.create_index(table, "PostTypeId")
    partitions.partition_table(table, count=2)

    source.write_text('<posts><row Id="2" PostTypeId="2" /></posts>')
    import_posts.main(str(source))

    assert storage.read(table, 1) is None
    assert storage.find(table, "PostTypeId", 2) == [
        {"Id": 2, "PostTypeId": 2, "_id": 2}
    ]


def test_repartition_uses_live_data_and_keeps_indexes(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1, "kind": "old"})
    storage.create_index(table, "kind")
    partitions.partition_table(table, count=2)
    storage.create(table, {"_id": 2, "kind": "new"})
    storage.update(table, 1, {"kind": "changed"})

    partitions.partition_table(table, count=3, replace=True)

    assert partitions.partition_info(table)["count"] == 3
    assert storage.read(table, 2)["kind"] == "new"
    assert storage.find(table, "kind", "changed") == [{"_id": 1, "kind": "changed"}]
    assert storage.find(table, "kind", "old") == []


def test_failed_repartition_leaves_old_generation_active(tmp_path, monkeypatch):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1})
    partitions.partition_table(table, count=2)
    storage.create(table, {"_id": 2})
    before = partitions.partition_info(table)

    def interrupt(_path):
        raise OSError("interruption simulée avant la publication")

    monkeypatch.setattr(indexes, "sync_directory", interrupt)
    with pytest.raises(OSError, match="interruption simulée"):
        partitions.partition_table(table, count=3, replace=True)
    assert partitions.partition_info(table) == before
    assert storage.read(table, 2) == {"_id": 2}


def test_partition_preserves_integer_and_numeric_string_ids(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 42, "kind": "integer"})
    storage.create(table, {"_id": "42", "kind": "string"})
    partitions.partition_table(table, count=4)
    storage.create_index(table, "_id")

    assert storage.read(table, 42)["kind"] == "integer"
    assert storage.read(table, "42")["kind"] == "string"
    assert storage.find(table, "_id", 42, use_index=False) == storage.find(table, "_id", 42)
    assert storage.find(table, "_id", "42", use_index=False) == storage.find(table, "_id", "42")
