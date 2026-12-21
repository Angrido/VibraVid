# 21.12.26
# ruff: noqa: E402

import os
import subprocess
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parents[2]
for p in (str(repo_root), str(repo_root / "GUI")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webgui.settings")

import django

django.setup()

from searchapp import self_update

SECRET = "token=SECRET-123 at /private/path"


def test_a_failed_git_pull_keeps_its_output_out_of_the_reply(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(self_update.shutil, "which", lambda name: "git")
    monkeypatch.setattr(self_update, "_repo_root", lambda: str(tmp_path))
    monkeypatch.setattr(self_update.subprocess, "check_output", lambda *a, **k: "origin")

    def failing_pull(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0], output="", stderr=SECRET)

    monkeypatch.setattr(self_update.subprocess, "run", failing_pull)

    reply = self_update._update_source()

    assert reply["success"] is False
    assert "SECRET" not in reply["message"]
    assert "logs" in reply["message"]
    assert SECRET in caplog.text


def test_a_failed_git_remote_keeps_the_exception_out_of_the_reply(monkeypatch, tmp_path):
    monkeypatch.setattr(self_update.shutil, "which", lambda name: "git")
    monkeypatch.setattr(self_update, "_repo_root", lambda: str(tmp_path))

    def failing_remote(*args, **kwargs):
        raise OSError(SECRET)

    monkeypatch.setattr(self_update.subprocess, "check_output", failing_remote)

    assert "SECRET" not in self_update._update_source()["message"]
