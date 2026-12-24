"""Menu workflows through the real HTTP handler, with no socket or device access."""

import io
import json
import subprocess
import sys
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive import config
from reflexdive.client.mlx_local import AppleSiliconProfile
from reflexdive.recipes import yaml_loader
from reflexdive.recipes.point_guide import PointResult
from reflexdive.types import Rect, WindowInfo
from reflexdive.ui import server as ui

WIN = WindowInfo(42, 23, "Demo", "org.fixture", "Reports", Rect(50, 60, 480, 300))


@pytest.fixture
def menu(tmp_path, monkeypatch):
    """Real TOML and YAML. Isolate credentials, native probes, workers and processes."""
    path = tmp_path / "config.toml"
    env = {
        "HOME": str(tmp_path),
        "REFLEXDIVE_CONFIG": str(path),
        "REFLEXDIVE_RECIPES_DIR": str(tmp_path / "recipes"),
    }
    monkeypatch.setenv("HOME", str(tmp_path))
    for module in (config, ui, yaml_loader):
        monkeypatch.setattr(module, "os", SimpleNamespace(environ=env))
    # A selected profile must stay distinct from the default on every menu path.
    monkeypatch.setattr(config, "DEFAULT_CONFIG_PATH", tmp_path / "unused" / "default.toml")
    monkeypatch.setattr(yaml_loader, "builtin_recipes_dir", lambda: tmp_path / "builtin")
    monkeypatch.setattr(ui, "STATIC_DIR", tmp_path / "static")
    ui.STATIC_DIR.mkdir()
    (ui.STATIC_DIR / "index.html").write_text("<main>Test menu</main>")
    monkeypatch.setitem(sys.modules, "Vision", SimpleNamespace())
    monkeypatch.setattr(ui, "screen_recording_granted", Mock(return_value=True))
    monkeypatch.setattr(ui, "ax_is_trusted", Mock(return_value=False))
    monkeypatch.setattr(ui, "list_windows", Mock(return_value=[WIN]))
    monkeypatch.setattr(ui, "find_local_model_dir", Mock(return_value=None))
    monkeypatch.setattr(
        ui,
        "detect_apple_silicon_profile",
        lambda: AppleSiliconProfile(True, "Test", 16, False, False, "demo"),
    )
    monkeypatch.setattr(ui, "provider_dicts", lambda cfg: [{"id": "codex", "available": True}])
    client = SimpleNamespace(health=Mock(return_value=(True, ["demo"], 10.14)))
    monkeypatch.setattr(ui, "make_client", Mock(return_value=client))
    monkeypatch.setattr(ui, "MLXReflexClient", Mock(return_value=client))
    for name in ("run_watch", "run_point", "run_catch", "run_sweep", "run_do", "run_voice"):
        monkeypatch.setattr(ui, name, Mock())
    children = []

    def launch(*args, **kwargs):
        child = Mock(pid=100 + len(children))
        child.poll.return_value = None
        children.append(child)
        return child

    processes = SimpleNamespace(
        Popen=Mock(side_effect=launch),
        run=Mock(),
        DEVNULL=subprocess.DEVNULL,
        TimeoutExpired=subprocess.TimeoutExpired,
    )
    monkeypatch.setattr(ui, "subprocess", processes)
    jobs = []

    def worker(*, target, **kwargs):
        return SimpleNamespace(start=lambda: jobs.append(target))

    monkeypatch.setattr(
        ui, "threading", SimpleNamespace(Thread=worker, Event=threading.Event, Lock=threading.Lock)
    )
    monkeypatch.setattr(
        ui, "ThreadingHTTPServer", lambda addr, cls: SimpleNamespace(server_address=addr, handler=cls)
    )
    server, runtime = ui.create_ui_server(port=8743, auth_token="test-token")

    def request(route, body=None, *, auth=True, origin=None, host="127.0.0.1:8743"):
        method = "GET" if body is None else "POST"
        raw = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else b"")
        headers = [
            f"{method} {route} HTTP/1.1",
            f"Host: {host}",
            "Connection: close",
            f"Content-Length: {len(raw)}",
            "Content-Type: application/json",
        ]
        if auth:
            headers.append("X-ReflexDive-Token: test-token")
        if origin:
            headers.append(f"Origin: {origin}")
        wire = ("\r\n".join(headers) + "\r\n\r\n").encode() + raw
        response = bytearray()
        sock = SimpleNamespace(makefile=lambda *a: io.BytesIO(wire), sendall=response.extend)
        server.handler(sock, ("127.0.0.1", 52301), server)
        hdr, _, data = bytes(response).partition(b"\r\n\r\n")
        status = int(hdr.split()[1])
        if b"application/json" in hdr:
            assert b"Cache-Control: no-store" in hdr
            return status, json.loads(data)
        return status, data.decode()

    return SimpleNamespace(
        call=request,
        rt=runtime,
        config=path,
        env=env,
        jobs=jobs,
        client=client,
        proc=processes,
        children=children,
    )


def test_tour_opt_out_applies_to_the_current_macos_installation(menu, monkeypatch):
    route = "/api/tour-preference"
    config.save_config(config.Config(reflex_model="retained", planner_provider="none"))
    original_config = menu.config.read_bytes()
    assert menu.call(route, {"show_on_launch": False}) == (200, {"show_on_launch": False})
    variable = "REFLEXDIVE_MACOS_INSTALLATION_ID"
    monkeypatch.setitem(menu.env, variable, "first-copy")
    ui.UIRuntime().save_tour_preference(False)
    assert ui.UIRuntime().get_tour_preference() is False

    monkeypatch.setitem(menu.env, variable, "second-copy")
    assert ui.UIRuntime().get_tour_preference() is True
    ui.UIRuntime().save_tour_preference(False)
    assert ui.UIRuntime().get_tour_preference() is False
    ui.UIRuntime().save_tour_preference(True)
    assert ui.UIRuntime().get_tour_preference() is True
    assert menu.call(route) == (200, {"show_on_launch": False})
    assert menu.config.read_bytes() == original_config


@pytest.mark.parametrize("key", ["allow_mouse_fallback", "draw_som_tags", "use_ocr"])
def test_string_false_never_enables_an_option_or_saves_a_partial_patch(menu, key):
    config.save_config(config.Config(reflex_model="previous", planner_provider="none"))
    original = menu.config.read_bytes()
    code, _ = menu.call("/api/config", {"reflex_model": "new", key: "false"})
    assert code == 400 and menu.config.read_bytes() == original
    menu.client.health.assert_not_called()


@pytest.mark.parametrize("action", ["watch_start", "watch_toggle", "watch_once"])
def test_watch_forwards_file_verification_and_failure_guard(menu, tmp_path, action):
    path = tmp_path / "quarterly report.pdf"
    ui.run_watch.return_value = SimpleNamespace(
        triggered=False,
        trigger_prob=0.99,
        reflex_ms=2,
        failed=False,
        reason="incomplete",
        file_verified=False,
    )
    code, data = menu.call(
        "/api/action",
        dict(action=action, window="42", until="Ready", verify_file=str(path), failure_text="Export failed"),
    )
    assert code == 200 and data["ok"]
    if action == "watch_once":
        kwargs = ui.run_watch.call_args.kwargs
        assert str(kwargs["verify_file"]) == str(path) and kwargs["failure_text"] == "Export failed"
        assert kwargs["once"] and not kwargs["notify"] and not data["triggered"]
        assert not data["failed"] and not data["file_verified"] and data["reason"] == "incomplete"
        menu.proc.Popen.assert_not_called()
    else:
        args = menu.proc.Popen.call_args.args[0]
        assert args[args.index("--verify-file") + 1] == str(path)
        assert args[args.index("--failure-text") + 1] == "Export failed"
        ui.run_watch.assert_not_called()


def test_save_round_trip_keeps_or_clears_keys_without_exposing_them(menu):
    config.save_config(config.Config(stream_capture=True, privacy_policies={"secure-app": "exclude"}))
    settings = {
        "backend": "remote",
        "reflex_url": " https://decision.invalid/v1 ",
        "reflex_model": " demo ",
        "remote_protocol": "apus",
        "api_key": "private-decision-value",
        "planner_api_key": "private-planner-value",
        "mlx_mode": "inprocess",
        "mlx_url": "http://127.0.0.1:7125/v1",
        "mlx_model": "demo-local",
        "ollama_url": "http://127.0.0.1:9127",
        "ollama_model": "demo-ollama",
        "planner_provider": "codex",
        "planner_url": "https://planner.invalid/v1",
        "planner_model": "demo-planner",
        "risk_threshold": 0.35,
        "block_threshold": 0.8,
        "draw_som_tags": False,
        "use_ocr": False,
        "allow_mouse_fallback": False,
    }
    code, result = menu.call("/api/config", settings)
    assert code == 200 and result["ok"] and result["path"] == str(menu.config)
    assert result["status"]["config_path"] == str(menu.config)
    assert result["status"]["config"]["has_api_key"]
    assert result["status"]["config"]["has_planner_api_key"] is True
    stored = config.load_config()
    for key, value in settings.items():
        assert getattr(stored, key) == (value.strip() if isinstance(value, str) else value)
    assert stored.stream_capture and stored.privacy_policies == {"secure-app": "exclude"}
    code, kept = menu.call(
        "/api/config", {"api_key": "__KEEP__", "planner_api_key": "__KEEP__", "risk_threshold": 0.6}
    )
    assert code == 200 and config.load_config() == replace(stored, risk_threshold=0.6)
    _, status = menu.call("/api/status?refresh=1")
    assert status["health"] == {"ok": True, "models": ["demo"], "ms": 10.1}
    assert all(
        s not in json.dumps([result, kept, status])
        for s in ("private-decision-value", "private-planner-value")
    )
    code, cleared = menu.call("/api/config", {"api_key": "", "planner_api_key": "  "})
    assert code == 200 and not cleared["status"]["config"]["has_api_key"]
    assert cleared["status"]["config"]["has_planner_api_key"] is False
    assert config.load_config().api_key is None and config.load_config().planner_api_key is None


def test_invalid_threshold_and_malformed_json_do_not_replace_config(menu):
    assert menu.call("/api/config", {"risk_threshold": "not a number"})[0] == 400
    assert menu.call("/api/config", b'{"broken"')[0] == 400
    assert not menu.config.exists()
    menu.client.health.assert_not_called()


def test_unavailable_permission_and_health_probes_remain_distinct(menu):
    ui.ax_is_trusted.side_effect = RuntimeError("do not expose diagnostic text")
    menu.client.health.side_effect = TimeoutError("local secret")
    _, cold = menu.call("/api/status?refresh=1")
    assert cold["permissions"]["checking"] and not cold["health"]["ok"]
    assert len(menu.jobs) == 1
    menu.jobs.pop()()
    _, status = menu.call("/api/status")
    assert not status["permissions"]["checking"]
    assert status["permissions"]["screen_recording"] and not status["permissions"]["accessibility"]
    assert not status["permissions"]["apple_vision"] and status["health"]["models"] == []
    assert "local secret" not in json.dumps(status)
    menu.client.health.assert_called_once()


@pytest.mark.parametrize("target", ["remote", "mlx", "ollama"])
def test_engine_test_uses_requested_backend_without_switching_the_saved_backend(menu, target):
    cfg = config.Config(backend="ollama", mlx_mode="inprocess", ollama_url="http://127.0.0.1:9127/v1/")
    config.save_config(cfg)
    menu.client.health.return_value = (False, [], 3.14)
    code, data = menu.call("/api/test", {"target": target})
    assert code == 200 and not data["ok"] and data["target"] == target and data["models"] == []
    if target == "remote":
        assert ui.make_client.call_args.args[0].backend == "remote"
    else:
        kwargs = ui.MLXReflexClient.call_args.kwargs
        assert kwargs["mlx_url"] == (cfg.mlx_url if target == "mlx" else cfg.ollama_url.rstrip("/"))
        assert kwargs["mode"] == ("inprocess" if target == "mlx" else "openai_http")
    assert config.load_config() == cfg and menu.rt._events[0]["level"] == "red"


def test_engine_test_validates_unsaved_draft_without_saving_or_leaking_key(menu):
    saved = config.Config(
        backend="remote",
        reflex_url="https://saved.example.invalid/v1",
        reflex_model="saved-model",
        api_key="saved-secret",
    )
    config.save_config(saved)
    original_bytes = menu.config.read_bytes()

    # Testing a draft with a new origin while keeping the saved key must be rejected (400).
    code, err = menu.call(
        "/api/test",
        {
            "backend": "remote",
            "reflex_url": "https://other.example.invalid/v1",
            "reflex_model": "draft-model",
            "api_key": "__KEEP__",
        },
    )
    assert code == 400 and "origin" in err["error"]
    menu.client.health.assert_not_called()

    # Providing an explicit key for the new origin tests the draft without modifying config.toml.
    menu.client.health.return_value = (True, ["draft-model"], 42.6)
    code, data = menu.call(
        "/api/test",
        {
            "backend": "remote",
            "reflex_url": "https://other.example.invalid/v1",
            "reflex_model": "draft-model",
            "remote_protocol": "openai",
            "api_key": "draft-secret",
        },
    )
    assert code == 200 and data == {"ok": True, "models": ["draft-model"], "ms": 42.6, "target": "remote"}
    tested_cfg = ui.make_client.call_args.args[0]
    assert tested_cfg.reflex_url == "https://other.example.invalid/v1"
    assert tested_cfg.reflex_model == "draft-model"
    assert tested_cfg.remote_protocol == "openai"
    assert tested_cfg.api_key == "draft-secret"
    assert menu.config.read_bytes() == original_bytes
    assert config.load_stored_config() == saved


@pytest.mark.parametrize("path", ["/api/windows", "/api/status", "/api/recipes"])
def test_protected_menu_data_rejects_missing_token_and_nonlocal_origin(menu, path):
    assert menu.call(path, auth=False)[0] == 401
    assert menu.call(path, origin="https://outside.invalid")[0] == 403
    assert menu.call(path, host="outside.invalid:8743")[0] == 403
    ui.list_windows.assert_not_called()
    menu.client.health.assert_not_called()


def test_native_shell_window_picker_and_static_root(menu):
    ui.list_windows.return_value = [replace(WIN, window_id=i) for i in range(1, 26)]
    status, data = menu.call("/api/windows?token=test-token", auth=False)
    assert status == 200 and len(data["windows"]) == 18
    assert data["windows"][0] == dict(
        window_id=1, app_name="Demo", title="Reports", label=WIN.display_label, width=480, height=300
    )
    assert menu.call("/", auth=False) == (200, "<main>Test menu</main>")
    menu.config.write_text("private-test-content")
    assert menu.call("/../config.toml")[0] == 404
    assert menu.call("/api/unknown", {})[0] == 404
    with pytest.raises(ValueError, match="loopback"):
        ui.create_ui_server(host="0.0.0.0")


@pytest.mark.parametrize("found", [True, False])
def test_menu_point_reports_location_or_no_match_without_exposing_native_handles(menu, found):
    target = SimpleNamespace(label="导出", ax_ref=object()) if found else None
    ui.run_point.return_value = PointResult(found, target, 0.9412 if found else 0.1, 51.21, 7, 5)
    code, data = menu.call("/api/action", dict(action="point", window=42, query="  找到导出  ", seconds=2.5))
    assert code == 200 and data["ok"] == data["found"] == found
    assert data["label"] == ("导出" if found else "No match") and "ax_ref" not in data
    kwargs = ui.run_point.call_args.kwargs
    assert kwargs["query"] == "找到导出" and kwargs["window_query"] == "42"
    assert kwargs["show_halo"] and not kwargs["blocking_halo"] and kwargs["seconds"] == 2.5
    menu.proc.Popen.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        {"action": "point", "window": "42", "query": "  "},
        {"action": "do", "goal": "Open"},
        {"action": "watch_start"},
        {"action": "watch_once"},
        {"action": "watch_toggle"},
        {"action": "import_recipe", "yaml_text": "  "},
        {"action": "run_recipe", "recipe_id": "missing"},
        {"action": "not-registered"},
    ],
)
def test_incomplete_actions_do_not_launch_any_work(menu, body):
    status, response = menu.call("/api/action", body)
    assert status in (200, 400) and response["error"] and not response.get("ok")
    for operation in (ui.run_point, ui.run_do, ui.run_watch, menu.proc.Popen):
        operation.assert_not_called()


def test_menu_internal_error_never_discloses_backend_diagnostics(menu):
    ui.run_point.side_effect = RuntimeError("fake-private-token")
    status, response = menu.call("/api/action", dict(action="point", window=42, query="Settings"))
    assert status == 500 and not response["ok"] and "fake-private-token" not in json.dumps(response)


def test_watch_replacement_timeout_and_natural_process_exit(menu):
    payload = dict(action="watch_start", window=42, until="Build complete", then="Open", speak=True)
    _, started = menu.call("/api/action", payload)
    original = menu.children[0]
    assert started["pid"] == original.pid and started["name"] == "watch"
    assert menu.proc.Popen.call_args.args[0][3:] == [
        "watch",
        "--until",
        "Build complete",
        "--window",
        "42",
        "--then",
        "Open",
        "--speak",
    ]
    original.wait.side_effect = subprocess.TimeoutExpired("synthetic", 3)
    _, replaced = menu.call("/api/action", payload | {"until": "Tests complete"})
    original.terminate.assert_called_once()
    original.kill.assert_called_once()
    assert replaced["pid"] != original.pid and set(menu.rt.active_recipes()) == {"watch"}
    menu.children[-1].poll.return_value = 0
    assert not menu.rt.active_recipes()
    assert menu.rt._events[0]["source"] == "watch" and "finished" in menu.rt._events[0]["title"]
    assert menu.call("/api/action", dict(action="stop_recipe", name="watch"))[1]["stopped"] is None


@pytest.mark.parametrize(
    "action,key",
    [
        ("sweep_toggle", "sweep"),
        ("watch_toggle", "watch:build"),
        ("catch_toggle", "catch"),
        ("bridge_toggle", "bridge"),
    ],
)
def test_repeat_menu_toggle_stops_exactly_the_started_process(menu, tmp_path, action, key):
    payload = dict(
        action=action,
        key=key,
        window=42,
        until="Done",
        then="Open",
        speak=True,
        out=str(tmp_path / "Slides folder"),
        port=8912,
    )
    _, start = menu.call("/api/action", payload)
    assert start["ok"] and start["name"] == key and menu.rt.active_recipes()[key]["pid"] == start["pid"]
    command = menu.proc.Popen.call_args.args[0][3:]
    if key == "bridge":
        assert command == ["bridge", "--port", "8912"]
    else:
        assert command[command.index("--window") + 1] == "42"
    if key == "catch":
        assert command[command.index("--out") + 1] == payload["out"]
    if key == "watch:build":
        assert "--speak" in command and command[command.index("--then") + 1] == "Open"
    _, stopped = menu.call("/api/action", payload)
    assert stopped["stopped"] == key and not menu.rt.active_recipes()
    menu.proc.Popen.assert_called_once()
    menu.children[0].terminate.assert_called_once()


def test_stop_all_retires_every_recipe_and_is_idempotent(menu):
    for action in ("sweep_toggle", "voice_toggle", "bridge_toggle"):
        assert menu.call("/api/action", dict(action=action, window=42))[1]["ok"]
    _, stopped = menu.call("/api/action", dict(action="stop_all"))
    assert set(stopped["stopped"]) == {"sweep", "voice", "bridge"}
    assert menu.call("/api/action", dict(action="stop_all"))[1]["stopped"] == []
    assert not menu.rt.active_recipes()
    for child in menu.children:
        child.terminate.assert_called_once()


def test_one_shot_sweep_and_archive_are_not_background_jobs(menu, tmp_path):
    ui.run_sweep.return_value = SimpleNamespace(
        detected=True, dismissed=False, annoyance_prob=0.83, reflex_ms=42.15
    )
    ui.run_catch.return_value = SimpleNamespace(saved=[object(), object()], notes_path=tmp_path / "notes.md")
    _, check = menu.call("/api/action", dict(action="sweep_once", window=42))
    _, archive = menu.call("/api/action", dict(action="catch_once", window=42, out=str(tmp_path)))
    assert check["detected"] and not check["dismissed"]
    assert archive["saved"] == 2 and archive["notes_path"] == str(tmp_path / "notes.md")
    for op in (ui.run_catch, ui.run_sweep):
        assert op.call_args.kwargs["once"] and op.call_args.kwargs["window_query"] == "42"
    assert ui.run_catch.call_args.kwargs["out_dir"] == str(tmp_path)
    menu.proc.Popen.assert_not_called()


@pytest.mark.parametrize("kind,field", [("watch", "until"), ("point", "query"), ("do", "goal")])
def test_user_recipe_import_and_selected_window_override(menu, tmp_path, kind, field):
    from reflexdive.recipes.dual_brain import DoResult

    yaml = f"id: demo\ntitle: Test recipe\nkind: {kind}\nwindow: 77\n{field}: Review\n"
    code, installed = menu.call("/api/action", dict(action="import_recipe", yaml_text=yaml))
    assert code == 200 and installed["ok"] and installed["recipe"]["id"] == "demo"
    assert (tmp_path / "recipes/demo.yaml").read_text() == yaml
    assert menu.call("/api/recipes")[1]["recipes"] == installed["recipes"]
    ui.run_point.return_value = PointResult(True, SimpleNamespace(label="Review"), 0.91, 7, 5, 1)
    ui.run_do.return_value = DoResult(True, True, status="completed", notes="Verified")
    request = dict(action="run_recipe", recipe_id="demo", window=42)
    status, result = menu.call("/api/action", request)
    assert status == 200 and result["ok"]
    if kind == "watch":
        args = menu.proc.Popen.call_args.args[0]
        assert args[args.index("--until") + 1] == "Review" and args[args.index("--window") + 1] == "42"
        assert menu.call("/api/action", request)[1]["stopped"] == "recipe:demo"
    else:
        op = ui.run_do if kind == "do" else ui.run_point
        assert op.call_args.kwargs[field] == "Review" and op.call_args.kwargs["window_query"] == "42"
        menu.proc.Popen.assert_not_called()


def test_invalid_yaml_does_not_write_a_broken_recipe(menu, tmp_path):
    code, error = menu.call("/api/action", dict(action="import_recipe", yaml_text="kind: watch\nid: bad\n"))
    assert code == 400 and error["error"]
    assert not (tmp_path / "recipes/bad.yaml").exists() and menu.rt.get_recipes() == []


def test_native_shortcuts_target_only_the_sandboxed_destinations(menu, tmp_path, monkeypatch):
    from reflexdive.mac import menubar

    install = Mock(return_value=str(tmp_path / "bin/rdive"))
    monkeypatch.setattr(menubar, "_install_cli_symlink", install)
    assert menu.call("/api/action", dict(action="open_config"))[1]["ok"]
    assert menu.config.is_file() and menu.proc.Popen.call_args.args[0] == ["/usr/bin/open", str(menu.config)]
    assert not config.DEFAULT_CONFIG_PATH.exists()
    _, captures = menu.call("/api/action", dict(action="open_captures"))
    location = tmp_path / "Desktop/ReflexDive-Captures"
    assert location.is_dir() and captures["path"] == str(location)
    assert menu.proc.Popen.call_args.args[0] == ["/usr/bin/open", str(location)]
    assert menu.call("/api/action", dict(action="install_cli"))[1]["path"] == install.return_value
    install.assert_called_once()


@pytest.mark.parametrize("pane", ["Privacy_ScreenCapture", "Privacy_Accessibility"])
def test_privacy_shortcut_requests_only_the_requested_permission(menu, monkeypatch, pane):
    quartz = SimpleNamespace(CGRequestScreenCaptureAccess=Mock())
    ax = SimpleNamespace(AXIsProcessTrustedWithOptions=Mock(), kAXTrustedCheckOptionPrompt="prompt")
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    monkeypatch.setitem(sys.modules, "ApplicationServices", ax)
    _, data = menu.call("/api/action", dict(action="open_privacy", pane=pane))
    assert data["ok"] and data["pane"] == pane
    assert menu.proc.Popen.call_args.args[0][1].endswith("?" + pane)
    if pane == "Privacy_Accessibility":
        ax.AXIsProcessTrustedWithOptions.assert_called_once_with({"prompt": True})
        quartz.CGRequestScreenCaptureAccess.assert_not_called()
    else:
        quartz.CGRequestScreenCaptureAccess.assert_called_once()
        ax.AXIsProcessTrustedWithOptions.assert_not_called()


@pytest.mark.parametrize("failure", ["none", "installer", "model", "timeout"])
def test_optional_voice_runtime_install_is_deduplicated_and_reports_partial_failure(
    menu, monkeypatch, failure
):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: "/fake/uv")

    def result(bad):
        return SimpleNamespace(returncode=int(bad), stderr="install failed" if bad else "", stdout="")

    menu.proc.run.side_effect = (
        subprocess.TimeoutExpired("mock", 240)
        if failure == "timeout"
        else [result(failure == "installer"), result(failure == "model")]
    )
    for _ in range(2):
        code, data = menu.call("/api/action", dict(action="install_voice"))
        assert code == 200 and data["status"] == "installing"
    assert len(menu.jobs) == 1
    menu.jobs.pop()()
    status = menu.rt._voice_install
    assert status["status"] == ("error" if failure in ("timeout", "installer", "model") else "installed")
    if failure == "model":
        assert "download failed" in status["detail"]
    assert menu.proc.run.call_count == (1 if failure in ("timeout", "installer") else 2)
    assert menu.proc.run.call_args_list[0].args[0][:3] == ["/fake/uv", "pip", "install"]
    if failure in (None, "model"):
        download_cmd = menu.proc.run.call_args_list[1].args[0]
        assert download_cmd[1:4] == ["-m", "reflexdive.audio.stt", "--download"]
    menu.proc.Popen.assert_not_called()


def test_voice_install_persists_across_restart_when_weights_present(menu, tmp_path, monkeypatch):
    import importlib.util
    import shutil
    from pathlib import Path

    from reflexdive.audio import stt

    monkeypatch.setattr(ui, "find_local_model_dir", stt.find_local_model_dir)
    monkeypatch.setattr(shutil, "which", lambda name: "/fake/uv")

    def fake_run(cmd, **kwargs):
        if len(cmd) >= 5 and cmd[1:4] == ["-m", "reflexdive.audio.stt", "--download"]:
            model_dir = Path.home() / ".reflexdive" / "models" / cmd[4]
            model_dir.mkdir(parents=True, exist_ok=True)
            for name in (
                "config.json",
                "vocab.json",
                "added_tokens.json",
                "encoder_model_quantized.onnx",
                "decoder_model_merged_quantized.onnx",
            ):
                (model_dir / name).write_bytes(b"ok")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    menu.proc.run.side_effect = fake_run
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: object() if name in ("onnx_asr", "sounddevice") else None,
    )
    code, data = menu.call("/api/action", dict(action="install_voice"))
    assert code == 200 and data["status"] == "installing"
    menu.jobs.pop()()
    assert menu.rt._voice_install["status"] == "installed"

    # Simulate full quit and restart with a fresh UIRuntime (in-memory voice_install resets to idle).
    restarted = ui.UIRuntime(auth_token="test-token")
    perms = restarted.get_status()["permissions"]
    assert perms["voice_install"]["status"] == "idle"
    assert perms["voice_runtime"] is True
    assert perms["whisper_weights"] is True
    assert perms["local_whisper"] is True


def test_bundled_voice_install_targets_writable_user_extras_dir(menu, tmp_path, monkeypatch):
    import importlib.util
    import shutil
    from pathlib import Path

    menu.env["REFLEXDIVE_BUNDLED_RUNTIME"] = "1"
    monkeypatch.setattr(shutil, "which", lambda name: "/fake/uv")
    menu.proc.run.side_effect = [
        SimpleNamespace(returncode=0, stderr="", stdout=""),
        SimpleNamespace(returncode=0, stderr="", stdout=""),
    ]
    code, data = menu.call("/api/action", dict(action="install_voice"))
    assert code == 200 and data["status"] == "installing"
    menu.jobs.pop()()

    expected_extras = (
        Path.home()
        / ".local/share/apus-reflex-dive/extras"
        / f"py{sys.version_info.major}.{sys.version_info.minor}"
    )
    install_cmd = menu.proc.run.call_args_list[0].args[0]
    assert "--target" in install_cmd
    assert install_cmd[install_cmd.index("--target") + 1] == str(expected_extras)
    warm_env = menu.proc.run.call_args_list[1].kwargs["env"]
    assert str(expected_extras) in warm_env["PYTHONPATH"].split(":")
    assert menu.rt._voice_install["status"] == "installed"

    # When uv is unavailable and bundled python has no pip, report an actionable error without running pip.
    menu.proc.run.reset_mock()
    menu.rt._voice_install = {"status": "idle", "detail": ""}
    monkeypatch.setattr(menu.rt, "_find_uv_binary", lambda: None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None if name == "pip" else object())
    menu.call("/api/action", dict(action="install_voice"))
    menu.jobs.pop()()
    assert menu.rt._voice_install["status"] == "error"
    assert "uv" in menu.rt._voice_install["detail"]
    menu.proc.run.assert_not_called()


@pytest.mark.parametrize("operation", ["update", "open"])
def test_menu_edit_never_persists_process_credentials(menu, operation):
    menu.env.update(APUS_API_KEY="ephemeral-decision", OPENAI_API_KEY="ephemeral-planner")
    if operation == "update":
        config.save_config(config.Config(api_key="stored-decision", planner_api_key="stored-planner"))
        code, result = menu.call(
            "/api/config", {"api_key": "__KEEP__", "planner_api_key": "__KEEP__", "risk_threshold": 0.51}
        )
    else:
        code, result = menu.call("/api/action", {"action": "open_config"})
    assert code == 200 and result["ok"]
    assert "ephemeral-" not in menu.config.read_text() and "ephemeral-" not in json.dumps(result)
    assert config.load_config().api_key == "ephemeral-decision"
    assert config.load_config().planner_api_key == "ephemeral-planner"
    if operation == "update":
        saved = config.load_stored_config()
        assert saved.api_key == "stored-decision" and saved.planner_api_key == "stored-planner"
        assert saved.risk_threshold == 0.51


def test_status_redacts_legacy_endpoint_credentials_in_config_and_provider_discovery(menu, monkeypatch):
    from reflexdive.client import planner

    cfg = config.Config(
        reflex_url="https://private-user:private-password@decision.invalid/api?token=private-query",
        planner_url="https://planner.invalid/v1?key=private-planner",
        mlx_url="https://private-mlx@mlx.invalid/",
        ollama_url="https://ollama.invalid/v1?token=private-ollama",
    )
    config.save_config(cfg)

    def discover(current):
        return [
            planner.ProviderInfo(name, name, "local", True, "available", getattr(current, name + "_url"))
            for name in ("mlx", "ollama", "planner")
        ]

    monkeypatch.setattr(planner, "discover_available_providers", discover)
    monkeypatch.setattr(ui, "provider_dicts", planner.provider_dicts)
    code, status = menu.call("/api/status")
    assert code == 200 and "private-" not in json.dumps(status)
    assert config.load_stored_config() == cfg


@pytest.mark.parametrize("field", ["reflex_url", "mlx_url", "ollama_url", "planner_url"])
@pytest.mark.parametrize(
    "url",
    [
        "https://demo:private-test@endpoint.invalid/v1",
        "https://endpoint.invalid/v1?token=private-test",
    ],
)
def test_endpoint_credentials_are_rejected_before_saving_or_refreshing(menu, field, url):
    config.save_config(config.Config())
    before = menu.config.read_bytes()
    code, response = menu.call("/api/config", {field: url})
    assert code == 400 and "private-test" not in json.dumps(response)
    assert any(term in response["error"].lower() for term in ("api", "key", "credential", "授权", "密钥"))
    assert menu.config.read_bytes() == before
    menu.client.health.assert_not_called()


@pytest.mark.parametrize("reason,status", [("blocked", 403), ("paused", 409), ("cancelled", 409)])
def test_point_policy_and_window_changes_are_actionable_client_responses(menu, reason, status):
    from reflexdive.engine.session import TaskStopped

    ui.run_point.side_effect = TaskStopped("Selection unavailable", reason)
    code, reply = menu.call("/api/action", dict(action="point", query="Locate export", window="42"))
    assert code == status and reply["error"] and not reply.get("ok")
    menu.proc.Popen.assert_not_called()


@pytest.mark.parametrize("body", [b"null", b"[true]", b'"settings"', b"false", b"42"])
def test_non_object_json_cannot_apply_an_empty_config_update(menu, body):
    status, reply = menu.call("/api/config", body)
    assert status == 400 and reply["error"]
    assert not menu.config.exists()
    menu.client.health.assert_not_called()


@pytest.mark.parametrize("action", ["stop_all", "stop_recipe", "open_config"])
def test_damaged_profile_does_not_disable_stopping_or_repair(menu, action):
    menu.rt.start_background("watch", ["watch", "--until", "ready"], "status")
    proc = menu.children[-1]
    menu.config.write_text('broken = "not-closed')
    code, body = menu.call("/api/action", dict(action=action, name="watch"))
    assert code == 200 and body["ok"]
    if action == "open_config":
        assert menu.proc.Popen.call_args.args[0] == ["/usr/bin/open", str(menu.config)]
        assert menu.config.read_text() == 'broken = "not-closed'
    else:
        assert proc.terminate.called


def test_damaged_profile_status_response_is_safe(menu):
    menu.config.write_text('broken = "private-input')
    code, body = menu.call("/api/status")
    assert code == 400 and "error" in body and "private-input" not in str(body)


@pytest.mark.parametrize(
    "invalid",
    [
        {"planner_url": "bad-scheme://missing"},
        {"mlx_url": "http://:123"},
        {"ollama_url": "http://localhost:bad"},
        {"risk_threshold": True},
        {"block_threshold": float("nan")},
        {"block_threshold": 0.22},
        {"risk_threshold": 0.75},
    ],
)
def test_reject_invalid_settings_without_partial_commit(menu, invalid):
    config.save_config(config.Config(risk_threshold=0.2, block_threshold=0.45))
    before = menu.config.read_bytes()
    code, _ = menu.call("/api/config", invalid)
    assert code == 400 and menu.config.read_bytes() == before


@pytest.mark.parametrize(
    "action",
    ["watch_toggle", "watch_start", "watch_once", "sweep_toggle", "sweep_once", "catch_toggle", "catch_once"],
)
def test_menu_lost_window_never_starts_display_capture(menu, action):
    # The picker clears its value when the selected window closes or enumeration fails.
    status, reply = menu.call("/api/action", {"action": action, "window": "", "until": "Ready"})
    for op in (menu.proc.Popen, ui.run_watch, ui.run_sweep, ui.run_catch):
        op.assert_not_called()
    assert status in (200, 400, 409) and not reply.get("ok") and reply.get("error")


@pytest.mark.parametrize("kind", ["watch", "sweep", "catch"])
def test_menu_recipe_without_saved_or_selected_window_never_captures_display(menu, kind):
    yaml = f"id: missing-window\ntitle: Report monitor\nkind: {kind}\nuntil: Ready\n"
    assert menu.call("/api/action", dict(action="import_recipe", yaml_text=yaml))[0] == 200
    status, reply = menu.call("/api/action", dict(action="run_recipe", recipe_id="missing-window", window=""))
    menu.proc.Popen.assert_not_called()
    assert status in (200, 400, 409) and not reply.get("ok") and reply.get("error")


@pytest.mark.parametrize(
    "action,key", [("watch_toggle", "watch:build"), ("sweep_toggle", "sweep"), ("catch_toggle", "catch")]
)
def test_menu_lost_window_does_not_prevent_stopping_a_recipe(menu, action, key):
    code, started = menu.call("/api/action", dict(action=action, window=42, key=key, until="Ready"))
    assert code == 200 and started["name"] == key
    ui.list_windows.return_value = []
    code, stopped = menu.call("/api/action", dict(action="stop_recipe", name=key))
    assert code == 200 and stopped["stopped"] == key
    assert menu.proc.Popen.call_count == 1
    menu.children[0].terminate.assert_called_once()


@pytest.mark.parametrize("saved", ["42", "Demo", "Reports"])
def test_menu_recipe_resolves_an_explicit_saved_window_to_one_visible_id(menu, saved):
    yaml = f"id: saved-window\ntitle: Guard\nkind: sweep\nwindow: {saved}\n"
    assert menu.call("/api/action", dict(action="import_recipe", yaml_text=yaml))[0] == 200
    code, reply = menu.call("/api/action", dict(action="run_recipe", recipe_id="saved-window", window=""))
    assert code == 200 and reply.get("ok")
    args = menu.proc.Popen.call_args.args[0]
    assert args[args.index("--window") + 1] == "42"


@pytest.mark.parametrize("window", ["77", "Demo", "Reports"])
def test_menu_capture_requires_a_unique_visible_target(menu, window):
    ui.list_windows.return_value = [WIN, replace(WIN, window_id=84)]
    code, reply = menu.call("/api/action", dict(action="sweep_toggle", window=window))
    assert code == 400 and reply.get("error")
    menu.proc.Popen.assert_not_called()


@pytest.mark.parametrize("voice", [False, True])
def test_task_worker_checks_original_private_window_before_creating_a_remote_client(menu, voice):
    ui.list_windows.return_value = [replace(WIN, title="Bank account")]
    body = dict(window_id=WIN.window_id) | ({"voice": True} if voice else {"goal": "Open Preview"})
    reply = menu.rt.tasks.start(body, synchronous=True)
    ui.make_client.assert_not_called()
    ui.run_voice.assert_not_called()
    ui.run_do.assert_not_called()
    assert reply["status"] == "blocked"


@pytest.mark.parametrize("slot", ["decision", "planner"])
@pytest.mark.parametrize("keep", [True, False])
def test_changing_ui_origin_does_not_reuse_a_saved_key_or_probe_the_new_service(menu, slot, keep):
    config.save_config(
        config.Config(
            reflex_url="https://a.invalid/v1",
            api_key="decision-fixture",
            planner_url="https://a.invalid/v1",
            planner_api_key="planner-fixture",
        )
    )
    original = menu.config.read_bytes()
    url, secret = ("reflex_url", "api_key") if slot == "decision" else ("planner_url", "planner_api_key")
    patch = {url: "https://b.invalid/v1"}
    if keep:
        patch[secret] = "__KEEP__"
    status, reply = menu.call("/api/config", patch)
    assert status == 400 and "key" in reply["error"].lower()
    assert "fixture" not in str(reply)
    assert menu.config.read_bytes() == original
    menu.client.health.assert_not_called()


@pytest.mark.parametrize("slot", ["decision", "planner"])
@pytest.mark.parametrize("replacement", ["old-fixture", "new-fixture", ""])
def test_ui_accepts_an_explicit_key_update_on_a_new_origin(menu, slot, replacement):
    url, secret = ("reflex_url", "api_key") if slot == "decision" else ("planner_url", "planner_api_key")
    config.save_config(config.Config(**{url: "https://A.invalid/v1", secret: "old-fixture"}))
    status, _ = menu.call("/api/config", {url: "https://a.invalid:443/new/path", secret: "__KEEP__"})
    assert status == 200 and getattr(config.load_stored_config(), secret) == "old-fixture"
    status, response = menu.call("/api/config", {url: "https://b.invalid", secret: replacement})
    assert status == 200 and "fixture" not in json.dumps(response)
    for loaded in (config.load_stored_config(), config.load_config(), ui.make_client.call_args.args[0]):
        assert getattr(loaded, url) == "https://b.invalid"
        assert getattr(loaded, secret) == (replacement or None)


@pytest.mark.parametrize("slot", ["decision", "planner"])
@pytest.mark.parametrize("replacement", [None, "__KEEP__", "", "new-fixture"])
def test_ui_key_only_environment_cannot_leak_after_change_and_reload(menu, slot, replacement):
    from reflexdive.engine.loop import make_client

    config.save_config(
        config.Config(reflex_url="https://original.invalid", planner_url="https://plan.invalid")
    )
    before = menu.config.read_bytes()
    if slot == "decision":
        url, key, env = "reflex_url", "api_key", "REFLEXDIVE_API_KEY"
    else:
        url, key, env = "planner_url", "planner_api_key", "REFLEXDIVE_PLANNER_API_KEY"
    menu.env[env] = "old-environment-only"
    patch = {url: "https://unrelated.invalid"}
    if replacement is not None:
        patch[key] = replacement
    code, reply = menu.call("/api/config", patch)
    assert code == 400 and "old-environment-only" not in str(reply)
    menu.client.health.assert_not_called()
    assert menu.config.read_bytes() == before
    effective = config.load_config()
    if slot == "decision":
        client = make_client(effective)
        assert (client.host, client.api_key) == ("original.invalid", "old-environment-only")
    else:
        assert (effective.planner_url, effective.planner_api_key) == (
            "https://plan.invalid",
            "old-environment-only",
        )


@pytest.mark.parametrize("stop_everything", [True, False])
def test_stop_cannot_miss_a_background_process_while_it_is_being_registered(menu, stop_everything):
    from concurrent.futures import ThreadPoolExecutor

    launch = menu.proc.Popen.side_effect
    started = threading.Event()
    release = threading.Event()
    stopping = threading.Event()

    def start_child(*args, **kwargs):
        proc = launch(*args, **kwargs)
        started.set()
        assert release.wait(3)
        return proc

    def stop():
        stopping.set()
        if stop_everything:
            return menu.rt.stop_all()
        return menu.rt.stop_background("watch:build")

    menu.proc.Popen.side_effect = start_child
    with ThreadPoolExecutor(max_workers=2) as pool:
        task = pool.submit(menu.rt.start_background, "watch:build", ["watch", "-w", "42"], "build")
        assert started.wait(2)
        stop_task = pool.submit(stop)
        try:
            assert stopping.wait(2)
            assert not stop_task.done()
        finally:
            release.set()
        assert task.result(timeout=2)["ok"]
        assert stop_task.result(timeout=2)["stopped"] == (
            ["watch:build"] if stop_everything else "watch:build"
        )
    assert not menu.rt.active_recipes()
    menu.children[0].terminate.assert_called_once()


def test_automatic_target_owners_include_only_visible_permitted_user_windows(menu):
    ui.list_windows.return_value = [
        WIN,
        replace(WIN, window_id=43, pid=50, title="Bank portal"),
        replace(WIN, window_id=44, pid=51, title="1Password"),
        replace(WIN, window_id=45, pid=52, on_screen=False),
        replace(WIN, window_id=46, pid=53, bundle_id="ai.apus.reflexdive"),
        replace(WIN, window_id=47, pid=54, title="Personal"),
    ]
    config.save_config(config.Config(privacy_policies={"personal": "read_only"}))
    status, snap = menu.call("/api/windows")
    assert status == 200 and snap["auto_owners"] == {"42": 23}
    assert {w["window_id"] for w in snap["windows"]}.isdisjoint({44, 45, 46})
    assert not any("1Password" in str(w) for w in snap["windows"])
    menu.client.health.assert_not_called()


@pytest.mark.parametrize("configured,resolved", [("auto", "codex"), ("claude", "none"), ("codex", "codex")])
def test_planner_status_uses_one_cli_discovery_snapshot(menu, monkeypatch, configured, resolved):
    config.save_config(config.Config(planner_provider=configured))
    probe = Mock(
        return_value=[
            {"id": "codex", "kind": "cli", "available": True, "preferred": configured == "auto"},
            {"id": "claude", "kind": "cli", "available": False},
        ]
    )
    monkeypatch.setattr(ui, "provider_dicts", probe)
    status, body = menu.call("/api/status")
    assert status == 200 and body["config"]["planner_resolved"] == resolved
    probe.assert_called_once()
