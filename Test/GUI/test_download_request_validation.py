# 20.12.26

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "GUI"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

import pytest
from django.core.management import call_command
from django.test import Client

from searchapp.views import download


@pytest.fixture
def client(monkeypatch):
    call_command("migrate", verbosity=0, interactive=False)
    monkeypatch.delenv("VIBRAVID_USERNAME", raising=False)
    return Client(HTTP_HOST="localhost")


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr(download, "_run_download_in_thread", lambda *a, **k: calls.append((a, k)))
    return calls


def test_series_season_without_episodes_does_not_start_a_download(client, started):
    payload = json.dumps({"name": "Show", "type": "tv"})

    response = client.post("/download/", {"source_alias": "raiplay", "item_payload": payload, "season": "1"})

    assert response.status_code == 302
    assert started == []


@pytest.mark.parametrize("payload", ["[]", "[1]", "3", '"text"'])
def test_download_payload_that_is_not_an_object_is_refused(client, started, payload):
    response = client.post("/download/", {"source_alias": "raiplay", "item_payload": payload})

    assert response.status_code == 302
    assert started == []


@pytest.mark.parametrize("body", ["[]", "3", "null"])
def test_poster_lookup_with_a_body_that_is_not_an_object_answers_400(client, body):
    response = client.post("/api/resolve-tmdb-posters/", data=body, content_type="application/json")

    assert response.status_code == 400


def test_series_download_with_a_list_payload_redirects_instead_of_500(client, started):
    response = client.post("/series-detail/", {"source_alias": "raiplay", "item_payload": "[1]", "download_type": "selected_episodes", "season_number": "1", "selected_episodes": "1"})

    assert response.status_code == 302
    assert started == []


def test_a_quality_for_a_provider_that_is_gone_is_reported_in_the_downloads_page(client, monkeypatch):
    from searchapp.views import _shared

    jobs = []
    monkeypatch.setattr(_shared, "_submit_download_task", jobs.append)
    payload = json.dumps({"name": "Film", "type": "film", "is_movie": True})

    response = client.post("/download/", {"source_alias": "gone", "item_payload": payload, "quality": "1080p"})

    assert response.status_code == 302 and len(jobs) == 1
    with pytest.raises(Exception, match="gone"):
        jobs[0]()
    entry = next(item for item in _shared.download_tracker.get_history() if item["site"] == "gone")
    assert entry["status"] == "failed"


@pytest.mark.parametrize("body", ["{}", "[]", "not json", '{"download_id": 3}'])
def test_stopping_a_download_without_its_id_answers_400(client, body):
    assert client.post("/api/kill-download/", data=body, content_type="application/json").status_code == 400


def test_a_result_without_a_poster_does_not_point_to_an_outside_image():
    from searchapp.api.base import Entries
    from searchapp.views import _shared

    assert _shared._media_item_to_display_dict(Entries(name="Film", type="film"), "raiplay")["bg_image_url"] == ""
