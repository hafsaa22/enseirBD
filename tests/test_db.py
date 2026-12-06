import pytest

from minidb import storage
from minidb import metrics


def test_create_and_read(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1, "Title": "hello"})
    assert storage.read(table, 1) == {"_id": 1, "Title": "hello"}


def test_create_generates_id(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    _id = storage.create(table, {"Title": "sans id"})
    assert storage.read(table, _id)["Title"] == "sans id"


def test_create_rejects_duplicate_id(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1, "Title": "premier"})
    with pytest.raises(ValueError, match="_id déjà présent"):
        storage.create(table, {"_id": 1, "Title": "doublon"})
    assert storage.read(table, 1)["Title"] == "premier"


def test_read_missing(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    assert storage.read(table, 1) is None
    storage.create(table, {"_id": 1})
    assert storage.read(table, 2) is None


def test_update(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1, "Title": "hello", "Score": 3})
    assert storage.update(table, 1, {"Score": 10})
    assert storage.read(table, 1) == {"_id": 1, "Title": "hello", "Score": 10}
    assert not storage.update(table, 2, {"Score": 1})


def test_delete(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 1})
    storage.create(table, {"_id": 2})
    assert storage.delete(table, 1)
    assert storage.read(table, 1) is None
    assert storage.read(table, 2) == {"_id": 2}
    assert not storage.delete(table, 1)


def test_stats_count_lines_read(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(100):
        storage.create(table, {"_id": i})
    storage.read(table, 99)
    assert metrics.report()["lines_read"] == 100
    assert metrics.report()["bytes_read"] > 0

    storage.read(table, 0)
    assert metrics.report()["lines_read"] == 1


def test_id_types_are_distinct_and_invalid_ids_rejected(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    storage.create(table, {"_id": 42, "Title": "integer"})
    storage.create(table, {"_id": "42", "Title": "string"})
    storage.create_index(table, "_id")
    assert storage.read(table, 42)["Title"] == "integer"
    assert storage.read(table, "42")["Title"] == "string"
    assert storage.update(table, "42", {"Title": "updated"})
    assert storage.read(table, 42)["Title"] == "integer"
    assert storage.delete(table, "42")
    assert storage.read(table, "42") is None
    for invalid in (None, True, 42.0, [42], {"id": 42}):
        with pytest.raises(ValueError, match="_id doit être"):
            storage.create(table, {"_id": invalid})
