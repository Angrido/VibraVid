# 27.11.26

"""Audio taken from another catalog's playlist downloads with the main tracks, not in a second pass after them."""

from types import SimpleNamespace

from VibraVid.core.downloader.hls import HLS_Downloader
from VibraVid.core.manifest.stream import Stream


def _downloader(other_tracks):
    dl = HLS_Downloader.__new__(HLS_Downloader)
    dl.other_tracks = list(other_tracks)
    fake_row = Stream(type="audio", language="ja", selected=True, is_external=True)
    fake_row.id = "EXT"
    dl.media_downloader = SimpleNamespace(
        streams=[Stream(type="video", selected=True), fake_row],
        other_tracks=list(other_tracks),
        external_other_tracks=[dict(t) for t in other_tracks if t["type"].startswith("audio")],
    )
    return dl


def test_single_audio_track_becomes_a_stream_of_the_main_download():
    jpn = {"type": "audio", "language": "ja", "url": "https://vix/jpn_480p.m3u8?token=x", "headers": {}, "single_audio": True}
    dv = {"type": "video:dv", "url": "https://cdn/dv.m3u8"}
    dl = _downloader([jpn, dv])
    dl._promote_single_audio_tracks()

    audio = [s for s in dl.media_downloader.streams if s.type == "audio"]
    assert len(audio) == 1  # the table's external placeholder is replaced, not duplicated
    stream = audio[0]
    assert (stream.language, stream.selected, stream.is_external, stream.playlist_url, stream.format) == (
        "ja", True, False, "https://vix/jpn_480p.m3u8?token=x", "hls")
    # nothing left for the second pass, the other kinds of track keep using it
    assert dl.other_tracks == [dv] and dl.media_downloader.other_tracks == [dv]
    assert dl.media_downloader.external_other_tracks == []


def test_audio_tracks_without_single_audio_keep_the_second_pass():
    plain = {"type": "audio", "language": "en", "url": "https://cdn/en.m3u8"}
    dl = _downloader([plain])
    dl._promote_single_audio_tracks()
    assert dl.other_tracks == [plain]
    assert [s.type for s in dl.media_downloader.streams if not s.is_external] == ["video"]


def test_rest_of_the_start_sees_the_promoted_audio(monkeypatch):
    from VibraVid.core.downloader import hls

    jpn = {"type": "audio", "language": "ja", "url": "https://vix/jpn_480p.m3u8", "headers": {}, "single_audio": True}
    dl = _downloader([jpn])
    md = dl.media_downloader
    md.parse_stream = lambda **_: md.streams
    md.raw_m3u8 = None
    logged = []
    dl.m3u8_url, dl.m3u8_content, dl.headers, dl.has_drm, dl.ad_decision_fn = "https://vix/ita.m3u8", None, {}, False, None
    dl.custom_filters, dl.embedded_audio_language, dl.display_selected_only, dl.hls_enc_override = {}, "it", False, None
    dl.chapters, dl.key, dl.license_request_fn = [], None, None
    dl._precheck = lambda _url: None
    dl._new_media_downloader = lambda *a, **k: md
    dl._update_status = lambda _text: None
    dl._no_match_result = lambda: None
    dl._collect_embedded_cc = lambda _streams: []
    dl._collect_drm_from_streams = lambda _streams: {}
    dl._log_tracks_json = lambda streams, *_: logged.append(list(streams))
    dl._skip_download_result = lambda: "skipped"
    monkeypatch.setattr(hls.context_tracker, "skip_download", True, raising=False)

    assert dl.start() == "skipped"
    assert [(s.language, s.is_external) for s in logged[0] if s.type == "audio"] == [("ja", False)]
