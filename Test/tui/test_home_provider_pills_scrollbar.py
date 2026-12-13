# 13.12.26

import pytest
from textual.containers import VerticalScroll

from VibraVid.tui.app import VibraVidApp
from VibraVid.tui.bridge import SiteInfo
from VibraVid.tui.screens.home import HomeScreen


def many_sites(count: int) -> list[SiteInfo]:
    return [SiteInfo(f"provider{index:03d}", index, "Film_&_Serie", "test") for index in range(count)]


@pytest.mark.anyio
@pytest.mark.parametrize("size", [(140, 40), (100, 30), (80, 24)])
async def test_provider_pills_are_packed_for_the_width_left_by_the_scrollbar(size):
    app = VibraVidApp()
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        home = app.screen
        assert isinstance(home, HomeScreen)
        await home._render_provider_pills(many_sites(120))
        await pilot.pause()
        wrap = home.query_one("#home-sites-wrap", VerticalScroll)
        assert wrap.max_scroll_y > 0
        await home._render_provider_pills(many_sites(120))
        await pilot.pause()
        assert home._pills_width == wrap.scrollable_content_region.width
