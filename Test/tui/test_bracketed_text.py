# 21.12.26

from types import SimpleNamespace

import pytest
from textual.app import App
from textual.content import Content
from textual.widgets import Button, Static

from VibraVid.core.ui.tracker import download_tracker
from VibraVid.tui import bridge
from VibraVid.tui.app import VibraVidApp
from VibraVid.tui.formatting import literal
from VibraVid.tui.screens.detail import TitleDetailScreen
from VibraVid.tui.screens.history import HistoryScreen
from VibraVid.tui.screens.search import SearchScreen


@pytest.mark.parametrize("text", ["[Oshi no Ko]", "x [/foo] y", "[Errno 2] missing", "Film [h264].mkv"])
def test_literal_text_survives_markup(text):
    assert Content.from_markup(f"[bold]{literal(text)}[/bold]").plain == text


@pytest.mark.anyio
async def test_history_shows_brackets_in_title_path_and_error(monkeypatch):
    entry = {
        "id": "abc", "title": "[Oshi no Ko]", "site": "s", "type": "Serie", "status": "failed",
        "path": "/media/Film [h264].mkv", "error": "bad [/tag] here",
    }
    monkeypatch.setattr(download_tracker, "get_history", lambda: [entry])

    class TestApp(App):
        def on_mount(self):
            self.push_screen(HistoryScreen())

    app = TestApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        detail = str(app.screen.query_one("#history-item-detail", Static).render())
        assert "[Oshi no Ko]" in detail and "Film [h264].mkv" in detail and "bad [/tag] here" in detail


@pytest.mark.anyio
async def test_search_results_show_the_provider_and_bracketed_title():
    item = SimpleNamespace(id="1", name="[Oshi no Ko]", year=2023, is_movie=False, is_song=False)
    app = VibraVidApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await app.push_screen(SearchScreen(site=None))
        app.screen._apply_results([("crunchyroll", item)], {}, None)
        await pilot.pause()
        await pilot.pause()
        row = str(app.screen.query("FuzzyItemLabel").first(Static).render())
        assert "[crunchyroll]" in row and "[Oshi no Ko]" in row
        assert "(Q)" in str(app.screen.query_one("#btn-batch-enqueue", Button).label)


@pytest.mark.anyio
async def test_a_notification_with_a_stray_tag_is_shown_as_is():
    app = VibraVidApp()
    async with app.run_test() as pilot:
        app.notify("boom [/tag]", severity="error")
        await pilot.pause()
        assert app.is_running
        assert [n.markup for n in app._notifications] == [False]


@pytest.mark.anyio
async def test_download_starts_one_run_per_partial_season(monkeypatch):
    calls = []

    def start(site, item, season=None, episodes=None):
        calls.append((site, season, episodes))
        screen._current_site = "other"
        if season == "1":
            raise RuntimeError("first season failed")
        return True

    monkeypatch.setattr(bridge, "get_seasons", lambda site, item: [])
    monkeypatch.setattr(bridge, "start_download", start)
    app = VibraVidApp()
    async with app.run_test(size=(160, 50)) as pilot:
        screen = TitleDetailScreen(site="s", item=SimpleNamespace(name="Show", is_movie=False))
        await app.push_screen(screen)
        await app.workers.wait_for_complete()
        screen._seasons = [SimpleNamespace(number=n, episodes=[SimpleNamespace(number=e) for e in range(1, 6)]) for n in (1, 2)]
        screen._episode_selections = {1: {1}, 2: {3, 4}}
        screen._on_download()
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert calls == [("s", "1", "1"), ("s", "2", "3-4")]
