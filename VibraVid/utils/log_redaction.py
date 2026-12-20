# 20.12.26

from typing import Any
from urllib.parse import urlsplit

_SECRET_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "x-api-key"})


def redact_url(url: str | None) -> str:
    if not url:
        return "none"
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return "[redacted URL]"
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        return f"{parsed.scheme.lower()}://{host}"
    except (TypeError, ValueError):
        return "[redacted URL]"


def header_names(headers: dict[str, Any] | None) -> str:
    if not headers:
        return ""
    keys = [str(k) for k in headers if str(k).strip()]
    filtered = [k for k in keys if k.lower() not in _SECRET_HEADERS]
    return ",".join(sorted(filtered))
