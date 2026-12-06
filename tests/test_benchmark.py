import json

from benchmarks.compare import compare


def test_benchmark_uses_copy_of_source(tmp_path):
    source = tmp_path / "posts.jsonl"
    lines = [{"_id": index, "PostTypeId": index % 2} for index in range(12)]
    source.write_text("".join(json.dumps(doc) + "\n" for doc in lines))
    before = source.read_bytes()

    result = compare(source, partition_count=3)

    assert source.read_bytes() == before
    assert result["id_scan"]["lines_read"] == 12
    assert 0 < result["id_partition"]["lines_read"] < 12
    assert result["id_index"]["lines_read"] == 1
    assert result["type_scan"]["documents"] == result["type_partition"]["documents"]
