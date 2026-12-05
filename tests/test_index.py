import pytest

import db
import stats


@pytest.fixture
def table(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(100):
        db.create(table, {"_id": i, "OwnerUserId": i % 10})
    return table


def test_read_uses_index(table):
    db.read(table, 99)
    assert stats.report()["lines_read"] == 100  # sans index : tout le fichier

    db.create_index(table, "_id")
    assert db.read(table, 99) == {"_id": 99, "OwnerUserId": 9}
    assert stats.report()["lines_read"] == 1  # avec index : une seule ligne
    assert db.read(table, 1000) is None


def test_find_same_result_with_and_without_index(table):
    without = db.find(table, "OwnerUserId", 3)
    assert stats.report()["lines_read"] == 100

    db.create_index(table, "OwnerUserId")
    with_index = db.find(table, "OwnerUserId", 3)
    assert stats.report()["lines_read"] == 10
    assert with_index == without
    assert len(with_index) == 10


def test_index_file_on_disk(table, tmp_path):
    db.create_index(table, "OwnerUserId")
    assert (tmp_path / "posts.jsonl.OwnerUserId.idx").exists()
    assert db.index_fields(table) == ["OwnerUserId"]
    db.drop_index(table, "OwnerUserId")
    assert db.index_fields(table) == []


def test_create_updates_index(table):
    db.create_index(table, "OwnerUserId")
    db.create(table, {"_id": "new", "OwnerUserId": 3})
    assert {d["_id"] for d in db.find(table, "OwnerUserId", 3)} >= {"new", 3}


def test_update_updates_index(table):
    db.create_index(table, "OwnerUserId")
    db.update(table, 3, {"OwnerUserId": 42})
    assert db.find(table, "OwnerUserId", 42) == [{"_id": 3, "OwnerUserId": 42}]
    assert 3 not in {d["_id"] for d in db.find(table, "OwnerUserId", 3)}


def test_delete_updates_index(table):
    db.create_index(table, "_id")
    db.delete(table, 50)
    assert db.read(table, 50) is None
    assert db.read(table, 99) == {"_id": 99, "OwnerUserId": 9}


def test_duplicate_check_with_index(table):
    db.create_index(table, "_id")
    with pytest.raises(ValueError, match="_id déjà présent"):
        db.create(table, {"_id": 5})
