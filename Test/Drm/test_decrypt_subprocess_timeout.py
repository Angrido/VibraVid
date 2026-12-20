# 20.12.26

import sys
import time

from VibraVid.core.decryptor import _subprocess_runner


def test_timed_out_process_is_killed_and_reaped(tmp_path, monkeypatch):
    started = []
    real_popen = _subprocess_runner.subprocess.Popen

    def recording_popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        started.append(process)
        return process

    monkeypatch.setattr(_subprocess_runner.subprocess, "Popen", recording_popen)
    encrypted = tmp_path / "in.bin"
    encrypted.write_bytes(b"x")

    ok, message = _subprocess_runner.run_with_progress(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        "test",
        str(encrypted),
        str(tmp_path / "out.bin"),
        progress_cb=lambda _: None,
        timeout_seconds=1,
    )

    assert ok is False
    assert "Timeout" in message
    deadline = time.monotonic() + 5
    while started[0].returncode is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert started[0].returncode is not None
