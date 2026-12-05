import pytest

import db
import stats


def test_create_and_read(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    db.create(table, {"_id": 1, "Title": "hello"})
    assert db.read(table, 1) == {"_id": 1, "Title": "hello"}


def test_create_generates_id(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    _id = db.create(table, {"Title": "sans id"})
    assert db.read(table, _id)["Title"] == "sans id"


def test_create_rejects_duplicate_id(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    db.create(table, {"_id": 1, "Title": "premier"})
    with pytest.raises(ValueError, match="_id déjà présent"):
        db.create(table, {"_id": 1, "Title": "doublon"})
    assert db.read(table, 1)["Title"] == "premier"


def test_read_missing(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    assert db.read(table, 1) is None
    db.create(table, {"_id": 1})
    assert db.read(table, 2) is None


def test_update(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    db.create(table, {"_id": 1, "Title": "hello", "Score": 3})
    assert db.update(table, 1, {"Score": 10})
    assert db.read(table, 1) == {"_id": 1, "Title": "hello", "Score": 10}
    assert not db.update(table, 2, {"Score": 1})


def test_delete(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    db.create(table, {"_id": 1})
    db.create(table, {"_id": 2})
    assert db.delete(table, 1)
    assert db.read(table, 1) is None
    assert db.read(table, 2) == {"_id": 2}
    assert not db.delete(table, 1)


def test_stats_count_lines_read(tmp_path):
    table = str(tmp_path / "posts.jsonl")
    for i in range(100):
        db.create(table, {"_id": i})
    db.read(table, 99)
    assert stats.report()["lines_read"] == 100
    assert stats.report()["bytes_read"] > 0

    db.read(table, 0)
    assert stats.report()["lines_read"] == 1
