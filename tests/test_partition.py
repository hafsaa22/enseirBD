import os

import pytest

import db
import load_data
import stats


def test_partition_routes_key_and_scans_other_fields(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(80):
        db.create(table, {"_id": i, "PostTypeId": i % 2})

    db.partition_table(table, count=8)
    assert db.partition_info(table) == {"key": "_id", "count": 8}
    assert sum(os.path.getsize(db._partition_file(table, i)) for i in range(8)) == os.path.getsize(table)

    assert db.find(table, "_id", 79) == [{"_id": 79, "PostTypeId": 1}]
    key_lines = stats.report()["lines_read"]
    assert 0 < key_lines < 80

    assert len(db.find(table, "PostTypeId", 1)) == 40
    assert stats.report()["lines_read"] == 80


def test_partition_crud_and_indexes(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(20):
        db.create(table, {"_id": i, "PostTypeId": i % 2})
    db.create_index(table, "PostTypeId")
    db.partition_table(table, count=4)

    assert db.index_fields(table) == ["PostTypeId"]
    assert len(db.find(table, "PostTypeId", 1)) == 10
    db.create(table, {"_id": 100, "PostTypeId": 1})
    assert db.read(table, 100)["PostTypeId"] == 1
    with pytest.raises(ValueError, match="_id déjà présent"):
        db.create(table, {"_id": 100})
    assert db.update(table, 100, {"PostTypeId": 0})
    assert 100 not in {doc["_id"] for doc in db.find(table, "PostTypeId", 1)}
    assert 100 in {doc["_id"] for doc in db.find(table, "PostTypeId", 0)}
    assert db.delete(table, 100)
    assert db.read(table, 100) is None
    db.drop_index(table, "PostTypeId")
    assert db.index_fields(table) == []


def test_partition_cannot_overwrite_new_writes(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    db.create(table, {"_id": 1})
    db.partition_table(table, count=2)
    db.create(table, {"_id": 2})
    with pytest.raises(ValueError, match="déjà partitionnée"):
        db.partition_table(table, count=2)
    assert db.read(table, 2) == {"_id": 2}


def test_xml_reimport_refreshes_partitions_and_indexes(tmp_path, monkeypatch):
    table = str(tmp_path / "posts.jsonl")
    source = tmp_path / "Posts.xml"
    monkeypatch.setattr(load_data, "TABLE", table)
    source.write_text('<posts><row Id="1" PostTypeId="1" /></posts>')
    load_data.main(str(source))
    db.create_index(table, "PostTypeId")
    db.partition_table(table, count=2)

    source.write_text('<posts><row Id="2" PostTypeId="2" /></posts>')
    load_data.main(str(source))

    assert db.read(table, 1) is None
    assert db.find(table, "PostTypeId", 2) == [
        {"Id": 2, "PostTypeId": 2, "_id": 2}
    ]
