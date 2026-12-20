# 20.12.26

from VibraVid.core.velora.util._hls import parse_hls_variant_playlist

_PLAYLIST = """#EXTM3U
#EXT-X-TARGETDURATION:6
#EXT-X-MEDIA-SEQUENCE:41
#EXT-X-KEY:METHOD=AES-128,URI="key.bin"
#EXTINF:6.0,
seg41.ts
#EXTINF:6.0,
seg42.ts
#EXT-X-KEY:METHOD=AES-128,URI="key.bin",IV=0x0000000000000000000000000000ABCD
#EXTINF:6.0,
seg43.ts
#EXT-X-ENDLIST
"""


def test_implicit_iv_is_the_media_sequence_number_of_each_segment():
    segments, _ = parse_hls_variant_playlist(_PLAYLIST, "https://cdn.example/")

    assert [seg["enc"]["iv"] for seg in segments] == [
        f"{41:032x}",
        f"{42:032x}",
        "0000000000000000000000000000abcd",
    ]


def test_clear_segments_get_no_iv():
    segments, _ = parse_hls_variant_playlist("#EXTM3U\n#EXTINF:6.0,\na.ts\n", "https://cdn.example/")

    assert segments[0]["enc"]["iv"] is None
