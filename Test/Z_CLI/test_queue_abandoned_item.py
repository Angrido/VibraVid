# 21.12.26

import json
import os

import pytest

from VibraVid.cli.command import queue
from VibraVid.utils import config_manager


@pytest.fixture
def running_item(tmp_path, monkeypatch):
    monkeypatch.setattr(config_manager, "base_path", str(tmp_path))
    queue.enqueue_argv(["--help"], tag="t")
    item, path = queue._claim_next_any(queue._all_queue_paths(), None)
    assert item["runner_pid"] == os.getpid()
    return path


def _owned_by(path, pid):
    data = json.loads(open(path, encoding="utf-8").read())
    data["items"][0]["runner_pid"] = pid
    queue._save_queue(path, data)


def test_an_item_whose_runner_died_can_be_run_again(running_item, monkeypatch):
    monkeypatch.setattr(queue, "_pid_alive", lambda pid: False)
    _owned_by(running_item, 999999)

    item, _ = queue._claim_next_any([running_item], None)

    assert item["attempts"] == 2


def test_an_item_whose_runner_died_can_be_cleared(running_item, monkeypatch):
    monkeypatch.setattr(queue, "_pid_alive", lambda pid: False)
    _owned_by(running_item, 999999)

    queue.clear("t")

    assert not os.path.exists(running_item)


def test_an_item_whose_download_outlived_the_runner_is_not_started_twice(running_item, monkeypatch):
    queue._record_child(running_item, json.loads(open(running_item, encoding="utf-8").read())["items"][0]["id"], 777777)
    monkeypatch.setattr(queue, "_pid_alive", lambda pid: pid == 777777)
    _owned_by(running_item, 999999)

    assert queue._claim_next_any([running_item], None) == (None, None)


def test_an_item_of_a_live_runner_stays_running(running_item, monkeypatch):
    monkeypatch.setattr(queue, "_pid_alive", lambda pid: True)
    _owned_by(running_item, 999999)

    assert queue._claim_next_any([running_item], None) == (None, None)
