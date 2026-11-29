# 21.11.26

import pytest
from textual import events, on
from textual.app import App
from textual.geometry import Offset

from VibraVid.tui.widgets.fuzzy_list import FuzzyItem, FuzzyItemLabel, FuzzyList


def _items(*keys):
    return [FuzzyItem(key=k, label=k.upper(), payload=(k,)) for k in keys]


class _ListApp(App):
    def __init__(self):
        super().__init__()
        self.highlighted: list[str] = []
        self.activated: list[FuzzyItem] = []

    def compose(self):
        yield FuzzyList(id="fl")

    def on_fuzzy_list_highlighted(self, event: FuzzyList.Highlighted) -> None:
        self.highlighted.append(event.item.key)

    @on(FuzzyList.Activated)
    def record_activation(self, event: FuzzyList.Activated) -> None:
        self.activated.append(event.item)


@pytest.mark.anyio
async def test_refresh_keeps_the_highlighted_title():
    """Sites finishing during a global search re-render the list: Enter/d must still act on the same title."""
    app = _ListApp()
    async with app.run_test() as pilot:
        fuzzy = app.query_one(FuzzyList)
        fuzzy.set_items(_items("a", "b", "c"))
        await pilot.pause()
        fuzzy.query_one("#fuzzy-list").index = 1
        await pilot.pause()
        assert fuzzy.get_highlighted_item().key == "b"
        app.highlighted.clear()

        fuzzy.set_items(_items("new", "a", "b", "c"), reset_filter=False)
        await pilot.pause()

        assert fuzzy.get_highlighted_item().key == "b"
        assert app.highlighted == []  # same title: no spurious Highlighted (it would reset the provider pick)


@pytest.mark.anyio
async def test_refresh_falls_back_to_the_first_row_when_the_title_is_gone():
    app = _ListApp()
    async with app.run_test() as pilot:
        fuzzy = app.query_one(FuzzyList)
        fuzzy.set_items(_items("a", "b"))
        await pilot.pause()
        fuzzy.query_one("#fuzzy-list").index = 1
        await pilot.pause()
        app.highlighted.clear()

        fuzzy.set_items(_items("x", "a"), reset_filter=False)
        await pilot.pause()

        assert fuzzy.get_highlighted_item().key == "x"
        assert app.highlighted == ["x"]


@pytest.mark.anyio
async def test_clicking_a_label_detached_by_a_refresh_does_not_crash(monkeypatch):
    app = _ListApp()
    async with app.run_test() as pilot:
        fuzzy = app.query_one(FuzzyList)
        fuzzy.set_items(_items("one"))
        await pilot.pause()

        label = fuzzy.query_one(FuzzyItemLabel)
        assert label.allow_select is False

        await label.remove()
        assert label.parent is None
        monkeypatch.setattr(app.screen, "get_widget_and_offset_at", lambda *_: (label, Offset(0, 0)))
        monkeypatch.setattr(app.screen, "get_widget_at", lambda *_: (app.screen, app.screen.region))

        app.screen._forward_event(events.MouseDown(None, 0, 0, 0, 0, 1, False, False, False))


@pytest.mark.anyio
async def test_double_click_on_a_label_still_activates_the_row():
    app = _ListApp()
    async with app.run_test() as pilot:
        fuzzy = app.query_one(FuzzyList)
        items = _items("one")
        fuzzy.set_items(items)
        await pilot.pause()

        await pilot.double_click(fuzzy.query_one(FuzzyItemLabel))
        await pilot.pause()

        assert items[0] in app.activated
