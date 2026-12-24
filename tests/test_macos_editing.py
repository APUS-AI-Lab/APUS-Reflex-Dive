"""Behavior of the native menu bar launcher."""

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


def test_screen_recording_setup_tracks_the_running_ad_hoc_signature(tmp_path):
    import shutil
    import subprocess
    import sys

    import pytest

    if sys.platform != "darwin" or not shutil.which("swiftc"):
        pytest.skip("requires Swift on macOS")
    source = (ROOT / "scripts/macos_app_main.swift").read_text()
    program = tmp_path / "screen-recording.swift"
    executable = tmp_path / "screen-recording"
    program.write_text(
        source.split("final class AppDelegate", 1)[0]
        + """
final class MemoryDefaults: UserDefaults {
    private var values = [String: Data]()
    override func data(forKey key: String) -> Data? { values[key] }
    override func set(_ value: Any?, forKey key: String) { values[key] = value as? Data }
}

let defaults = MemoryDefaults()
let installed = currentAdHocCodeHash()!
let rebuilt = Data(repeating: 1, count: installed.count)
let authorized = Data(repeating: 2, count: installed.count)
let shouldNotCheck = { () -> Bool in fatalError("Unexpected permission check") }
precondition(!shouldOfferScreenRecordingSetup(codeHash: nil, defaults: defaults, hasAccess: shouldNotCheck))
precondition(shouldOfferScreenRecordingSetup(codeHash: installed, defaults: defaults, hasAccess: { false }))
precondition(!shouldOfferScreenRecordingSetup(codeHash: installed, defaults: defaults, hasAccess: shouldNotCheck))
precondition(shouldOfferScreenRecordingSetup(codeHash: rebuilt, defaults: defaults, hasAccess: { false }))
precondition(!shouldOfferScreenRecordingSetup(codeHash: authorized, defaults: defaults, hasAccess: { true }))
precondition(!shouldOfferScreenRecordingSetup(codeHash: authorized, defaults: defaults, hasAccess: shouldNotCheck))
print(installed.map { String(format: "%02x", $0) }.joined())
"""
    )
    subprocess.run(
        ["swiftc", "-module-cache-path", str(tmp_path / "modules"), program, "-o", executable],
        check=True,
        timeout=120,
    )
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", executable], check=True, timeout=10)
    signature = subprocess.run(
        ["/usr/bin/codesign", "-d", "--verbose=4", executable],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stderr
    fingerprint = subprocess.check_output([executable], text=True, timeout=10).strip()
    assert f"CDHash={fingerprint}" in signature.splitlines()
