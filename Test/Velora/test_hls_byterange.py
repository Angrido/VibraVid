# 13.12.26

from VibraVid.core.velora.util._hls import parse_hls_variant_playlist

BASE = "https://cdn.example/path/"


def test_init_slice_of_a_single_file_gets_its_own_range():
    playlist = "\n".join([
        "#EXTM3U",
        '#EXT-X-MAP:URI="video.mp4",BYTERANGE="720@0"',
        "#EXTINF:6.0,",
        "#EXT-X-BYTERANGE:1000@720",
        "video.mp4",
        "#EXTINF:6.0,",
        "#EXT-X-BYTERANGE:1500",
        "video.mp4",
        "#EXT-X-ENDLIST",
    ])
    segments, init_url = parse_hls_variant_playlist(playlist, BASE)

    assert init_url == BASE + "video.mp4"
    assert segments[0]["init_headers"] == {"Range": "bytes=0-719"}
    assert [s["headers"]["Range"] for s in segments] == ["bytes=720-1719", "bytes=1720-3219"]


def test_implicit_offset_restarts_when_the_file_changes():
    playlist = "\n".join([
        "#EXTM3U",
        "#EXTINF:6.0,",
        "#EXT-X-BYTERANGE:500@100",
        "a.ts",
        "#EXTINF:6.0,",
        "#EXT-X-BYTERANGE:300",
        "b.ts",
        "#EXTINF:6.0,",
        "#EXT-X-BYTERANGE:200",
        "b.ts",
        "#EXT-X-ENDLIST",
    ])
    segments, _ = parse_hls_variant_playlist(playlist, BASE)

    assert [s["headers"]["Range"] for s in segments] == ["bytes=100-599", "bytes=0-299", "bytes=300-499"]


def test_playlist_without_ranges_has_no_range_headers():
    playlist = "#EXTM3U\n#EXT-X-MAP:URI=\"init.mp4\"\n#EXTINF:6.0,\nseg1.m4s\n#EXT-X-ENDLIST"
    segments, init_url = parse_hls_variant_playlist(playlist, BASE)

    assert init_url == BASE + "init.mp4"
    assert "headers" not in segments[0]
    assert "init_headers" not in segments[0]
