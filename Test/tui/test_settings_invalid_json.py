# 21.12.26

import copy

import pytest
from textual.app import App
from textual.widgets import Input

from VibraVid.tui.screens.settings import SettingsScreen
from VibraVid.utils import config_manager


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("section", "store", "data", "field"),
    [
        ("DRM", "_config_data", {"DRM": {"name": "old", "vault": {"supa": {"url": "u"}}}}, "#cfg-DRM-vault"),
        ("LOGIN", "_login_data", {"site": {"name": "old", "args": {"a": 1}}}, "#login-site-args"),
    ],
)
async def test_invalid_json_is_refused_and_nothing_changes(monkeypatch, section, store, data, field):
    saved = []
    monkeypatch.setattr(config_manager, store, data)
    monkeypatch.setattr(config_manager, "save_login", lambda: saved.append("login"))
    monkeypatch.setattr(config_manager, "save_config", lambda: saved.append("config"))
    before = copy.deepcopy(data)

    class TestApp(App):
        def on_mount(self):
            self.push_screen(SettingsScreen())

    app = TestApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        app.screen._load_section(section)
        await pilot.pause()
        app.screen.query_one(field.replace("vault", "name").replace("args", "name"), Input).value = "new"
        app.screen.query_one(field, Input).value = "{broken"
        app.screen.action_save_current_section()
        await pilot.pause()
        assert any(n.severity == "error" for n in app._notifications)

    assert data == before
    assert saved == []
