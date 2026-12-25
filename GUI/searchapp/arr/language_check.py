# 12.11.26

import logging
import sys
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import Any, NamedTuple

import requests
from django.db import close_old_connections
from django.db.models import Max, Min

from VibraVid.core.utils.audio_selection import matches_audio_language

from . import manual_service
from .arr_service import _build_clients, _episode_has_aired, _load_arr_config

logger = logging.getLogger("ARR")

TARGET_LANGUAGE = "it"
INTERVAL_HOURS = (0, 1, 3, 6, 12, 24, 48)
INTERVAL_KEY = "language_check_interval_hours"

_run_lock = threading.Lock()
_progress: dict[str, Any] = {"done": 0, "total": 0, "finished_at": None}
_interval_changed = threading.Event()
_loop_lock = threading.Lock()
_loop_started = False

Scope = tuple[set[int] | None, set[int] | None]


class Target(NamedTuple):
    media_key: str
    title_key: str
    ids: dict[str, int]
    upcoming: bool = False


def movie_key(movie_id: int) -> str:
    return f"movie:{movie_id}"


def serie_key(series_id: int) -> str:
    return f"serie:{series_id}"


def episode_key(episode_id: int) -> str:
    return f"episode:{episode_id}"


def verdict_for(match: dict, match_name: str, audio_supported: bool, codes: list[str]) -> str:
    from ..models import ArrLanguageCheck

    unconfirmed_episode = match.get("upcoming") and match["episode"] is not None
    if not audio_supported and "(ITA)" in match_name.upper() and not unconfirmed_episode:
        return ArrLanguageCheck.Verdict.AVAILABLE
    if not audio_supported or not codes:
        return ArrLanguageCheck.Verdict.UNKNOWN
    if any(code and matches_audio_language([code], TARGET_LANGUAGE) for code in codes):
        return ArrLanguageCheck.Verdict.AVAILABLE
    return ArrLanguageCheck.Verdict.ABSENT


def record(
    media_key: str,
    title_key: str,
    verdict: str,
    codes: list[str],
    provider: str,
    source_url: str = "",
    upcoming: bool = False,
) -> None:
    from ..models import ArrLanguageCheck

    ArrLanguageCheck.objects.update_or_create(
        media_key=media_key,
        defaults={
            "title_key": title_key,
            "verdict": verdict,
            "languages": codes,
            "provider": provider or "",
            "source_url": source_url or "",
            "upcoming": upcoming,
        },
    )


def _check(movie_id: int | None = None, episode_id: int | None = None) -> tuple[str, list[str], str, str]:
    from searchapp.api import get_api
    from searchapp.api.base import Entries

    from ..models import ArrLanguageCheck

    match = manual_service.find_on_provider(movie_id=movie_id, episode_id=episode_id)
    payload, provider = match["payload"], match["provider"] or ""
    if not payload:
        return ArrLanguageCheck.Verdict.NOT_FOUND, [], provider, ""
    item = Entries(**{k: v for k, v in payload.items() if k in Entries.__dataclass_fields__})
    try:
        languages = get_api(provider).get_available_audio_languages(item, match["season"], match["episode"])
        supported = True
    except (NotImplementedError, AttributeError):
        languages, supported = [], False
    codes = [language.get("code", "") for language in languages]
    return verdict_for(match, item.name or "", supported, codes), codes, provider, match.get("url") or ""


def _has_unaired_episodes(season: dict) -> bool:
    stats = season.get("statistics") or {}
    listed, aired = stats.get("totalEpisodeCount", 0), stats.get("episodeCount", 0)
    return bool(season.get("seasonNumber") and season.get("monitored", True) and listed > aired)


def has_upcoming_episodes(series: dict) -> bool:
    if not series.get("monitored", True):
        return False
    aired = (series.get("statistics") or {}).get("episodeCount", 0)
    return bool(series.get("nextAiring") or not aired or any(map(_has_unaired_episodes, series.get("seasons") or [])))


def _movie_target(movie_id: int, upcoming: bool = False) -> Target:
    return Target(movie_key(movie_id), movie_key(movie_id), {"movie_id": movie_id}, upcoming)


def _episode_target(series_id: int, episode_id: int, upcoming: bool = False) -> Target:
    return Target(episode_key(episode_id), serie_key(series_id), {"episode_id": episode_id}, upcoming)


def _upcoming_episodes(sonarr, processor, series_ids: set[int] | None) -> Iterator[Target]:
    for series in sonarr.get_series():
        if not has_upcoming_episodes(series) or (series_ids is not None and series["id"] not in series_ids):
            continue
        for episode in sonarr.get_episodes_for_series(series["id"]):
            if episode.get("hasFile") or not episode.get("monitored", True) or _episode_has_aired(episode):
                continue
            if processor.allowed_by_tags(series["title"], series.get("tags", []), "sonarr", episode["seasonNumber"]):
                yield _episode_target(series["id"], episode["id"], upcoming=True)


def _upcoming_movies(radarr, processor, movie_ids: set[int] | None) -> Iterator[Target]:
    for movie in radarr.get_movies():
        if movie_ids is not None and movie["id"] not in movie_ids:
            continue
        if not movie.get("monitored", True) or not manual_service.is_upcoming_movie(movie):
            continue
        if processor.allowed_by_tags(movie["title"], movie.get("tags", []), "radarr"):
            yield _movie_target(movie["id"], upcoming=True)


def _clients_for(movie_ids: set[int] | None, series_ids: set[int] | None) -> tuple[dict, Any, Any]:
    cfg = _load_arr_config()
    sonarr, radarr = _build_clients(cfg)
    if not sonarr and not radarr:
        raise manual_service.ArrNotConfigured
    return (
        cfg,
        sonarr if series_ids is None or series_ids else None,
        radarr if movie_ids is None or movie_ids else None,
    )


def _upcoming_targets(movie_ids: set[int] | None, series_ids: set[int] | None) -> tuple[list[Target], bool]:
    cfg, sonarr, radarr = _clients_for(movie_ids, series_ids)
    processor = manual_service._processor(cfg, sonarr, radarr)
    targets: list[Target] = []
    complete = True
    for client, upcoming, ids in ((sonarr, _upcoming_episodes, series_ids), (radarr, _upcoming_movies, movie_ids)):
        if not client:
            continue
        try:
            targets.extend(upcoming(client, processor, ids))
        except requests.RequestException as exc:
            complete = False
            logger.warning("[language check] %s did not list its upcoming titles: %s", client.label, exc)
    return targets, complete


def _missing_targets(movie_ids: set[int] | None, series_ids: set[int] | None) -> list[Target]:
    items = manual_service._missing_items(*_clients_for(movie_ids, series_ids))
    targets = []
    for item in items:
        if item["content_type"] == "movie":
            if movie_ids is None or item["id"] in movie_ids:
                targets.append(_movie_target(item["id"]))
            continue
        if series_ids is not None and item["id"] not in series_ids:
            continue
        for season in item["seasons"]:
            for episode in season["episodes"]:
                targets.append(_episode_target(item["id"], episode["id"]))
    return targets


def _run(targets: list[Target], scope: Scope, with_upcoming: bool) -> None:
    from ..models import ArrLanguageCheck

    close_old_connections()
    _progress.update(done=0, total=len(targets), finished_at=None)
    all_upcoming_listed = False
    try:
        if with_upcoming:
            upcoming, all_upcoming_listed = _upcoming_targets(*scope)
            targets = list({target.media_key: target for target in upcoming + targets}.values())
            _progress["total"] = len(targets)
        for target in targets:
            try:
                verdict, codes, provider, source_url = _check(**target.ids)
            except Exception as exc:
                logger.warning("[language check] %s could not be checked: %s", target.media_key, exc)
                verdict, codes, provider, source_url = ArrLanguageCheck.Verdict.FAILED, [], "", ""
            record(target.media_key, target.title_key, verdict, codes, provider, source_url, upcoming=target.upcoming)
            _progress["done"] += 1
        stale = ArrLanguageCheck.objects.exclude(media_key__in=[target.media_key for target in targets])
        movie_ids, series_ids = scope
        if movie_ids is not None or series_ids is not None:
            titles = {movie_key(i) for i in movie_ids or ()} | {serie_key(i) for i in series_ids or ()}
            stale = stale.filter(title_key__in=titles)
        if not all_upcoming_listed:
            stale = stale.filter(upcoming=False)
        stale.delete()
        logger.info("[language check] %s item(s) checked for Italian audio", len(targets))
    finally:
        _progress["finished_at"] = time.time()
        close_old_connections()


def _run_and_release(targets: list[Target], scope: Scope, with_upcoming: bool) -> None:
    try:
        _run(targets, scope, with_upcoming)
    finally:
        _run_lock.release()


def start_check(movie_ids: set[int] | None = None, series_ids: set[int] | None = None) -> bool:
    if not _run_lock.acquire(blocking=False):
        return False
    try:
        scope = (movie_ids, series_ids)
        args = (_missing_targets(*scope), scope, True)
        threading.Thread(target=_run_and_release, args=args, daemon=True, name="ArrLanguageCheck").start()
    except BaseException:
        _run_lock.release()
        raise
    return True


def _summary(counts: Counter) -> dict[str, Any]:
    from ..models import ArrLanguageCheck

    total = sum(counts.values())
    available = counts[ArrLanguageCheck.Verdict.AVAILABLE]
    if available == total:
        tone, label = "good", "Italian audio"
    elif available:
        tone, label = "warn", "Italian audio"
    elif counts[ArrLanguageCheck.Verdict.ABSENT]:
        tone, label = "bad", "No Italian audio"
    elif counts[ArrLanguageCheck.Verdict.NOT_FOUND] == total:
        tone, label = "muted", "Not on any provider"
    else:
        tone, label = "muted", "Audio not verified"
    return {"tone": tone, "label": label, "count": f"{available}/{total}" if tone == "warn" else ""}


def title_summaries(only_upcoming: bool = False) -> dict[str, dict[str, Any]]:
    from ..models import ArrLanguageCheck

    counts: dict[str, Counter] = defaultdict(Counter)
    not_there_yet: dict[str, Counter] = defaultdict(Counter)
    links: dict[str, dict[str, str]] = defaultdict(dict)
    rows = ArrLanguageCheck.objects.order_by("media_key")
    if only_upcoming:
        rows = rows.filter(upcoming=True)
    for title_key, verdict, provider, source_url, upcoming in rows.values_list(
        "title_key", "verdict", "provider", "source_url", "upcoming"
    ):
        inconclusive = verdict not in (ArrLanguageCheck.Verdict.AVAILABLE, ArrLanguageCheck.Verdict.ABSENT)
        (not_there_yet if upcoming and inconclusive else counts)[title_key][verdict] += 1
        if source_url and not links[title_key]:
            links[title_key] = {"url": source_url, "provider": provider}
    return {title_key: {**_summary(verdicts), "source": links[title_key]} for title_key, verdicts in {**not_there_yet, **counts}.items()}


def interval_hours() -> int:
    try:
        value = int(_load_arr_config().get(INTERVAL_KEY) or 0)
    except (TypeError, ValueError):
        return 0
    return value if value in INTERVAL_HOURS else 0


def set_interval_hours(value: int) -> None:
    from VibraVid.utils import config_manager

    # Only this key, merged into the file on disk; raises OSError when the file cannot be written.
    config_manager.patch_file("config", {"ARR": {INTERVAL_KEY: value}})
    _interval_changed.set()


def _checked_at(aggregate, **filters) -> float | None:
    from ..models import ArrLanguageCheck

    value = ArrLanguageCheck.objects.filter(**filters).aggregate(value=aggregate("checked_at"))["value"]
    return value.timestamp() if value else None


def check_status() -> dict[str, Any]:
    finished = _progress["finished_at"] or _checked_at(Max)
    return {
        "running": _run_lock.locked(),
        "done": _progress["done"],
        "total": _progress["total"],
        "last_checked": int(finished) if finished else None,
        "interval_hours": interval_hours(),
        "titles": title_summaries(),
    }


def run_scheduled_check() -> None:
    if not _run_lock.acquire(blocking=False):
        return
    try:
        targets = _missing_targets(None, None)
    except manual_service.ArrNotConfigured:
        _run_lock.release()
        return
    except requests.RequestException as exc:
        logger.warning("[language check] Sonarr or Radarr did not answer: %s", exc)
        _run_lock.release()
        return
    _run_and_release(targets, (None, None), with_upcoming=False)


def _loop() -> None:
    last_attempt = 0.0
    while True:
        wait = None
        try:
            hours = interval_hours()
            if hours:
                close_old_connections()
                wait = max(last_attempt, _checked_at(Min, upcoming=False) or 0) + hours * 3600 - time.time()
                if wait <= 0:
                    last_attempt = time.time()
                    run_scheduled_check()
                    continue
        except Exception:
            logger.exception("[language check] Scheduled check failed")
            last_attempt = time.time()
        _interval_changed.clear()
        _interval_changed.wait(3600 if wait is None else min(max(wait, 60), 3600))


def start_language_check_loop() -> None:
    global _loop_started
    if not any(cmd in sys.argv for cmd in ("runserver", "runserver_plus")):
        return
    with _loop_lock:
        if _loop_started:
            return
        _loop_started = True
    threading.Thread(target=_loop, daemon=True, name="ArrLanguageCheckLoop").start()
