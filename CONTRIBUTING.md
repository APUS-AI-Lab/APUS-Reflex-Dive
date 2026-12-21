# Contributing to APUS-Reflex-Dive

**English** | [简体中文](CONTRIBUTING.zh-CN.md)

Thanks for your interest in contributing.

## Development setup

Requirements: macOS 14+ on Apple Silicon, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Xcode or Command Line Tools with `swiftc`. Node.js is optional and enables the menu interaction tests.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
uv sync --locked --extra dev --inexact --python 3.13
.venv/bin/python -I -c 'from pathlib import Path; import reflexdive; p = Path(reflexdive.__file__).resolve(); print(p); assert p.parent == Path.cwd().resolve() / "reflexdive"'
.venv/bin/rdive --version
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest -q
```

Add `--extra voice` or `--extra mlx` for optional workflows. If Node.js is missing, the menu interaction tests are reported as skipped; optional tests also skip when NumPy or the chess rules package is absent. See the [task controls and verification guide](docs/feat-task-loop/使用与复验.md) to run them separately.

To run the local web control center from the checkout, use `.venv/bin/rdive ui` and press Ctrl+C when finished.

## Local build from a reviewed checkout

```bash
./scripts/check_local_build.sh
```

The script creates `.venv` in the current directory, installs development dependencies from the lockfile, verifies the source checkout, runs Ruff and pytest, and builds the wheel, self-contained app, DMG, and `.pkg` installer. It verifies signatures, bundle contents, and SHA-256. Results are written to `dist/`. It uses a local ad-hoc signature and does not upload for notarization or replace an installed app.

To check a GitHub pull request, review its code first, then replace `123` with the PR number:

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
PR=123
git fetch origin "pull/$PR/head"
git switch --detach FETCH_HEAD
git rev-parse HEAD
./scripts/check_local_build.sh
```

### Build the wheel and macOS app step by step

```bash
uv build --wheel --python .venv/bin/python
VERSION="$(.venv/bin/python -I -c 'from importlib.metadata import version; print(version("apus-reflex-dive"))')"
WHEEL="dist/apus_reflex_dive-${VERSION}-py3-none-any.whl"
.venv/bin/python -m zipfile -t "$WHEEL"

# For an app-only iteration, use ./scripts/build_dmg.sh --app-only.
./scripts/build_dmg.sh
APP="dist/APUS Reflex Dive.app"
DMG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).dmg"
codesign --verify --deep --strict --verbose=2 "$APP"
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "$APP/Contents/MacOS/APUSReflexDive" --cli --version
codesign --verify --deep --strict --verbose=2 "$APP"
hdiutil verify "$DMG"
shasum -a 256 "$WHEEL" "$DMG"
```

The native build compiles the Swift launcher with a macOS 14.0 deployment target, verifies the Mach-O minimum, packages the Python source and web UI, and signs the app ad hoc by default. A deployment target check alone cannot prove compatibility with an older OS. The first launch needs a Python runtime; the installer can download dependencies. The smoke test pins the checkout interpreter, invokes the bundled CLI without opening a window, then checks that startup preserved the signature.

For distribution, use a configured Developer ID via `APPLE_SIGN_IDENTITY`. Supplying `APPLE_NOTARY_PROFILE` also submits the DMG to Apple for notarization. Only set these variables for authorized releases. Local signature and disk-image checks do not establish notarization.

**macOS Screen Recording permission after rebuilding or upgrading an ad-hoc build**: macOS binds Screen Recording TCC grants for ad-hoc signed apps (`APPLE_SIGN_IDENTITY=-`) to each build's `cdhash`. After replacing an ad-hoc `.app` — or if multiple copies exist in `/Applications`, `~/Applications`, and `dist/` — System Settings may still show the switch ON while macOS prompts again and hides window titles. Remove the stale entry with `-` in **System Settings → Privacy & Security → Screen & System Audio Recording** (or run `tccutil reset ScreenCapture ai.apus.reflexdive`), re-add the single installed app, and fully quit and reopen it. To preserve permissions across local rebuilds without a Developer ID, create a trusted local Code Signing certificate via **Keychain Access → Certificate Assistant → Create a Certificate** (`Certificate Type: Code Signing`) and pass `APPLE_SIGN_IDENTITY="<Certificate Name>"` when building.

### Verify the upgrade and record evidence

Quit any older menu-bar instance before testing the new bundle. To test an installed copy, compare the source file changed by your PR with the copy under `Contents/Resources/app/`, then launch that exact app:

```bash
cmp reflexdive/cli.py "dist/APUS Reflex Dive.app/Contents/Resources/app/reflexdive/cli.py"
command -v rdive || true
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "dist/APUS Reflex Dive.app/Contents/MacOS/APUSReflexDive"
```

An existing `rdive` on your PATH may still refer to another checkout. Use `.venv/bin/rdive` for local tests. For each PR, report the commit, host and interpreter versions, regression results, artifact checksums, signing mode, and a real check of the changed workflow. Flag any checks you could not run. Keep credentials and private screen contents out of reports.

## Pull requests

- Target `dev` for routine feature and bugfix PRs. Releases merge `dev` into `main` after maintainer approval.
- Describe the user-visible issue, its cause, and the fix.
- Include the commit, macOS version, architecture, tool versions, and test/build results.
- Run a real check of the changed workflow and summarize evidence without credentials or private screen contents.
- Note any checks that were skipped and why.

## Code and UI conventions

- Follow the existing Python style; run Ruff before submitting.
- Keep popover UI strings in all four locales (`zh`, `en`, `ja`, `ko`).
- Add or update tests for behavior changes.
- Do not commit API keys, personal endpoints, private URLs, or screen captures containing private data.
- Keep changes focused; avoid unrelated refactors in the same PR.

## Security

Do not open public issues for security vulnerabilities. Report them privately to the maintainers.
