# 29.11.26

from types import SimpleNamespace

from VibraVid.services.crunchyroll import downloader as cr_downloader
from VibraVid.services.crunchyroll.client import CrunchyrollHardSubError


class _SharedClient:
    def __init__(self):
        self.closed = False

    def clear_all_sessions(self):
        pass

    def get_available_versions(self, url_id):
        return [{"audio_locale": "ja-JP", "guid": "G1", "roles": ["main"]}]

    def close(self):
        self.closed = True


def _refusing_session(*_args, **_kwargs):
    raise CrunchyrollHardSubError("only burned-in subtitles")


def test_a_refused_episode_leaves_the_series_client_open_for_the_next_ones(monkeypatch):
    monkeypatch.setattr(cr_downloader, "start_message", lambda: None)
    monkeypatch.setattr(cr_downloader, "print_episode_header", lambda *_: None)
    monkeypatch.setattr(cr_downloader, "map_episode_path", lambda *_: ((), "Show S01E01"))
    monkeypatch.setattr(cr_downloader, "effective_select_filter", lambda _kind: "jpn")
    monkeypatch.setattr(cr_downloader, "parse_select_audio_filter", lambda _f: [["ja-JP"]])
    monkeypatch.setattr(cr_downloader.time, "sleep", lambda _s: None)
    monkeypatch.setattr(cr_downloader, "get_playback_session", _refusing_session)

    client = _SharedClient()
    serie = SimpleNamespace(client=client, series_name="Show", year=None)
    episode = SimpleNamespace(name="Ep 1", url="https://www.crunchyroll.com/watch/ABC", main_guid=None)

    result = cr_downloader.download_episode(episode, 1, 1, serie)

    assert result == (None, True, "only burned-in subtitles")
    assert client.closed is False
