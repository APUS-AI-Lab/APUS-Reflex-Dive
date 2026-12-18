#!/usr/bin/env python3
"""Bundle a relocatable, self-contained CPython 3.13 + core dependency runtime inside .app.

Copies the standalone CPython interpreter and stdlib plus only the non-optional runtime
dependencies declared in pyproject.toml (no dev/test/voice/mlx extras, no __pycache__,
no external symlinks, and verified free of host-specific Mach-O dylib references).
"""

from __future__ import annotations

import importlib.metadata as md
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

PRUNE_STDLIB_DIRS = {
    "__pycache__",
    "ensurepip",
    "idlelib",
    "lib2to3",
    "pydoc_data",
    "test",
    "tests",
    "tkinter",
    "turtledemo",
    "venv",
}

ALLOWED_DYLIB_PREFIXES = (
    "/System/Library/",
    "/usr/lib/",
    "@executable_path/",
    "@loader_path/",
    "@rpath/",
)


def _canonical_name(raw: str) -> str:
    return re.sub(r"[-_.]+", "-", raw.strip()).lower()


def _parse_req_name(req: str) -> tuple[str | None, str | None]:
    """Return (canonical_dist_name, marker_expr) for a PEP 508 requirement line."""
    body, _, marker = req.partition(";")
    marker_clean = marker.strip() or None
    head = body.strip().split("[", 1)[0]
    m = re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*", head)
    if not m:
        return None, marker_clean
    return _canonical_name(m.group(0)), marker_clean


def _marker_applies(marker: str | None) -> bool:
    if not marker:
        return True
    if "extra" in marker:
        return False
    if "sys_platform" in marker:
        if "darwin" in marker:
            return sys.platform == "darwin"
        if "win32" in marker or "linux" in marker:
            return False
    return True


def _collect_core_distributions(pyproject_path: Path) -> list[md.Distribution]:
    """Resolve the exact transitive core dependencies of apus-reflex-dive from the active venv."""
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    direct = data.get("project", {}).get("dependencies", [])
    queue: list[str] = []
    for req in direct:
        name, marker = _parse_req_name(req)
        if name and _marker_applies(marker):
            queue.append(name)

    installed = {_canonical_name(d.metadata["Name"]): d for d in md.distributions() if d.metadata["Name"]}
    seen: set[str] = set()
    resolved: list[md.Distribution] = []
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        dist = installed.get(name)
        if dist is None:
            raise RuntimeError(f"Required runtime package {name!r} is missing from build .venv")
        seen.add(name)
        resolved.append(dist)
        for dep in dist.requires or []:
            dep_name, marker = _parse_req_name(dep)
            if dep_name and dep_name not in seen and _marker_applies(marker):
                queue.append(dep_name)
    return resolved


def _is_macho(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        with path.open("rb") as fh:
            magic = fh.read(4)
    except OSError:
        return False
    return magic in (
        b"\xfe\xed\xfa\xce",
        b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf",
        b"\xcf\xfa\xed\xfe",
        b"\xca\xfe\xba\xbe",
        b"\xbe\xba\xfe\xca",
    )


def _audit_relocatability(runtime_root: Path) -> None:
    resolved_root = runtime_root.resolve()
    bad_links: list[str] = []
    bad_dylibs: list[str] = []
    for dirpath, dirnames, filenames in os.walk(runtime_root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            if p.is_symlink():
                target = p.resolve()
                if not target.is_relative_to(resolved_root):
                    bad_links.append(f"{p} -> {target}")
            elif _is_macho(p):
                out = subprocess.check_output(["/usr/bin/otool", "-L", str(p)], text=True)
                section_idx = 0
                for line in out.splitlines():
                    if not line.startswith("\t"):
                        section_idx = 0
                        continue
                    dep = line.strip().split(" (", 1)[0]
                    if not dep:
                        continue
                    # First entry per arch slice for a .dylib is its own LC_ID_DYLIB self-id
                    # (e.g. Pillow's /DLC/PIL/.dylibs/libjpeg.dylib).
                    if section_idx == 0 and p.suffix == ".dylib" and dep.endswith("/" + p.name):
                        section_idx += 1
                        continue
                    section_idx += 1
                    if not dep.startswith(ALLOWED_DYLIB_PREFIXES):
                        bad_dylibs.append(f"{p.relative_to(runtime_root)} -> {dep}")
    if bad_links:
        raise RuntimeError("Found non-relocatable symlinks escaping bundle:\n  " + "\n  ".join(bad_links))
    if bad_dylibs:
        raise RuntimeError(
            "Found Mach-O binaries linked against host-specific libraries (use standalone uv Python 3.13):\n  "
            + "\n  ".join(bad_dylibs)
        )


def _copy_stdlib(src_stdlib: Path, dst_stdlib: Path) -> None:
    dst_stdlib.mkdir(parents=True, exist_ok=True)
    for item in src_stdlib.iterdir():
        if item.name in PRUNE_STDLIB_DIRS or item.name == "site-packages":
            continue
        if item.name.startswith("config-3."):
            continue
        dst = dst_stdlib / item.name
        if item.is_dir():
            shutil.copytree(
                item,
                dst,
                symlinks=False,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "test", "tests"),
            )
        elif item.is_file() and item.suffix not in (".pyc", ".pyo"):
            shutil.copy2(item, dst)


def _copy_distributions(dists: list[md.Distribution], dst_site: Path) -> None:
    dst_site.mkdir(parents=True, exist_ok=True)
    for dist in dists:
        files = dist.files or []
        copied = 0
        for rel in files:
            rel_str = str(rel)
            if rel_str.startswith("..") or "__pycache__" in rel.parts or rel.suffix in (".pyc", ".pyo"):
                continue
            src = Path(dist.locate_file(rel))
            if not src.exists() or src.is_dir():
                continue
            dst = dst_site / rel_str
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
        if copied == 0:
            raise RuntimeError(f"Distribution {dist.metadata['Name']} had no copyable files in RECORD")


def bundle_runtime(pyproject_path: Path, dst_runtime: Path) -> None:
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    real_python = Path(sys.executable).resolve()
    base_prefix = Path(sys.base_prefix).resolve()
    src_stdlib = base_prefix / "lib" / py_ver
    if not real_python.is_file() or not src_stdlib.is_dir():
        raise RuntimeError(f"Unsupported Python layout: exe={real_python}, stdlib={src_stdlib}")

    if dst_runtime.exists():
        shutil.rmtree(dst_runtime)
    dst_bin = dst_runtime / "bin"
    dst_lib = dst_runtime / "lib" / py_ver
    dst_site = dst_lib / "site-packages"
    dst_bin.mkdir(parents=True, exist_ok=True)

    # Copy real Mach-O interpreter binary (never a symlink to host ~/.local/share/uv)
    dst_python = dst_bin / "python3"
    shutil.copy2(real_python, dst_python)
    dst_python.chmod(0o755)
    # Provide relative intra-bundle symlink for tools expecting python3.13
    (dst_bin / py_ver).symlink_to("python3")

    # Copy pruned standard library + transitive core site-packages from active .venv
    _copy_stdlib(src_stdlib, dst_lib)
    dists = _collect_core_distributions(pyproject_path)
    _copy_distributions(dists, dst_site)

    # Audit zero escaping symlinks and zero host-specific dylib links
    _audit_relocatability(dst_runtime)

    names = ", ".join(f"{d.metadata['Name']}=={d.version}" for d in dists)
    total_mb = sum(p.stat().st_size for p in dst_runtime.rglob("*") if p.is_file() and not p.is_symlink()) / (
        1024 * 1024
    )
    print(f"==> Bundled self-contained {py_ver} runtime ({total_mb:.1f} MiB): {names}")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <pyproject.toml> <dst-runtime-dir>", file=sys.stderr)
        return 2
    bundle_runtime(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
