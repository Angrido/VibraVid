# 20.12.26

from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

from VibraVid.core.manifest.mpd import DashParser


def _parser_started(seconds_ago: float, buffer_depth: str = "PT30S") -> DashParser:
    parser = DashParser.__new__(DashParser)
    ast = (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()
    parser._root = ElementTree.fromstring(f'<MPD availabilityStartTime="{ast}" timeShiftBufferDepth="{buffer_depth}"/>')
    return parser


def test_window_ends_at_the_newest_available_number_with_start_number_one():
    first, last = _parser_started(60.5)._estimate_live_number_window(6, 1, 1)

    assert last == 10
    assert first == 6


def test_window_follows_a_large_start_number():
    first, last = _parser_started(60.5)._estimate_live_number_window(6, 1, 100000)

    assert last == 100009
    assert first == 100005
