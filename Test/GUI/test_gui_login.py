"""Optional GUI login, bot-token path, and the opt-in gate for code-installing endpoints."""

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "GUI"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

from django.core.management import call_command
from django.test import Client

from searchapp import security


@pytest.fixture(autouse=True)
def _db():
    call_command("migrate", verbosity=0, interactive=False)
    security.login_throttle._failures.clear()
    yield


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setenv("VIBRAVID_USERNAME", "admin")
    monkeypatch.setenv("VIBRAVID_PASSWORD", "s3cret")


def _get(client, path, **extra):
    return client.get(path, HTTP_HOST="127.0.0.1", **extra)


def test_gui_is_open_without_credentials(monkeypatch):
    monkeypatch.delenv("VIBRAVID_USERNAME", raising=False)
    monkeypatch.delenv("VIBRAVID_PASSWORD", raising=False)
    assert _get(Client(), "/settings/").status_code == 200


def test_pages_redirect_to_login_and_api_gets_401(auth_on):
    client = Client()
    response = _get(client, "/settings/")
    assert response.status_code == 302 and response["Location"].startswith("/login/")
    api = _get(client, "/api/logs/list/")
    assert api.status_code == 401
    assert client.post("/api/save-settings/", data="{}", content_type="application/json", HTTP_HOST="127.0.0.1").status_code == 401
    assert client.post("/api/upload-service/", HTTP_HOST="127.0.0.1").status_code == 401


def test_login_flow_and_logout(auth_on):
    client = Client()
    bad = client.post("/login/", {"username": "admin", "password": "nope"}, HTTP_HOST="127.0.0.1")
    assert bad.status_code == 401
    ok = client.post("/login/", {"username": "admin", "password": "s3cret", "next": "/settings/"}, HTTP_HOST="127.0.0.1")
    assert ok.status_code == 302 and ok["Location"] == "/settings/"
    assert _get(client, "/settings/").status_code == 200
    client.post("/logout/", HTTP_HOST="127.0.0.1")
    assert _get(client, "/settings/").status_code == 302


def test_changing_the_password_signs_out_existing_sessions(auth_on, monkeypatch):
    client = Client()
    client.post("/login/", {"username": "admin", "password": "s3cret"}, HTTP_HOST="127.0.0.1")
    assert _get(client, "/settings/").status_code == 200

    monkeypatch.setenv("VIBRAVID_PASSWORD", "rotated")

    assert _get(client, "/settings/").status_code == 302


def test_login_rejects_open_redirect(auth_on):
    response = Client().post("/login/", {"username": "admin", "password": "s3cret", "next": "https://evil.example/"}, HTTP_HOST="127.0.0.1")
    assert response.status_code == 302 and response["Location"] == "/"


def test_login_is_throttled_after_repeated_failures(auth_on):
    client = Client()
    for _ in range(security.LoginThrottle.MAX_FAILURES):
        client.post("/login/", {"username": "admin", "password": "x"}, HTTP_HOST="127.0.0.1")
    blocked = client.post("/login/", {"username": "admin", "password": "s3cret"}, HTTP_HOST="127.0.0.1")
    assert blocked.status_code == 429


def test_machine_endpoints_keep_their_own_auth(auth_on, monkeypatch):
    client = Client()
    monkeypatch.setenv("VIBRAVID_BOT_SECRET", "botsecret")
    assert _get(client, "/api/bot/sites/", HTTP_X_VIBRAVID_TOKEN="botsecret").status_code != 401
    assert _get(client, "/api/remote/health/").status_code == 200
    assert client.post("/api/arr/webhook/radarr/", data="{}", content_type="application/json", HTTP_HOST="127.0.0.1").status_code != 302

    # get-downloads: the Telegram sidecar authenticates by token, nobody else
    assert _get(client, "/api/get-downloads/").status_code == 401
    assert _get(client, "/api/get-downloads/", HTTP_X_VIBRAVID_TOKEN="wrong").status_code == 401
    assert _get(client, "/api/get-downloads/", HTTP_X_VIBRAVID_TOKEN="botsecret").status_code == 200


def test_service_upload_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("VIBRAVID_ALLOW_SERVICE_UPLOAD", raising=False)
    client = Client()
    assert client.post("/api/upload-service/", HTTP_HOST="127.0.0.1").status_code == 403
    assert client.post("/api/imp-service/refresh/", HTTP_HOST="127.0.0.1").status_code == 403


def test_hooks_and_imp_service_edits_are_blocked_unless_enabled(monkeypatch, tmp_path):
    from VibraVid.utils import config_manager

    monkeypatch.delenv("VIBRAVID_ALLOW_SERVICE_UPLOAD", raising=False)
    cfg = tmp_path / "config.toml"
    cfg.write_text('[DEFAULT]\nimp_service = ["default"]\nauto_check_update = true\n', encoding="utf-8")
    monkeypatch.setattr(config_manager, "config_file_path", str(cfg))

    client = Client()

    def save(**body):
        return client.post("/api/save-settings/", data=json.dumps({"file_type": "config", **body}),
                           content_type="application/json", HTTP_HOST="127.0.0.1")

    blocked = save(patch={"HOOKS": {"post_download": [{"command": "touch /tmp/pwned"}]}})
    assert blocked.status_code == 403
    assert save(patch={"DEFAULT": {"imp_service": ["https://example.com/x.git"]}}).status_code == 403
    assert save(content='[DEFAULT]\nimp_service = ["/evil"]\n').status_code == 403
    assert "pwned" not in cfg.read_text(encoding="utf-8")


def test_local_cdm_loader_edits_are_blocked_unless_enabled(monkeypatch, tmp_path):
    from VibraVid.utils import config_manager

    monkeypatch.delenv("VIBRAVID_ALLOW_SERVICE_UPLOAD", raising=False)
    cfg = tmp_path / "config.toml"
    cfg.write_text('[DRM.local_cdm.edge]\nsystem = "playready"\npath = "/old/device"\n', encoding="utf-8")
    monkeypatch.setattr(config_manager, "config_file_path", str(cfg))

    client = Client()

    def save(**body):
        return client.post("/api/save-settings/", data=json.dumps({"file_type": "config", **body}),
                           content_type="application/json", HTTP_HOST="127.0.0.1")

    assert save(patch={"DRM": {"local_cdm": {"edge": {"loader": "/tmp/evil.py"}}}}).status_code == 403
    assert save(patch={"DRM": {"local_cdm": {"new": {"loader": "/tmp/evil.py"}}}}).status_code == 403
    assert save(content='[DRM.local_cdm.x]\nloader = "/tmp/evil.py"\n').status_code == 403
    assert "evil" not in cfg.read_text(encoding="utf-8")
    monkeypatch.setattr(config_manager, "patch_file", lambda *a, **k: cfg.read_text(encoding="utf-8"))
    assert save(patch={"DRM": {"local_cdm": {"edge": {"path": "/new/device"}}}}).status_code == 200


def test_invalid_toml_error_does_not_echo_the_parser_message(monkeypatch, tmp_path):
    """Code-scanning alert 67 (py/stack-trace-exposure): the parser text stays in the log."""
    from VibraVid.utils import config_manager

    cfg = tmp_path / "config.toml"
    cfg.write_text("[DEFAULT]\n", encoding="utf-8")
    monkeypatch.setattr(config_manager, "config_file_path", str(cfg))

    response = Client().post("/api/save-settings/", data=json.dumps({"file_type": "config", "content": "key = zzzmarker ="}),
                             content_type="application/json", HTTP_HOST="127.0.0.1")

    assert response.status_code == 400
    error = response.json()["error"]
    assert "zzzmarker" not in error and "line" not in error.lower() and "column" not in error.lower()
    assert cfg.read_text(encoding="utf-8") == "[DEFAULT]\n"  # nothing was written


@pytest.mark.parametrize("path", ["/api/bot/sites/", "/api/bot/status/", "/api/bot/logs/"])
def test_bot_api_needs_login_or_secret_when_login_is_on_and_no_secret_is_set(auth_on, monkeypatch, path):
    monkeypatch.delenv("VIBRAVID_BOT_SECRET", raising=False)
    client = Client()
    assert _get(client, path).status_code == 401
    client.post("/login/", {"username": "admin", "password": "s3cret"}, HTTP_HOST="127.0.0.1")
    assert _get(client, path).status_code == 200


def test_bot_download_is_not_reachable_without_login_or_secret(auth_on, monkeypatch):
    monkeypatch.delenv("VIBRAVID_BOT_SECRET", raising=False)
    response = Client().post("/api/bot/download/", data=json.dumps({"site": "x", "payload": {"name": "y"}}),
                             content_type="application/json", HTTP_HOST="127.0.0.1")
    assert response.status_code == 401


def test_webhook_without_secret_is_refused_when_login_is_on(auth_on, monkeypatch):
    from searchapp.arr import arr_service

    monkeypatch.setattr(arr_service, "_load_arr_config", lambda: {"enabled": True, "enable_radarr_webhook": True})
    response = Client().post("/api/arr/webhook/radarr/", data="{}", content_type="application/json", HTTP_HOST="127.0.0.1")
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "192.168.1.50", "[::1]:8000", "localhost", "vibravid", "nas.local", "box.home.arpa"])
def test_without_login_the_gui_answers_on_ip_addresses_and_local_names(monkeypatch, host):
    for name in ("ALLOWED_HOSTS", "VIBRAVID_USERNAME", "VIBRAVID_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    assert Client().get("/settings/", HTTP_HOST=host).status_code == 200


def test_without_login_a_public_domain_is_refused_against_dns_rebinding(monkeypatch):
    for name in ("ALLOWED_HOSTS", "VIBRAVID_USERNAME", "VIBRAVID_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    assert Client().get("/settings/", HTTP_HOST="attacker.example.com").status_code == 400
    assert Client().post("/api/save-settings/", data="{}", content_type="application/json",
                         HTTP_HOST="rebind.attacker.example.com").status_code == 400


def test_a_public_domain_is_served_when_listed_or_when_login_is_on(monkeypatch, auth_on):
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    assert Client().get("/login/", HTTP_HOST="vibravid.example.com").status_code == 200

    monkeypatch.delenv("VIBRAVID_USERNAME")
    monkeypatch.setenv("ALLOWED_HOSTS", "vibravid.example.com")
    assert security.foreign_host_blocked("vibravid.example.com") is False


def test_a_token_with_non_ascii_characters_is_refused_not_an_error(monkeypatch):
    monkeypatch.setenv("VIBRAVID_BOT_SECRET", "s3cret")
    response = Client().post("/api/bot/search/", data="{}", content_type="application/json",
                             HTTP_HOST="127.0.0.1", HTTP_X_VIBRAVID_TOKEN="tökén")
    assert response.status_code == 403


def test_the_settings_page_with_the_credentials_is_not_kept_by_the_browser():
    assert "no-store" in _get(Client(), "/settings/")["Cache-Control"]


def test_failed_logins_older_than_the_window_are_forgotten(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: clock[0])
    throttle = security.LoginThrottle()
    for number in range(50):
        throttle.record_failure(f"10.0.0.{number}")

    clock[0] += throttle.WINDOW_SECONDS + 1
    throttle.record_failure("10.0.1.1")

    assert list(throttle._failures) == ["10.0.1.1"]


def _fail_login(client, forwarded):
    return client.post("/login/", {"username": "admin", "password": "nope"}, HTTP_HOST="127.0.0.1",
                       HTTP_X_FORWARDED_FOR=forwarded).status_code


def test_behind_a_trusted_proxy_the_lockout_follows_the_visitor(auth_on, monkeypatch):
    monkeypatch.setenv("TRUST_X_FORWARDED_FOR", "true")
    client = Client()
    for number in range(security.LoginThrottle.MAX_FAILURES):
        assert _fail_login(client, f"1.1.1.{number}, 203.0.113.7") == 401

    assert _fail_login(client, "9.9.9.9, 203.0.113.7") == 429
    assert _fail_login(client, "203.0.113.8") == 401


def test_the_forwarded_address_is_ignored_unless_the_proxy_is_trusted(auth_on, monkeypatch):
    monkeypatch.delenv("TRUST_X_FORWARDED_FOR", raising=False)
    client = Client()
    for number in range(security.LoginThrottle.MAX_FAILURES):
        assert _fail_login(client, f"203.0.113.{number}") == 401

    assert _fail_login(client, "203.0.113.200") == 429


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_the_generated_secret_key_is_readable_only_by_its_owner(monkeypatch, tmp_path):
    from webgui import settings

    monkeypatch.delenv("DJANGO_SECRET_KEY", raising=False)
    monkeypatch.setattr(settings, "_DB_DIR", tmp_path)

    key = settings._get_secret_key()

    key_file = tmp_path / ".django_secret_key"
    assert key_file.read_text(encoding="utf-8") == key
    assert key_file.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("ports", [("203.0.113.7:{}", "203.0.113.9:1"), ("[2001:db8::7]:{}", "[2001:db8::9]:1")])
def test_the_lockout_ignores_the_port_a_proxy_adds_to_the_address(auth_on, monkeypatch, ports):
    same, other = ports
    monkeypatch.setenv("TRUST_X_FORWARDED_FOR", "true")
    client = Client()
    for number in range(security.LoginThrottle.MAX_FAILURES):
        assert _fail_login(client, same.format(50000 + number)) == 401

    assert _fail_login(client, same.format(60000)) == 429
    assert _fail_login(client, other) == 401


def test_an_invalid_forwarded_address_falls_back_to_the_connection(auth_on, monkeypatch):
    monkeypatch.setenv("TRUST_X_FORWARDED_FOR", "true")
    client = Client()
    for number in range(security.LoginThrottle.MAX_FAILURES):
        assert _fail_login(client, f"garbage{number}") == 401

    assert _fail_login(client, "garbage") == 429


def test_the_secret_key_is_kept_on_a_disk_that_refuses_permissions(monkeypatch, tmp_path):
    from pathlib import Path

    from webgui import settings

    def refuse(self, mode):
        raise PermissionError("not supported")

    monkeypatch.delenv("DJANGO_SECRET_KEY", raising=False)
    monkeypatch.setattr(settings, "_DB_DIR", tmp_path)
    monkeypatch.setattr(Path, "chmod", refuse)

    assert settings._get_secret_key() == settings._get_secret_key()
