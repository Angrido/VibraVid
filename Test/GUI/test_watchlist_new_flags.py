# 21.11.26
# ruff: noqa: E402

"""Watchlist "New" badge: raised by a check, cleared by the user, and new episodes of a new season are reported."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
GUI_DIR = ROOT / "GUI"
for path in (ROOT, GUI_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

import pytest
from django.core.management import call_command
from django.test import Client

from searchapp.models import WatchlistItem
from searchapp.views import _shared


@pytest.fixture(autouse=True)
def db():
    call_command("migrate", verbosity=0)
    WatchlistItem.objects.all().delete()


def _show(**fields):
    return WatchlistItem.objects.create(
        name="Show", source_alias="streamingcommunity", item_payload=json.dumps({"name": "Show", "type": "tv"}), **fields
    )


def _provider(monkeypatch, *episode_counts):
    seasons = [SimpleNamespace(number=n, episode_count=c) for n, c in enumerate(episode_counts, 1)]
    monkeypatch.setattr(_shared, "get_api", lambda _site: SimpleNamespace(get_series_metadata=lambda _item: seasons))


def test_a_new_short_season_resets_the_episode_count_so_its_next_episodes_are_reported(monkeypatch):
    item = _show(num_seasons=1, last_season_episodes=10)

    _provider(monkeypatch, 10, 1)
    assert _shared._update_single_item(item) is True
    item.refresh_from_db()
    assert (item.num_seasons, item.last_season_episodes, item.has_new_seasons) == (2, 1, True)

    WatchlistItem.objects.filter(pk=item.pk).update(has_new_seasons=False)
    _provider(monkeypatch, 10, 2)
    assert _shared._update_single_item(item) is True
    item.refresh_from_db()
    assert (item.last_season_episodes, item.has_new_episodes) == (2, True)


def test_mark_as_seen_clears_the_new_badge():
    item = _show(num_seasons=2, has_new_seasons=True, has_new_episodes=True)
    client = Client(HTTP_HOST="localhost")

    page = client.get("/watchlist/").content.decode()
    assert "Mark as seen" in page

    response = client.post(f"/watchlist/seen/{item.pk}/")

    assert response.status_code == 302
    item.refresh_from_db()
    assert (item.has_new_seasons, item.has_new_episodes) == (False, False)
    assert "Mark as seen" not in client.get("/watchlist/").content.decode()


def test_mark_as_seen_needs_a_post():
    item = _show(has_new_episodes=True)

    assert Client(HTTP_HOST="localhost").get(f"/watchlist/seen/{item.pk}/").status_code == 405


def test_settings_saved_by_the_page_script_get_a_json_reply_and_leave_no_message_behind():
    item = _show(num_seasons=2)
    client = Client(HTTP_HOST="localhost")
    url = f"/watchlist/auto/{item.pk}/"

    reply = client.post(url, {"auto_enabled": "on", "auto_season": "2"}, HTTP_ACCEPT="application/json")
    item.refresh_from_db()
    assert (item.auto_enabled, item.auto_season) == (True, 2)
    assert reply.json()["item"] == {"quality": "", "auto_status": "Waiting for next check"}
    assert "cn-msg" not in client.get("/watchlist/").content.decode()

    assert client.post(url, {"auto_enabled": "on", "auto_season": "2"}).status_code == 302


def test_refused_settings_are_reported_as_an_error_without_an_item():
    item = _show(num_seasons=2)
    reply = Client(HTTP_HOST="localhost").post(
        f"/watchlist/auto/{item.pk}/", {"auto_enabled": "on"}, HTTP_ACCEPT="application/json"
    ).json()
    assert reply["item"] is None
    assert [note["level"] for note in reply["messages"]] == ["error"]


def test_pausing_keeps_the_followed_season_for_when_downloads_are_turned_back_on():
    item = _show(num_seasons=3, auto_enabled=True, auto_season=3)
    client = Client(HTTP_HOST="localhost")

    client.post(f"/watchlist/auto/{item.pk}/", {"auto_season": "3"})

    item.refresh_from_db()
    assert (item.auto_enabled, item.auto_season, item.auto_all_seasons) == (False, 3, False)
    assert '<option value="3" selected>' in client.get("/watchlist/").content.decode()


def test_stored_choices_missing_from_the_lists_stay_selected_and_survive_another_change():
    item = _show(num_seasons=0, auto_enabled=True, auto_season=3, preferred_quality="4320p")
    client = Client(HTTP_HOST="localhost")

    page = client.get("/watchlist/").content.decode()
    assert '<option value="3" selected>' in page
    assert '<option value="4320p" selected>' in page

    client.post(f"/watchlist/auto/{item.pk}/", {"auto_enabled": "on", "auto_season": "all", "quality": "4320p"})
    item.refresh_from_db()
    assert (item.preferred_quality, item.auto_all_seasons) == ("4320p", True)


@pytest.mark.parametrize(("seconds", "label"), [(10800, "3 h"), (6000, "100 min")])
def test_an_unlisted_check_interval_is_shown_as_it_is(monkeypatch, seconds, label):
    monkeypatch.setattr("searchapp.watchlist_auto._get_interval_seconds", lambda: seconds)

    page = Client(HTTP_HOST="localhost").get("/watchlist/").content.decode()

    assert f'<option value="{seconds}" selected disabled>{label}</option>' in page
