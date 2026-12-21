# 29.11.26

from VibraVid.services import la7


def test_an_archive_episode_found_by_search_downloads_as_a_single_video(monkeypatch):
    episode_url = "https://www.la7.it/otto-e-mezzo/rivedila7/puntata-12-11-2026-123"
    monkeypatch.setattr(la7, "get_programs", lambda query: [])
    monkeypatch.setattr(la7, "get_films", lambda query: [])
    monkeypatch.setattr(la7, "get_videos", lambda query: [("Otto e mezzo - Puntata (12-11-2026)", episode_url)])

    assert la7.title_search("otto e mezzo") == 1
    entry = la7.entries_manager.get(0)
    assert (entry.url, entry.type) == (episode_url, "movie")
