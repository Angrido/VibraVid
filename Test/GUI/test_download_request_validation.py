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
