from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from minidb import metrics, storage
from minidb.service import DatabaseService


def test_update_and_delete_replay_are_idempotent(tmp_path):
    data_dir = str(tmp_path)
    database = DatabaseService(data_dir)
    database.create_document("posts", {"_id": 1, "value": "before"})
    database.update_document("posts", 1, {"value": "after"})
    events = database.replica.events()
    applied = tmp_path / "replication.applied"

    # La modification est durable, mais son marqueur a été perdu.
    applied.write_text(events[0]["event_id"] + "\n")
    restarted = DatabaseService(data_dir)
    restarted.start()
    assert storage.read(str(tmp_path / "posts.jsonl"), 1)["value"] == "after"
    assert events[1]["event_id"] in restarted.replica.applied

    restarted.delete_document("posts", 1)
    delete_event = restarted.replica.events()[-1]
    applied.write_text("".join(event["event_id"] + "\n" for event in events))
    restarted_again = DatabaseService(data_dir)
    restarted_again.start()
    assert storage.read(str(tmp_path / "posts.jsonl"), 1) is None
    assert delete_event["event_id"] in restarted_again.replica.applied


def test_measurements_are_separate_for_concurrent_requests():
    barrier = Barrier(2)

    def measure(lines):
        metrics.reset()
        for _ in range(lines):
            metrics.count(b"abc")
        barrier.wait()
        return metrics.report()

    with ThreadPoolExecutor(max_workers=2) as pool:
        small = pool.submit(measure, 2)
        large = pool.submit(measure, 5)
        assert small.result() == {"lines_read": 2, "bytes_read": 6,
                                  "index_bytes_read": 0}
        assert large.result() == {"lines_read": 5, "bytes_read": 15,
                                  "index_bytes_read": 0}


def test_cluster_requires_single_writer_configuration(tmp_path):
    with pytest.raises(ValueError, match="NODE_NAME et WRITE_NODE"):
        DatabaseService(str(tmp_path), peers=("http://peer",))
    standalone = DatabaseService(str(tmp_path), node_name="node2", writer="node1")
    assert standalone.create_document("posts", {"_id": 1}) == 1
