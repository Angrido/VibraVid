# 06.06.25

import json
import logging
import os
import time

from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_http_methods
from searchapp.api import get_available_sites

from VibraVid.utils import config_manager

from .. import services_admin
from ..security import require_service_upload
from ..site_reachability import check_site, check_sites, forget_results, site_url
from ._shared import _UPDATE_CHECK_TTL, _update_check_cache

logger = logging.getLogger(__name__)


@require_http_methods(["GET"])
def site_status(request: HttpRequest) -> JsonResponse:
    refresh = request.GET.get("refresh") == "1"
    return JsonResponse({"sites": check_sites(sorted(get_available_sites()), refresh=refresh)})


@require_http_methods(["POST"])
def apply_site_domain(request: HttpRequest) -> JsonResponse:
    try:
        site = str(json.loads(request.body.decode("utf-8")).get("site") or "")
    except (ValueError, UnicodeDecodeError, AttributeError):
        site = ""
    if site not in get_available_sites():
        return JsonResponse({"success": False, "error": "Unknown provider."}, status=400)

    result = check_site(site, site_url(site))
    if result["state"] != "moved":
        return JsonResponse({"success": False, "error": "The site no longer redirects: nothing to replace."}, status=409)
    try:
        config_manager.approve_domain(site, result["proposed_url"])
    except ValueError:
        logger.warning("Domain of %s not replaced: it has no published domain", site, exc_info=True)
        return JsonResponse({"success": False, "error": "This provider has no published domain to replace."}, status=400)

    forget_results()
    return JsonResponse({"success": True, "site": site, "url": result["proposed_url"], "host": result["final_host"]})


@require_http_methods(["GET"])
def registry_status(request: HttpRequest) -> JsonResponse:
    """Diagnostic endpoint: report what the GUI service registry currently knows."""
    from searchapp import api as gui_api_module

    api_dir = os.path.dirname(gui_api_module.__file__)
    static_stubs = sorted(
        f[:-3] for f in os.listdir(api_dir)
        if f.endswith(".py") and f not in ("base.py", "__init__.py")
    )

    services_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "VibraVid", "services")
    services_on_disk = []
    if os.path.isdir(services_dir):
        for entry in sorted(os.listdir(services_dir)):
            full = os.path.join(services_dir, entry)
            if entry.startswith("_") or entry.startswith("."):
                continue
            if os.path.isdir(full) and services_admin.is_service_dir(full):
                services_on_disk.append(entry.lower())

    loaded = sorted(gui_api_module.get_available_sites())
    missing_from_dropdown = sorted(set(services_on_disk) - set(loaded))

    return JsonResponse({
        "loaded_in_dropdown": loaded,
        "services_on_disk": services_on_disk,
        "static_gui_stubs": static_stubs,
        "missing_from_dropdown": missing_from_dropdown,
        "load_errors": gui_api_module.get_load_errors(),
        "db_dir": os.environ.get("DJANGO_DB_DIR", "<unset>"),
        "hint": (
            "If 'loaded_in_dropdown' contains fewer entries than "
            "'services_on_disk', check 'load_errors' "
            "to see why the others aren't loading."
        ),
    })


@require_http_methods(["GET"])
def site_cli_options_schema(request: HttpRequest) -> JsonResponse:
    """Describe the custom CLI options a given site's register_cli_args() exposes."""
    from ._shared import get_site_extra_args_schema, get_site_login_status

    site = (request.GET.get("site") or "").strip()
    if not site:
        return JsonResponse({"error": "Missing 'site' parameter"}, status=400)

    try:
        args = get_site_extra_args_schema(site)
        login = get_site_login_status(site)
    except Exception:
        logger.exception("Failed to load CLI options schema for site '%s'", site)
        return JsonResponse({"error": "Could not load the options for this site."}, status=500)

    return JsonResponse({"args": args, "login": login})


@require_http_methods(["POST"])
def reload_config(request: HttpRequest) -> JsonResponse:
    try:
        file_type = None
        if request.content_type and "application/json" in request.content_type:
            try:
                data = json.loads(request.body.decode("utf-8"))
                file_type = data.get("file_type")
            except Exception:
                file_type = None

        if file_type == "login":
            config_manager.reload_login_only()
            message = "Login reloaded"
        elif file_type == "config":
            config_manager.reload_config_only()
            message = "Config reloaded"
        else:
            config_manager.reload()
            message = "Config reloaded"
        return JsonResponse({
            "success": True,
            "message": message
        })
    except Exception:
        logger.exception("Config reload failed")
        return JsonResponse({"success": False, "error": "Could not reload: details in the logs."}, status=500)


@require_http_methods(["GET"])
def check_updates(request: HttpRequest) -> JsonResponse:
    """Return current and latest version info, with a 1-hour in-memory cache."""
    import urllib.request

    from VibraVid.utils.upload.update import _RELEASE_URL, auto_check_enabled
    from VibraVid.utils.upload.version import __version__

    if not auto_check_enabled():
        return JsonResponse({"disabled": True})

    cached = _update_check_cache
    if cached and time.monotonic() - cached.get("ts", 0) < _UPDATE_CHECK_TTL:
        return JsonResponse(cached["result"])

    try:
        req = urllib.request.Request(_RELEASE_URL, headers={"User-Agent": "VibraVid-update-check/1"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
        latest = data.get("tag_name", "").lstrip("v")
        html_url = data.get("html_url", "")
    except Exception as exc:
        logger.warning(f"Update check failed: {exc}")
        return JsonResponse({"error": "Could not check for updates."}, status=502)

    def _ver_tuple(v):
        try:
            return tuple(int(x) for x in v.split("."))
        except Exception:
            return (0,)

    update_available = _ver_tuple(latest) > _ver_tuple(__version__)
    result = {
        "current": __version__,
        "latest": latest,
        "update_available": update_available,
        "html_url": html_url,
    }
    _update_check_cache["ts"] = time.monotonic()
    _update_check_cache["result"] = result
    return JsonResponse(result)


@require_http_methods(["POST"])
def trigger_binaries_update(request: HttpRequest) -> JsonResponse:
    """Check FFmpeg, dovi_tool, MKVToolNix and Velora"""
    from VibraVid.utils.upload.update import check_all_binaries_update

    try:
        result = check_all_binaries_update()
    except Exception:
        logger.exception("Binaries update failed")
        return JsonResponse({"success": False, "message": "Could not update the binaries. Open the logs for details."}, status=500)

    return JsonResponse({"success": True, "results": result})


@require_http_methods(["GET"])
def dependencies_status(request: HttpRequest) -> JsonResponse:
    from VibraVid.setup.dependencies import dependency_report

    return JsonResponse({"dependencies": dependency_report()})


@require_http_methods(["POST"])
def install_dependency(request: HttpRequest) -> JsonResponse:
    from VibraVid.setup.dependencies import DEPENDENCY_GROUPS, manual_install_command
    from VibraVid.utils.upload import update

    try:
        name = str(json.loads(request.body.decode("utf-8")).get("name") or "")
    except (ValueError, UnicodeDecodeError, AttributeError):
        name = ""
    if name not in DEPENDENCY_GROUPS:
        return JsonResponse({"success": False, "error": "Unknown tool."}, status=400)

    try:
        installed = update.install_dependency(name)
    except Exception:
        logger.exception("Installation of %s failed", name)
        installed = False

    if installed:
        return JsonResponse({"success": True})
    return JsonResponse({"success": False, "command": manual_install_command(DEPENDENCY_GROUPS[name])})


@require_http_methods(["POST"])
@require_service_upload
def refresh_external_import(request: HttpRequest) -> JsonResponse:
    """Check the git sources of `imp_service` now, apply any newer commit and reload the services."""
    from VibraVid.services._base.site_loader import refresh_external_sources

    from .settings_view import _reload_service_registries

    try:
        results = refresh_external_sources()
        if any(r["updated"] for r in results):
            for err in _reload_service_registries([]):
                logger.warning("imp_service reload: %s", err)
    except Exception:
        logger.exception("External import refresh failed")
        return JsonResponse({"success": False, "message": "Could not refresh the external services. Open the logs for details."}, status=500)

    return JsonResponse({"success": True, "results": results})


@require_http_methods(["POST"])
def trigger_update(request: HttpRequest) -> JsonResponse:
    """Perform an in-app update appropriate to how VibraVid is running."""
    from ..self_update import perform_update

    try:
        result = perform_update()
    except Exception:
        logger.exception("Self-update failed")
        return JsonResponse({"success": False, "message": "The update failed. Open the logs for details."}, status=500)

    return JsonResponse(result)

__all__ = [
    'site_status',
    'apply_site_domain',
    'registry_status', 'site_cli_options_schema', 'reload_config',
    'check_updates', 'trigger_binaries_update', 'dependencies_status', 'install_dependency', 'refresh_external_import', 'trigger_update',
]
