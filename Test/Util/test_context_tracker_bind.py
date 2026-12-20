# 20.12.26

import threading

from VibraVid.core.ui.tracker import ContextTracker


def _run_in_thread(target):
    seen = {}
    thread = threading.Thread(target=target, args=(seen,))
    thread.start()
    thread.join()
    return seen


def test_bound_worker_sees_the_parent_thread_context():
    tracker = ContextTracker()
    tracker.site_name = "raiplay"
    tracker.skip_decrypt = True
    tracker.http_version = "2"

    def worker(seen):
        seen.update(site=tracker.site_name, skip=tracker.skip_decrypt, http=tracker.http_version)

    assert _run_in_thread(tracker.bind(worker)) == {"site": "raiplay", "skip": True, "http": "2"}


def test_bound_worker_keeps_its_own_download_results():
    tracker = ContextTracker()
    tracker.report_download_error("parent failure")

    def worker(seen):
        tracker.report_download_error("worker failure")
        seen["errors"] = list(tracker.download_errors)

    assert _run_in_thread(tracker.bind(worker)) == {"errors": ["worker failure"]}
    assert tracker.download_errors == ["parent failure"]
