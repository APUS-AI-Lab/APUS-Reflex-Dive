#!/usr/bin/env bash
# Rebuild a reviewed checkout without installing into ~/Applications or linking the CLI.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [[ $# -ne 0 || "$(uname -s)" != Darwin ]]; then
  echo 'Run ./scripts/check_local_build.sh on macOS.' >&2
  exit 2
fi
if [[ -L .venv || -L dist ]]; then
  echo 'Use a fresh checkout with local .venv and dist directories.' >&2
  exit 1
fi
unset VIRTUAL_ENV PYTHONPATH PYTHONHOME UV_PROJECT_ENVIRONMENT
export PYTHONDONTWRITEBYTECODE=1
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git rev-parse HEAD
  git status --short
fi
sw_vers -productVersion
uname -m
xcrun swiftc --version
uv --version
if [[ -x .venv/bin/python ]]; then
  .venv/bin/python -I -c 'import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 13) else "Use a fresh checkout with Python 3.12 or 3.13")'
  uv sync --locked --extra dev --inexact --python .venv/bin/python
else
  uv sync --locked --extra dev --inexact --python 3.13
fi
PYTHON=.venv/bin/python
"$PYTHON" --version
"$PYTHON" -I -c '
from pathlib import Path
import reflexdive
p = Path(reflexdive.__file__).resolve()
print("CLI source", p)
if p.parent != Path.cwd().resolve() / "reflexdive":
    raise SystemExit("Wrong checkout imported")
'
.venv/bin/rdive --version
.venv/bin/ruff check .
.venv/bin/ruff format --check .
"$PYTHON" -m pytest -ra
uv build --wheel --python "$PYTHON"
VERSION="$("$PYTHON" -I -c 'from importlib.metadata import version; print(version("apus-reflex-dive"))')"
WHEEL="dist/apus_reflex_dive-${VERSION}-py3-none-any.whl"
DMG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).dmg"
PKG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).pkg"
"$PYTHON" -m zipfile -t "$WHEEL"
# Never submit a local PR test build for notarization. Preserve an explicit local signing identity if set.
APPLE_SIGN_IDENTITY="${APPLE_SIGN_IDENTITY:--}" APPLE_NOTARY_PROFILE='' ./scripts/build_dmg.sh
PKG_PAYLOAD="$(/usr/sbin/pkgutil --payload-files "$PKG")"
if [[ "$PKG_PAYLOAD" != *'./Applications/APUS Reflex Dive.app/Contents/MacOS/APUSReflexDive'* ]]; then
  echo "PKG verification failed: $PKG" >&2
  exit 1
fi
"$PYTHON" -I - "$WHEEL" <<'PY'
from pathlib import Path
import sys
import zipfile

app = Path("dist/APUS Reflex Dive.app/Contents/Resources/app")
files = [*Path("reflexdive").rglob("*.py"), *Path("reflexdive/ui/static").glob("*")]
with zipfile.ZipFile(sys.argv[1]) as wheel:
    for f in files:
        if not f.is_file() or f.name.startswith("."):
            continue
        if f.read_bytes() != wheel.read(f.as_posix()) or f.read_bytes() != (app / f).read_bytes():
            raise SystemExit(f"Packaged file differs from checkout: {f}")
print("Verified Python and UI files in wheel and app")
PY
shasum -a 256 "$WHEEL" "$DMG" "$PKG"
