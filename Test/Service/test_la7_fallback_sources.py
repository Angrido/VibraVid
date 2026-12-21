# 21.12.26

from VibraVid.services.la7 import client


def test_the_longest_mp4_address_is_picked():
    sources = [{"url": "https://a.example/x.mp4", "path": "/x.mp4"}, {"url": "https://a.example/long/quality_1080.mp4", "path": "/long/quality_1080.mp4"}]

    assert client._pick_fallback_sources(sources, "")["mp4"] == "https://a.example/long/quality_1080.mp4"
    assert client._pick_fallback_sources([], "")["mp4"] is None
