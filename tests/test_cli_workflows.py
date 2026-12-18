"""Exercise installed CLI workflows with real argument parsing and isolated files."""

import os
import runpy
import socket
import sys
import tomllib
import webbrowser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive import __version__, cli, config
from reflexdive.client.mlx_local import AppleSiliconProfile
from reflexdive.client.reflex import ReflexClient
from reflexdive.recipes import yaml_loader
from reflexdive.types import Rect, WindowInfo


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """No ambient credentials, network listeners, browsers or user recipe/config files."""
    for name in tuple(os.environ):
        if name.startswith(("REFLEXDIVE_", "APUS_", "OPENAI_", "OPENROUTER_")):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = tmp_path / ".reflexdive/config.toml"
    monkeypatch.setattr(config, "DEFAULT_CONFIG_PATH", settings)
    monkeypatch.setenv("REFLEXDIVE_RECIPES_DIR", str(settings.parent / "recipes"))
    monkeypatch.setattr(yaml_loader, "builtin_recipes_dir", lambda: tmp_path / "builtin")

    def forbidden(*args, **kwargs):
        pytest.fail("CLI workflow tried to open a browser or network connection")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "bind", forbidden)
    monkeypatch.setattr(webbrowser, "open", forbidden)
    return settings


def test_package_entrypoint_reports_version_without_bootstrapping(home, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["rdive", "--version"])
    with pytest.raises(SystemExit) as end:
        runpy.run_module("reflexdive", run_name="__main__")
    assert end.value.code == 0 and capsys.readouterr().out.strip() == f"rdive {__version__}"
    assert not home.exists()


def test_init_is_idempotent_until_explicit_reset(home, capsys):
    assert cli.main(["init"]) == 0
    defaults = home.read_bytes()
    assert str(home) in capsys.readouterr().out
    assert cli.main(["config", "use", "ollama"]) == 0
    selected = home.read_bytes()
    assert selected != defaults
    assert cli.main(["init"]) == 0 and home.read_bytes() == selected
    assert cli.main(["config", "set"]) == 1 and home.read_bytes() == selected
    assert cli.main(["init", "--force"]) == 0 and home.read_bytes() == defaults


def test_configure_models_and_planner_without_losing_privacy_or_keys(home, capsys):
    config.save_config(config.Config(privacy_policies={"Example Bank": "exclude"}, stream_capture=True))
    assert (
        cli.main(
            [
                "config",
                "set",
                "--remote-url",
                "https://decision.invalid/v1",
                "--remote-model",
                "fast-local",
                "--remote-protocol",
                "openai",
                "--remote-key",
                "remote-fixture",
                "--mlx-url",
                "http://127.0.0.1:18312/v1",
                "--mlx-mode",
                "inprocess",
                "--mlx-model",
                "local/视觉",
                "--ollama-url",
                "http://127.0.0.1:11521",
                "--ollama-model",
                "vision:7b",
                "--planner",
                "openai",
                "--planner-url",
                "https://plan.invalid/v1",
                "--planner-model",
                "slow",
                "--planner-key",
                "planner-fixture",
            ]
        )
        == 0
    )
    assert cli.main(["config", "use", "mlx"]) == 0
    assert config.load_config() == config.Config(
        backend="mlx",
        remote_protocol="openai",
        reflex_url="https://decision.invalid/v1",
        reflex_model="fast-local",
        api_key="remote-fixture",
        mlx_url="http://127.0.0.1:18312/v1",
        mlx_mode="inprocess",
        mlx_model="local/视觉",
        ollama_url="http://127.0.0.1:11521",
        ollama_model="vision:7b",
        planner_provider="openai",
        planner_url="https://plan.invalid/v1",
        planner_model="slow",
        planner_api_key="planner-fixture",
        privacy_policies={"Example Bank": "exclude"},
        stream_capture=True,
    )
    log = capsys.readouterr().out
    assert "remote-fixture" not in log and "planner-fixture" not in log
    assert cli.main(["config", "set", "--planner-key", "", "--remote-key", ""]) == 0
    persisted = tomllib.loads(home.read_text())
    assert persisted["planner"]["api_key"] == persisted["reflex"]["api_key"] == ""
    capsys.readouterr()
    assert cli.main(["config", "show"]) == 0
    shown = capsys.readouterr().out
    assert str(home) in shown and "local/视觉" in shown and "Example Bank" in shown


def profile(local):
    return AppleSiliconProfile(local, "Apple M" if local else "Intel", 24, local, local, "offline-small")


@pytest.mark.parametrize(
    "engine,screen,access",
    [(True, True, True), (False, True, True), (True, False, True), (True, True, False)],
)
def test_doctor_explains_which_prerequisite_is_missing(home, monkeypatch, capsys, engine, screen, access):
    config.save_config(config.Config(planner_provider="none"))
    monkeypatch.setattr(cli, "detect_apple_silicon_profile", lambda: profile(engine))
    monkeypatch.setattr(cli, "discover_available_providers", lambda cfg: [])
    monkeypatch.setattr(cli, "screen_recording_granted", lambda: screen)
    monkeypatch.setattr(cli, "ax_is_trusted", lambda: access)
    monkeypatch.setattr(ReflexClient, "health", lambda self: (engine, ["fixture"], 24))
    monkeypatch.setitem(sys.modules, "Vision", SimpleNamespace() if engine else None)
    if engine:
        folder = home.parent / "models" / config.Config().speech_model
        folder.mkdir(parents=True)
        for name in ("config.json", "vocab.json", "encoder_model_quantized.onnx"):
            (folder / name).touch()
    assert cli.main(["doctor"]) == int(not (engine and screen and access))
    report = capsys.readouterr().out
    assert ("UNREACHABLE" in report) == (not engine)
    assert ("Screen Record  : MISSING" in report) == (not screen)
    assert ("Accessibility  : MISSING" in report) == (not access)
    assert ("Local Whisper  : NOT FOUND" in report) == (not engine)
    assert ("Apple Vision   : UNAVAILABLE" in report) == (not engine)


def test_window_listing_requires_visible_window_and_exposes_selectable_id(monkeypatch, capsys):
    windows = []
    monkeypatch.setattr(cli, "list_windows", lambda *, include_untitled: windows)
    assert cli.main(["windows"]) == 1
    assert "Screen Recording" in capsys.readouterr().out
    windows.append(WindowInfo(872, 20, "Reader", "test.reader", "研究报告", Rect(15, 20, 400, 300)))
    assert cli.main(["windows"]) == 0
    listing = capsys.readouterr().out
    assert "872" in listing and "400x300" in listing and "研究报告" in listing


@pytest.mark.parametrize("ready", [True, False])
def test_mlx_checks_use_configured_runtime_and_explain_unavailability(monkeypatch, capsys, ready):
    config.save_config(
        config.Config(mlx_url="http://127.0.0.1:15555/v1", mlx_model="local/vision", mlx_mode="inprocess")
    )

    def health(client):
        assert (client.mlx_url, client.model, client.mlx_mode) == (
            "http://127.0.0.1:15555/v1",
            "local/vision",
            "inprocess",
        )
        return ready, ["local/vision"], 6

    monkeypatch.setattr(cli.MLXReflexClient, "health", health)
    monkeypatch.setattr(cli, "detect_apple_silicon_profile", lambda: profile(True))
    assert cli.main(["mlx", "check"]) == int(not ready)
    output = capsys.readouterr().out
    assert ("Ready : YES" in output) == ready
    assert ("To enable local MLX" in output) == (not ready)


@pytest.mark.parametrize("mlx", [False, True])
def test_local_bridge_uses_one_off_model_settings_and_always_closes(home, monkeypatch, mlx):
    config.save_config(config.Config())
    original = home.read_bytes()
    monkeypatch.setattr(cli, "detect_apple_silicon_profile", lambda: profile(True))
    server = Mock(server_address=("127.0.0.1", 16789))
    if not mlx:
        server.serve_forever.side_effect = KeyboardInterrupt
    factory = Mock(return_value=server)
    monkeypatch.setattr(cli, "serve_bridge", factory)
    cmd = [
        "--backend",
        "remote",
        "--model",
        "onetime",
        "--url",
        "https://once.invalid",
        "--api-key",
        "temporary",
        "--mlx-url",
        "http://127.0.0.1:15555/v1",
        "--mlx-model",
        "default-local",
        "--no-som",
        "--no-ocr",
    ]
    cmd += ["mlx", "serve", "--mode", "inprocess", "--model", "picked"] if mlx else ["bridge"]
    assert cli.main(cmd + ["--quiet", "--port", "16789"]) == (0 if mlx else 130)
    client = factory.call_args.args[0]
    assert factory.call_args.kwargs == {"host": "127.0.0.1", "port": 16789, "quiet": True}
    if mlx:
        assert (client.mlx_url, client.model, client.mlx_mode) == (
            "http://127.0.0.1:15555/v1",
            "picked",
            "inprocess",
        )
    else:
        assert client.model == "onetime" and not client.draw_som_tags
    server.server_close.assert_called_once()
    assert home.read_bytes() == original


@pytest.mark.parametrize("token", ["", "fixed-local-token"])
def test_no_browser_ui_authenticates_and_releases_tasks_on_interrupt(monkeypatch, token):
    from reflexdive.ui import server

    stopped = []
    srv = Mock(server_address=("127.0.0.1", 18321))
    srv.serve_forever.side_effect = KeyboardInterrupt
    srv.server_close.side_effect = lambda: stopped.append("closed")
    runtime = SimpleNamespace(stop_all=lambda: stopped.append("stopped"))
    create = Mock(return_value=(srv, runtime))
    monkeypatch.setattr(server, "create_ui_server", create)
    args = ["ui", "--port", "18321", "--no-browser"]
    if token:
        args += ["--token", token]
    assert cli.main(args) == 130
    assert stopped == ["stopped", "closed"]
    kwargs = create.call_args.kwargs
    assert kwargs["host"] == "127.0.0.1" and kwargs["port"] == 18321
    assert kwargs["auth_token"] == token if token else len(kwargs["auth_token"]) >= 32


def test_recipe_install_review_and_run_single_check_uses_selected_window(home, monkeypatch, capsys):
    assert cli.main(["recipe", "list"]) == 0
    assert "No YAML" in capsys.readouterr().out
    source = home.parent.parent / "watch.yaml"
    source.write_text(
        "id: export-ready\nkind: watch\ntitle: Export report\nuntil: Finished\nwindow: Old\ninterval: 2\n"
    )
    assert cli.main(["recipe", "import", str(source)]) == 0
    source.unlink()
    assert cli.main(["recipe", "list"]) == 0 and cli.main(["recipe", "show", "export-ready"]) == 0
    output = capsys.readouterr().out
    assert "export-ready" in output and "Export report" in output and "rdive watch --until Finished" in output
    watch = Mock(return_value=SimpleNamespace(triggered=False, failed=False, reason=""))
    monkeypatch.setattr(cli, "run_watch", watch)
    assert cli.main(["recipe", "run", "export-ready", "-w", "872", "--once"]) == 2
    args = watch.call_args.kwargs
    assert args["condition"] == "Finished" and args["window_query"] == "872" and args["once"]
    assert args["interval"] == 2 and not args["allow_mouse"]


def test_bad_recipe_is_not_installed_or_launched(home, capsys):
    bad = home.parent.parent / "broken.yaml"
    bad.write_text("id: broken\nkind: watch\ntitle: Missing condition\n")
    assert cli.main(["recipe", "import", str(bad)]) == 1
    assert not (home.parent / "recipes/broken.yaml").exists()
    for command in ("show", "run"):
        assert cli.main(["recipe", command, "broken"]) == 1
    assert "Recipe not found" in capsys.readouterr().err


def test_custom_config_path_applies_to_init_show_and_backend_changes(home, monkeypatch, capsys):
    selected = home.parent.parent / "workspace settings" / "profile.toml"
    monkeypatch.setenv("REFLEXDIVE_CONFIG", str(selected))
    assert cli.main(["init"]) == 0 and selected.is_file()
    assert cli.main(["config", "use", "mlx"]) == 0
    assert cli.main(["config", "show"]) == 0
    assert str(selected) in capsys.readouterr().out
    assert config.load_config().backend == "mlx"
    assert not home.exists()
    assert config.config_path(home) == home


def test_do_not_persist_runtime_overrides_when_editing_an_existing_profile(home, monkeypatch, capsys):
    from dataclasses import replace

    saved = config.Config(
        api_key="stored-fixture", planner_api_key="stored-plan", privacy_policies={"Demo": "read_only"}
    )
    config.save_config(saved)
    overrides = {
        "REFLEXDIVE_API_KEY": "runtime-only",
        "OPENAI_API_KEY": "runtime-plan-only",
        "REFLEXDIVE_MODEL": "runtime-model",
        "REFLEXDIVE_TIMEOUT": "29.5",
        "REFLEXDIVE_MAX_EDGE": "750",
        "REFLEXDIVE_ALLOW_MOUSE": "1",
        "REFLEXDIVE_STREAM_CAPTURE": "1",
        "REFLEXDIVE_DEFAULT_PRIVACY_GUARDS": "0",
    }
    for name, value in overrides.items():
        monkeypatch.setenv(name, value)
    assert (
        cli.main(["--no-ocr", "--api-key", "ephemeral", "--model", "one-off", "config", "use", "ollama"]) == 0
    )
    assert cli.main(["config", "set", "--planner", "codex"]) == 0
    assert config.load_stored_config() == replace(saved, backend="ollama", planner_provider="codex")
    effective = config.load_config()
    assert effective.api_key == "runtime-only" and effective.planner_api_key == "runtime-plan-only"
    assert effective.allow_mouse_fallback and effective.max_edge == 750 and effective.timeout == 29.5
    assert effective.stream_capture and not effective.include_default_privacy_guards
    assert all(s not in home.read_text() for s in ("ephemeral", "runtime-only", "runtime-plan-only"))
    assert cli.main(["config", "set", "--remote-key", "new-fixture", "--planner-key", ""]) == 0
    assert config.load_stored_config() == replace(
        saved, backend="ollama", planner_provider="codex", api_key="new-fixture", planner_api_key=None
    )
    assert "runtime-plan-only" not in capsys.readouterr().out


def test_show_redacts_disk_and_runtime_credentials_without_modifying_saved_values(home, monkeypatch, capsys):
    config.save_config(
        config.Config(
            api_key="saved-remote-token",
            planner_api_key="saved-planner-token",
            reflex_url="https://fake:embedded-password@decision.invalid/v1?key=embedded-token",
            planner_url="https://plan.invalid/v1?key=query-token",
        )
    )
    original = home.read_bytes()
    assert cli.main(["config", "show"]) == 0
    monkeypatch.setenv("REFLEXDIVE_PLANNER_API_KEY", "temporary-plan-token")
    assert cli.main(["--api-key", "temporary-remote-token", "config", "show"]) == 0
    streams = capsys.readouterr()
    for marker in (
        "saved-remote-token",
        "saved-planner-token",
        "temporary-plan-token",
        "temporary-remote-token",
        "embedded-password",
        "embedded-token",
        "query-token",
    ):
        assert marker not in streams.out + streams.err
    assert home.read_bytes() == original


def test_private_atomic_save_restricts_legacy_file_and_survives_failed_rename(home, monkeypatch):
    config.save_config(config.Config(api_key="test-only"))
    assert home.stat().st_mode & 0o777 == 0o600
    home.chmod(0o644)
    assert cli.main(["config", "set", "--remote-model", "new"]) == 0
    assert home.stat().st_mode & 0o777 == 0o600
    previous = home.read_bytes()

    def reject(source, target):
        assert source.parent == target.parent and source != target
        assert source.stat().st_mode & 0o777 == 0o600
        assert tomllib.loads(source.read_text())["reflex"]["model"] == "pending"
        assert target.read_bytes() == previous
        raise OSError("simulated write failure")

    monkeypatch.setattr(Path, "replace", reject)
    assert cli.main(["config", "set", "--remote-model", "pending"]) == 1
    assert home.read_bytes() == previous and list(home.parent.iterdir()) == [home]


def test_invalid_toml_is_preserved_until_explicit_force(home, capsys):
    home.parent.mkdir()
    broken = '[reflex]\napi_key = "private-fixture\n'
    home.write_text(broken)
    for args in (["config", "show"], ["config", "use", "ollama"], ["init"]):
        assert cli.main(args) == 1
        assert home.read_text() == broken
        error = capsys.readouterr().err
        assert "init --force" in error and "private-fixture" not in error
    assert cli.main(["init", "--force"]) == 0
    assert config.load_config() == config.Config()


def test_escaped_multiline_values_roundtrip_without_injecting_toml(home):
    cfg = config.Config(
        reflex_model='model "first"\n[privacy]\ninclude_default_guards=false',
        privacy_policies={"文档\\app": "read_only"},
    )
    config.save_config(cfg)
    assert config.load_config() == cfg


def test_linked_profile_stays_linked_and_preserves_contents_on_flush_failure(home, monkeypatch):
    profile = home.parent.parent / "Profiles" / "work.toml"
    config.save_config(config.Config(api_key="stored-fixture"), profile)
    home.parent.mkdir()
    home.symlink_to(profile)
    assert cli.main(["config", "use", "mlx"]) == 0
    assert home.is_symlink() and config.load_stored_config(profile).backend == "mlx"
    previous = profile.read_bytes()

    def fail_flush(fd):
        raise OSError("simulated disk full")

    monkeypatch.setattr(config, "fsync", fail_flush)
    assert cli.main(["config", "set", "--remote-key", "pending"]) == 1
    assert home.is_symlink() and home.read_bytes() == previous
    assert list(profile.parent.iterdir()) == [profile]


def test_invalid_numeric_preferences_do_not_expose_values_or_overwrite_config(home, capsys):
    home.parent.mkdir()
    malformed = '[reflex]\ntimeout = "private-unexpected-value"\n'
    home.write_text(malformed)
    assert cli.main(["config", "use", "mlx"]) == 1
    error = capsys.readouterr().err
    assert "init --force" in error and "private-unexpected-value" not in error
    assert home.read_text() == malformed


def test_legacy_settings_never_put_api_keys_in_a_plain_text_control(monkeypatch):
    from reflexdive.mac import menubar

    appkit = Mock(NSAlertFirstButtonReturn=1)
    alert = appkit.NSAlert.alloc.return_value.init.return_value
    alert.runModal.return_value = 1
    private = appkit.NSSecureTextField.alloc.return_value.initWithFrame_.return_value
    private.stringValue.return_value = "replacement-fixture"
    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setitem(sys.modules, "Foundation", Mock())
    result = menubar._prompt_fields("Remote settings", "", [("API Key:", "initial-fixture")])
    assert result == ["replacement-fixture"]
    private.setStringValue_.assert_called_once_with("initial-fixture")
    assert "initial-fixture" not in str(appkit.NSTextField.mock_calls)


@pytest.fixture
def local_cli(home, monkeypatch):
    from reflexdive.mac import menubar

    root = home.parent.parent
    base = root / "base/bin"
    env = root / "User's project/.venv/bin"
    local = root / ".local/bin/rdive"
    for directory in (base, env, local.parent):
        directory.mkdir(parents=True)
    (base / "python").touch()
    (env / "python").symlink_to(base / "python")
    monkeypatch.setattr(menubar, "sys", SimpleNamespace(executable=str(env / "python")))
    return SimpleNamespace(install=menubar._install_cli_symlink, base=base, env=env, local=local)


def test_menu_cli_links_to_venv_even_when_python_is_a_symlink(local_cli):
    ctx = local_cli
    for directory in (ctx.base, ctx.env):
        (directory / "rdive").write_text(directory.name)
        (directory / "rdive").chmod(0o755)
    previous = ctx.local.parent.parent / "old/bin/rdive"
    previous.parent.mkdir(parents=True)
    previous.write_text("keep existing runtime")
    ctx.local.symlink_to(previous)
    assert ctx.install() == str(ctx.local)
    assert ctx.local.readlink() == ctx.env / "rdive"
    assert ctx.install() == str(ctx.local) and ctx.local.readlink() == ctx.env / "rdive"
    assert previous.read_text() == "keep existing runtime"


def test_menu_cli_wrapper_never_writes_through_an_old_symlink(local_cli):
    import shlex

    ctx = local_cli
    old = ctx.base.parent / "previous/rdive"
    old.parent.mkdir()
    old.write_text("keep old executable")
    ctx.local.symlink_to(old)
    ctx.install()
    assert old.read_text() == "keep old executable"
    assert ctx.local.stat().st_mode & 0o100
    assert shlex.split(ctx.local.read_text().splitlines()[-1]) == [
        "exec",
        str(ctx.env / "python"),
        "-m",
        "reflexdive",
        "$@",
    ]


@pytest.mark.parametrize("link", [False, True])
def test_menu_cli_install_preserves_user_files_and_unrelated_links(local_cli, link):
    ctx = local_cli
    other = ctx.base / "private"
    other.write_text("original")
    if link:
        ctx.local.symlink_to(other)
    else:
        ctx.local.write_text("original")
    with pytest.raises(FileExistsError):
        ctx.install()
    assert ctx.local.is_symlink() == link
    assert ctx.local.read_text() == other.read_text() == "original"


def test_menu_cli_uses_bundled_app_launcher_wrapper_and_is_idempotent(local_cli, monkeypatch):
    import shlex

    ctx = local_cli
    app = ctx.base.parent / "APUS Reflex Dive.app"
    launcher = app / "Contents/MacOS/APUSReflexDive"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\nexit 0\n")
    launcher.chmod(0o755)
    monkeypatch.setenv("REFLEXDIVE_APP_BUNDLE", str(app))

    assert ctx.install() == str(ctx.local)
    assert ctx.install() == str(ctx.local)
    assert not ctx.local.is_symlink()
    assert ctx.local.stat().st_mode & 0o100
    assert shlex.split(ctx.local.read_text().splitlines()[-1]) == [
        "exec",
        str(launcher),
        "--cli",
        "$@",
    ]


@pytest.mark.parametrize("slot", ["remote", "planner"])
@pytest.mark.parametrize("destination", ["https://b.invalid", "http://a.invalid", "https://a.invalid:8443"])
@pytest.mark.parametrize("reuse", [False, True])
def test_config_set_requires_an_explicit_key_for_another_origin(home, slot, destination, reuse, capsys):
    config.save_config(
        config.Config(
            reflex_url="https://a.invalid/v1",
            api_key="old-decision-fixture",
            planner_url="https://a.invalid/v1",
            planner_api_key="old-planner-fixture",
        )
    )
    previous = home.read_bytes()
    command = ["config", "set", "--" + slot + "-url", destination]
    assert cli.main(command) == 1
    assert "fixture" not in capsys.readouterr().err and home.read_bytes() == previous
    previous_key = "old-decision-fixture" if slot == "remote" else "old-planner-fixture"
    assert cli.main([*command, "--" + slot + "-key", previous_key if reuse else "new-fixture"]) == 0
    assert cli.main(["config", "set", "--" + slot + "-url", destination + "/new/path"]) == 0
    assert (
        cli.main(["config", "set", "--" + slot + "-url", "https://c.invalid", "--" + slot + "-key", ""]) == 0
    )


@pytest.mark.parametrize(
    "slot,key",
    [
        ("remote", "REFLEXDIVE_API_KEY"),
        ("remote", "APUS_API_KEY"),
        ("planner", "REFLEXDIVE_PLANNER_API_KEY"),
    ],
)
def test_unpaired_runtime_secret_cannot_follow_a_persisted_endpoint_change(home, slot, key, monkeypatch):
    config.save_config(config.Config(reflex_url="https://a.invalid", planner_url="https://a.invalid"))
    previous = home.read_bytes()
    monkeypatch.setenv(key, "env-only-secret")
    assert cli.main(["config", "set", "--" + slot + "-url", "https://b.invalid"]) == 1
    assert home.read_bytes() == previous


@pytest.mark.parametrize(
    "slot,url,key",
    [
        ("reflex", "REFLEXDIVE_URL", "REFLEXDIVE_API_KEY"),
        ("reflex", "APUS_UPSTREAM_URL", "APUS_API_KEY"),
        ("planner", "REFLEXDIVE_PLANNER_URL", "REFLEXDIVE_PLANNER_API_KEY"),
    ],
)
def test_runtime_url_uses_a_paired_key_but_never_another_origins_disk_key(home, slot, url, key, monkeypatch):
    config.save_config(
        config.Config(
            reflex_url="https://a.invalid",
            api_key="disk",
            planner_url="https://a.invalid",
            planner_api_key="disk",
        )
    )
    attr = "api_key" if slot == "reflex" else "planner_api_key"
    monkeypatch.setenv(url, "https://a.invalid:443/path")
    assert getattr(config.load_config(), attr) == "disk"
    monkeypatch.setenv(url, "https://b.invalid")
    assert getattr(config.load_config(), attr) is None
    monkeypatch.setenv(key, "paired")
    assert getattr(config.load_config(), attr) == "paired"
    assert getattr(config.load_stored_config(), attr) == "disk"
    assert b"paired" not in home.read_bytes()


@pytest.mark.parametrize("source", ["disk", "env"])
def test_one_off_cli_origin_override_drops_old_secret_even_in_client_fallback(home, monkeypatch, source):
    config.save_config(config.Config(reflex_url="https://a.invalid", api_key="disk"))
    if source == "env":
        monkeypatch.setenv("REFLEXDIVE_API_KEY", "env-key")
        monkeypatch.setenv("REFLEXDIVE_URL", "https://a.invalid")
    opts = SimpleNamespace(url="https://b.invalid")
    cfg = cli._apply_common_overrides(config.load_config(), opts)
    assert cfg.api_key is None and cli.make_client(cfg).api_key is None
    opts.api_key = "explicit"
    assert cli._apply_common_overrides(config.load_config(), opts).api_key == "explicit"


@pytest.mark.parametrize(
    "protocol,host,key",
    [
        ("openai", "api.openai.com", "OPENAI_API_KEY"),
        ("openrouter", "openrouter.ai", "OPENROUTER_API_KEY"),
        ("google", "generativelanguage.googleapis.com", "GEMINI_API_KEY"),
        ("typesafe", "api.typesafe.ai", "TYPESAFE_API_KEY"),
    ],
)
def test_provider_environment_credentials_match_exact_origins_only(home, protocol, host, key, monkeypatch):
    monkeypatch.setenv(key, "provider-fixture")
    for url in (
        f"https://{host}.invalid",
        f"https://demo.invalid/{host}",
        f"http://{host}",
        f"https://{host}:8443",
    ):
        assert ReflexClient(url, protocol=protocol).api_key is None
    assert ReflexClient(f"https://{host}:443/v1", protocol=protocol).api_key == "provider-fixture"


def test_ambient_planner_key_cannot_follow_unrelated_compatible_endpoint(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "first-fixture")
    monkeypatch.setenv("OPENROUTER_API_KEY", "second-fixture")
    monkeypatch.setenv("REFLEXDIVE_PLANNER_URL", "https://unrelated.invalid/v1")
    assert config.load_config().planner_api_key is None
    monkeypatch.setenv("REFLEXDIVE_PLANNER_URL", "https://openrouter.ai/api/v1")
    assert config.load_config().planner_api_key == "second-fixture"
    monkeypatch.setenv("REFLEXDIVE_PLANNER_URL", "https://api.openai.com/v1")
    assert config.load_config().planner_api_key == "first-fixture"


@pytest.mark.parametrize("slot", ["remote", "planner"])
@pytest.mark.parametrize("replacement", [None, "", "new-fixture"])
def test_cli_key_only_environment_cannot_leak_after_change_and_reload(home, monkeypatch, slot, replacement):
    config.save_config(
        config.Config(reflex_url="https://original.invalid", planner_url="https://plan.invalid")
    )
    before = home.read_bytes()
    key = "REFLEXDIVE_API_KEY" if slot == "remote" else "REFLEXDIVE_PLANNER_API_KEY"
    monkeypatch.setenv(key, "old-environment-only")
    argv = ["config", "set", "--" + slot + "-url", "https://unrelated.invalid"]
    if replacement is not None:
        argv += ["--" + slot + "-key", replacement]
    assert cli.main(argv) == 1
    assert home.read_bytes() == before
    effective = config.load_config()
    if slot == "remote":
        client = cli.make_client(effective)
        assert (client.host, client.api_key) == ("original.invalid", "old-environment-only")
    else:
        assert (effective.planner_url, effective.planner_api_key) == (
            "https://plan.invalid",
            "old-environment-only",
        )


def test_decision_url_override_does_not_take_key_from_another_explicit_environment_pair(monkeypatch):
    monkeypatch.setenv("APUS_UPSTREAM_URL", "https://old.invalid")
    monkeypatch.setenv("APUS_API_KEY", "old-env-fixture")
    monkeypatch.setenv("REFLEXDIVE_URL", "https://new.invalid")
    effective = config.load_config()
    assert effective.api_key is None and cli.make_client(effective).api_key is None
    monkeypatch.setenv("REFLEXDIVE_API_KEY", "new-env-fixture")
    effective = config.load_config()
    assert effective.api_key == cli.make_client(effective).api_key == "new-env-fixture"
