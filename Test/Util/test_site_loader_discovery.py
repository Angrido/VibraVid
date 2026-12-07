# 07.12.26

"""Characterization tests for `load_search_functions`: which services are loaded, with which metadata,
and how every kind of broken or unusual service folder is reported."""

import logging
import os
import stat
import types

import pytest

from VibraVid.services._base import site_loader


class FakeCache:
    def __init__(self, manifest=None):
        self.manifest = manifest or {}
        self.saved = []

    def load(self, service, name):
        assert (service, name) == ("_site_loader", "manifest")
        return dict(self.manifest)

    def save(self, service, name, data, ttl=None):
        self.saved.append(dict(data))


class FakeConsole:
    def __init__(self):
        self.lines = []

    def print(self, text, *args, **kwargs):
        self.lines.append(str(text))


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = types.SimpleNamespace(cache=FakeCache(), console=FakeConsole(), root=tmp_path)
    monkeypatch.setattr(site_loader, "disk_cache", state.cache)
    monkeypatch.setattr(site_loader, "console", state.console)
    monkeypatch.setattr(site_loader, "get_is_binary_installation", lambda: False)
    monkeypatch.setattr(site_loader, "hidden_services", lambda: set())
    monkeypatch.setattr(site_loader, "_warned_unknown_hidden", set())
    monkeypatch.setattr(site_loader, "__file__", str(tmp_path / "default" / "_base" / "site_loader.py"))
    return state


def make_service(base, name, body):
    folder = base / name
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text(body, encoding="utf-8")
    return folder / "__init__.py"


def summary(loaded):
    return [
        (key, lazy.module_name, lazy.indice, lazy._use_for, lazy.source, lazy.base_path, lazy.has_cli_args)
        for key, lazy in loaded.items()
    ]


def load(monkeypatch, sources):
    monkeypatch.setattr(site_loader, "imp_sources", sources)
    return site_loader.load_search_functions()


def test_custom_source_is_parsed_sorted_and_renumbered(env, monkeypatch, caplog):
    src = env.root / "custom"
    make_service(src, "zeta", 'indice = 9\n_useFor = "Anime"\n')
    make_service(src, "alpha", "indice=4\n_useFor='Film_Serie'\n\ndef register_cli_args(parser):\n    pass\n")
    make_service(src, "_helper", "indice = 0\n")
    # Not services: plain files (the real services/ folder has AGENTS.md), caches and dot folders with sub-folders.
    (src / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
    for folder in ("__pycache__/sub", ".git/objects", ".github/workflows"):
        (src / folder).mkdir(parents=True)
    caplog.set_level(logging.DEBUG, logger=site_loader.__name__)

    loaded = load(monkeypatch, ["", "  ", str(src)])

    assert summary(loaded) == [
        ("alpha_search", "alpha", 0, "Film_Serie", str(src), str(src), True),
        ("zeta_search", "zeta", 1, "Anime", str(src), str(src), False),
    ]
    assert "Skipping helper module '_helper'" in caplog.text
    # Custom sources are never rewritten.
    assert (src / "zeta" / "__init__.py").read_text(encoding="utf-8").startswith("indice = 9")
    assert env.console.lines == []
    assert set(env.cache.saved[-1]) == {str(src / "alpha" / "__init__.py"), str(src / "zeta" / "__init__.py")}


def test_broken_metadata_is_reported_and_skipped(env, monkeypatch, caplog):
    src = env.root / "custom"
    make_service(src, "noindice", '_useFor = "Serie"\n')
    make_service(src, "nousefor", "indice = 1\n")
    make_service(src, "badindice", 'indice = abc\n_useFor = "Serie"\n')
    make_service(src, "oddtype", 'indice = 2\n_useFor = "Podcast"\n')
    make_service(src, "good", 'indice = 3\n_useFor = "Live"\n')

    loaded = load(monkeypatch, [str(src)])

    assert [lazy.module_name for lazy in loaded.values()] == ["oddtype", "good"]
    # glob order is filesystem-dependent: compare as sets of lines.
    assert sorted(env.console.lines) == sorted([
        "[red]Error: Module 'badindice' is missing 'indice' declaration[/red]",
        "[red]Error: Module 'noindice' is missing 'indice' declaration[/red]",
        "[red]Error: Module 'nousefor' is missing '_useFor' declaration[/red]",
        "[yellow]Warning: Module 'oddtype' declares unknown _useFor='Podcast' (expected: Anime, Film_Serie, Live, Serie, Song, Tor)[/yellow]",
    ])
    assert "Failed to parse indice value" in caplog.text
    assert "3 module(s) were found but not loaded due to configuration errors" in caplog.text


def test_first_source_wins_and_duplicate_indices_are_warned(env, monkeypatch, caplog):
    first, second = env.root / "one", env.root / "two"
    make_service(first, "shared", 'indice = 1\n_useFor = "Serie"\n')
    make_service(second, "shared", 'indice = 5\n_useFor = "Anime"\n')
    make_service(second, "other", 'indice = 1\n_useFor = "Anime"\n')
    caplog.set_level(logging.INFO, logger=site_loader.__name__)

    loaded = load(monkeypatch, [str(first), str(second)])

    assert summary(loaded) == [
        ("shared_search", "shared", 0, "Serie", str(first), str(first), False),
        ("other_search", "other", 1, "Anime", str(second), str(second), False),
    ]
    assert f"Skipping duplicate module 'shared' from source '{second}'" in caplog.text
    assert env.console.lines == ["[yellow]Warning: Duplicate indice=1 for modules 'other' and 'shared'[/yellow]"]
    # The skipped duplicate still counts as a service folder.
    assert "1 module(s) were found but not loaded due to configuration errors" in caplog.text


def test_missing_and_unresolved_sources_are_skipped(env, monkeypatch, caplog):
    monkeypatch.setattr(site_loader.git_source, "is_remote_source", lambda s: s.startswith("git+"))
    monkeypatch.setattr(site_loader.git_source, "redact", lambda s: "git+<redacted>")
    monkeypatch.setattr(site_loader.git_source, "resolve_remote_source", lambda s: None)

    loaded = load(monkeypatch, [str(env.root / "nowhere"), "git+https://token@example/repo"])

    assert loaded == {}
    assert f"Import source path not found: {env.root / 'nowhere'}" in caplog.text
    assert "Could not resolve imp_service git source: git+<redacted>" in caplog.text
    assert env.console.lines == ["[red]Error: Could not resolve imp_service git source: git+<redacted>[/red]"]


def test_resolved_git_source_uses_the_redacted_label(env, monkeypatch):
    checkout = env.root / "checkout"
    make_service(checkout, "remote", 'indice = 0\n_useFor = "Serie"\n')
    monkeypatch.setattr(site_loader.git_source, "is_remote_source", lambda s: True)
    monkeypatch.setattr(site_loader.git_source, "redact", lambda s: "git+<redacted>")
    monkeypatch.setattr(site_loader.git_source, "resolve_remote_source", lambda s: str(checkout))

    loaded = load(monkeypatch, ["git+https://token@example/repo"])

    assert summary(loaded) == [("remote_search", "remote", 0, "Serie", "git+<redacted>", str(checkout), False)]


def test_default_source_rewrites_out_of_order_indices(env, monkeypatch, caplog):
    base = env.root / "default"
    make_service(base, "late", 'indice = 7\n_useFor = "Serie"\n')
    make_service(base, "early", '# 01.01.25\nindice = 3\n_useFor = "Anime"\n')
    caplog.set_level(logging.INFO, logger=site_loader.__name__)

    loaded = load(monkeypatch, ["default"])

    assert summary(loaded) == [
        ("early_search", "early", 0, "Anime", "default", str(base), False),
        ("late_search", "late", 1, "Serie", "default", str(base), False),
    ]
    assert (base / "early" / "__init__.py").read_text(encoding="utf-8") == '# 01.01.25\nindice = 0\n_useFor = "Anime"\n'
    assert (base / "late" / "__init__.py").read_text(encoding="utf-8") == 'indice = 1\n_useFor = "Serie"\n'
    assert "Updating indice for module early: 3 -> 0" in caplog.text
    manifest = env.cache.saved[-1]
    assert manifest[str(base / "early" / "__init__.py")]["indice"] == 0
    assert manifest[str(base / "late" / "__init__.py")]["indice"] == 1

    # Second run: indices now match, nothing is rewritten.
    env.cache.manifest = manifest
    env.cache.saved.clear()
    caplog.clear()
    load(monkeypatch, ["default"])
    assert "Updating indice" not in caplog.text
    assert env.cache.saved == []


def test_hidden_services_keep_their_place_in_the_numbering(env, monkeypatch, caplog):
    base = env.root / "default"
    for name, indice in (("a", 0), ("b", 1), ("c", 2)):
        make_service(base, name, f'indice = {indice}\n_useFor = "Serie"\n')
    monkeypatch.setattr(site_loader, "hidden_services", lambda: {"b", "ghost"})
    caplog.set_level(logging.INFO, logger=site_loader.__name__)

    loaded = load(monkeypatch, ["default"])

    assert [(lazy.module_name, lazy.indice) for lazy in loaded.values()] == [("a", 0), ("c", 1)]
    assert "Module 'b' is in hidden_services: not loaded." in caplog.text
    assert "hidden_services lists unknown service(s): ghost" in caplog.text
    assert "were found but not loaded" not in caplog.text
    assert (base / "c" / "__init__.py").read_text(encoding="utf-8").startswith("indice = 2")

    caplog.clear()
    load(monkeypatch, ["default"])
    assert "unknown service(s)" not in caplog.text  # warned once per process


def test_manifest_hit_skips_parsing_and_stale_entries_are_pruned(env, monkeypatch):
    src = env.root / "custom"
    init = make_service(src, "cached", 'indice = 0\n_useFor = "Serie"\n')
    stat = os.stat(init)
    env.cache.manifest = {
        str(init): {"mtime": stat.st_mtime, "size": stat.st_size, "indice": 4, "use_for": "Song", "has_cli_args": True},
        "gone/__init__.py": {"mtime": 1, "size": 1, "indice": 0, "use_for": "Serie"},
    }

    loaded = load(monkeypatch, [str(src)])

    assert summary(loaded) == [("cached_search", "cached", 0, "Song", str(src), str(src), True)]
    assert list(env.cache.saved[-1]) == [str(init)]


def test_manifest_without_changes_is_not_saved(env, monkeypatch):
    src = env.root / "custom"
    init = make_service(src, "cached", 'indice = 0\n_useFor = "Serie"\n')
    stat = os.stat(init)
    env.cache.manifest = {str(init): {"mtime": stat.st_mtime, "size": stat.st_size, "indice": 0, "use_for": "Serie"}}
    load(monkeypatch, [str(src)])
    assert env.cache.saved == []


def test_unreadable_init_is_reported(env, monkeypatch):
    src = env.root / "custom"
    (src / "broken" / "__init__.py").mkdir(parents=True)  # a folder where the file should be

    loaded = load(monkeypatch, [str(src)])

    # The folder is matched by the __init__.py glob and, having a sub-folder and no __init__.py file, also looks compiled.
    assert loaded == {}
    assert env.console.lines[0] == "[yellow]Warning: compiled service 'broken' has no build matching this Python/OS[/yellow]"
    assert env.console.lines[1].startswith("[red]Error: Could not read metadata from broken: ")
    assert len(env.console.lines) == 2


# ── Compiled services (no __init__.py, one variant folder per platform)

def make_compiled(base, name, variant="cp313-win_amd64"):
    (base / name / variant).mkdir(parents=True)


def test_compiled_service_without_matching_build_is_counted_and_warned(env, monkeypatch, caplog):
    src = env.root / "custom"
    make_compiled(src, "nobuild")
    make_compiled(src, "_private")
    make_service(src, "plain", 'indice = 0\n_useFor = "Serie"\n')
    monkeypatch.setattr(site_loader.CompiledService, "find_entry", lambda self: None)

    loaded = load(monkeypatch, [str(src)])

    assert [lazy.module_name for lazy in loaded.values()] == ["plain"]
    assert env.console.lines == ["[yellow]Warning: compiled service 'nobuild' has no build matching this Python/OS[/yellow]"]
    assert "Compiled service 'nobuild' has no build for this system (variants: cp313-win_amd64)" in caplog.text
    assert "1 module(s) were found but not loaded" in caplog.text


@pytest.mark.parametrize("source", ["custom", "default"])
def test_compiled_service_metadata_comes_from_the_imported_module(env, monkeypatch, source):
    base = env.root / source
    make_compiled(base, "binsvc")
    entry = base / "binsvc" / "cp313-win_amd64" / "binsvc.pyd"
    entry.write_bytes(b"\0")
    loaded_as = []

    def fake_load(self, qualified):
        loaded_as.append(qualified)
        module = types.ModuleType(qualified)
        module.indice, module._useFor = 0, "Tor"
        module.register_cli_args = lambda parser: None
        return module

    monkeypatch.setattr(site_loader.CompiledService, "find_entry", lambda self: str(entry))
    monkeypatch.setattr(site_loader.CompiledService, "load", fake_load)

    loaded = load(monkeypatch, ["default" if source == "default" else str(base)])

    label = "default" if source == "default" else str(base)
    assert summary(loaded) == [("binsvc_search", "binsvc", 0, "Tor", label, str(base), True)]
    assert loaded_as == ["VibraVid.services.binsvc" if source == "default" else "binsvc"]
    assert list(env.cache.saved[-1]) == [str(entry)]


def test_compiled_service_import_error_is_reported(env, monkeypatch):
    src = env.root / "custom"
    make_compiled(src, "binsvc")
    entry = src / "binsvc" / "cp313-win_amd64" / "binsvc.pyd"
    entry.write_bytes(b"\0")
    monkeypatch.setattr(site_loader.CompiledService, "find_entry", lambda self: str(entry))

    def boom(self, qualified):
        raise ImportError("DLL load failed")
    monkeypatch.setattr(site_loader.CompiledService, "load", boom)

    assert load(monkeypatch, [str(src)]) == {}
    assert env.console.lines == ["[red]Error: Could not read metadata from binsvc: DLL load failed[/red]"]


def test_binary_installation_reads_the_bundled_services(env, monkeypatch):
    bundle = env.root / "bundle"
    make_service(bundle / "VibraVid" / "services", "packed", 'indice = 0\n_useFor = "Serie"\n')
    monkeypatch.setattr(site_loader, "get_is_binary_installation", lambda: True)
    monkeypatch.setattr(site_loader.sys, "_MEIPASS", str(bundle), raising=False)

    loaded = load(monkeypatch, ["default"])

    assert [(lazy.module_name, lazy.base_path) for lazy in loaded.values()] == [
        ("packed", os.path.join(str(bundle), "VibraVid", "services"))
    ]


def test_broken_first_copy_lets_the_next_source_load(env, monkeypatch, caplog):
    first, second = env.root / "one", env.root / "two"
    make_service(first, "shared", "indice = 1\n")  # no _useFor: not loaded
    make_service(second, "shared", 'indice = 5\n_useFor = "Anime"\n')

    loaded = load(monkeypatch, [str(first), str(second)])

    assert summary(loaded) == [("shared_search", "shared", 0, "Anime", str(second), str(second), False)]
    assert env.console.lines == ["[red]Error: Module 'shared' is missing '_useFor' declaration[/red]"]


# ── Index rewrite guards (default source only)

def test_compiled_default_service_out_of_place_is_not_rewritten(env, monkeypatch):
    base = env.root / "default"
    make_service(base, "aaa", 'indice = 0\n_useFor = "Serie"\n')
    make_compiled(base, "binsvc")
    entry = base / "binsvc" / "cp313-win_amd64" / "binsvc.pyd"
    entry.write_bytes(b"\0")

    def fake_load(self, qualified):
        module = types.ModuleType(qualified)
        module.indice, module._useFor = 5, "Tor"
        return module

    monkeypatch.setattr(site_loader.CompiledService, "find_entry", lambda self: str(entry))
    monkeypatch.setattr(site_loader.CompiledService, "load", fake_load)

    loaded = load(monkeypatch, ["default"])

    # binsvc moves from 5 to 1, but it has no __init__.py to rewrite: no warning, nothing created.
    assert [(lazy.module_name, lazy.indice) for lazy in loaded.values()] == [("aaa", 0), ("binsvc", 1)]
    assert env.console.lines == []
    assert not (base / "binsvc" / "__init__.py").exists()


def test_read_only_init_out_of_place_warns_and_still_loads(env, monkeypatch):
    base = env.root / "default"
    make_service(base, "aaa", 'indice = 0\n_useFor = "Serie"\n')
    init = make_service(base, "locked", 'indice = 3\n_useFor = "Anime"\n')
    os.chmod(init, stat.S_IREAD)
    try:
        loaded = load(monkeypatch, ["default"])
    finally:
        os.chmod(init, stat.S_IREAD | stat.S_IWRITE)

    assert [(lazy.module_name, lazy.indice) for lazy in loaded.values()] == [("aaa", 0), ("locked", 1)]
    assert len(env.console.lines) == 1
    assert env.console.lines[0].startswith("[yellow]Warning: Could not update indice in locked: ")
    assert init.read_text(encoding="utf-8").startswith("indice = 3")
