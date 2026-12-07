# 07.12.26

"""Characterization tests for `VibraVid.cli.run.main`: which branch runs, in which order, and with which exit code."""

import sys
import types

import pytest

from VibraVid.cli import run
from VibraVid.core.run_plan import RunPlanError


class FakeSite:
    """Stand-in for a loaded search function (`-i fakesite` / `-i 0`)."""

    module_name = "fakesite"
    indice = 0
    use_for = "Film_Serie"

    def __init__(self, module=None):
        self.module = module or types.ModuleType("VibraVid.services.fakesite")
        self.has_cli_args = callable(getattr(self.module, "register_cli_args", None))

    def get_module(self):
        return self.module

    def __call__(self, *args, **kwargs):
        pass


@pytest.fixture
def env(monkeypatch):
    """Stub every side effect of main(); `env.calls` records them in order."""
    calls = []
    state = types.SimpleNamespace(
        calls=calls,
        site=FakeSite(),
        update_info={"error": None, "available": False, "current": "1.0", "latest": "1.0", "mode": "pip"},
        queue=False,
        ffmpeg="ffmpeg",
        ffprobe="ffprobe",
        plan_error=None,
        imported=(False, False),
        down=(False, False),
        remote=(False, False),
        direct=False,
        close_console=True,
        menu=["0"],
        answers=["n"],
    )

    def rec(name, result=None):
        def _fn(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result() if callable(result) else result
        return _fn

    monkeypatch.setattr(run, "load_search_functions", lambda: {"fakesite": state.site})
    monkeypatch.setattr(run, "setup_logger", rec("setup_logger"))
    monkeypatch.setattr(run, "context_tracker", types.SimpleNamespace(cdm_override=None))
    monkeypatch.setattr(run, "check_for_updates", rec("check_for_updates", lambda: state.update_info))
    monkeypatch.setattr(run, "_show_update_notice", rec("update_notice"))
    monkeypatch.setattr(run, "auto_check_enabled", lambda: False)
    monkeypatch.setattr(run, "_startup_prefetch", types.SimpleNamespace(
        start_update_check=rec("start_update_check"),
        start_vault_warm=rec("start_vault_warm"),
        collect=rec("collect"),
    ))
    monkeypatch.setattr(run, "show_dependencies", rec("show_dependencies"))
    monkeypatch.setattr(run, "handle_queue_dispatch", rec("queue", lambda: state.queue))
    monkeypatch.setattr(run, "_initialize_paths", rec("init_paths"))
    monkeypatch.setattr(run, "get_ffmpeg_path", lambda: state.ffmpeg)
    monkeypatch.setattr(run, "get_ffprobe_path", lambda: state.ffprobe)
    monkeypatch.setattr(run, "maybe_auto_update_binaries", rec("auto_update_binaries"))
    monkeypatch.setattr(run, "execute_hooks", rec("hooks"))
    monkeypatch.setattr(run, "start_message", rec("start_message"))
    monkeypatch.setattr(run, "git_update", rec("git_update"))
    monkeypatch.setattr(run, "binary_update", rec("binary_update", True))

    def apply_config(args):
        calls.append(("apply_config", (args,), {}))
        if state.plan_error:
            raise state.plan_error
    monkeypatch.setattr(run, "apply_config_updates", apply_config)
    monkeypatch.setattr(run, "apply_limits", rec("apply_limits"))
    monkeypatch.setattr(run, "_report_cdm_settings", rec("report_cdm"))
    monkeypatch.setattr(run, "build_site_options", lambda *a: {"drm": None})
    monkeypatch.setattr(run, "handle_import", rec("import", lambda: state.imported))
    monkeypatch.setattr(run, "handle_direct_download", rec("down", lambda: state.down))
    import VibraVid.remote.cli as remote_cli
    monkeypatch.setattr(remote_cli, "handle_remote_download", rec("remote", lambda: state.remote))
    monkeypatch.setattr(run, "call_global_search", rec("global_search"))
    monkeypatch.setattr(run, "handle_direct_site_selection", rec("direct_site", lambda: state.direct))
    monkeypatch.setattr(run, "get_user_site_selection", rec("menu", lambda: state.menu.pop(0)))
    monkeypatch.setattr(run, "run_function", rec("run_function"))
    monkeypatch.setattr(run, "_apply_interactive_site_options", rec("interactive_options"))
    monkeypatch.setattr(run, "msg", types.SimpleNamespace(ask=rec("ask", lambda: state.answers.pop(0))))
    monkeypatch.setattr(run, "force_exit", rec("force_exit"))
    monkeypatch.setattr(run.equivalent_command_builder, "log_equivalent_command", rec("equivalent_command"))
    monkeypatch.setattr(run, "config_manager", types.SimpleNamespace(
        config=types.SimpleNamespace(get_bool=lambda *a: state.close_console)
    ))
    monkeypatch.setattr(run, "get_log_file_path", lambda: "run.log")
    monkeypatch.setattr(run, "get_written_exports", lambda: ["out.json"])
    monkeypatch.setattr(run, "get_last_hook_context", lambda name: {"from": name} if name == "post_run" else None)
    return state


def run_main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["manual.py", *argv])
    run.main()


def names(state):
    return [name for name, _args, _kwargs in state.calls]


def call_of(state, name):
    return next((args, kwargs) for n, args, kwargs in state.calls if n == name)


def assert_post_run(state):
    assert state.calls[-1] == ("hooks", ("post_run",), {"context": {"from": "post_run"}})


# ── Early exits (before paths/ffmpeg are initialized)

def test_check_update_up_to_date_prints_and_returns(env, monkeypatch, capsys):
    run_main(monkeypatch, "--check-update")
    out = capsys.readouterr().out
    assert "up to date (1.0)" in out
    assert "Log: run.log" in out and "Exported: out.json" in out
    assert "init_paths" not in names(env)
    assert_post_run(env)


def test_check_update_error_and_available(env, monkeypatch, capsys):
    env.update_info = {**env.update_info, "error": "offline"}
    run_main(monkeypatch, "--check-update")
    assert "Update check unavailable: offline" in capsys.readouterr().out

    env.update_info = {**env.update_info, "error": None, "available": True}
    run_main(monkeypatch, "--check-update")
    assert "update_notice" in names(env)


@pytest.mark.parametrize("ok, code", [(True, 0), (False, 1)])
def test_site_account_check_exits_with_its_result(env, monkeypatch, ok, code):
    # --check is a site option: the service registers it (e.g. dazn).
    env.site.module.register_cli_args = lambda p: [p.add_argument("--check").dest]
    env.site.module.check_account = lambda value: ok if value == "a:b" else None
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch, "-i", "fakesite", "--check", "a:b")
    assert exc.value.code == code
    assert "init_paths" not in names(env)
    assert_post_run(env)


def test_check_without_account_checker_goes_on(env, monkeypatch):
    env.site.module.register_cli_args = lambda p: [p.add_argument("--check").dest]
    run_main(monkeypatch, "-i", "fakesite", "--check", "a:b", "--dep")
    assert "show_dependencies" in names(env)


def test_tui_launches_the_tui_and_returns(env, monkeypatch):
    tui = types.ModuleType("VibraVid.tui.app")
    tui.main = lambda: env.calls.append(("tui", (), {}))
    monkeypatch.setitem(sys.modules, "VibraVid.tui.app", tui)
    run_main(monkeypatch, "--tui")
    assert names(env)[names(env).index("start_vault_warm") + 1] == "tui"
    assert "init_paths" not in names(env)


def test_dep_shows_dependencies(env, monkeypatch):
    run_main(monkeypatch, "--dep")
    assert "show_dependencies" in names(env)
    assert "init_paths" not in names(env)


def test_vault_import_exits_with_run_cli_code(env, monkeypatch):
    importer = types.ModuleType("VibraVid.utils.vault.importer")
    importer.run_cli = lambda path, site, all_, dry: 3 if (path, site, all_, dry) == ("v.db", "sc", True, False) else 99
    monkeypatch.setitem(sys.modules, "VibraVid.utils.vault.importer", importer)
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch, "--vault-import", "v.db", "--meta-site", "sc", "--vault-import-all")
    assert exc.value.code == 3


def test_clear_without_site_prints_error_and_returns(env, monkeypatch, capsys):
    run_main(monkeypatch, "--clear")
    assert "--clear requires -i" in capsys.readouterr().out
    assert "queue" not in names(env)


def test_queue_dispatch_ends_the_run(env, monkeypatch):
    env.queue = True
    run_main(monkeypatch)
    assert "queue" in names(env) and "init_paths" not in names(env)


# ── After initialization

@pytest.mark.parametrize("ffmpeg, ffprobe, missing", [(None, "p", "FFmpeg."), ("f", None, "FFprobe."), (None, None, "FFmpeg, FFprobe.")])
def test_missing_ffmpeg_exits_with_1(env, monkeypatch, capsys, ffmpeg, ffprobe, missing):
    env.ffmpeg, env.ffprobe = ffmpeg, ffprobe
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch)
    assert exc.value.code == 1
    assert f"Missing required dependency: {missing}" in capsys.readouterr().out
    assert "pre_run" not in str(env.calls)
    assert_post_run(env)


def test_update_runs_the_binary_update_and_returns(env, monkeypatch, capsys):
    run_main(monkeypatch, "-UP")
    seq = names(env)
    assert "auto_update_binaries" not in seq
    assert seq.index("hooks") < seq.index("start_message") < seq.index("git_update") < seq.index("binary_update")
    assert "Update process initiated successfully!" in capsys.readouterr().out
    assert "apply_config" not in seq


def test_git_update_failure_does_not_stop_the_run(env, monkeypatch):
    def boom():
        raise RuntimeError("no git")
    monkeypatch.setattr(run, "git_update", boom)
    run_main(monkeypatch, "-UP")
    assert "binary_update" in names(env)


def test_binary_update_lists_each_tool(env, monkeypatch, capsys):
    import VibraVid.utils.upload.update as upd
    monkeypatch.setattr(upd, "check_all_binaries_update", lambda: {"ffmpeg": {"success": True, "message": "ok"}})
    run_main(monkeypatch, "--binary-update")
    out = capsys.readouterr().out
    assert "Binary update for: ffmpeg" in out and "ffmpeg: ok" in out
    assert "auto_update_binaries" not in names(env)


def test_invalid_run_plan_exits_with_1(env, monkeypatch, capsys):
    env.plan_error = RunPlanError(["bad -sv"])
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch)
    assert exc.value.code == 1
    assert "bad -sv" in capsys.readouterr().out
    assert "apply_limits" not in names(env)


@pytest.mark.parametrize("branch", ["imported", "down", "remote"])
@pytest.mark.parametrize("ok, code", [(True, 0), (False, 1)])
def test_direct_download_paths_exit_with_their_result(env, monkeypatch, branch, ok, code):
    setattr(env, branch, (True, ok))
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch)
    assert exc.value.code == code
    assert "direct_site" not in names(env)


def test_global_search_returns_without_the_menu(env, monkeypatch):
    run_main(monkeypatch, "--global", "-s", "matrix")
    assert call_of(env, "global_search")[0] == ("matrix",)
    assert "direct_site" not in names(env)


def test_direct_site_selection_receives_the_selections_and_logs_the_command(env, monkeypatch):
    env.direct = True
    run_main(monkeypatch, "-i", "fakesite", "-s", "x", "-S", "1", "-E", "2-3", "--year", "2020")
    args, _ = call_of(env, "direct_site")
    assert args[3] == "x"
    assert args[4] == {"season": "1", "episode": "2-3", "year": "2020"}
    assert "equivalent_command" in names(env)
    assert "menu" not in names(env) and "force_exit" not in names(env)


def test_no_selections_when_no_season_episode_or_year(env, monkeypatch):
    run_main(monkeypatch, "-s", "x")
    assert call_of(env, "direct_site")[0][4] is None


# ── Interactive menu

def test_interactive_single_choice_when_close_console(env, monkeypatch):
    run_main(monkeypatch, "-s", "x")
    seq = names(env)
    assert seq.count("menu") == 1 and "ask" not in seq
    assert call_of(env, "run_function")[1] == {"search_terms": "x", "selections": None}
    assert seq.index("run_function") < seq.index("equivalent_command") < seq.index("force_exit")
    assert_post_run(env)


def test_interactive_global_choice(env, monkeypatch):
    env.menu = ["global"]
    run_main(monkeypatch, "-s", "x")
    assert "global_search" in names(env) and "run_function" not in names(env)
    assert "force_exit" in names(env)


def test_interactive_loop_repeats_until_no(env, monkeypatch):
    env.menu = ["0", "global"]
    env.answers = ["y", "n"]
    run_main(monkeypatch, "--close-console", "false")
    seq = names(env)
    assert seq.count("menu") == 2 and seq.count("ask") == 2
    assert seq.count("run_function") == 1 and seq.count("global_search") == 1
    assert seq[-2] == "force_exit"


def test_close_console_flag_overrides_config(env, monkeypatch):
    env.close_console = False
    run_main(monkeypatch, "--close-console", "true")
    assert "ask" not in names(env)


def test_pending_update_notice_shown_before_the_menu(env, monkeypatch):
    monkeypatch.setattr(run._startup_prefetch, "collect", lambda name, timeout: {"available": True})
    run_main(monkeypatch)
    seq = names(env)
    assert seq.index("update_notice") < seq.index("menu")


# ── Help

def test_site_only_help(env, monkeypatch, capsys):
    env.site.module.register_cli_args = lambda p: p.add_argument("--fake-opt", help="only fakesite")
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch, "-i", "fakesite", "--help")
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--fake-opt" in out and "--search" not in out


def test_generic_help_lists_other_sites_options(env, monkeypatch, capsys):
    module = types.ModuleType("VibraVid.services.fakesite")
    module.register_cli_args = lambda p: p.add_argument("--fake-opt", help="only fakesite")
    env.site = FakeSite(module)
    with pytest.raises(SystemExit) as exc:
        run_main(monkeypatch, "--help")
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--fake-opt" in out and "--search" in out
