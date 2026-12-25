"""Run packaging guardrails with a temporary home and no network or Mac UI."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = "APUS Reflex Dive.app"


def executable(path, body):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("#!/bin/bash\nset -eu\n" + body)
    path.chmod(0o755)


@pytest.fixture
def isolated(tmp_path):
    repo = tmp_path / "PR checkout"
    home = tmp_path / "home"
    home.mkdir()
    (repo / "scripts").mkdir(parents=True)
    for script in ("install.sh", "build_dmg.sh"):
        shutil.copy(ROOT / "scripts" / script, repo / "scripts" / script)
    shutil.copy(ROOT / "pyproject.toml", repo)
    # Never execute tools from the host's configured installation in an installer test.
    tools = tmp_path / "tools"
    executable(tools / "uv", 'printf "%s\\n" "$@" >> "$HOME/uv.log"\n')
    executable(repo / ".venv/bin/python", "exit 0")
    executable(repo / ".venv/bin/rdive", 'printf "%s\\n" "$@" >> "$HOME/rdive.log"\n')
    env = {"HOME": str(home), "PATH": f"{tools}:/usr/bin:/bin", "TMPDIR": str(tmp_path)}

    def run(script, *args):
        return subprocess.run(
            ["/bin/bash", str(repo / "scripts" / script), *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    return repo, home, run


@pytest.mark.parametrize("args", [(), ("--voice",)])
def test_installer_reuses_environment_and_updates_current_editable_checkout(isolated, args):
    repo, home, run = isolated
    link = home / ".local/bin/rdive"
    link.parent.mkdir(parents=True)
    link.symlink_to(home / "old/.venv/bin/rdive")
    result = run("install.sh", *args)
    assert result.returncode == 0, result.stderr
    assert link.resolve() == repo / ".venv/bin/rdive"
    command = (home / "uv.log").read_text().splitlines()
    assert "install" in command and "--editable" in command and str(repo) in command
    assert ("voice" in command) == bool(args)
    assert (home / "rdive.log").read_text().splitlines() == ["init"]


def test_existing_user_executable_never_overwritten(isolated):
    _, home, run = isolated
    path = home / ".local/bin/rdive"
    executable(path, "echo user-owned")
    original = path.read_bytes()
    result = run("install.sh", "--voice")
    assert result.returncode != 0
    assert not path.is_symlink() and path.read_bytes() == original


def test_unknown_installer_target_rejected(isolated):
    _, home, run = isolated
    other = home / "unrelated"
    other.mkdir()
    (other / "pyproject.toml").write_text('[project]\nname = "another-package"\n')
    result = run("install.sh", "--dir", str(other), "--voice")
    assert result.returncode != 0 and not (home / "uv.log").exists()


def test_upgrade_preserves_existing_user_app(isolated):
    repo, home, run = isolated
    old = home / "Applications" / APP
    old.mkdir(parents=True)
    (old / "custom-data").write_text("preserve")
    new = repo / "dist" / APP
    new.mkdir(parents=True)
    (new / "current-source").write_text("PR")
    executable(repo / "scripts/build_dmg.sh", "exit 0")
    result = run("install.sh", "--voice", "--with-app")
    if sys.platform == "darwin":
        assert result.returncode != 0 or (old / "current-source").is_file()
    assert [p.read_text() for p in (home / "Applications").rglob("custom-data")] == ["preserve"]


def test_failed_build_preserves_prior_artifacts_and_uses_venv(isolated):
    repo, home, run = isolated
    previous = repo / "dist" / APP
    previous.mkdir(parents=True)
    (previous / "sentinel").write_text("previous")
    executable(repo / ".venv/bin/python", 'echo called >> "$HOME/venv.log"\nexit 73')
    result = run("build_dmg.sh", "--app-only")
    assert result.returncode != 0
    assert (home / "venv.log").is_file()
    assert (previous / "sentinel").read_text() == "previous"


def test_missing_venv_has_actionable_guidance(isolated):
    repo, _, run = isolated
    (repo / ".venv/bin/python").unlink()
    result = run("build_dmg.sh", "--app-only")
    assert result.returncode != 0 and ".venv" in result.stderr and "uv" in result.stderr


def test_unrecognized_flags_do_not_build_or_sign(isolated):
    _, _, run = isolated
    result = run("build_dmg.sh", "--application")
    assert result.returncode != 0 and "Usage" in result.stderr


@pytest.mark.parametrize("name", ["install.sh", "build_dmg.sh", "build_pkg.sh", "serve_vllm.sh", "tunnel.sh"])
def test_system_bash_can_parse_scripts(name):
    subprocess.run(["/bin/bash", "-n", str(ROOT / "scripts" / name)], check=True)


def test_serve_vllm_script_detects_loop_and_vllm_snapshots_in_dry_run(tmp_path):
    script = ROOT / "scripts" / "serve_vllm.sh"
    assert script.is_file() and script.stat().st_mode & 0o111

    # 1. Loop snapshot requires APUS_TOKEN and runs deploy.sh on port 8000.
    loop_dir = tmp_path / "APUS-Reflex4-Loop"
    loop_dir.mkdir()
    (loop_dir / "loop_config.json").write_text("{}")
    (loop_dir / "deploy.sh").write_text("#!/usr/bin/env bash\nexit 0\n")

    no_tok = subprocess.run(
        ["/bin/bash", str(script), "--model-dir", str(loop_dir), "--dry-run"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert no_tok.returncode != 0 and "APUS_TOKEN" in no_tok.stderr

    ok_loop = subprocess.run(
        ["/bin/bash", str(script), "--model-dir", str(loop_dir), "--dry-run"],
        env={"PATH": "/usr/bin:/bin", "APUS_TOKEN": "tok-test"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert ok_loop.returncode == 0, ok_loop.stderr
    assert "PORT=8000 bash deploy.sh" in ok_loop.stdout

    # 2. vLLM snapshot supports both local CUDA deploy.sh and Docker mode.
    vllm_dir = tmp_path / "APUS-Reflex2.1"
    (vllm_dir / "third_party" / "vllm").mkdir(parents=True)
    (vllm_dir / "third_party" / "vllm" / "install_backport.py").write_text("")
    (vllm_dir / "deploy.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    (vllm_dir / "Dockerfile").write_text("FROM scratch\n")

    ok_vllm = subprocess.run(
        [
            "/bin/bash",
            str(script),
            "--model-dir",
            str(vllm_dir),
            "--apply-backport",
            "--port",
            "8100",
            "--dry-run",
        ],
        env={"PATH": "/usr/bin:/bin", "PYTHON_BIN": "/opt/venv/bin/python"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert ok_vllm.returncode == 0, ok_vllm.stderr
    assert "install_backport.py --apply" in ok_vllm.stdout
    assert "bash deploy.sh --host 127.0.0.1 --port 8100 --gpu-memory-utilization 0.85" in ok_vllm.stdout

    ok_docker = subprocess.run(
        ["/bin/bash", str(script), "--model-dir", str(vllm_dir), "--docker", "--dry-run"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert ok_docker.returncode == 0, ok_docker.stderr
    assert "docker build -t apus-reflex21" in ok_docker.stdout
    assert "-p 127.0.0.1:8000:8000" in ok_docker.stdout


def test_bundle_upgrade_copies_new_source_without_merging_or_losing_existing_data(isolated):
    repo, home, run = isolated
    runtime = home / ".local/share/apus-reflex-dive"
    old = runtime / "reflexdive/removed.py"
    old.parent.mkdir(parents=True)
    old.write_text("legacy")
    (repo / "reflexdive/ui/static").mkdir(parents=True)
    (repo / "reflexdive/ui/static/index.html").write_text("new")
    (repo / "README.md").write_text("# Current build")
    (repo / "recipes").mkdir()
    (home / ".reflexdive").mkdir()
    config = home / ".reflexdive/config.toml"
    config.write_text('backend = "ollama"\n')
    shutil.copytree(repo / ".venv", runtime / ".venv")
    result = run("install.sh", "--from-bundle")
    assert result.returncode == 0, result.stderr
    command = (home / "uv.log").read_text().splitlines()
    project = Path(command[command.index("--editable") + 1])
    assert project.is_relative_to(runtime) and project != runtime
    assert (project / "reflexdive/ui/static/index.html").read_text() == "new"
    assert not (project / "reflexdive/removed.py").exists()
    assert old.read_text() == "legacy"
    assert config.read_text() == 'backend = "ollama"\n'
    assert (home / "rdive.log").read_text().splitlines() == ["init"]


def test_pr_documentation_and_bundle_use_the_maintained_installer():
    swift = (ROOT / "scripts/macos_app_main.swift").read_text()
    builder = (ROOT / "scripts/build_dmg.sh").read_text()
    assert "removeItem(at:" not in swift
    assert "--from-bundle" in swift
    assert "bundle_python_runtime.py" in builder
    assert "make_dmg_bg.py" in builder
    assert "build_pkg.sh" in builder
    assert "Install-CLI-and-Runtime.command" not in builder
    assert swift.count('"-B", "-P", "-m", "reflexdive"') == 2
    assert "xattr -cr" not in (ROOT / "README.md").read_text()
    assert "#local-builds-for-every-pr" in (ROOT / ".github/pull_request_template.md").read_text()


def test_pr_build_is_discoverable_and_runs_without_installing_over_user_files():
    command = ROOT / "scripts" / "check_local_build.sh"
    assert command.is_file() and command.stat().st_mode & 0o111
    assert "./scripts/check_local_build.sh" in (ROOT / "README.md").read_text()
    assert "./scripts/check_local_build.sh" in (ROOT / ".github/pull_request_template.md").read_text()
    subprocess.run(["/bin/bash", "-n", command], check=True)


def test_lock_contains_optional_modules():
    import tomllib

    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    project = next(p for p in packages if p["name"] == "apus-reflex-dive")
    assert {"mlx", "voice", "dev"} <= set(project["optional-dependencies"])


def test_subprocesses_do_not_modify_signed_application_or_import_old_cwd():
    swift = (ROOT / "scripts/macos_app_main.swift").read_text()
    for name in ("PYTHONDONTWRITEBYTECODE", "PYTHONSAFEPATH"):
        assert f'env["{name}"] = "1"' in swift


def test_clone_commands_and_installer_share_the_canonical_repository():
    url = "https://github.com/APUS-AI-Lab/APUS-Reflex-Dive"
    readme = (ROOT / "README.md").read_text()
    assert f"git clone {url}.git\ncd APUS-Reflex-Dive" in readme
    assert url + ".git" in (ROOT / "scripts/install.sh").read_text()
    assert url + "/blob/main/" in (ROOT / ".github/pull_request_template.md").read_text()


def test_native_launcher_and_bundle_declare_same_deployment_target():
    script = (ROOT / "scripts/build_dmg.sh").read_text()
    assert 'MACOS_MIN="14.0"' in script
    assert '-target "${ARCH}-apple-macosx${MACOS_MIN}"' in script
    assert "<key>LSMinimumSystemVersion</key>\n  <string>${MACOS_MIN}</string>" in script
    assert "/usr/bin/otool -l" in script


def test_failed_cold_bundle_install_cleans_partial_venv_and_snapshot(isolated):
    repo, home, run = isolated
    (repo / "reflexdive").mkdir(parents=True)
    (repo / "README.md").write_text("# Test")
    runtime = home / ".local/share/apus-reflex-dive"
    uv_stub = repo.parent / "tools/uv"
    executable(
        uv_stub,
        'if [[ "$1" == "venv" ]]; then\n'
        '  mkdir -p "$4/bin"\n'
        '  printf "#!/bin/sh\\nexit 0\\n" > "$4/bin/python"\n'
        '  chmod +x "$4/bin/python"\n'
        "  exit 0\n"
        "fi\n"
        "exit 42\n",
    )
    failed = run("install.sh", "--from-bundle")
    assert failed.returncode == 42
    assert not (runtime / ".venv").exists()
    assert not list(runtime.glob("source.*"))

    # A failed upgrade must preserve an already-existing working venv.
    (runtime / ".venv/bin").mkdir(parents=True)
    sentinel = runtime / ".venv/bin/python"
    executable(sentinel, "exit 0")
    upgrade_fail = run("install.sh", "--from-bundle")
    assert upgrade_fail.returncode == 42
    assert sentinel.is_file()
    assert not list(runtime.glob("source.*"))


def test_upgrade_backup_avoids_duplicate_app_bundle_extension(isolated):
    repo, home, run = isolated
    old = home / "Applications" / APP
    old.mkdir(parents=True)
    (old / "custom-data").write_text("preserve")
    new = repo / "dist" / APP
    new.mkdir(parents=True)
    (new / "current-source").write_text("PR")
    executable(repo / "scripts/build_dmg.sh", "exit 0")
    result = run("install.sh", "--with-app")
    if sys.platform == "darwin":
        assert result.returncode == 0, result.stderr
        backups = list((home / "Applications").glob(".rdive-previous.*"))
        assert len(backups) == 1
        assert not (backups[0] / APP).exists()
        assert (backups[0] / f"{APP}.previous" / "custom-data").read_text() == "preserve"


def test_build_signing_supports_local_certificate_and_preserves_env_identity():
    builder = (ROOT / "scripts/build_dmg.sh").read_text()
    checker = (ROOT / "scripts/check_local_build.sh").read_text()
    assert '"$SIGN_ID" == "Developer ID Application:"*' in builder
    assert "sign_macho()" in builder
    assert "--options runtime --timestamp" in builder
    assert "macos_python_entitlements.plist" in builder
    assert "/usr/bin/codesign --force --deep" not in builder
    assert '/usr/bin/codesign --verify --deep --strict --verbose=2 "$APP_BUNDLE"' in builder
    assert (
        "APPLE_SIGN_IDENTITY=\"${APPLE_SIGN_IDENTITY:--}\" APPLE_NOTARY_PROFILE='' ./scripts/build_dmg.sh"
        in checker
    )
    assert 'PKG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).pkg"' in checker


def test_swift_launcher_checks_complete_venv_and_supports_clean_restart():
    swift = (ROOT / "scripts/macos_app_main.swift").read_text()
    assert 'appendingPathComponent("rdive")' in swift
    assert 'appendingPathComponent("bin/python3")' in swift
    assert 'env["REFLEXDIVE_BUNDLED_RUNTIME"] = "1"' in swift
    assert 'env["REFLEXDIVE_APP_BUNDLE"] = Bundle.main.bundleURL.path' in swift
    assert 'env["PYTHONNOUSERSITE"] = "1"' in swift
    assert 'env.removeValue(forKey: "PYTHONHOME")' in swift
    assert "makeSignalSource(signal: SIGTERM" in swift
    assert '"Restart APUS Reflex Dive"' in swift


def test_swift_launcher_offers_screen_recording_recovery_after_signature_change():
    swift = (ROOT / "scripts/macos_app_main.swift").read_text()
    launch = swift.split("func finishLaunchingUI", 1)[1].split("func installTerminationSignalHandler", 1)[0]
    assert "shouldOfferScreenRecordingSetup" in launch
    assert "#selector(setUpScreenRecording(_:))" in launch
    recovery = swift.split("@objc func setUpScreenRecording", 1)[1].split(
        "func installTerminationSignalHandler", 1
    )[0]
    assert recovery.index("alert.runModal()") < recovery.index('"/usr/bin/tccutil"')
    assert '["reset", "ScreenCapture", bundleID]' in recovery
    assert recovery.index("reset.waitUntilExit()") < recovery.index("CGRequestScreenCaptureAccess()")
    assert "#selector(setUpAccessibility(_:))" in launch
    ax_recovery = swift.split("@objc func setUpAccessibility", 1)[1].split(
        "func installTerminationSignalHandler", 1
    )[0]
    assert ax_recovery.index("alert.runModal()") < ax_recovery.index('"/usr/bin/tccutil"')
    assert '["reset", "Accessibility", bundleID]' in ax_recovery
    assert ax_recovery.index("reset.waitUntilExit()") < ax_recovery.index("AXIsProcessTrustedWithOptions")


def test_installer_source_check_resolves_symlinked_paths():
    installer = (ROOT / "scripts/install.sh").read_text()
    assert 'Path(sys.argv[1]).resolve() / "reflexdive"' in installer
    builder = (ROOT / "scripts/build_dmg.sh").read_text()
    assert "APPLE_SIGN_KEYCHAIN" in builder
    assert "Open Anyway" in builder and "仍要打开" in builder
    assert "xattr -cr" not in builder


def test_pkg_builder_disables_bundle_relocation_and_verifies_payload():
    pkg_script = (ROOT / "scripts/build_pkg.sh").read_text()
    assert 'item["BundleIsRelocatable"] = False' in pkg_script
    assert 'item["BundleHasStrictIdentifier"] = True' in pkg_script
    assert 'item["BundleOverwriteAction"] = "upgrade"' in pkg_script
    assert "APPLE_INSTALLER_SIGN_IDENTITY" in pkg_script
    assert "/usr/sbin/pkgutil --payload-files" in pkg_script


def test_self_contained_runtime_collects_only_core_dependencies():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "bundle_python_runtime", ROOT / "scripts/bundle_python_runtime.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    dists = mod._collect_core_distributions(ROOT / "pyproject.toml")
    names = {mod._canonical_name(d.metadata["Name"]) for d in dists}
    assert {"numpy", "pillow"} <= names
    if sys.platform == "darwin":
        assert {
            "pyobjc-core",
            "pyobjc-framework-quartz",
            "pyobjc-framework-screencapturekit",
            "pyobjc-framework-vision",
        } <= names
    for excluded in ("pytest", "ruff", "onnx-asr", "sounddevice", "mlx", "mlx-vlm"):
        assert excluded not in names


def test_dmg_background_generator_creates_retina_png(tmp_path):
    import importlib.util

    from PIL import Image

    spec = importlib.util.spec_from_file_location("make_dmg_bg", ROOT / "scripts/make_dmg_bg.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    out = tmp_path / "dmg-bg.png"
    mod.build_background(out)
    assert out.is_file()
    with Image.open(out) as img:
        assert img.format == "PNG"
        assert img.size == (1200, 760)
