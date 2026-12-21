# 21.12.26

from types import SimpleNamespace

import pytest

from VibraVid.core.downloader import base
from VibraVid.core.downloader.base import DownloadResult
from VibraVid.core.ui.tracker import download_tracker
from VibraVid.services._base import site_search_manager
from VibraVid.utils import hooks


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(hooks, "execute_hooks", lambda *args, **kwargs: None)
    monkeypatch.setattr(download_tracker, "_persist_history_entry", lambda entry: None)
    monkeypatch.setattr(download_tracker, "history", [])
    monkeypatch.setattr(download_tracker, "_history_loaded", True)
    monkeypatch.setattr(base, "DELAY_SS", 0)
    yield
    download_tracker.downloads.clear()


class _Downloader(base.BaseDownloader):
    def __init__(self, path):
        self.output_path = str(path)
        self.download_id = "d1"
        download_tracker.start_download(self.download_id, "Film", "test")
        self.media_downloader = SimpleNamespace(no_match_skip=True)


@pytest.mark.parametrize("method", ["_no_match_result", "_skip_download_result"])
def test_a_skipped_download_does_not_stay_running_for_ever(tmp_path, method):
    downloader = _Downloader(tmp_path / "Film.mkv")
    assert len(download_tracker.get_active_downloads()) == 1

    result = getattr(downloader, method)()

    assert result == DownloadResult(str(tmp_path / "Film.mkv"), False, None)
    assert download_tracker.get_active_downloads() == []
    assert download_tracker.get_history() == []


@pytest.mark.parametrize("kind", ["film", "song", "live"])
@pytest.mark.parametrize(("result", "expected"), [
    (DownloadResult(None, True), False),
    (False, False),
    (DownloadResult(None, True, "no key"), False),
    (DownloadResult("a.mkv", False), True),
    (DownloadResult(None, False), True),
])
def test_a_failure_without_a_reason_is_still_a_failure(monkeypatch, kind, result, expected):
    monkeypatch.setattr(site_search_manager, "tmdb_artwork", SimpleNamespace(resolve_movie_poster_url=lambda **kwargs: None))
    monkeypatch.setattr(site_search_manager, "_set_sidecar_target", lambda *args: None)

    done = site_search_manager.base_process_search_result(
        SimpleNamespace(name="Film", type=kind), download_film_func=lambda item: result, download_live_func=lambda item: result,
    )

    assert done is expected
