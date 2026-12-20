# 20.12.26

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "GUI"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

from searchapp.views._shared import _expand_episode_selection


def test_ranges_wildcards_and_single_numbers_keep_only_available_episodes():
    assert _expand_episode_selection("1-3,7,*", {1, 2, 3, 4}) == [1, 2, 3, 4]
    assert _expand_episode_selection("2-", {1, 2, 3}) == [2, 3]
    assert _expand_episode_selection("9", {1, 2}) == []


def test_a_huge_typed_range_does_not_build_a_huge_set():
    started = time.monotonic()

    assert _expand_episode_selection("1-999999999999", {1, 2, 3}) == [1, 2, 3]
    assert time.monotonic() - started < 1
