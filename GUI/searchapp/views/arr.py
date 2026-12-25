# 06.06.25

import json
import logging
import re
import threading
import time

from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .. import security
from ..models import ArrMediaRequest, ArrProcessingQueue
from ._shared import _is_recent_webhook, _mark_native_webhook_seen

logger = logging.getLogger(__name__)

QUEUE_KEY = re.compile(r"radarr_\d+|sonarr_\d+_s\d+_e\d+")
MAX_QUEUE_KEYS = 500


def _json_object(request: HttpRequest) -> dict | None:
    """The request body as a JSON object, or None: the webhook code reads it with .get(), so `[]` or `3` must not get that far."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _json_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _json_list(value) -> list:
    return value if isinstance(value, list) else []


def _reject_bad_token(request: HttpRequest, cfg: dict, section: str, source_tag: str) -> JsonResponse | None:
    if security.webhook_token_valid(request, _json_dict(cfg.get(section)).get("webhook_secret", "")):
        return None
    logger.warning(f"[{source_tag} WEBHOOK] Missing or invalid webhook token")
    return JsonResponse({"status": "error", "message": "Invalid webhook token"}, status=403)


def _manual_mode_response(source_tag: str) -> JsonResponse:
    logger.info(f"[{source_tag} WEBHOOK] Automatic downloads are off, nothing will be downloaded")
    return JsonResponse({"status": "manual", "message": "Automatic downloads are off in VibraVid"}, status=200)


@require_http_methods(["GET"])
def arr_stack(request: HttpRequest) -> HttpResponse:
    """Display VibraVid's internal queue for media accepted from ARR."""
    from ..arr.arr_service import _load_arr_config, automatic_downloads_enabled

    cfg = _load_arr_config()
    status_filter = request.GET.get("status", "all")
    source_filter = request.GET.get("source", "all")
    sync_filter = request.GET.get("sync", "all")
    query = request.GET.get("q", "").strip()

    queue_entries = ArrProcessingQueue.objects.select_related("media_request").order_by("-enqueued_at")
    if status_filter != "all":
        queue_entries = queue_entries.filter(media_request__status=status_filter)
    if source_filter != "all":
        queue_entries = queue_entries.filter(media_request__arr_source=source_filter)
    if sync_filter != "all":
        queue_entries = queue_entries.filter(media_request__sync_source=sync_filter)
    if query:
        queue_entries = queue_entries.filter(
            Q(media_request__title__icontains=query)
            | Q(dedup_key__icontains=query)
            | Q(media_request__provider__icontains=query)
            | Q(media_request__tmdb_id__icontains=query)
            | Q(media_request__imdb_id__icontains=query)
            | Q(media_request__tvdb_id__icontains=query)
        )

    status_counts = {
        status: ArrMediaRequest.objects.filter(status=status).count()
        for status, _ in ArrMediaRequest.Status.choices
    }
    active_count = ArrProcessingQueue.objects.filter(completed_at__isnull=True).count()
    total_count = ArrProcessingQueue.objects.count()
    filtered_count = queue_entries.count()

    return render(request, "searchapp/cinema_arr.html", {
        "nav_active": "arr",
        "arr_enabled": cfg.get("enabled", False),
        "polling_enabled": cfg.get("enable_polling", False),
        "auto_download": automatic_downloads_enabled(cfg),
        "entries": queue_entries[:300],
        "shown_count": min(filtered_count, 300),
        "filtered_count": filtered_count,
        "total_count": total_count,
        "active_count": active_count,
        "status_counts": status_counts,
        "status_choices": ArrMediaRequest.Status.choices,
        "sync_choices": ArrMediaRequest.SyncSource.choices,
        "filters": {
            "q": request.GET.get("q", "").strip(),
            "status": request.GET.get("status", "all"),
            "source": request.GET.get("source", "all"),
            "sync": request.GET.get("sync", "all"),
        },
    })


@csrf_exempt
@require_http_methods(["POST"])
def seerr_webhook(request: HttpRequest) -> JsonResponse:
    """
    Seerr/Overseerr webhook endpoint.
    POST /api/arr/webhook/seerr/

    Validates X-Webhook-Token, logs the event, and triggers immediate sync.
    """
    try:
        from ..arr.arr_service import _load_arr_config, automatic_downloads_enabled, trigger_webhook_sync
        from ..models import ArrWebhookEvent

        # ── Log incoming request ──
        logger.info("=" * 60)
        logger.info("[SEERR WEBHOOK] Received request")
        logger.info(f"[SEERR WEBHOOK] Method: {request.method}")
        logger.info(f"[SEERR WEBHOOK] Content-Type: {request.content_type}")
        logger.info("[SEERR WEBHOOK] Request body size: %d bytes", len(request.body))
        logger.info("=" * 60)

        cfg = _load_arr_config()
        rejected = _reject_bad_token(request, cfg, "seerr", "SEERR")
        if rejected:
            return rejected

        logger.info(f"[SEERR WEBHOOK] ARR enabled: {cfg.get('enabled')}")
        logger.info(f"[SEERR WEBHOOK] Seerr webhook enabled: {cfg.get('enable_seerr_webhook')}")

        if not cfg.get("enabled"):
            logger.warning("[SEERR WEBHOOK] ARR services are disabled, ignoring webhook")
            return JsonResponse({"status": "disabled", "message": "ARR services are disabled"}, status=200)

        if not cfg.get("enable_seerr_webhook"):
            logger.warning("[SEERR WEBHOOK] Seerr webhook is disabled, ignoring")
            return JsonResponse({"status": "disabled", "message": "Seerr webhook is disabled"}, status=200)

        if not automatic_downloads_enabled(cfg):
            return _manual_mode_response("SEERR")

        # Parse payload
        payload = _json_object(request)
        if payload is None:
            logger.error("[SEERR WEBHOOK] Invalid JSON in request body")
            return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)

        # Detect event type
        notification_type = str(payload.get("notification_type") or "").upper()
        logger.info(f"[SEERR WEBHOOK] notification_type: {notification_type}")

        # Accept multiple variants: MEDIA_APPROVED, MEDIA_AUTO_APPROVED, MEDIA_PENDING, TEST_NOTIFICATION
        if notification_type in ("MEDIA_APPROVED", "MEDIA_AUTO_APPROVED", "MEDIA_PENDING", "TEST_NOTIFICATION"):
            event_type = notification_type
        else:
            event_type = "UNKNOWN"
            logger.warning(f"[SEERR WEBHOOK] Unknown notification_type: {notification_type}")

        # Log the event
        media = _json_dict(payload.get("media"))
        media_type = str(media.get("media_type", "")).lower() or None
        tmdb_id = media.get("tmdbId")
        tmdb_id_str = str(tmdb_id) if tmdb_id is not None else None

        webhook_event = ArrWebhookEvent.objects.create(
            event_type=event_type,
            source="seerr",
            media_type=media_type,
            tmdb_id=tmdb_id_str,
            raw_payload=payload,
            processed=False,
        )
        logger.info(f"[SEERR WEBHOOK] Created ArrWebhookEvent id={webhook_event.id}, event_type={event_type}")

        # Handle test notification
        if event_type == "TEST_NOTIFICATION":
            webhook_event.processed = True
            webhook_event.save(update_fields=["processed"])
            webhook_event.event_type = "TEST"
            webhook_event.save(update_fields=["event_type"])
            logger.info("[SEERR WEBHOOK] Test notification processed successfully")
            return JsonResponse({"status": "ok", "message": "Test notification received"})

        # Handle media events
        if event_type in ("MEDIA_APPROVED", "MEDIA_AUTO_APPROVED", "MEDIA_PENDING"):
            logger.info(f"[SEERR WEBHOOK] Media: {media.get('title')} (tmdbId={media.get('tmdbId')}, type={media.get('media_type')})")
            webhook_priority_enabled = cfg.get("webhook_priority_enabled", True)
            native_window = int(cfg.get("native_webhook_priority_window_seconds", 120))
            fallback_delay = int(cfg.get("seerr_fallback_delay_seconds", 20))

            def _async_sync():
                try:
                    from django.db import close_old_connections
                    close_old_connections()

                    if webhook_priority_enabled and tmdb_id_str and media_type in {"tv", "movie"}:
                        preferred_source = "sonarr" if media_type == "tv" else "radarr"
                        if _is_recent_webhook(tmdb_id_str, source=preferred_source, window_seconds=native_window, touch=False):
                            webhook_event.processed = True
                            webhook_event.ignored_by_priority = True
                            webhook_event.save(update_fields=["processed", "ignored_by_priority"])
                            logger.info(
                                f"[SEERR WEBHOOK ASYNC] Skipped by priority; native {preferred_source} webhook already handled tmdbId={tmdb_id_str}"
                            )
                            return

                        if fallback_delay > 0:
                            time.sleep(fallback_delay)
                            if _is_recent_webhook(tmdb_id_str, source=preferred_source, window_seconds=native_window, touch=False):
                                webhook_event.processed = True
                                webhook_event.ignored_by_priority = True
                                webhook_event.save(update_fields=["processed", "ignored_by_priority"])
                                logger.info(
                                    f"[SEERR WEBHOOK ASYNC] Skipped after fallback delay; native {preferred_source} webhook arrived for tmdbId={tmdb_id_str}"
                                )
                                return

                    logger.info(f"[SEERR WEBHOOK ASYNC] Starting sync for event {webhook_event.id}")
                    count = trigger_webhook_sync(payload)
                    webhook_event.processed = True
                    webhook_event.save(update_fields=["processed"])
                    logger.info(f"[SEERR WEBHOOK ASYNC] Sync complete: {count} items enqueued")
                except Exception as exc:
                    webhook_event.error = str(exc)
                    webhook_event.save(update_fields=["error"])
                    logger.error(f"[SEERR WEBHOOK ASYNC] Sync error: {exc}", exc_info=True)

            threading.Thread(target=_async_sync, daemon=True).start()
            logger.info(f"[SEERR WEBHOOK] Started async sync thread for {event_type}")
            return JsonResponse({"status": "ok", "message": f"Processing {event_type}"})

        logger.info(f"[SEERR WEBHOOK] Event {event_type} acknowledged but not processed")
        return JsonResponse({"status": "ok", "message": f"Event {event_type} acknowledged"})

    except Exception as exc:
        logger.error(f"[SEERR WEBHOOK] Unexpected error: {exc}", exc_info=True)
        return JsonResponse({"status": "error", "message": "The webhook could not be processed."}, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def sonarr_webhook(request: HttpRequest) -> JsonResponse:
    """
    Sonarr native webhook endpoint.
    POST /api/arr/webhook/sonarr/

    Validates X-Webhook-Token, logs the event, and triggers immediate targeted sync.
    """
    try:
        from ..arr.arr_service import (
            _load_arr_config,
            _series_tmdb_id,
            automatic_downloads_enabled,
            trigger_sonarr_webhook_sync,
        )
        from ..models import ArrWebhookEvent

        # ── Log incoming request ──
        logger.info("=" * 60)
        logger.info("[SONARR WEBHOOK] Received request")
        logger.info("[SONARR WEBHOOK] Request body size: %d bytes", len(request.body))
        logger.info("=" * 60)

        cfg = _load_arr_config()
        rejected = _reject_bad_token(request, cfg, "sonarr_webhook", "SONARR")
        if rejected:
            return rejected

        logger.info(f"[SONARR WEBHOOK] ARR enabled: {cfg.get('enabled')}")
        logger.info(f"[SONARR WEBHOOK] Sonarr webhook enabled: {cfg.get('enable_sonarr_webhook')}")

        if not cfg.get("enabled"):
            logger.warning("[SONARR WEBHOOK] ARR services are disabled, ignoring")
            return JsonResponse({"status": "disabled", "message": "ARR services are disabled"}, status=200)

        if not cfg.get("enable_sonarr_webhook"):
            logger.warning("[SONARR WEBHOOK] Sonarr webhook is disabled, ignoring")
            return JsonResponse({"status": "disabled", "message": "Sonarr webhook is disabled"}, status=200)

        if not automatic_downloads_enabled(cfg):
            return _manual_mode_response("SONARR")

        payload = _json_object(request)
        if payload is None:
            logger.error("[SONARR WEBHOOK] Invalid JSON in request body")
            return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)

        event_type = str(payload.get("eventType") or "UNKNOWN").upper()
        logger.info(f"[SONARR WEBHOOK] eventType: {event_type}")

        series_data = _json_dict(payload.get("series"))
        # Keep the request thread network-free. A TVDB-only payload is resolved
        # to TMDB in the async worker below; never store tvdbId as a tmdbId.
        tmdb_id = series_data.get("tmdbId")
        tmdb_id_str = str(tmdb_id) if tmdb_id is not None else None
        _mark_native_webhook_seen(tmdb_id_str, "sonarr")

        webhook_event = ArrWebhookEvent.objects.create(
            event_type=event_type,
            source="sonarr",
            media_type="tv",
            tmdb_id=tmdb_id_str,
            arr_item_id=series_data.get("id"),
            raw_payload=payload,
            processed=False,
        )
        logger.info(f"[SONARR WEBHOOK] Created ArrWebhookEvent id={webhook_event.id}")

        if event_type == "TEST":
            logger.info("[SONARR WEBHOOK TEST] Test notification received")
            webhook_event.processed = True
            webhook_event.save(update_fields=["processed"])
            return JsonResponse({
                "status": "ok",
                "message": "Test notification received",
                "payload_preview": payload,
            })

        # Handle events that should trigger sync
        # - DOWNLOAD/GRAB: Sonarr has downloaded episodes -> sync those episodes
        # - SeriesAdd: Series was added to Sonarr (usually after Seerr approval) -> sync missing episodes
        # - EpisodeFileDelete: a file was removed (trigger documented in arr.md) -> sync missing episodes
        if event_type in ("DOWNLOAD", "GRAB", "SERIESADD", "EPISODEFILEDELETE"):
            episodes = _json_list(payload.get("episodes"))
            logger.info(f"[SONARR WEBHOOK] Series: {series_data.get('title')} (id={series_data.get('id')})")
            logger.info(f"[SONARR WEBHOOK] Episodes count: {len(episodes)}")
            logger.info(f"[SONARR WEBHOOK] Triggering sync for event {event_type}")

            def _async_sync():
                try:
                    from django.db import close_old_connections
                    close_old_connections()
                    resolved_tmdb_id = _series_tmdb_id(series_data)
                    if resolved_tmdb_id:
                        resolved_tmdb_id = str(resolved_tmdb_id)
                        # Avoid resolving the same TVDB id again inside the
                        # targeted sync and make native-webhook priority work
                        # with Sonarr payloads that omit tmdbId.
                        series_data["tmdbId"] = resolved_tmdb_id
                        _mark_native_webhook_seen(resolved_tmdb_id, "sonarr")
                        if webhook_event.tmdb_id != resolved_tmdb_id:
                            webhook_event.tmdb_id = resolved_tmdb_id
                            webhook_event.save(update_fields=["tmdb_id"])
                    logger.info(f"[SONARR WEBHOOK ASYNC] Starting sync for event {webhook_event.id} (type={event_type})")
                    if event_type == "SERIESADD":
                        # For SeriesAdd, use trigger_sonarr_webhook_sync which is
                        # designed for Sonarr native webhooks and can find the series by ID
                        count = trigger_sonarr_webhook_sync(payload)
                    else:
                        count = trigger_sonarr_webhook_sync(payload)
                    webhook_event.processed = True
                    webhook_event.save(update_fields=["processed"])
                    logger.info(f"[SONARR WEBHOOK ASYNC] Sync complete: {count} items enqueued")
                except Exception as exc:
                    webhook_event.error = str(exc)
                    webhook_event.save(update_fields=["error"])
                    logger.error(f"[SONARR WEBHOOK ASYNC] Sync error: {exc}", exc_info=True)

            threading.Thread(target=_async_sync, daemon=True).start()
            logger.info(f"[SONARR WEBHOOK] Started async sync thread for {event_type}")
            return JsonResponse({"status": "ok", "message": f"Processing Sonarr event {event_type}"})

        elif event_type == "SERIESDELETE":
            logger.info("[SONARR WEBHOOK] Series deleted event ignored (no sync needed)")
            webhook_event.processed = True
            webhook_event.save(update_fields=["processed"])
            return JsonResponse({"status": "ok", "message": "SeriesDelete acknowledged, no action needed"})

        logger.info(f"[SONARR WEBHOOK] Event {event_type} acknowledged but not processed")
        return JsonResponse({"status": "ok", "message": f"Event {event_type} acknowledged"})

    except Exception as exc:
        logger.error(f"[SONARR WEBHOOK] Unexpected error: {exc}", exc_info=True)
        return JsonResponse({"status": "error", "message": "The webhook could not be processed."}, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def radarr_webhook(request: HttpRequest) -> JsonResponse:
    """
    Radarr native webhook endpoint.
    POST /api/arr/webhook/radarr/

    Validates X-Webhook-Token, logs the event, and triggers immediate targeted sync.
    """
    try:
        from ..arr.arr_service import _load_arr_config, automatic_downloads_enabled, trigger_radarr_webhook_sync
        from ..models import ArrWebhookEvent

        # ── Log incoming request ──
        logger.info("=" * 60)
        logger.info("[RADARR WEBHOOK] Received request")
        logger.info("[RADARR WEBHOOK] Request body size: %d bytes", len(request.body))
        logger.info("=" * 60)

        cfg = _load_arr_config()
        rejected = _reject_bad_token(request, cfg, "radarr_webhook", "RADARR")
        if rejected:
            return rejected

        logger.info(f"[RADARR WEBHOOK] ARR enabled: {cfg.get('enabled')}")
        logger.info(f"[RADARR WEBHOOK] Radarr webhook enabled: {cfg.get('enable_radarr_webhook')}")

        if not cfg.get("enabled"):
            logger.warning("[RADARR WEBHOOK] ARR services are disabled, ignoring")
            return JsonResponse({"status": "disabled", "message": "ARR services are disabled"}, status=200)

        if not cfg.get("enable_radarr_webhook"):
            logger.warning("[RADARR WEBHOOK] Radarr webhook is disabled, ignoring")
            return JsonResponse({"status": "disabled", "message": "Radarr webhook is disabled"}, status=200)

        if not automatic_downloads_enabled(cfg):
            return _manual_mode_response("RADARR")

        payload = _json_object(request)
        if payload is None:
            logger.error("[RADARR WEBHOOK] Invalid JSON in request body")
            return JsonResponse({"status": "error", "message": "Invalid JSON"}, status=400)

        event_type = str(payload.get("eventType") or "UNKNOWN").upper()
        logger.info(f"[RADARR WEBHOOK] eventType: {event_type}")

        movie_data = _json_dict(payload.get("movie"))
        tmdb_id = movie_data.get("tmdbId")
        tmdb_id_str = str(tmdb_id) if tmdb_id is not None else None
        _mark_native_webhook_seen(tmdb_id_str, "radarr")

        webhook_event = ArrWebhookEvent.objects.create(
            event_type=event_type,
            source="radarr",
            media_type="movie",
            tmdb_id=tmdb_id_str,
            arr_item_id=movie_data.get("id"),
            raw_payload=payload,
            processed=False,
        )
        logger.info(f"[RADARR WEBHOOK] Created ArrWebhookEvent id={webhook_event.id}")

        if event_type == "TEST":
            logger.info("[RADARR WEBHOOK TEST] Test notification received")
            webhook_event.processed = True
            webhook_event.save(update_fields=["processed"])
            return JsonResponse({
                "status": "ok",
                "message": "Test notification received",
                "payload_preview": payload,
            })

        logger.info(f"[RADARR WEBHOOK] Movie: {movie_data.get('title')} (id={movie_data.get('id')})")

        def _async_sync():
            try:
                from django.db import close_old_connections
                close_old_connections()
                logger.info(f"[RADARR WEBHOOK ASYNC] Starting sync for event {webhook_event.id}")
                count = trigger_radarr_webhook_sync(payload)
                webhook_event.processed = True
                webhook_event.save(update_fields=["processed"])
                logger.info(f"[RADARR WEBHOOK ASYNC] Sync complete: {count} items enqueued")
            except Exception as exc:
                webhook_event.error = str(exc)
                webhook_event.save(update_fields=["error"])
                logger.error(f"[RADARR WEBHOOK ASYNC] Sync error: {exc}", exc_info=True)

        threading.Thread(target=_async_sync, daemon=True).start()
        logger.info(f"[RADARR WEBHOOK] Started async sync thread for {event_type}")
        return JsonResponse({"status": "ok", "message": f"Processing Radarr event {event_type}"})

    except Exception as exc:
        logger.error(f"[RADARR WEBHOOK] Unexpected error: {exc}", exc_info=True)
        return JsonResponse({"status": "error", "message": "The webhook could not be processed."}, status=500)


@require_http_methods(["GET"])
def arr_status(request: HttpRequest) -> JsonResponse:
    """
    ARR status endpoint.
    GET /api/arr/status/

    Returns current ARR configuration state and recent activity.
    """
    try:
        from ..arr.arr_service import _load_arr_config, automatic_downloads_enabled
        from ..models import ArrMediaRequest, ArrWebhookEvent

        cfg = _load_arr_config()

        # Recent counts
        pending_count = ArrMediaRequest.objects.filter(status="pending").count()
        downloading_count = ArrMediaRequest.objects.filter(status="downloading").count()
        completed_count = ArrMediaRequest.objects.filter(status="completed").count()
        failed_count = ArrMediaRequest.objects.filter(status="failed").count()
        webhook_count = ArrWebhookEvent.objects.count()

        # Latest test payloads per source
        def _latest_test(source_hint):
            qs = ArrWebhookEvent.objects.filter(
                event_type__iexact="test"
            ).order_by("-id")[:20]
            for ev in qs:
                p = ev.raw_payload or {}
                if source_hint == "sonarr" and "series" in p:
                    return p
                if source_hint == "radarr" and "movie" in p:
                    return p
                if source_hint == "seerr" and "notification_type" in p:
                    return p
            return None

        return JsonResponse({
            "enabled": cfg.get("enabled", False),
            "auto_download": automatic_downloads_enabled(cfg),
            "polling_enabled": cfg.get("enable_polling", False),
            "webhook_enabled": cfg.get("enable_seerr_webhook", False),
            "sonarr_webhook_enabled": cfg.get("enable_sonarr_webhook", False),
            "radarr_webhook_enabled": cfg.get("enable_radarr_webhook", False),
            "max_concurrent_downloads": cfg.get("max_concurrent_downloads", 1),
            "webhook_priority_enabled": cfg.get("webhook_priority_enabled", True),
            "native_webhook_priority_window_seconds": cfg.get("native_webhook_priority_window_seconds", 120),
            "seerr_fallback_delay_seconds": cfg.get("seerr_fallback_delay_seconds", 20),
            "polling_interval": cfg.get("polling_interval", 300),
            "full_resync_interval": cfg.get("full_resync_interval", 21600),
            "sonarr_configured": bool(cfg.get("sonarr", {}).get("url")),
            "radarr_configured": bool(cfg.get("radarr", {}).get("url")),
            "last_sonarr_test_payload": _latest_test("sonarr"),
            "last_radarr_test_payload": _latest_test("radarr"),
            "last_seerr_test_payload": _latest_test("seerr"),
            "stats": {
                "pending": pending_count,
                "downloading": downloading_count,
                "completed": completed_count,
                "failed": failed_count,
                "total_webhooks": webhook_count,
            },
        })
    except Exception:
        logger.exception("Could not read the ARR status")
        return JsonResponse({"status": "error", "message": "Could not read the ARR status."}, status=500)


@require_http_methods(["POST"])
def arr_trigger_sync(request: HttpRequest) -> JsonResponse:
    """
    Manually trigger ARR sync.
    POST /api/arr/trigger-sync/
    """
    try:
        from ..arr.arr_service import _load_arr_config, automatic_downloads_enabled, trigger_polling_sync

        cfg = _load_arr_config()
        if not cfg.get("enabled"):
            return JsonResponse({"status": "disabled", "message": "ARR services are disabled"})
        if not automatic_downloads_enabled(cfg):
            return JsonResponse({
                "status": "disabled",
                "message": "Automatic downloads are off. Pick what to download from Missing from library.",
            })

        def _async_sync():
            try:
                from django.db import close_old_connections
                close_old_connections()
                count = trigger_polling_sync(full_resync=True, manual=True)
                logger.info("Manual sync complete: %d items enqueued", count)
            except Exception as exc:
                logger.exception("Manual sync error: %s", exc)

        threading.Thread(target=_async_sync, daemon=True).start()
        return JsonResponse({"status": "ok", "message": "Sync triggered in background"})

    except Exception:
        logger.exception("Could not start the ARR sync")
        return JsonResponse({"status": "error", "message": "Could not start the sync."}, status=500)


@require_http_methods(["POST"])
def arr_delete_request(request: HttpRequest, queue_id: int) -> JsonResponse:
    """
    Remove an ARR queue entry and its media request.
    POST /api/arr/queue/<queue_id>/delete/
    """
    try:
        with transaction.atomic():
            queue_entry = (
                ArrProcessingQueue.objects
                .select_for_update()
                .select_related("media_request")
                .get(pk=queue_id)
            )

            # A running worker would otherwise race with the next sync and
            # download the same item twice.
            if queue_entry.started_at and not queue_entry.completed_at:
                return JsonResponse(
                    {"status": "error", "message": "Download in progress, wait for it to finish"},
                    status=409,
                )

            media_request = queue_entry.media_request
            media_request_id = media_request.id

            # The queue row goes with it through on_delete=CASCADE.
            media_request.delete()

        logger.info(
            "Deleted ARR queue entry %s (media request %s): %s",
            queue_id, media_request_id, media_request.title,
        )
        return JsonResponse({"status": "ok", "message": "ARR request deleted"})

    except ArrProcessingQueue.DoesNotExist:
        return JsonResponse({"status": "error", "message": "ARR queue entry not found"}, status=404)

    except Exception as exc:
        logger.exception("Failed to delete ARR queue entry %s: %s", queue_id, exc)
        return JsonResponse({"status": "error", "message": "Could not delete ARR request"}, status=500)


def _json_body(request: HttpRequest) -> dict:
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return body if isinstance(body, dict) else {}


def _int_ids(values) -> set[int]:
    if not isinstance(values, list):
        return set()
    return {value for value in values if isinstance(value, int) and not isinstance(value, bool) and value > 0}


@require_http_methods(["GET"])
def arr_missing(request: HttpRequest) -> HttpResponse:
    from ..arr.manual_service import scan_missing

    try:
        scan = scan_missing()
        scan_failed = False
    except Exception:
        logger.exception("Missing library scan failed")
        scan, scan_failed = {"configured": True, "problems": {}, "series": [], "movies": [], "episode_total": 0}, True
    return render(request, "searchapp/cinema_arr_missing.html", {"nav_active": "arr", "scan_failed": scan_failed, **scan})


def _start_selected(movie_ids: set[int], episode_ids: set[int]) -> dict | JsonResponse:
    from ..arr.manual_service import ArrNotConfigured, start_selected_downloads

    try:
        return start_selected_downloads(movie_ids, episode_ids)
    except ArrNotConfigured:
        return JsonResponse({"status": "error", "message": "Sonarr and Radarr are not configured."}, status=400)
    except Exception:
        logger.exception("Manual ARR download failed to start")
        return JsonResponse({"status": "error", "message": "Could not reach Sonarr or Radarr. Retry in a moment."}, status=502)


@require_http_methods(["POST"])
def arr_missing_download(request: HttpRequest) -> JsonResponse:
    body = _json_body(request)
    movie_ids, episode_ids = _int_ids(body.get("movies")), _int_ids(body.get("episodes"))
    if not movie_ids and not episode_ids:
        return JsonResponse({"status": "error", "message": "Select at least one episode or movie."}, status=400)
    result = _start_selected(movie_ids, episode_ids)
    if isinstance(result, JsonResponse):
        return result
    return JsonResponse({"status": "ok", **result})


@require_http_methods(["POST"])
def arr_retry_request(request: HttpRequest, queue_id: int) -> JsonResponse:
    entry = ArrProcessingQueue.objects.select_related("media_request").filter(pk=queue_id).first()
    if entry is None:
        return JsonResponse({"status": "error", "message": "ARR queue entry not found"}, status=404)
    item = entry.media_request
    if not item.retryable:
        return JsonResponse({"status": "error", "message": "Only a failed download can be retried."}, status=409)
    movie_ids = {item.arr_id} if item.arr_source == "radarr" else set()
    episode_ids = {item.episode_id} if item.arr_source == "sonarr" and item.episode_id else set()
    if not movie_ids and not episode_ids:
        return JsonResponse(
            {"status": "error", "message": "This request cannot be retried from here. Pick it in Missing from library."},
            status=400,
        )
    result = _start_selected(movie_ids, episode_ids)
    if isinstance(result, JsonResponse):
        return result
    if not result["queued"]:
        message = (
            "Already queued or downloading."
            if result["skipped"]
            else "Sonarr or Radarr no longer lists it as missing, so there is nothing to retry."
        )
        return JsonResponse({"status": "error", "message": message}, status=409)
    return JsonResponse({"status": "ok", "message": "Queued again. The list updates by itself."})


@require_http_methods(["GET"])
def arr_missing_states(request: HttpRequest) -> JsonResponse:
    from ..arr.manual_service import live_queue_states

    keys = list(dict.fromkeys(key for key in request.GET.get("keys", "").split(",") if QUEUE_KEY.fullmatch(key)))
    if not keys or len(keys) > MAX_QUEUE_KEYS:
        return JsonResponse({"status": "error", "message": "Send between 1 and 500 valid queue keys."}, status=400)
    states = live_queue_states(keys)
    return JsonResponse({
        "status": "ok",
        "states": {
            key: {"state": entry["state"], "html": render_to_string("searchapp/_arr_missing_state.html", entry).strip()}
            for key, entry in states.items()
        },
    })


def _record_check(movie_id: int | None, match: dict, verdict: str, codes: list[str]) -> None:
    from ..arr import language_check

    if movie_id is not None:
        title_key, media_key = language_check.movie_key(movie_id), language_check.movie_key(movie_id)
    elif match.get("series_id") is not None:
        title_key, media_key = language_check.serie_key(match["series_id"]), language_check.episode_key(match["episode_id"])
    else:
        return
    language_check.record(media_key, title_key, verdict, codes, match.get("provider") or "", match.get("url") or "",
                          upcoming=match.get("upcoming", False))


@require_http_methods(["POST"])
def arr_missing_check(request: HttpRequest) -> JsonResponse:
    from searchapp.api import get_api
    from searchapp.api.base import Entries

    from VibraVid.core.utils.audio_selection import configured_audio_languages, matches_audio_language

    from ..arr import language_check
    from ..arr.manual_service import ArrNotConfigured, find_on_provider
    from ..models import ArrLanguageCheck
    from .download import track_report

    body = _json_body(request)
    movie_id = next(iter(_int_ids([body.get("movie")])), None)
    episode_id = next(iter(_int_ids([body.get("episode")])), None)
    if (movie_id is None) == (episode_id is None):
        return JsonResponse({"status": "error", "message": "Choose one episode or one movie to check."}, status=400)

    try:
        match = {**find_on_provider(movie_id=movie_id, episode_id=episode_id), "episode_id": episode_id}
        payload = match["payload"]
        if not payload:
            _record_check(movie_id, match, ArrLanguageCheck.Verdict.NOT_FOUND, [])
            series_only = match.get("series_only")
            if series_only:
                return JsonResponse({"status": "ok", "found": False, "series_only": True, **series_only,
                                     "message": "Found only as a series, while Radarr lists it as a movie."})
            return JsonResponse({"status": "ok", "found": False, "provider": match["provider"],
                                 "searched": match.get("searched", []),
                                 "message": "Not found on any configured provider."})
        item = Entries(**{k: v for k, v in payload.items() if k in Entries.__dataclass_fields__})
        try:
            report = track_report(get_api(match["provider"]), item, match["season"], match["episode"], item.name)
        except NotImplementedError:
            report = {"qualities": [], "audio_languages": [], "audio_supported": False}
    except ArrNotConfigured:
        return JsonResponse({"status": "error", "message": "Sonarr and Radarr are not configured."}, status=400)
    except Exception:
        logger.exception("Language check failed")
        return JsonResponse({"status": "error", "message": "Unable to check languages right now. Retry in a moment."}, status=502)

    codes = [language["code"] for language in report["audio_languages"]]
    _record_check(movie_id, match, language_check.verdict_for(match, item.name or "", report["audio_supported"], codes), codes)
    wanted = configured_audio_languages()
    for language in report["audio_languages"]:
        language["wanted"] = any(matches_audio_language([language["code"]], w["code"]) for w in wanted)
    return JsonResponse({
        "status": "ok",
        "found": True,
        "provider": match["provider"],
        "url": match.get("url") or "",
        "match": item.name,
        "qualities": report["qualities"],
        "audio_supported": report["audio_supported"],
        "audio_languages": report["audio_languages"],
        "wanted": wanted,
    })


@require_http_methods(["POST"])
def arr_language_check_start(request: HttpRequest) -> JsonResponse:
    import requests

    from ..arr import language_check
    from ..arr.manual_service import ArrNotConfigured

    body = _json_body(request)
    movie_ids, series_ids = _int_ids([body.get("movie")]), _int_ids([body.get("series")])
    if body.get("scope") == "all":
        scope = {"movie_ids": None, "series_ids": None}
    elif len(movie_ids) + len(series_ids) == 1:
        scope = {"movie_ids": movie_ids, "series_ids": series_ids}
    else:
        return JsonResponse({"status": "error", "message": "Choose one movie, one series or the whole library."}, status=400)
    try:
        started = language_check.start_check(**scope)
    except ArrNotConfigured:
        return JsonResponse({"status": "error", "message": "Sonarr and Radarr are not configured."}, status=400)
    except requests.RequestException:
        logger.exception("Italian audio check could not list the missing items")
        return JsonResponse({"status": "error", "message": "Could not reach Sonarr or Radarr. Retry in a moment."}, status=502)
    if not started:
        return JsonResponse({"status": "error", "message": "A check is already running."}, status=409)
    return JsonResponse({"status": "ok", **language_check.check_status()})


@require_http_methods(["GET"])
def arr_language_check_status(request: HttpRequest) -> JsonResponse:
    from ..arr import language_check

    return JsonResponse({"status": "ok", **language_check.check_status()})


@require_http_methods(["POST"])
def arr_language_check_interval(request: HttpRequest) -> JsonResponse:
    from ..arr import language_check

    hours = _json_body(request).get("hours")
    if isinstance(hours, bool) or hours not in language_check.INTERVAL_HOURS:
        return JsonResponse({"status": "error", "message": "Invalid interval."}, status=400)
    try:
        language_check.set_interval_hours(hours)
    except OSError:
        logger.exception("Could not save the Italian audio check interval")
        return JsonResponse({"status": "error", "message": "Could not save the check interval. Please retry."}, status=500)
    return JsonResponse({"status": "ok", "interval_hours": hours})


@require_http_methods(["GET"])
def arr_library(request: HttpRequest) -> HttpResponse:
    from ..arr.language_check import INTERVAL_HOURS, check_status, title_summaries
    from ..arr.library_service import scan_library, title_activity

    library = scan_library()
    language = check_status()
    upcoming = title_summaries(only_upcoming=True)
    for card in library["series"] + library["movies"]:
        summaries = language["titles"] if card["missing"] or card["kind"] == "movie" else upcoming
        card["lang"] = summaries.get(f"{card['kind']}:{card['id']}") if card["checkable"] else None
    return render(request, "searchapp/cinema_arr_library.html", {
        "nav_active": "arr", "language": language, "interval_choices": INTERVAL_HOURS,
        "activity": title_activity(), **library,
    })


@require_http_methods(["GET"])
def arr_library_activity(request: HttpRequest) -> JsonResponse:
    from ..arr.library_service import title_activity

    return JsonResponse({"status": "ok", "titles": title_activity()})


def _arr_title_page(request: HttpRequest, load, arr_id: int) -> HttpResponse:
    import requests

    from ..arr.clients._base import connection_problem
    from ..arr.manual_service import ArrNotConfigured

    context = {"nav_active": "arr", "configured": True, "problem": ""}
    try:
        context.update(load(arr_id))
    except ArrNotConfigured:
        context["configured"] = False
    except requests.RequestException as exc:
        if getattr(exc.response, "status_code", None) == 404:
            raise Http404 from exc
        logger.exception("ARR title %s could not be loaded", arr_id)
        context["problem"] = connection_problem(exc)
    return render(request, "searchapp/cinema_arr_title.html", context)


@require_http_methods(["GET"])
def arr_series_detail(request: HttpRequest, series_id: int) -> HttpResponse:
    from ..arr.library_service import series_detail

    return _arr_title_page(request, series_detail, series_id)


@require_http_methods(["GET"])
def arr_movie_detail(request: HttpRequest, movie_id: int) -> HttpResponse:
    from ..arr.library_service import movie_detail

    return _arr_title_page(request, movie_detail, movie_id)


__all__ = ['arr_stack', 'seerr_webhook', 'sonarr_webhook', 'radarr_webhook', 'arr_status', 'arr_trigger_sync',
           'arr_delete_request', 'arr_retry_request', 'arr_missing', 'arr_missing_download', 'arr_missing_states', 'arr_missing_check',
           'arr_language_check_start', 'arr_language_check_status', 'arr_language_check_interval',
           'arr_library', 'arr_library_activity', 'arr_series_detail', 'arr_movie_detail']
