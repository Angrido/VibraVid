# 25.12.26

import importlib
import json

import pytest

from VibraVid.setup import dependencies
from VibraVid.setup.binary_paths import BinaryPaths
from VibraVid.utils.upload import update as updater


@pytest.fixture
def tools(tmp_path, monkeypatch):
    monkeypatch.setenv("VIBRAVID_BINARY_DIR", str(tmp_path))
    paths = BinaryPaths()
    paths.system, paths.arch, paths.libc, paths.is_termux = "linux", "x64", "glibc", False
    paths.get_remote_tool_version = lambda tool: "2.0.0"
    paths._paths_json_cache = {"linux_x64_deno": ["linux/x64/deno/deno"]}
    paths.fetched = []

    def write(client, url, tmp, tool, binary_name):
        paths.fetched.append(binary_name)
        with open(tmp, "wb") as handle:
            handle.write(b"binary")

    paths._download_with_progress = write
    checker = importlib.import_module("VibraVid.setup.checker")
    for module in (updater, checker, dependencies):
        monkeypatch.setattr(module, "binary_paths", paths)
    monkeypatch.setattr(checker.shutil, "which", lambda name: None)
    monkeypatch.setattr(checker, "_should_download", lambda group: False)
    return paths


def test_a_tool_outside_the_installation_level_is_installed_on_request(tools, tmp_path):
    assert updater.install_dependency("deno") is True
    assert (tmp_path / "tools" / "deno").read_bytes() == b"binary"
    assert json.loads((tmp_path / "tools" / ".versions.json").read_text())["deno"] == "2.0.0"


def test_an_installed_tool_is_not_downloaded_again(tools):
    updater.install_dependency("deno")
    updater.install_dependency("deno")
    assert tools.fetched == ["deno"]


def test_a_tool_deleted_while_the_app_runs_can_be_installed_again(tools, tmp_path):
    updater.install_dependency("deno")
    (tmp_path / "tools" / "deno").unlink()
    assert updater.install_dependency("deno") is True
    assert tools.fetched == ["deno", "deno"]


def test_a_tool_without_a_build_for_this_system_is_reported_as_not_installed(tools):
    assert updater.install_dependency("mkvmerge") is False
    assert tools.fetched == []


def test_a_tool_installed_on_request_is_kept_up_to_date(tools):
    updater.install_dependency("deno")
    tools.get_remote_tool_version = lambda tool: "3.0.0"
    results = updater.check_all_binaries_update()
    assert list(results) == ["deno"]
    assert results["deno"]["updated"] is True


def test_a_tool_placed_by_hand_outside_the_installation_level_is_left_alone(tools, tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "deno").write_bytes(b"mine")
    assert updater.check_all_binaries_update(only_installed=True) == {}
    assert (tmp_path / "tools" / "deno").read_bytes() == b"mine"


def test_an_unreachable_version_file_does_not_block_the_installation(tools):
    tools.get_remote_tool_version = lambda tool: None
    assert updater.install_dependency("deno") is True


@pytest.mark.parametrize(
    ("system", "termux", "group", "command"),
    [
        ("linux", False, "mkvtoolnix", "sudo apt install mkvtoolnix"),
        ("linux", True, "mkvtoolnix", "pkg install mkvtoolnix"),
        ("darwin", False, "ffmpeg", "brew install ffmpeg"),
        ("windows", False, "ffmpeg", None),
        ("linux", False, "velora", None),
    ],
)
def test_manual_command_matches_the_system(tools, system, termux, group, command):
    tools.system, tools.is_termux = system, termux
    assert dependencies.manual_install_command(group) == command


def test_every_listed_dependency_can_be_installed():
    assert {name for name, _ in dependencies.external_dependencies()} == set(dependencies.DEPENDENCY_GROUPS)
    assert set(dependencies.DEPENDENCY_GROUPS.values()) <= set(updater._GENERIC_UPDATABLE_TOOLS)
