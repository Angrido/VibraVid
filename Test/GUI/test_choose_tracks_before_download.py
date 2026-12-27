# 27.12.26

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "GUI"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

from django.test import RequestFactory

from searchapp.api.base import Entries
from searchapp.api.streamingcommunity import StreamingCommunityAPI
from searchapp.views import _shared
from searchapp.views import download as download_module
from VibraVid.core.manifest.stream import Stream
from VibraVid.core.ui.manual_tracks import (
    ManualTrackBroker,
    TrackSelectionError,
    describe_track,
    parse_chosen_tracks,
)
from VibraVid.core.ui.tracker import context_tracker


def _video(height, **extra):
    return Stream(type="video", height=height, width=height * 16 // 9, codecs="avc1", bitrate=height * 4000, **extra)


def _audio(language, **extra):
    return Stream(type="audio", language=language, resolved_language=language, codecs="mp4a.40.2", **extra)


def _subtitle(language, **extra):
    return Stream(type="subtitle", language=language, resolved_language=language, playlist_url=f"https://x.test/{language}.m3u8", **extra)


def _descriptors(streams):
    return [describe_track(stream, index) for index, stream in enumerate(streams)]


def _choose(chosen, offered):
    broker = ManualTrackBroker()
    broker.preselect("job", _descriptors(chosen))
    return broker.choose("job", offered, timeout=0.01)


def test_tracks_chosen_before_the_download_are_applied_without_asking():
    offered = [_video(1080), _video(720), _audio("it"), _audio("en"), _subtitle("it", forced=True), _subtitle("it")]
    assert _choose([offered[1], offered[3], offered[4]], offered) == {1, 3, 4}
    assert [stream.selected for stream in offered] == [False, True, False, True, True, False]


def test_choice_follows_an_episode_with_other_order_bitrate_and_codec():
    chosen = [_video(1080), _audio("it"), _subtitle("en")]
    episode = [_subtitle("it"), _subtitle("en"), _audio("en"), _audio("it", bitrate=640000), _video(720), _video(1080)]
    assert _choose(chosen, episode) == {1, 3, 5}


def test_two_audio_codecs_of_one_language_stay_distinct():
    offered = [_video(1080), _audio("it", channels="2"), _audio("it", channels="6")]
    assert _choose([offered[0], offered[2]], offered) == {0, 2}


def test_identical_tracks_keep_the_ticked_one():
    offered = [_video(1080), _audio("it"), _audio("it")]
    broker = ManualTrackBroker()
    broker.preselect("job", [describe_track(offered[0], 0), describe_track(offered[2], 2)])
    assert broker.choose("job", offered, timeout=0.01) == {0, 2}
    assert _choose(offered, offered) == {0, 1, 2}


def test_track_name_tells_a_commentary_apart():
    main, commentary = _audio("it", name="Italiano"), _audio("it", name="Commento")
    assert _choose([_video(1080), commentary], [commentary, main, _video(1080)]) == {0, 2}


def test_missing_subtitle_is_left_out():
    assert _choose([_video(1080), _audio("it"), _subtitle("it")], [_video(1080), _audio("it")]) == {0, 1}


@pytest.mark.parametrize("episode", [
    [_video(1080), _audio("en")],
    [_video(720), _audio("it")],
    [_video(1080), _video(720)],
])
def test_missing_audio_or_video_asks_on_the_downloads_page(episode):
    with pytest.raises(TrackSelectionError, match="timed out"):
        _choose([_video(1080), _audio("it")], episode)


def test_finished_job_forgets_the_choice():
    broker = ManualTrackBroker()
    offered = [_video(1080)]
    broker.preselect("job", _descriptors(offered))
    broker.forget("job")
    with pytest.raises(TrackSelectionError, match="timed out"):
        broker.choose("job", offered, timeout=0.01)


@pytest.mark.parametrize("raw", [
    "not json", "{}", "[1]", '[{"type": "audio"}]',
    json.dumps([{**describe_track(None, 0), "bitrate": "high"}]),
    json.dumps([{**describe_track(None, 0), "index": True}]),
    json.dumps([describe_track(None, 0)] * 201),
])
def test_malformed_choice_is_refused(raw):
    with pytest.raises(ValueError):
        parse_chosen_tracks(raw)


def test_choice_drops_unknown_fields():
    track = describe_track(_audio("it"), 0)
    assert parse_chosen_tracks(json.dumps([{**track, "url": "https://x.test"}])) == [track]
    assert parse_chosen_tracks("") == []


def test_streamingcommunity_lists_tracks_with_the_configured_ones_ticked(monkeypatch):
    streams = [_video(1080), _video(720), Stream(type="image"), _audio("it"), _audio("en"), _subtitle("it"), _subtitle("en")]
    settings = {"select_video": "720", "select_audio": "ita", "select_subtitle": "eng"}
    from searchapp.api import streamingcommunity
    original = streamingcommunity.config_manager.config.get
    monkeypatch.setattr(streamingcommunity.config_manager.config, "get",
                        lambda section, key, *args, **kwargs: settings.get(key) or original(section, key, *args, **kwargs))
    monkeypatch.setattr(StreamingCommunityAPI, "_inspection_streams", lambda *args: streams)
    tracks = StreamingCommunityAPI.__new__(StreamingCommunityAPI).get_available_tracks(Entries(name="Movie", type="movie"))
    assert [track["index"] for track in tracks] == list(range(6))
    assert [(track["type"], track["height"] or track["language"]) for track in tracks if track["selected"]] == [
        ("video", 720), ("audio", "it"), ("subtitle", "en")]


@pytest.mark.parametrize("listing, expected", [
    ({"get_available_tracks": lambda *args: [{"type": "audio"}]}, [{"type": "audio"}]),
    ({}, []),
])
def test_inspection_reports_tracks_only_where_the_provider_lists_them(monkeypatch, listing, expected):
    api = SimpleNamespace(get_available_qualities=lambda *args: ["1080p"], get_available_audio_languages=lambda *args: [], **listing)
    monkeypatch.setattr(download_module, "get_api", lambda site: api)
    request = RequestFactory().post("/api/available-qualities/", json.dumps({
        "source_alias": "streamingcommunity", "item_payload": {"name": "Movie", "type": "movie"},
    }), content_type="application/json")
    assert json.loads(download_module.available_qualities(request).content)["tracks"] == expected


def _post_movie(chosen_tracks, manual_tracks="on"):
    request = RequestFactory().post("/download/", {
        "source_alias": "streamingcommunity", "item_payload": json.dumps({"name": "Movie", "type": "movie"}),
        "manual_tracks": manual_tracks, "chosen_tracks": chosen_tracks,
    })
    request._messages = Mock()
    return download_module.start_download(request)


def test_movie_download_receives_the_chosen_tracks(monkeypatch):
    calls = []
    monkeypatch.setattr(download_module, "_run_download_in_thread", lambda *args, **kwargs: calls.append(kwargs))
    chosen = _descriptors([_video(1080), _audio("it")])
    _post_movie(json.dumps(chosen))
    assert calls[0]["chosen_tracks"] == chosen
    _post_movie("broken")
    assert len(calls) == 1
    _post_movie(json.dumps(chosen), manual_tracks="")
    assert "chosen_tracks" not in calls[1]


def test_season_download_receives_the_chosen_tracks(monkeypatch):
    calls = []
    monkeypatch.setattr(_shared, "_run_download_in_thread", lambda *args, **kwargs: calls.append(kwargs))
    chosen = _descriptors([_audio("it")])
    request = RequestFactory().post("/series-detail/", {
        "source_alias": "streamingcommunity", "item_payload": json.dumps({"name": "Show", "type": "tv"}),
        "download_type": "full_season", "season_number": "1", "manual_tracks": "on", "chosen_tracks": json.dumps(chosen),
    })
    request._messages = Mock()
    _shared._handle_series_download(request)
    assert calls[0]["chosen_tracks"] == chosen


def test_worker_applies_the_choice_and_keeps_it_for_a_retry(monkeypatch):
    offered = [_video(1080), _audio("it"), _audio("en")]
    seen = {}

    class Provider:
        def start_download(self, media_item, season=None, episodes=None):
            seen["manual"] = context_tracker.manual_tracks
            seen["retry"] = context_tracker.retry_request["chosen_tracks"]
            seen["selected"] = _shared.manual_track_broker.choose(context_tracker.download_id, offered, timeout=0.01)
            return False

    monkeypatch.setattr(_shared, "get_api", lambda site: Provider())
    for name in ("_add_scheduled_download", "_remove_scheduled_download", "_mark_task_failed", "_log_gui_equivalent_command",
                 "_acquire_download_slot", "_release_download_slot"):
        monkeypatch.setattr(_shared, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(_shared, "_is_scheduled_cancelled", lambda download_id: False)
    chosen = _descriptors([offered[0], offered[2]])
    task = _shared._run_download_in_thread("streamingcommunity", {"name": "Movie", "type": "film"}, chosen_tracks=chosen, _submit=False)
    with pytest.raises(RuntimeError):
        task()
    assert seen == {"manual": True, "retry": chosen, "selected": {0, 2}}
    assert _shared.manual_track_broker._preselected == {}
