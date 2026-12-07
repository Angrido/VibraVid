# 07.12.26

"""Characterization tests for `WorkerMixin._decrypt_worker`: which path each completed segment takes
(HLS AES-128, HLS/DASH CENC live decrypt with the shared init, ISM live/clear, clear live merge) and how errors land."""

from pathlib import Path

import pytest

from VibraVid.core.velora._decrypt_pipeline import worker as worker_mod
from VibraVid.core.velora._decrypt_pipeline.context import _SegmentDownloadContext
from VibraVid.core.velora._decrypt_pipeline.worker import WorkerMixin
from VibraVid.core.velora.util.formatting import normalize_path_key

FTYP = (24).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\0" * 12
INIT = FTYP + (8).to_bytes(4, "big") + b"moov"


class Merger:
    def __init__(self, calls):
        self.calls = calls

    def submit(self, number, path):
        self.calls.append(("merge", number, Path(path).name))


class Host(WorkerMixin):
    """WorkerMixin with every per-protocol step recorded instead of run."""

    def __init__(self, calls, key="kid:key"):
        self.calls = calls
        self.key = key
        self.fail_with = None

    def _stream_kids(self, stream):
        return set()

    def _kids_poisoned(self, kids):
        return None

    def _decrypt_hls_segment(self, ctx, fp, seg, skipped=False):
        self._maybe_fail()
        self.calls.append(("hls_aes", fp.name, skipped))

    def _decrypt_dash_segment(self, ctx, fp, seg, decryptor, init_path):
        self._maybe_fail()
        self.calls.append(("cenc", fp.name, decryptor, init_path and Path(init_path).name))

    def _build_ism_init_from_fragment(self, ctx, fp):
        self.calls.append(("ism_build", fp.name))
        return fp.with_name("ism_protected.mp4"), fp.with_name("ism_clean.mp4")

    def _ism_clear_segment(self, ctx, fp, seg):
        self.calls.append(("ism_clear", fp.name))

    def _decrypt_ism_segment(self, ctx, fp, seg, decryptor, init_path):
        self.calls.append(("ism_decrypt", fp.name, decryptor, Path(init_path).name))

    def _fetch_exact_range(self, ctx, url, headers, byte_range):
        self.calls.append(("fetch_range", url, byte_range))
        return INIT

    def _maybe_fail(self):
        if self.fail_with:
            raise RuntimeError(self.fail_with)


@pytest.fixture
def calls():
    return []


def make_ctx(protocol, tmp_path, calls, merger=True, **flags):
    ctx = _SegmentDownloadContext(
        stream=object(), protocol=protocol, protocol_lower=protocol.lower(), bar_manager=None, task_key="vid",
        dl_segs=[], total=0, stream_dir=tmp_path, all_headers={"User-Agent": "ua"}, progress_label="",
    )
    ctx.live_merger = Merger(calls) if merger else None
    ctx.dash_decryptor = "dash-dec"
    ctx.ism_decryptor = "ism-dec"
    for name, value in flags.items():
        setattr(ctx, name, value)
    return ctx


def add_seg(ctx, tmp_path, name, number, method="NONE", seg_type="media", data=b"data", **extra):
    fp = tmp_path / name
    fp.write_bytes(data)
    ctx.segment_meta_by_path[normalize_path_key(str(fp))] = {"number": number, "seg_type": seg_type, "enc": {"method": method}, **extra}
    return {"path": str(fp)}


def run_worker(host, ctx, items, live_decryption=True):
    for item in items:
        ctx.decrypt_queue.put(item)
    ctx.decrypt_queue.put(None)
    host._decrypt_worker(ctx, live_decryption)


# ── Items that are ignored before any dispatch

def test_ignored_items(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls)
    # Registered AES-128 segments: only the missing/empty file checks keep them from being decrypted.
    missing = add_seg(ctx, tmp_path, "missing.ts", 0, method="AES-128")
    Path(missing["path"]).unlink()
    empty = add_seg(ctx, tmp_path, "empty.ts", 1, method="AES-128", data=b"")
    orphan = tmp_path / "orphan.ts"
    orphan.write_bytes(b"x")
    run_worker(host, ctx, [{}, {"path": ""}, missing, empty, {"path": str(orphan)}])
    # Ignored, not failed: nothing reaches decrypt_errors (and so the track's error limit).
    assert calls == []
    assert ctx.decrypt_errors == []


@pytest.mark.parametrize("stop, aborted", [(True, None), (False, "earlier error")])
def test_stopped_or_aborted_track_skips_everything(calls, tmp_path, stop, aborted):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls, decrypt_aborted_reason=aborted)
    if stop:
        ctx.decrypt_stop.set()
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s0.ts", 0, method="AES-128")])
    assert calls == []
    assert ctx.decrypt_errors == []


# ── HLS

def test_hls_aes128_decrypts_including_resumed_segments(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls)
    item = add_seg(ctx, tmp_path, "s0.ts", 0, method="aes-128")
    run_worker(host, ctx, [item, {**item, "skipped": True}])
    assert calls == [("hls_aes", "s0.ts", False), ("hls_aes", "s0.ts", True)]


def test_skipped_non_aes_segments_are_left_alone(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_clear_merge=True)
    run_worker(host, ctx, [{**add_seg(ctx, tmp_path, "s0.mp4", 0), "skipped": True}])
    assert calls == []
    assert ctx.decrypt_errors == []


@pytest.mark.parametrize("merger", [True, False])
def test_hls_clear_ts_is_merged_live(calls, tmp_path, merger):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls, merger=merger, needs_hls_clear_merge=True)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s3.ts", 3)])
    assert calls == ([("merge", 3, "s3.ts")] if merger else [])


def test_hls_without_live_support_waits_for_the_batch_decrypt(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s0.mp4", 0, method="SAMPLE-AES"), add_seg(ctx, tmp_path, "s1.ts", 1)])
    assert calls == []
    assert ctx.decrypt_errors == []


def test_hls_sample_aes_live_uses_the_shared_init(calls, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_mod, "strip_cenc_signaling", lambda data: b"clean")
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls, needs_hls_live=True)
    media = add_seg(ctx, tmp_path, "s1.mp4", 1, method="SAMPLE-AES-CTR")
    plain_media = add_seg(ctx, tmp_path, "s2.mp4", 2)  # a non SAMPLE-AES media segment is not live-decrypted
    init = add_seg(ctx, tmp_path, "init.mp4", -1, seg_type="init", data=INIT)
    run_worker(host, ctx, [media, plain_media, init, media])
    assert calls == [
        ("merge", -1, "init.mp4"),
        ("cenc", "s1.mp4", "dash-dec", "_frag_init_protected.mp4"),
        ("cenc", "s1.mp4", "dash-dec", "_frag_init_protected.mp4"),
    ]


# ── DASH

def test_dash_clear_track_is_merged_live(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_clear_merge=True, needs_dash_live=True)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s0.mp4", 0)])
    assert calls == [("merge", 0, "s0.mp4")]


def test_dash_without_live_decrypt_does_nothing(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s0.mp4", 0)])
    assert calls == []
    assert ctx.decrypt_errors == []


def test_dash_self_initializing_segments_decrypt_without_init(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True, no_dedicated_init=True)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "s0.mp4", 0)])
    assert calls == [("cenc", "s0.mp4", "dash-dec", None)]


def test_dash_init_is_cached_stripped_and_flushes_pending_segments(calls, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_mod, "strip_cenc_signaling", lambda data: b"clean:" + data)
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True)
    early = [add_seg(ctx, tmp_path, f"s{n}.mp4", n) for n in (1, 2)]
    init = add_seg(ctx, tmp_path, "init.mp4", 0, seg_type="init", data=INIT)
    late = add_seg(ctx, tmp_path, "s3.mp4", 3)
    run_worker(host, ctx, [*early, init, init, late])

    assert calls == [
        ("merge", 0, "init.mp4"),
        ("cenc", "s1.mp4", "dash-dec", "_frag_init_protected.mp4"),
        ("cenc", "s2.mp4", "dash-dec", "_frag_init_protected.mp4"),
        ("cenc", "s3.mp4", "dash-dec", "_frag_init_protected.mp4"),
    ]
    assert ctx.dash_pending == []
    assert (tmp_path / "_frag_init_protected.mp4").read_bytes() == INIT
    assert (tmp_path / "init.mp4").read_bytes() == b"clean:" + INIT


def test_dash_init_strip_failure_keeps_the_original(calls, tmp_path, monkeypatch):
    def boom(data):
        raise ValueError("bad box")
    monkeypatch.setattr(worker_mod, "strip_cenc_signaling", boom)
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "init.mp4", 0, seg_type="init", data=INIT), add_seg(ctx, tmp_path, "s1.mp4", 1)])
    # The protected copy is written and cached before the strip fails.
    assert calls == [("merge", 0, "init.mp4"), ("cenc", "s1.mp4", "dash-dec", "_frag_init_protected.mp4")]
    assert (tmp_path / "init.mp4").read_bytes() == INIT
    assert ctx.decrypt_errors == []


def test_dash_init_redirect_body_is_refetched_with_the_same_range(calls, tmp_path, monkeypatch):
    monkeypatch.setattr(worker_mod, "repair_init_segment", lambda data: "https://cdn.example/init" if data == b"js" else None)
    monkeypatch.setattr(worker_mod, "strip_cenc_signaling", lambda data: b"clean")
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True)
    init = add_seg(ctx, tmp_path, "init.mp4", 0, seg_type="init", data=b"js", headers={"Range": "bytes=0-99"})
    run_worker(host, ctx, [init])
    assert calls == [("fetch_range", "https://cdn.example/init", (0, 99)), ("merge", 0, "init.mp4")]
    assert (tmp_path / "_frag_init_protected.mp4").read_bytes() == INIT
    assert (tmp_path / "init.mp4").read_bytes() == b"clean"


class FakeClient:
    seen = {}

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url):
        FakeClient.seen["url"] = url
        body = self.body
        return type("Resp", (), {"content": body, "raise_for_status": lambda self: None})()


@pytest.mark.parametrize("body, repaired", [(INIT, True), (b"still js", False)])
def test_dash_init_redirect_without_range_uses_a_fresh_client(calls, tmp_path, monkeypatch, body, repaired):
    monkeypatch.setattr(worker_mod, "repair_init_segment", lambda data: "https://cdn.example/init" if data == b"js" else None)
    monkeypatch.setattr(worker_mod, "strip_cenc_signaling", lambda data: b"clean")
    created = {}

    def create_client(headers, timeout, follow_redirects):
        created.update(headers=headers, follow_redirects=follow_redirects)
        return FakeClient(body)
    monkeypatch.setattr(worker_mod, "create_client", create_client)
    host = Host(calls)
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True)
    init = add_seg(ctx, tmp_path, "init.mp4", 0, seg_type="init", data=b"js", headers={"Cookie": "c"})
    run_worker(host, ctx, [init, add_seg(ctx, tmp_path, "s1.mp4", 1)])

    assert created == {"headers": {"User-Agent": "ua", "Cookie": "c"}, "follow_redirects": True}
    assert FakeClient.seen["url"] == "https://cdn.example/init"
    if repaired:
        assert (tmp_path / "init.mp4").read_bytes() == b"clean"
        assert calls[-1] == ("cenc", "s1.mp4", "dash-dec", "_frag_init_protected.mp4")
    else:
        # Invalid after the redirect: logged, the original file stays the cached init.
        assert (tmp_path / "init.mp4").read_bytes() == b"js"
        assert calls[-1] == ("cenc", "s1.mp4", "dash-dec", "init.mp4")
    assert ctx.decrypt_errors == []


# ── ISM

def test_ism_clear_builds_the_init_once(calls, tmp_path):
    host = Host(calls, key=None)
    ctx = make_ctx("ism", tmp_path, calls, needs_ism_clear_merge=True)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "f0.mp4", 0), add_seg(ctx, tmp_path, "f1.mp4", 1)])
    assert calls == [("ism_build", "f0.mp4"), ("merge", -1, "ism_clean.mp4"), ("ism_clear", "f0.mp4"), ("ism_clear", "f1.mp4")]


def test_ism_live_decrypt_uses_the_protected_init(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("ism", tmp_path, calls, merger=False)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "f0.mp4", 0), add_seg(ctx, tmp_path, "f1.mp4", 1)])
    assert calls == [
        ("ism_build", "f0.mp4"),
        ("ism_decrypt", "f0.mp4", "ism-dec", "ism_protected.mp4"),
        ("ism_decrypt", "f1.mp4", "ism-dec", "ism_protected.mp4"),
    ]


@pytest.mark.parametrize("key, live", [(None, True), ("kid:key", False)])
def test_ism_without_key_or_live_decrypt_does_nothing(calls, tmp_path, key, live):
    host = Host(calls, key=key)
    ctx = make_ctx("ism", tmp_path, calls)
    run_worker(host, ctx, [add_seg(ctx, tmp_path, "f0.mp4", 0)], live_decryption=live)
    assert calls == []
    assert ctx.decrypt_errors == []


# ── Errors

def test_transient_error_is_recorded_and_the_track_goes_on(calls, tmp_path):
    host = Host(calls)
    host.fail_with = "flux crashed"
    ctx = make_ctx("hls", tmp_path, calls)
    item = add_seg(ctx, tmp_path, "s0.ts", 0, method="AES-128")
    run_worker(host, ctx, [item, item])
    assert ctx.decrypt_errors == ["flux crashed", "flux crashed"]
    assert ctx.decrypt_aborted_reason is None


def test_missing_content_key_aborts_the_track(calls, tmp_path):
    host = Host(calls)
    host.fail_with = "No content key for the track's default_KID 1234"
    ctx = make_ctx("dash", tmp_path, calls, needs_dash_live=True, no_dedicated_init=True)
    item = add_seg(ctx, tmp_path, "s0.mp4", 0)
    run_worker(host, ctx, [item, item])
    # The second item is dropped by the abort check, so only one error is recorded.
    assert ctx.decrypt_errors == [host.fail_with]
    assert ctx.decrypt_aborted_reason == host.fail_with


def test_task_done_is_only_called_for_failed_items(calls, tmp_path):
    host = Host(calls)
    ctx = make_ctx("hls", tmp_path, calls)
    item = add_seg(ctx, tmp_path, "s0.ts", 0, method="AES-128")
    run_worker(host, ctx, [item])
    assert ctx.decrypt_queue.unfinished_tasks == 2  # the item and the None sentinel
    host.fail_with = "boom"
    run_worker(host, ctx, [item])
    assert ctx.decrypt_queue.unfinished_tasks == 3
