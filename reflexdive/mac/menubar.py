"""Native macOS Menu Bar companion app for `APUS Reflex Dive.app` (`rdive menubar`).

Pure PyObjC AppKit accessory app (zero Electron, zero Dock clutter, <45 MB RAM):
- One-click switch between Remote APUS-Reflex endpoint and Apple Silicon Local MLX
- Native Cocoa configuration dialogs for Remote Endpoint & Local MLX Model
- One-click launch / stop for all 5 toC recipes + Dual-Brain `do` + `/v1/decisions` Bridge
- Built-in System Doctor and one-click `rdive` CLI installation
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .. import __version__
from ..audio.stt import find_local_model_dir
from ..client.mlx_local import detect_apple_silicon_profile
from ..config import (
    config_path,
    display_endpoint,
    load_config,
    load_stored_config,
    save_config,
    write_default_config,
)
from ..engine.loop import make_client
from ..mac.ax import is_trusted as ax_is_trusted
from ..mac.capture import list_windows, screen_recording_granted
from .overlay import notify_macos


def _prompt_fields(
    title: str,
    message: str,
    fields: list[tuple[str, str]],
) -> list[str] | None:
    """Show a clean native Cocoa dialog with labeled text inputs."""
    import AppKit
    import Foundation

    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(message)
    alert.addButtonWithTitle_("Save / Run")
    alert.addButtonWithTitle_("Cancel")

    row_h = 26.0
    gap = 8.0
    total_h = len(fields) * (row_h + gap) + 4.0
    container = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 380, total_h))

    inputs: list[Any] = []
    for i, (label_text, default_val) in enumerate(fields):
        y = total_h - (i + 1) * (row_h + gap)
        lbl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(0, y + 3, 105, 20))
        lbl.setStringValue_(label_text)
        lbl.setBezeled_(False)
        lbl.setEditable_(False)
        lbl.setDrawsBackground_(False)
        lbl.setAlignment_(AppKit.NSTextAlignmentRight)
        container.addSubview_(lbl)

        field_type = AppKit.NSSecureTextField if label_text == "API Key:" else AppKit.NSTextField
        inp = field_type.alloc().initWithFrame_(Foundation.NSMakeRect(112, y, 264, 24))
        inp.setStringValue_(default_val)
        container.addSubview_(inp)
        inputs.append(inp)

    alert.setAccessoryView_(container)
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return None
    return [str(inp.stringValue()).strip() for inp in inputs]


def _show_info(title: str, message: str) -> None:
    import AppKit

    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(message)
    alert.addButtonWithTitle_("OK")
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    alert.runModal()


_CLI_WRAPPER_MARKER = "# Managed by APUS Reflex Dive"


def _is_managed_cli_wrapper(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        return _CLI_WRAPPER_MARKER in path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _install_cli_symlink() -> str:
    """Symlink `rdive` into ~/.local/bin so terminal users can run `rdive` anywhere."""
    local_bin = Path.home() / ".local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    target = local_bin / "rdive"
    app_bundle_env = os.environ.get("REFLEXDIVE_APP_BUNDLE", "").strip()
    bundled_launcher: Path | None = None
    if app_bundle_env:
        candidate = Path(app_bundle_env) / "Contents" / "MacOS" / "APUSReflexDive"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            bundled_launcher = candidate
    # The venv interpreter is commonly a symlink to a shared Python. Its
    # neighboring console script belongs to the venv, not the shared runtime.
    python = Path(sys.executable).absolute()
    rdive_bin = python.with_name("rdive")
    if bundled_launcher is None and target == rdive_bin and target.is_file():
        return str(target)
    if target.is_symlink():
        if target.readlink().name != "rdive":
            raise FileExistsError(f"Refusing to replace an unrelated link at {target}")
    elif target.exists() and not _is_managed_cli_wrapper(target):
        raise FileExistsError(f"Refusing to replace an existing file at {target}")

    # Stage both variants privately. Writing through a stale symlink could
    # otherwise overwrite a different environment's executable.
    with tempfile.TemporaryDirectory(dir=local_bin, prefix=".rdive-") as directory:
        pending = Path(directory) / "rdive"
        if bundled_launcher is not None:
            wrapper = (
                f'#!/bin/sh\n{_CLI_WRAPPER_MARKER}\nexec {shlex.quote(str(bundled_launcher))} --cli "$@"\n'
            )
            pending.write_text(wrapper, encoding="utf-8")
            pending.chmod(0o755)
        elif rdive_bin.is_file():
            pending.symlink_to(rdive_bin)
        else:
            wrapper = f'#!/bin/sh\nexec {shlex.quote(str(python))} -m reflexdive "$@"\n'
            pending.write_text(wrapper, encoding="utf-8")
            pending.chmod(0o755)
        pending.replace(target)
    return str(target)


def run_menubar_app() -> int:
    import AppKit
    import Foundation
    import objc

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

    status_bar = AppKit.NSStatusBar.systemStatusBar()
    status_item = status_bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
    button = status_item.button()
    button.setTitle_("⚡Dive")
    button.setToolTip_(f"APUS Reflex Dive v{__version__}")

    procs: dict[str, subprocess.Popen[bytes]] = {}

    def _stop_proc(name: str) -> None:
        p = procs.pop(name, None)
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()

    def _stop_all() -> None:
        for key in list(procs.keys()):
            _stop_proc(key)

    def _spawn_rdive(name: str, args: list[str]) -> None:
        _stop_proc(name)
        env = os.environ.copy()
        procs[name] = subprocess.Popen(
            [sys.executable, "-m", "reflexdive", *args],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _default_window_hint() -> str:
        wins = list_windows(include_untitled=False)
        for w in wins:
            if w.app_name not in ("Terminal", "iTerm2", "Python"):
                return w.app_name
        return wins[0].app_name if wins else ""

    class MenuDelegate(Foundation.NSObject):
        status_header = None
        remote_item = None
        mlx_item = None
        auto_item = None
        voice_item = None
        sweep_item = None
        catch_item = None
        bridge_item = None

        def refreshStatus(self) -> None:
            cfg = load_config()
            client = make_client(cfg)
            ok, _models, ms = client.health()
            if cfg.backend == "mlx":
                tag = f"🟣 MLX ({cfg.mlx_model.split('/')[-1]})"
            elif cfg.backend == "auto":
                tag = f"⚡ Auto ({'Remote' if ok else 'MLX'})"
            else:
                tag = f"🟢 Remote ({cfg.reflex_model})"
            health_txt = f"OK · {ms:.0f}ms" if ok else "Offline"
            if self.status_header is not None:
                self.status_header.setTitle_(f"{tag} — {health_txt}")
            if self.remote_item is not None:
                self.remote_item.setState_(1 if cfg.backend == "remote" else 0)
            if self.mlx_item is not None:
                self.mlx_item.setState_(1 if cfg.backend == "mlx" else 0)
            if self.auto_item is not None:
                self.auto_item.setState_(1 if cfg.backend == "auto" else 0)
            if self.voice_item is not None:
                running = "voice" in procs and procs["voice"].poll() is None
                self.voice_item.setTitle_(
                    "Stop Voice Copilot" if running else "Start Voice Copilot (Hands-Free)"
                )
            if self.sweep_item is not None:
                running = "sweep" in procs and procs["sweep"].poll() is None
                self.sweep_item.setTitle_("Stop Pop-up Sweeper" if running else "Start Pop-up Sweeper")
            if self.catch_item is not None:
                running = "catch" in procs and procs["catch"].poll() is None
                self.catch_item.setTitle_(
                    "Stop Slide Catcher" if running else "Start Slide Catcher (~/Desktop/ReflexDive)"
                )
            if self.bridge_item is not None:
                running = "bridge" in procs and procs["bridge"].poll() is None
                self.bridge_item.setTitle_(
                    "Stop /v1/decisions Bridge (:8787)" if running else "Start /v1/decisions Bridge (:8787)"
                )

        @objc.IBAction
        def useRemote_(self, _sender: Any) -> None:
            cfg = load_stored_config()
            cfg.backend = "remote"
            save_config(cfg)
            self.refreshStatus()
            notify_macos("APUS Reflex Dive", f"Switched to Remote: {display_endpoint(cfg.reflex_url)}")

        @objc.IBAction
        def useMLX_(self, _sender: Any) -> None:
            cfg = load_stored_config()
            cfg.backend = "mlx"
            save_config(cfg)
            self.refreshStatus()
            notify_macos("APUS Reflex Dive", f"Switched to Local MLX: {cfg.mlx_model}")

        @objc.IBAction
        def useAuto_(self, _sender: Any) -> None:
            cfg = load_stored_config()
            cfg.backend = "auto"
            save_config(cfg)
            self.refreshStatus()
            notify_macos("APUS Reflex Dive", "Switched to Auto (Remote -> Local MLX failover)")

        @objc.IBAction
        def configureRemote_(self, _sender: Any) -> None:
            cfg = load_stored_config()
            vals = _prompt_fields(
                "Configure Remote APUS-Reflex Endpoint",
                "Enter your remote vLLM / RunPod / SSH tunnel endpoint.",
                [
                    ("Base URL:", cfg.reflex_url),
                    ("Model ID:", cfg.reflex_model),
                    ("API Key:", cfg.api_key or ""),
                ],
            )
            if vals is None:
                return
            cfg.backend = "remote"
            cfg.reflex_url = vals[0] or cfg.reflex_url
            cfg.reflex_model = vals[1] or cfg.reflex_model
            cfg.api_key = vals[2] or None
            save_config(cfg)
            self.refreshStatus()
            ok, models, ms = make_client(cfg).health()
            _show_info(
                "Remote Endpoint Saved",
                f"URL: {display_endpoint(cfg.reflex_url)}\nStatus: {'Connected (' + f'{ms:.0f} ms, models={models})' if ok else 'Saved (currently unreachable)'}",
            )

        @objc.IBAction
        def configureMLX_(self, _sender: Any) -> None:
            cfg = load_stored_config()
            prof = detect_apple_silicon_profile()
            vals = _prompt_fields(
                "Configure Local Apple Silicon MLX",
                f"Detected {prof.chip} ({prof.memory_gb} GB). Recommended: {prof.recommended_model}",
                [
                    ("Mode:", cfg.mlx_mode),
                    ("MLX URL:", cfg.mlx_url),
                    ("Model ID:", cfg.mlx_model or prof.recommended_model),
                ],
            )
            if vals is None:
                return
            cfg.backend = "mlx"
            cfg.mlx_mode = vals[0] if vals[0] in ("auto", "openai_http", "inprocess") else "auto"
            cfg.mlx_url = vals[1] or cfg.mlx_url
            cfg.mlx_model = vals[2] or prof.recommended_model
            save_config(cfg)
            self.refreshStatus()
            notify_macos("APUS Reflex Dive", f"Local MLX configured: {cfg.mlx_model}")

        @objc.IBAction
        def launchWatch_(self, _sender: Any) -> None:
            vals = _prompt_fields(
                "Watch Background Window",
                "Silently watch a window without stealing focus.",
                [
                    ("Window:", _default_window_hint()),
                    ("Until:", "Build Passed or In Stock"),
                    ("Then Click:", ""),
                ],
            )
            if vals is None or not vals[1]:
                return
            args = ["watch", "--until", vals[1], "--speak"]
            if vals[0]:
                args += ["--window", vals[0]]
            if vals[2]:
                args += ["--then", vals[2]]
            _spawn_rdive("watch", args)
            notify_macos("Watchdog Started", f"Watching {vals[0] or 'Display'} until: {vals[1]}")

        @objc.IBAction
        def launchPoint_(self, _sender: Any) -> None:
            vals = _prompt_fields(
                "Look & Point Visual Guide",
                "Highlights the exact button with a glowing ring (never clicks).",
                [
                    ("Window:", _default_window_hint()),
                    ("Find What:", "Export button"),
                ],
            )
            if vals is None or not vals[1]:
                return
            args = ["point", vals[1]]
            if vals[0]:
                args += ["--window", vals[0]]
            _spawn_rdive("point", args)

        @objc.IBAction
        def launchDo_(self, _sender: Any) -> None:
            vals = _prompt_fields(
                "Dual-Brain Task (rdive do)",
                "Reflex-First fast click; escalates to Slow Planner when needed with Safety Brake.",
                [
                    ("Window:", _default_window_hint()),
                    ("Goal:", "Click Pause Video"),
                ],
            )
            if vals is None or not vals[1]:
                return
            args = ["do", vals[1]]
            if vals[0]:
                args += ["--window", vals[0]]
            _spawn_rdive("do", args)
            notify_macos("Dual-Brain Task Started", vals[1])

        @objc.IBAction
        def toggleVoice_(self, _sender: Any) -> None:
            if "voice" in procs and procs["voice"].poll() is None:
                _stop_proc("voice")
                notify_macos("APUS Reflex Dive", "Voice Copilot stopped")
            else:
                _spawn_rdive("voice", ["voice", "--loop"])
                notify_macos("APUS Reflex Dive", "Voice Copilot listening (no wake word needed)")
            self.refreshStatus()

        @objc.IBAction
        def toggleSweep_(self, _sender: Any) -> None:
            if "sweep" in procs and procs["sweep"].poll() is None:
                _stop_proc("sweep")
                notify_macos("APUS Reflex Dive", "Pop-up Sweeper stopped")
            else:
                win = _default_window_hint()
                args = ["sweep"] + (["--window", win] if win else [])
                _spawn_rdive("sweep", args)
                notify_macos("APUS Reflex Dive", f"Pop-up Sweeper guarding {win or 'Display'}")
            self.refreshStatus()

        @objc.IBAction
        def toggleCatch_(self, _sender: Any) -> None:
            if "catch" in procs and procs["catch"].poll() is None:
                _stop_proc("catch")
                notify_macos("APUS Reflex Dive", "Slide Catcher stopped")
            else:
                win = _default_window_hint()
                out = str(Path.home() / "Desktop" / "ReflexDive-Captures")
                args = ["catch", "--out", out] + (["--window", win] if win else [])
                _spawn_rdive("catch", args)
                notify_macos("APUS Reflex Dive", f"Slide Catcher saving into {out}")
            self.refreshStatus()

        @objc.IBAction
        def toggleBridge_(self, _sender: Any) -> None:
            if "bridge" in procs and procs["bridge"].poll() is None:
                _stop_proc("bridge")
                notify_macos("APUS Reflex Dive", "Decisions Bridge stopped")
            else:
                _spawn_rdive("bridge", ["bridge", "--port", "8787"])
                notify_macos("APUS Reflex Dive", "Bridge active at http://127.0.0.1:8787/v1/decisions")
            self.refreshStatus()

        @objc.IBAction
        def stopAll_(self, _sender: Any) -> None:
            _stop_all()
            self.refreshStatus()
            notify_macos("APUS Reflex Dive", "All background recipes stopped")

        @objc.IBAction
        def runDoctor_(self, _sender: Any) -> None:
            cfg = load_config()
            ok, models, ms = make_client(cfg).health()
            prof = detect_apple_silicon_profile()
            stt = find_local_model_dir(cfg.speech_model)
            msg = "\n".join(
                [
                    f"Backend        : {cfg.backend}",
                    f"Inference      : {'OK (' + f'{ms:.0f}ms, {models})' if ok else 'Offline'}",
                    f"Screen Record  : {'OK' if screen_recording_granted() else 'MISSING'}",
                    f"Accessibility  : {'OK' if ax_is_trusted() else 'MISSING'}",
                    f"Apple Silicon  : {prof.chip} ({prof.memory_gb} GB, mlx-vlm={'yes' if prof.mlx_vlm_installed else 'no'})",
                    f"Local Whisper  : {'OK' if stt else 'Not downloaded'}",
                    f"Config File    : {config_path()}",
                ]
            )
            _show_info(f"APUS Reflex Dive v{__version__} — Doctor", msg)

        @objc.IBAction
        def installCli_(self, _sender: Any) -> None:
            try:
                dst = _install_cli_symlink()
            except OSError as exc:
                _show_info("CLI Installation Failed", str(exc))
                return
            _show_info("CLI Installed", f"Linked `rdive` to:\n{dst}\n\nEnsure ~/.local/bin is in your PATH.")

        @objc.IBAction
        def openConfig_(self, _sender: Any) -> None:
            path = config_path()
            if not path.exists():
                write_default_config(path)
            subprocess.Popen(["/usr/bin/open", str(path)])

        @objc.IBAction
        def quitApp_(self, _sender: Any) -> None:
            _stop_all()
            app.terminate_(None)

    delegate = MenuDelegate.alloc().init()
    menu = AppKit.NSMenu.alloc().init()

    def add_item(title: str, action: str | None = None) -> Any:
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action or "", "")
        if action:
            item.setTarget_(delegate)
        menu.addItem_(item)
        return item

    delegate.status_header = add_item("APUS Reflex Dive — Checking...")
    delegate.status_header.setEnabled_(False)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())

    # Recipes section
    add_item("Watch Background Window...", "launchWatch:")
    delegate.voice_item = add_item("Start Voice Copilot (Hands-Free)", "toggleVoice:")
    add_item("Look & Point Visual Guide...", "launchPoint:")
    delegate.sweep_item = add_item("Start Pop-up Sweeper", "toggleSweep:")
    delegate.catch_item = add_item("Start Slide Catcher (~/Desktop/ReflexDive)", "toggleCatch:")
    add_item("Dual-Brain Task (rdive do)...", "launchDo:")
    add_item("Stop All Active Recipes", "stopAll:")
    menu.addItem_(AppKit.NSMenuItem.separatorItem())

    # Backend & Endpoint configuration section
    delegate.remote_item = add_item("Backend: Remote APUS-Reflex Endpoint", "useRemote:")
    delegate.mlx_item = add_item("Backend: Local Apple Silicon MLX", "useMLX:")
    delegate.auto_item = add_item("Backend: Auto (Remote -> Local MLX)", "useAuto:")
    add_item("Configure Remote Endpoint...", "configureRemote:")
    add_item("Configure Local MLX Model...", "configureMLX:")
    menu.addItem_(AppKit.NSMenuItem.separatorItem())

    # Utilities
    delegate.bridge_item = add_item("Start /v1/decisions Bridge (:8787)", "toggleBridge:")
    add_item("Run System Doctor", "runDoctor:")
    add_item("Install 'rdive' CLI (~/.local/bin)", "installCli:")
    add_item("Open Config (~/.reflexdive/config.toml)", "openConfig:")
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    add_item("Quit APUS Reflex Dive", "quitApp:")

    status_item.setMenu_(menu)
    delegate.refreshStatus()

    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_menubar_app())
