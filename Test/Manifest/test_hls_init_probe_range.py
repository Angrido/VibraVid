# 27.12.26

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from VibraVid.core.decryptor import _models
from VibraVid.core.manifest import m3u8


@pytest.mark.parametrize(
    ("map_attributes", "expected_range"),
    [
        ('URI="video.mp4",BYTERANGE="720@100"', "bytes=100-819"),
        ('BYTERANGE="720",URI="video.mp4"', "bytes=0-719"),
        ('URI="video.mp4"', None),
    ],
)
def test_init_probe_downloads_only_the_declared_slice(monkeypatch, map_attributes, expected_range):
    requests = []

    def fake_client(headers, **_):
        requests.append(headers)
        return nullcontext()

    monkeypatch.setattr(m3u8, "create_client", fake_client)
    monkeypatch.setattr(m3u8, "get_with_retry", lambda _client, url: SimpleNamespace(content=b"init", url=url))
    monkeypatch.setattr(_models, "_run_flux_dump", lambda _path: None)
    parser = m3u8.HLSParser.__new__(m3u8.HLSParser)
    parser.headers = {"Referer": "https://site.example/"}

    parser._probe_init_segment(f"#EXTM3U\n#EXT-X-MAP:{map_attributes}\n#EXTINF:6.0,\nvideo.mp4\n", "https://cdn.example/a/index.m3u8")

    assert len(requests) == 1
    assert requests[0].get("Range") == expected_range
    assert requests[0]["Referer"] == "https://site.example/"
    assert "Range" not in parser.headers
