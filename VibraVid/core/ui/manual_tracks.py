"""Thread-safe, one-shot manual track selection for GUI download workers."""

import json
import logging
import threading
import time
import uuid
from types import SimpleNamespace

from VibraVid.core.utils.quality import stream_quality

logger = logging.getLogger(__name__)

MAX_CHOSEN_TRACKS = 200


class TrackSelectionError(RuntimeError):
    """Cancelled, expired or invalid interactive track selection."""


def _as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def describe_track(stream, index):
    """Expose track metadata only, never URLs, cookies or DRM secrets."""
    return {
        "index": index,
        "type": str(getattr(stream, "type", "") or ""),
        "name": str(getattr(stream, "name", "") or ""),
        "video_range": str(getattr(stream, "video_range", "") or ""),
        "default": bool(getattr(stream, "default", False)),
        "resolution": str(getattr(stream, "resolution", "") or ""),
        "width": _as_int(getattr(stream, "width", 0)),
        "height": _as_int(getattr(stream, "height", 0)),
        "codecs": str(getattr(stream, "codecs", "") or ""),
        "language": str(getattr(stream, "resolved_language", "") or getattr(stream, "language", "") or ""),
        "bitrate": _as_int(getattr(stream, "bitrate", 0)),
        "channels": str(getattr(stream, "channels", "") or ""),
        "forced": bool(getattr(stream, "forced", False)),
        "sdh": bool(getattr(stream, "is_sdh", False)),
        "cc": bool(getattr(stream, "is_cc", False)),
        "hi": bool(getattr(stream, "is_hi", False)),
        "ad": bool(getattr(stream, "is_ad", False)),
        "selected": bool(getattr(stream, "selected", False)),
    }


def selected_track_metadata(streams):
    """JSON-safe metadata for selected manifest tracks, without media URLs or secrets."""
    fields = (
        "type", "resolution", "height", "codecs", "language", "channels",
        "bitrate", "video_range", "forced", "sdh", "cc", "hi", "ad", "default",
    )
    output = []
    for stream in streams:
        if not getattr(stream, "selected", False):
            continue
        if getattr(stream, "type", "") not in {"video", "audio", "subtitle"}:
            continue
        info = describe_track(stream, len(output))
        output.append({key: info[key] for key in fields})
        if len(output) == 48:
            break
    return output


def parse_chosen_tracks(raw: str | None) -> list[dict]:
    if not raw:
        return []
    chosen = json.loads(raw)
    if not isinstance(chosen, list) or len(chosen) > MAX_CHOSEN_TRACKS:
        raise ValueError("Invalid track selection")
    expected = describe_track(None, 0)
    for track in chosen:
        if not isinstance(track, dict) or any(type(track.get(key)) is not type(value) for key, value in expected.items()):
            raise ValueError("Invalid track selection")
    return [{key: track[key] for key in expected} for track in chosen]


def _traits(track: dict) -> tuple:
    quality = stream_quality(SimpleNamespace(**track)) if track["type"] == "video" else ""
    return (quality, *(track[key] for key in ("type", "language", "video_range", "forced", "sdh", "cc", "hi", "ad")))


def _match_chosen_tracks(chosen: list[dict], offered: list[dict]) -> set[int] | None:
    selected = set()
    for wanted in chosen:
        candidates = [track for track in offered if track["index"] not in selected and _traits(track) == _traits(wanted)]
        if candidates:
            closest = max(candidates, key=lambda track: (
                sum(track[key] == wanted[key] for key in ("name", "codecs", "channels", "default", "width", "height")),
                -abs(track["bitrate"] - wanted["bitrate"]),
                track["index"] == wanted["index"],
            ))
            selected.add(closest["index"])
        elif wanted["type"] == "subtitle":
            logger.warning("Chosen subtitle %s is not available here, downloading without it", wanted["language"] or "und")
        else:
            return None
    return selected or None


class _Pending:
    def __init__(self, download_id, streams):
        self.download_id = download_id
        self.token = uuid.uuid4().hex
        self.tracks = [describe_track(stream, i) for i, stream in enumerate(streams)]
        self.event = threading.Event()
        self.selected = None


def _catalog_key(tracks):
    """Match a season's track catalogue without relying on manifest URLs.

    Segment bitrates may differ between episodes. When two tracks have the
    same other attributes, include bitrate to avoid ambiguous reuse.
    """
    keys = [
        (track["type"], track["resolution"], track["width"], track["height"],
         track["codecs"], track["video_range"], track["language"], track["channels"],
         track["default"], track["forced"], track["sdh"], track["cc"], track.get("hi", False), track.get("ad", False))
        for track in tracks
    ]
    if len(keys) != len(set(keys)):
        return tuple(key + (track["bitrate"],) for key, track in zip(keys, tracks, strict=True))
    return tuple(keys)


class ManualTrackBroker:
    def __init__(self):
        self._lock = threading.RLock()
        self._requests = {}
        self._remembered = {}
        self._preselected = {}

    def preselect(self, download_id: str, chosen: list[dict]) -> None:
        with self._lock:
            self._preselected[download_id] = chosen

    def forget(self, download_id):
        """Discard the remembered choice when a job completes or is cancelled."""
        with self._lock:
            self._remembered.pop(download_id, None)
            self._preselected.pop(download_id, None)

    def list_pending(self):
        with self._lock:
            return [
                {"download_id": req.download_id, "token": req.token, "tracks": req.tracks}
                for req in self._requests.values()
            ]

    def submit(self, download_id, token, selected):
        with self._lock:
            req = self._requests.get(download_id)
            if req is None or req.token != token or req.event.is_set():
                raise TrackSelectionError("Selection expired or unavailable")
            if not isinstance(selected, list) or not selected:
                raise TrackSelectionError("Select at least one track")
            if any(type(i) is not int or i < 0 or i >= len(req.tracks) for i in selected):
                raise TrackSelectionError("Invalid track index")
            if len(selected) != len(set(selected)):
                raise TrackSelectionError("Duplicate track index")
            req.selected = set(selected)
            req.event.set()

    def choose(self, download_id, streams, cancelled=None, timeout=900,
               on_wait=None, on_confirm=None):
        if not download_id or not streams:
            raise TrackSelectionError("No tracks available for manual selection")
        if cancelled is not None and cancelled():
            raise TrackSelectionError("Track selection cancelled")
        req = _Pending(download_id, streams)
        key = _catalog_key(req.tracks)
        with self._lock:
            if download_id in self._requests:
                raise TrackSelectionError("Another track selection is already pending")
            remembered = self._remembered.get(download_id)
            if remembered is not None and remembered[0] == key:
                selected = remembered[1]
            else:
                selected = _match_chosen_tracks(self._preselected.get(download_id, []), req.tracks)
            if selected is not None:
                for index, stream in enumerate(streams):
                    stream.selected = index in selected
                return set(selected)
            self._requests[download_id] = req
        try:
            # The worker releases its concurrency slot only when waiting for
            # a human, not when reusing an existing season selection.
            if on_wait is not None:
                on_wait()
            deadline = time.monotonic() + timeout
            while not req.event.wait(0.25):
                if cancelled is not None and cancelled():
                    raise TrackSelectionError("Track selection cancelled")
                if time.monotonic() >= deadline:
                    raise TrackSelectionError("Track selection timed out")
            if cancelled is not None and cancelled():
                raise TrackSelectionError("Track selection cancelled")
            selected = set(req.selected)
            for index, stream in enumerate(streams):
                stream.selected = index in selected
            with self._lock:
                self._remembered[download_id] = (key, selected)
                if self._requests.get(download_id) is req:
                    del self._requests[download_id]
            # Slot reacquisition may wait for an already-running job.
            if on_confirm is not None:
                on_confirm()
            return selected
        finally:
            with self._lock:
                if self._requests.get(download_id) is req:
                    del self._requests[download_id]


manual_track_broker = ManualTrackBroker()
