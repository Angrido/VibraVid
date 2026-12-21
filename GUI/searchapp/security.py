# 01.11.26

import hmac
import ipaddress
import logging
import os
import threading
import time
from functools import wraps

from django.http import JsonResponse

logger = logging.getLogger(__name__)

SESSION_KEY = "vibravid_authenticated"

# Machine-to-machine entry points that carry their own secret/key (see api_bot, api_remote, arr views).
EXEMPT_PREFIXES = (
    "/static/",
    "/login/",
    "/api/arr/webhook/",
    "/api/remote/",
)

# Used by the Telegram sidecar, which authenticates with X-VibraVid-Token instead of a session.
BOT_TOKEN_PATHS = ("/api/get-downloads/", "/api/bot/")


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _env_flag(name: str) -> bool:
    return _env(name).lower() in {"1", "true", "yes", "on"}


def gui_auth_enabled() -> bool:
    return bool(_env("VIBRAVID_USERNAME") and os.environ.get("VIBRAVID_PASSWORD"))


def client_address(request) -> str:
    if _env_flag("TRUST_X_FORWARDED_FOR"):
        forwarded = request.headers.get("X-Forwarded-For", "").rsplit(",", 1)[-1].strip()
        if forwarded.startswith("["):
            forwarded = forwarded[1:].partition("]")[0]
        elif forwarded.count(":") == 1:
            forwarded = forwarded.partition(":")[0]
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            logger.debug("X-Forwarded-For without a valid address")
    return request.META.get("REMOTE_ADDR", "")


def service_upload_allowed() -> bool:
    return _env_flag("VIBRAVID_ALLOW_SERVICE_UPLOAD")


LOCAL_NAME_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")


def is_local_host(host: str) -> bool:
    host = host.strip("[]").rstrip(".").lower()
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return "." not in host or host.endswith(LOCAL_NAME_SUFFIXES)


def foreign_host_blocked(host: str) -> bool:
    return not _env("ALLOWED_HOSTS") and not gui_auth_enabled() and not is_local_host(host)


def check_credentials(username: str, password: str) -> bool:
    expected_user = _env("VIBRAVID_USERNAME")
    expected_password = os.environ.get("VIBRAVID_PASSWORD") or ""
    # Evaluate both comparisons so the response time does not reveal which one failed.
    user_ok = hmac.compare_digest((username or "").encode(), expected_user.encode())
    password_ok = hmac.compare_digest((password or "").encode(), expected_password.encode())
    return bool(expected_user and expected_password and user_ok and password_ok)


def login_fingerprint() -> str:
    from django.utils.crypto import salted_hmac

    credentials = f"{_env('VIBRAVID_USERNAME')}\0{os.environ.get('VIBRAVID_PASSWORD') or ''}"
    return salted_hmac("vibravid.login", credentials).hexdigest()


def session_authenticated(session) -> bool:
    stored = session.get(SESSION_KEY)
    return isinstance(stored, str) and hmac.compare_digest(stored, login_fingerprint())


def bot_token_valid(request) -> bool:
    secret = _env("VIBRAVID_BOT_SECRET")
    supplied = request.headers.get("X-VibraVid-Token", "")
    return bool(secret and supplied and hmac.compare_digest(supplied.encode(), secret.encode()))


def could_be_forged_by_another_site(request) -> bool:
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return True
    return request.method == "POST" and request.content_type != "application/json"


def webhook_token_valid(request, expected: str) -> bool:
    if not expected:
        return not gui_auth_enabled() and not could_be_forged_by_another_site(request)
    supplied = request.headers.get("X-Webhook-Token", "")
    return hmac.compare_digest(supplied.encode(), expected.encode())


class LoginThrottle:
    """Per-address brake on failed logins (in memory, resets on restart)."""

    MAX_FAILURES = 5
    WINDOW_SECONDS = 300

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _recent(self, address: str) -> list[float]:
        cutoff = time.monotonic() - self.WINDOW_SECONDS
        recent = [stamp for stamp in self._failures.get(address, []) if stamp > cutoff]
        self._failures[address] = recent
        return recent

    def is_blocked(self, address: str) -> bool:
        with self._lock:
            return len(self._recent(address)) >= self.MAX_FAILURES

    def record_failure(self, address: str) -> None:
        with self._lock:
            for known in list(self._failures):
                if not self._recent(known):
                    del self._failures[known]
            self._recent(address).append(time.monotonic())

    def reset(self, address: str) -> None:
        with self._lock:
            self._failures.pop(address, None)


login_throttle = LoginThrottle()


def log_startup_warning() -> None:
    if not gui_auth_enabled():
        logger.warning(
            "GUI login is disabled: anyone who can reach this port controls the app. "
            "Set VIBRAVID_USERNAME and VIBRAVID_PASSWORD to require a login."
        )


def require_service_upload(view):
    """Refuse the view unless ``VIBRAVID_ALLOW_SERVICE_UPLOAD`` is on (it installs/executes code)."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not service_upload_allowed():
            return JsonResponse({
                "success": False,
                "error": "Disabled: installing or importing provider code can run arbitrary code on the "
                         "server. Set VIBRAVID_ALLOW_SERVICE_UPLOAD=1 to enable it.",
            }, status=403)
        return view(request, *args, **kwargs)

    return wrapper
