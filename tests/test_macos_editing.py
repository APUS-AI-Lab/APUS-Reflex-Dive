"""The menu bar shell must deliver editing commands to the WebKit responder."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_native_menu_has_standard_edit_commands_without_reading_the_pasteboard():
    source = (ROOT / "scripts/macos_app_main.swift").read_text()
    assert "NSApp.mainMenu =" in source
    for command, shortcut in (("cut", "x"), ("copy", "c"), ("paste", "v"), ("selectAll", "a")):
        assert f'#selector(NSText.{command}(_:)), keyEquivalent: "{shortcut}"' in source
    assert "NSPasteboard" not in source
    assert "addGlobalMonitorForEvents" not in source


def test_opening_snapshot_precedes_activation_and_uses_only_numeric_ids():
    source = (ROOT / "scripts/macos_app_main.swift").read_text()
    opening = source.split("@objc func togglePopover", 1)[1].split("@objc func openPopover", 1)[0]
    assert opening.index("frontWindowBeforeOpening()") < opening.index("NSApp.activate(")
    assert "reflexDiveDidOpen" in source and "WKNavigationDelegate" in source
    assert "kCGWindowOwnerPID" in source and "kCGWindowNumber" in source
    assert "kCGWindowName" not in source


def test_finder_launch_discovers_default_nvm_and_local_bin_without_shell(tmp_path):
    import shutil
    import subprocess
    import sys

    import pytest

    if sys.platform != "darwin" or not shutil.which("swift"):
        pytest.skip("requires Swift on macOS")
    source = (ROOT / "scripts/macos_app_main.swift").read_text()
    start = source.index("func commandSearchPath(")
    end = source.index("func bundledPythonEnvironment(", start)
    program = tmp_path / "path.swift"
    program.write_text(
        "import Foundation\n"
        + source[start:end]
        + """
let root = URL(fileURLWithPath: CommandLine.arguments[1])
print(commandSearchPath(environment: ["PATH": "/usr/bin:/bin:/usr/bin:.:relative"], home: root))
"""
    )
    versions = tmp_path / ".nvm/versions/node"
    (tmp_path / ".nvm/alias").mkdir(parents=True)
    (tmp_path / ".nvm/alias/default").write_text("22\n")
    for version in ["v22.7.0", "v22.18.0", "v24.1.0"]:
        path = versions / version / "bin/node"
        path.parent.mkdir(parents=True)
        path.write_text("#!/bin/sh\nexit 2\n")
        path.chmod(0o700)
    paths = subprocess.check_output(["swift", program, tmp_path], text=True, timeout=60).strip().split(":")
    assert paths[:2] == ["/usr/bin", "/bin"]
    assert str(tmp_path / ".local/bin") in paths
    assert str(versions / "v22.18.0/bin") in paths
    assert str(versions / "v24.1.0/bin") not in paths
    assert len(paths) == len(set(paths)) and all(p.startswith("/") for p in paths)
