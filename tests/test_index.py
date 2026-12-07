import pytest

from minidb import storage
from minidb import metrics
from minidb.service import DatabaseService


@pytest.fixture
def table(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(100):
        storage.create(table, {"_id": i, "OwnerUserId": i % 10})
    return table


def test_read_uses_index(table):
    storage.read(table, 99)
    assert metrics.report()["lines_read"] == 100  # sans index : tout le fichier

    storage.create_index(table, "_id")
    assert storage.read(table, 99) == {"_id": 99, "OwnerUserId": 9}
    assert metrics.report()["lines_read"] == 1  # avec index : une seule ligne
    assert storage.read(table, 1000) is None


def test_find_same_result_with_and_without_index(table):
    without = storage.find(table, "OwnerUserId", 3)
    assert metrics.report()["lines_read"] == 100

    storage.create_index(table, "OwnerUserId")
    with_index = storage.find(table, "OwnerUserId", 3)
    assert metrics.report()["lines_read"] == 10
    assert with_index == without
    assert len(with_index) == 10


def test_index_file_on_disk(table, tmp_path):
    storage.create_index(table, "OwnerUserId")
    assert (tmp_path / "posts.jsonl.OwnerUserId.idx").exists()
    assert storage.index_fields(table) == ["OwnerUserId"]
    storage.drop_index(table, "OwnerUserId")
    assert storage.index_fields(table) == []


def test_create_updates_index(table):
    storage.create_index(table, "OwnerUserId")
    storage.create(table, {"_id": "new", "OwnerUserId": 3})
    assert {d["_id"] for d in storage.find(table, "OwnerUserId", 3)} >= {"new", 3}


def test_update_updates_index(table):
    storage.create_index(table, "OwnerUserId")
    storage.update(table, 3, {"OwnerUserId": 42})
    assert storage.find(table, "OwnerUserId", 42) == [{"_id": 3, "OwnerUserId": 42}]
    assert 3 not in {d["_id"] for d in storage.find(table, "OwnerUserId", 3)}


def test_delete_updates_index(table):
    storage.create_index(table, "_id")
    storage.delete(table, 50)
    assert storage.read(table, 50) is None
    assert storage.read(table, 99) == {"_id": 99, "OwnerUserId": 9}


def test_duplicate_check_with_index(table):
    storage.create_index(table, "_id")
    with pytest.raises(ValueError, match="_id déjà présent"):
        storage.create(table, {"_id": 5})


def test_index_and_scan_agree_on_json_types_and_object_order(tmp_path):
    table = str(tmp_path / "values.jsonl")
    storage.create(table, {"_id": 1, "value": {"a": 1, "b": 2}})
    storage.create(table, {"_id": 2, "value": 1})
    storage.create(table, {"_id": 3, "value": 1.0})
    storage.create(table, {"_id": 4, "value": True})
    storage.create_index(table, "value")

    for value, expected in [({"b": 2, "a": 1}, [1]), (1, [2]),
                            (1.0, [3]), (True, [4])]:
        scanned = storage.find(table, "value", value, use_index=False)
        indexed = storage.find(table, "value", value)
        assert [doc["_id"] for doc in scanned] == expected
        assert indexed == scanned


def test_old_index_is_rebuilt_without_modifying_documents(tmp_path):
    table = str(tmp_path / "values.jsonl")
    storage.create(table, {"_id": 1, "value": {"b": 2, "a": 1}})
    storage.create_index(table, "value")
    index_path = tmp_path / "values.jsonl.value.idx"
    index_path.write_text('{"{\\"b\\": 2, \\"a\\": 1}": [0]}')
    original = (tmp_path / "values.jsonl").read_bytes()

    DatabaseService(str(tmp_path)).start()

    assert (tmp_path / "values.jsonl").read_bytes() == original
    assert storage.find(table, "value", {"a": 1, "b": 2})[0]["_id"] == 1
