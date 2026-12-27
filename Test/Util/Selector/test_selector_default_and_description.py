# 27.12.26

from types import SimpleNamespace

import pytest

from VibraVid.core.downloader._generic import Generic_Downloader
from VibraVid.core.utils.selector import StreamSelector


def _audio(language, default=False, is_ad=False, bitrate=128000, codecs="mp4a.40.2"):
    return SimpleNamespace(
        type="audio", id=f"{language}-{is_ad}", language=language, resolved_language=language, codecs=codecs,
        bitrate=bitrate, channels="2", default=default, is_ad=is_ad, selected=False,
    )


def _subtitle(language, default=False, forced=False):
    return SimpleNamespace(
        type="subtitle", id=f"{language}-{forced}", language=language, resolved_language=language, codecs="wvtt", format="vtt",
        default=default, forced=forced, is_cc=False, is_sdh=False, is_hi=False, segments=[{"url": "u"}], playlist_url=None, selected=False,
    )


def _pick_audio(select_audio, tracks=None):
    tracks = tracks or [
        _audio("ja", default=True),
        _audio("ja", default=True, is_ad=True, bitrate=256000),
        _audio("it"),
        _audio("it", is_ad=True, bitrate=256000),
        _audio("en"),
        _audio("en", is_ad=True),
    ]
    StreamSelector("false", select_audio, "false").apply(tracks)
    return {(track.language, track.is_ad) for track in tracks if track.selected}


@pytest.mark.parametrize(
    ("select_audio", "expected"),
    [
        ("ita|eng", {("it", False), ("en", False)}),
        ("default|ita", {("ja", False), ("it", False)}),
        ("1default|2ita", {("ja", False)}),
        ("default,MP4A", {("ja", False)}),
        ("default_ad", {("ja", True)}),
        ("default|default_ad", {("ja", False), ("ja", True)}),
        ("ita|ita_ad", {("it", False), ("it", True)}),
        ("ita|eng_ad", {("it", False), ("en", True)}),
        ("1ita|1ita_ad|2eng", {("it", False), ("it", True)}),
        ("ita|ita_ad;eng", {("it", False), ("it", True), ("en", False)}),
    ],
)
def test_audio_filter_combines_default_and_description(select_audio, expected):
    assert _pick_audio(select_audio) == expected


def test_default_slot_falls_through_when_no_track_is_marked_default():
    assert _pick_audio("1default|2ita", [_audio("ja"), _audio("it")]) == {("it", False)}


@pytest.mark.parametrize(
    ("select_subtitle", "expected"),
    [
        ("default|eng", {("ja", False), ("en", False)}),
        ("default|ita_forced", {("ja", False)}),
    ],
)
def test_subtitle_filter_combines_default_with_a_language(select_subtitle, expected):
    tracks = [_subtitle("ja", default=True), _subtitle("en"), _subtitle("it")]
    StreamSelector("false", "false", select_subtitle).apply(tracks)
    assert {(track.language, track.forced) for track in tracks if track.selected} == expected


@pytest.mark.parametrize(("select_audio", "expected"), [("ita|ita_ad", {("it", False), ("it", True)}), ("ita", {("it", False)})])
def test_explicit_sources_keep_the_description_only_when_it_is_named(select_audio, expected):
    tracks = [_audio("it", bitrate=256000), _audio("it", is_ad=True)]
    picks = Generic_Downloader._best_per_lang_explicit(tracks, select_audio)
    assert {(track.language, track.is_ad) for track in picks} == expected
