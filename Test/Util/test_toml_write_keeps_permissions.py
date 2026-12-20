# 20.12.26

import os
import stat
import sys

import pytest

from VibraVid.utils.config import ConfigManager

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


def test_rewriting_a_private_login_file_keeps_it_private(tmp_path):
    login = tmp_path / "login.toml"
    login.write_text("[a]\n", encoding="utf-8")
    os.chmod(login, 0o600)

    ConfigManager._write_toml(str(login), "[a]\nk = 1\n")

    assert stat.S_IMODE(login.stat().st_mode) == 0o600
    assert login.read_text(encoding="utf-8") == "[a]\nk = 1\n"
    assert [p.name for p in tmp_path.iterdir()] == ["login.toml"]


def test_a_new_login_file_is_created_private(tmp_path):
    login = tmp_path / "login.toml"

    ConfigManager._write_toml(str(login), "[a]\n")

    assert stat.S_IMODE(login.stat().st_mode) == 0o600
