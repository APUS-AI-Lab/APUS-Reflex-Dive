"""Zero-dependency Community YAML Recipe Engine for APUS-Reflex-Dive.

Allows users to share, import, and launch declarative `.yaml` automation recipes
from either bundled `recipes/community/` or user `~/.reflexdive/recipes/`.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

VALID_KINDS = ("watch", "sweep", "catch", "point", "do")
DEFAULT_USER_RECIPES_DIR = Path.home() / ".reflexdive" / "recipes"


@dataclass(frozen=True)
class CommunityRecipe:
    id: str
    title: str
    description: str
    kind: str  # watch | sweep | catch | point | do
    window: str = ""
    until: str = ""
    then: str = ""
    query: str = ""
    goal: str = ""
    focus: str = ""
    out: str = ""
    interval: float = 1.5
    threshold: float = 0.70
    speak: bool = False
    tags: tuple[str, ...] = ()
    author: str = "community"
    source_path: str = ""
    builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tags"] = list(self.tags)
        return d


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip().lower()).strip("-_")
    return slug or "custom-recipe"


def _unquote(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        inner = s[1:-1]
        if s[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\n", "\n")
        return inner
    return s


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ""
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return _unquote(s)
    # Strip trailing inline comment outside quotes
    if " #" in s:
        s = s.split(" #", 1)[0].strip()
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return ""
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_unquote(part.strip()) for part in inner.split(",") if part.strip()]
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Parse clean flat/list YAML without requiring PyYAML (also accepts JSON)."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("Recipe content is empty")
    if stripped.startswith("{"):
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError("Recipe JSON must be an object")
        return parsed

    # Prefer PyYAML if available in the environment, fall back to stdlib parser
    try:
        import yaml  # type: ignore[import-untyped]

        loaded = yaml.safe_load(text)
        if isinstance(loaded, dict):
            return loaded
    except Exception:
        pass

    result: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*-\s+", line) and current_list_key is not None:
            item = re.sub(r"^\s*-\s+", "", line).strip()
            result.setdefault(current_list_key, [])
            if isinstance(result[current_list_key], list):
                result[current_list_key].append(_parse_scalar(item))
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip()
        v = val.strip()
        if not k:
            continue
        if v == "":
            result[k] = []
            current_list_key = k
        else:
            result[k] = _parse_scalar(v)
            current_list_key = None
    return result


def parse_recipe_yaml(
    text: str,
    *,
    default_id: str = "",
    source_path: str = "",
    builtin: bool = False,
) -> CommunityRecipe:
    """Parse and validate a Community YAML recipe definition."""
    data = _parse_simple_yaml(text)
    kind = str(data.get("kind") or data.get("type") or "").strip().lower()
    if kind not in VALID_KINDS:
        raise ValueError(f"Unsupported recipe kind {kind!r}; expected one of {', '.join(VALID_KINDS)}")

    raw_id = str(data.get("id") or data.get("name") or default_id or "").strip()
    title = str(data.get("title") or raw_id or "Untitled Recipe").strip()
    recipe_id = _slugify(raw_id or title)
    desc = str(data.get("description") or data.get("summary") or "").strip()

    until = str(data.get("until") or data.get("condition") or "").strip()
    query = str(data.get("query") or "").strip()
    goal = str(data.get("goal") or "").strip()
    if kind == "watch" and not until:
        raise ValueError(f"Watch recipe {recipe_id!r} requires an `until:` condition")
    if kind == "point" and not query:
        raise ValueError(f"Point recipe {recipe_id!r} requires a `query:` field")
    if kind == "do" and not goal:
        raise ValueError(f"Do recipe {recipe_id!r} requires a `goal:` field")

    raw_tags = data.get("tags") or []
    if isinstance(raw_tags, str):
        tags = tuple(t.strip() for t in raw_tags.split(",") if t.strip())
    elif isinstance(raw_tags, list):
        tags = tuple(str(t).strip() for t in raw_tags if str(t).strip())
    else:
        tags = ()

    return CommunityRecipe(
        id=recipe_id,
        title=title,
        description=desc or f"{kind} automation recipe",
        kind=kind,
        window=str(data.get("window") or "").strip(),
        until=until,
        then=str(data.get("then") or "").strip(),
        query=query,
        goal=goal,
        focus=str(data.get("focus") or "").strip(),
        out=str(data.get("out") or "").strip(),
        interval=max(0.5, float(data.get("interval") or 1.5)),
        threshold=max(0.3, min(0.98, float(data.get("threshold") or 0.70))),
        speak=bool(data.get("speak", False)),
        tags=tags,
        author=str(data.get("author") or "community").strip(),
        source_path=source_path,
        builtin=builtin,
    )


def builtin_recipes_dir() -> Path:
    repo_dir = Path(__file__).resolve().parents[2] / "recipes" / "community"
    if repo_dir.is_dir():
        return repo_dir
    return Path(__file__).resolve().parent / "community"


def user_recipes_dir() -> Path:
    env = os.environ.get("REFLEXDIVE_RECIPES_DIR", "").strip()
    return Path(env).expanduser() if env else DEFAULT_USER_RECIPES_DIR


def list_community_recipes(
    *,
    builtin_dir: Path | None = None,
    user_dir: Path | None = None,
) -> list[CommunityRecipe]:
    """Discover all bundled + user-imported YAML recipes (user recipes override bundled IDs)."""
    by_id: dict[str, CommunityRecipe] = {}
    bdir = builtin_dir or builtin_recipes_dir()
    udir = user_dir or user_recipes_dir()

    for directory, is_builtin in ((bdir, True), (udir, False)):
        if not directory.is_dir():
            continue
        for p in sorted(list(directory.glob("*.yaml")) + list(directory.glob("*.yml"))):
            try:
                rec = parse_recipe_yaml(
                    p.read_text(encoding="utf-8"),
                    default_id=p.stem,
                    source_path=str(p),
                    builtin=is_builtin,
                )
                by_id[rec.id] = rec
            except Exception:
                continue

    return sorted(by_id.values(), key=lambda r: (not r.builtin, r.id))


def find_community_recipe(
    recipe_id: str,
    *,
    builtin_dir: Path | None = None,
    user_dir: Path | None = None,
) -> CommunityRecipe | None:
    target = _slugify(recipe_id)
    for r in list_community_recipes(builtin_dir=builtin_dir, user_dir=user_dir):
        if r.id == target or r.title.lower() == recipe_id.strip().lower():
            return r
    return None


def import_community_recipe(
    *,
    source_path: Path | str | None = None,
    yaml_text: str | None = None,
    user_dir: Path | None = None,
) -> CommunityRecipe:
    """Validate and install a YAML recipe into `~/.reflexdive/recipes/`."""
    default_id = ""
    if yaml_text is None:
        if not source_path:
            raise ValueError("Provide either source_path or yaml_text")
        src = Path(source_path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Recipe file not found: {src}")
        yaml_text = src.read_text(encoding="utf-8")
        default_id = src.stem

    parsed = parse_recipe_yaml(yaml_text, default_id=default_id, builtin=False)
    dst_dir = user_dir or user_recipes_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{parsed.id}.yaml"
    dst.write_text(yaml_text.strip() + "\n", encoding="utf-8")
    return parse_recipe_yaml(yaml_text, default_id=parsed.id, source_path=str(dst), builtin=False)


def recipe_to_cli_args(
    recipe: CommunityRecipe,
    *,
    window_override: str | None = None,
    once: bool = False,
) -> list[str]:
    """Translate a `CommunityRecipe` into `rdive` CLI arguments for direct or background launch."""
    win = (window_override if window_override is not None else recipe.window).strip()

    if recipe.kind == "watch":
        args = [
            "watch",
            "--until",
            recipe.until,
            "--interval",
            str(recipe.interval),
            "--threshold",
            str(recipe.threshold),
        ]
        if recipe.then:
            args += ["--then", recipe.then]
        if recipe.speak:
            args.append("--speak")
        if once:
            args.append("--once")
    elif recipe.kind == "sweep":
        args = ["sweep", "--interval", str(recipe.interval)]
        if once:
            args.append("--once")
    elif recipe.kind == "catch":
        out = recipe.out or str(Path.home() / "Desktop" / "ReflexDive-Captures")
        args = ["catch", "--out", out, "--interval", str(recipe.interval)]
        if recipe.focus:
            args += ["--focus", recipe.focus]
        if once:
            args.append("--once")
    elif recipe.kind == "point":
        args = ["point", recipe.query]
    elif recipe.kind == "do":
        args = ["do", recipe.goal]
    else:
        raise ValueError(f"Unsupported kind: {recipe.kind}")

    if win:
        args += ["--window", win]
    return args
