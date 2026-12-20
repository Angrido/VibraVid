# 20.12.26

from VibraVid.cli.command.queue import _load_queue


def test_unreadable_queue_is_set_aside_instead_of_overwritten(tmp_path):
    queue_file = tmp_path / "queue.json"
    queue_file.write_text('{"version": 1, "items": [{"id": "a"', encoding="utf-8")

    assert _load_queue(str(queue_file)) == {"version": 1, "items": []}

    backups = list(tmp_path.glob("queue.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8").startswith('{"version": 1')
    assert not queue_file.exists()


def test_missing_queue_starts_empty_without_backup(tmp_path):
    assert _load_queue(str(tmp_path / "queue.json")) == {"version": 1, "items": []}
    assert list(tmp_path.iterdir()) == []
