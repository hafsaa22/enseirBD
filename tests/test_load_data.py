import json

from minidb import storage
from scripts import import_posts
from minidb import metrics


def test_import_xml_and_measure_read(tmp_path, monkeypatch):
    source = tmp_path / "Posts.xml"
    source.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<posts><row Id="1" Score="29" Title="Un &amp; deux" />'
        '<row Id="2" Score="-3" Title="Autre" /></posts>',
        encoding="utf-8",
    )
    table = tmp_path / "posts.jsonl"
    monkeypatch.setattr(import_posts, "TABLE", str(table))

    import_posts.main(str(source))

    lines = table.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["Title"] == "Un & deux"
    assert storage.read(str(table), 2)["Score"] == -3
    assert metrics.report()["lines_read"] == 2
