# 21.12.26

import pytest

from VibraVid.core.downloader.base import DownloadResult
from VibraVid.services._base import Entries
from VibraVid.services.la7 import downloader


def _drm_info():
    return {"drm": "Widevine", "dash_url": "https://cdn.example.org/a.mpd", "drm_content_id": "", "title": "Film"}


def _clear_info():
    return {"drm": None, "dash_url": None, "hls_url": None, "mp4_url": None, "title": "Film"}


def test_a_failed_drm_film_keeps_its_reason(monkeypatch, tmp_path):
    monkeypatch.setattr(downloader, "get_playback_info", lambda url: _drm_info())
    monkeypatch.setattr(downloader, "movie_folder", lambda *parts: str(tmp_path))
    monkeypatch.setattr(downloader, "start_message", lambda: None)
    monkeypatch.setattr(downloader, "print_download_header", lambda *a, **k: None)

    class FailingDash:
        def __init__(self, **kwargs):
            pass

        def start(self):
            return DownloadResult(None, True, "License 403")

    monkeypatch.setattr(downloader, "DASH_Downloader", FailingDash)

    result = downloader.download_film(Entries(name="Film", type="movie", url="https://www.la7.it/film-1"))

    assert result == DownloadResult(None, True, "License 403")


def test_a_page_without_any_source_says_so(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="non-DRM source"):
        downloader._download_clear_stream("https://www.la7.it/x", _clear_info(), str(tmp_path / "x.mkv"))
