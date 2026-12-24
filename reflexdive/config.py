"""Configuration loader & writer for APUS-Reflex-Dive (~/.reflexdive/config.toml).

Supports seamless switching between:
- Remote APUS-Reflex / vLLM endpoint (`backend = "remote"`)
- Apple Silicon Local MLX inference (`backend = "mlx"`)
- Automatic failover (`backend = "auto"`, prefers Remote when reachable, else Local MLX)
Plus optional Slow-Brain Planner config for multi-step Dual-Brain tasks (`rdive do`).
"""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from os import fsync
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

DEFAULT_CONFIG_PATH = Path.home() / ".reflexdive" / "config.toml"
DEFAULT_REFLEX_URL = "http://127.0.0.1:8100"
DEFAULT_REFLEX_MODEL = "APUS-Reflex2.1"
DEFAULT_MLX_URL = "http://127.0.0.1:8080/v1"
DEFAULT_MLX_MODEL = "mlx-community/Qwen2.5-VL-3B-Instruct-4bit"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5vl:7b"


@dataclass
class Config:
    # Fast-brain Reflex backend selector: "remote" | "mlx" | "ollama" | "auto"
    backend: str = "remote"

    # Remote APUS-Reflex / TypeSafe / Google Decisions / OpenAI Decisions / OpenRouter endpoint
    reflex_url: str = DEFAULT_REFLEX_URL
    reflex_model: str = DEFAULT_REFLEX_MODEL
    remote_protocol: str = "auto"  # "auto" | "apus" | "typesafe" | "google" | "openai" | "openrouter"
    api_key: str | None = None
    timeout: float = 25.0

    # Local Apple Silicon MLX inference endpoint / in-process VLM
    mlx_mode: str = "auto"  # "auto" | "openai_http" | "inprocess"
    mlx_url: str = DEFAULT_MLX_URL
    mlx_model: str = DEFAULT_MLX_MODEL
    mlx_max_tokens: int = 192

    # Local Ollama VLM inference (offline local OpenAI-compatible server)
    ollama_url: str = DEFAULT_OLLAMA_URL
    ollama_model: str = DEFAULT_OLLAMA_MODEL

    # Optional Slow-Brain Planner (for multi-step Dual-Brain `rdive do`)
    planner_provider: str = (
        "auto"  # "auto" | "claude" | "codex" | "gemini" | "ollama" | "mlx" | "openai" | "none"
    )
    planner_url: str = ""
    planner_model: str = ""
    planner_api_key: str | None = None

    # Vision & perception
    max_edge: int = 1280
    jpeg_quality: int = 78
    draw_som_tags: bool = True
    use_ocr: bool = True
    incremental_ocr: bool = False
    stream_capture: bool = False

    # Safety & execution
    risk_threshold: float = 0.45
    block_threshold: float = 0.78
    allow_mouse_fallback: bool = False

    # On-device voice
    speech_model: str = "whisper-small-quantized"

    # Privacy & anti-detection policies (e.g. {"wechat": "read_only", "1password": "exclude"})
    include_default_privacy_guards: bool = True
    privacy_policies: dict[str, str] = field(default_factory=dict)


_DECISION_URLS = ("REFLEXDIVE_URL", "APUS_UPSTREAM_URL")
_DECISION_KEYS = ("REFLEXDIVE_API_KEY", "APUS_API_KEY", "APUS_REFLEX_API_KEY")
_PROVIDER_KEYS = {
    "typesafe": ("https://api.typesafe.ai", ("TYPESAFE_API_KEY",)),
    "google": ("https://generativelanguage.googleapis.com", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    "openai": ("https://api.openai.com", ("OPENAI_API_KEY",)),
    "openrouter": ("https://openrouter.ai", ("OPENROUTER_API_KEY",)),
}


def _first_env(env: Mapping[str, str], names: tuple[str, ...]) -> str | None:
    return next((env[name].strip() for name in names if env.get(name, "").strip()), None)


def _origin(url: str) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(url.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            return None
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        return (parts.scheme, parts.hostname, port) if port else None
    except ValueError:
        return None


def same_origin(left: str, right: str) -> bool:
    origin = _origin(left)
    return origin is not None and origin == _origin(right)


def _decision_env_key(url: str, env: Mapping[str, str]) -> str | None:
    # A URL from one namespace must not take a key explicitly paired in the other.
    unpaired = None
    for name, keys in (
        ("REFLEXDIVE_URL", ("REFLEXDIVE_API_KEY",)),
        ("APUS_UPSTREAM_URL", ("APUS_API_KEY", "APUS_REFLEX_API_KEY")),
    ):
        key = _first_env(env, keys)
        endpoint = env.get(name, "").strip()
        if not endpoint:
            unpaired = unpaired or key
        elif key and same_origin(url, endpoint):
            return key
    return unpaired


def provider_env_key(protocol: str, url: str, env: Mapping[str, str]) -> str | None:
    """An API-compatible service does not inherit another provider's credentials."""
    if protocol == "apus":
        endpoint = _first_env(env, _DECISION_URLS) or ""
        return _decision_env_key(url, env) if same_origin(endpoint, url) else None
    if protocol not in _PROVIDER_KEYS:
        return None
    endpoint, names = _PROVIDER_KEYS[protocol]
    return _first_env(env, names) if same_origin(endpoint, url) else None


def _stored_key(section: dict[str, Any], default: str, effective_url: str) -> str | None:
    saved_url = str(section.get("url") or default).strip()
    if saved_url != effective_url and not same_origin(saved_url, effective_url):
        return None
    return str(section.get("api_key") or "").strip() or None


def _toml_str(val: str) -> str:
    # JSON and TOML basic strings share these escapes. Also quote the DEL character.
    return json.dumps(val, ensure_ascii=False).replace(chr(127), r"\u007f")


def display_endpoint(value: str) -> str:
    """Hide userinfo and parameters that may carry an access token."""
    return "<redacted>" if any(c in value for c in "@?#") else value


def render_config_toml(cfg: Config) -> str:
    """Serialize Config into a clean, human-editable TOML file."""
    lines = [
        "# APUS-Reflex-Dive configuration",
        "# Switch backends with rdive config use remote|mlx|ollama|auto.",
        "",
        "[reflex]",
        f"backend = {_toml_str(cfg.backend)}          # remote | mlx | ollama | auto",
        f"protocol = {_toml_str(cfg.remote_protocol)}         # auto | apus | typesafe | google | openai | openrouter",
        f"url = {_toml_str(cfg.reflex_url)}",
        f"model = {_toml_str(cfg.reflex_model)}",
        f"api_key = {_toml_str(cfg.api_key or '')}",
        f"timeout = {cfg.timeout}",
        "",
        "[mlx]",
        f"mode = {_toml_str(cfg.mlx_mode)}            # auto | openai_http | inprocess",
        f"url = {_toml_str(cfg.mlx_url)}",
        f"model = {_toml_str(cfg.mlx_model)}",
        f"max_tokens = {cfg.mlx_max_tokens}",
        "",
        "[ollama]",
        f"url = {_toml_str(cfg.ollama_url)}",
        f"model = {_toml_str(cfg.ollama_model)}",
        "",
        "[planner]",
        f"provider = {_toml_str(cfg.planner_provider)}    # auto | claude | codex | gemini | ollama | mlx | openai | none",
        f"url = {_toml_str(cfg.planner_url)}",
        f"model = {_toml_str(cfg.planner_model)}",
        f"api_key = {_toml_str(cfg.planner_api_key or '')}",
        "",
        "[vision]",
        f"max_edge = {cfg.max_edge}",
        f"jpeg_quality = {cfg.jpeg_quality}",
        f"draw_som_tags = {'true' if cfg.draw_som_tags else 'false'}",
        f"use_ocr = {'true' if cfg.use_ocr else 'false'}",
        f"incremental_ocr = {'true' if cfg.incremental_ocr else 'false'}",
        f"stream_capture = {'true' if cfg.stream_capture else 'false'}",
        "",
        "[safety]",
        f"risk_threshold = {cfg.risk_threshold}",
        f"block_threshold = {cfg.block_threshold}",
        f"allow_mouse_fallback = {'true' if cfg.allow_mouse_fallback else 'false'}",
        "",
        "[voice]",
        f"speech_model = {_toml_str(cfg.speech_model)}",
        "",
        "[privacy]",
        f"include_default_guards = {'true' if cfg.include_default_privacy_guards else 'false'}",
        "",
        "[privacy.apps]",
    ]
    for app_key, pol in sorted(cfg.privacy_policies.items()):
        lines.append(f"{_toml_str(app_key)} = {_toml_str(pol)}")
    lines.append("")
    return "\n".join(lines)


def _env_float(env: Mapping[str, str], name: str, fallback: float) -> float:
    val = env.get(name)
    if not val:
        return fallback
    try:
        return float(val)
    except ValueError:
        return fallback


def _env_int(env: Mapping[str, str], name: str, fallback: int) -> int:
    val = env.get(name)
    if not val:
        return fallback
    try:
        return int(val)
    except ValueError:
        return fallback


def _env_bool(env: Mapping[str, str], name: str, fallback: bool) -> bool:
    val = env.get(name)
    if not val:
        return fallback
    return val.strip().lower() in ("1", "true", "yes", "on")


def config_path(path: Path | None = None) -> Path:
    """Resolve the same selected profile for init, display, editing and execution."""
    return (path or Path(os.environ.get("REFLEXDIVE_CONFIG") or DEFAULT_CONFIG_PATH)).expanduser()


def load_config(path: Path | None = None) -> Config:
    """Read settings for execution, including process-specific overrides."""
    return _load(config_path(path), os.environ)


def load_stored_config(path: Path | None = None) -> Config:
    """Read only persistent values for editing. Never copy process secrets into a file."""
    return _load(config_path(path), {})


def _load(path: Path, env: Mapping[str, str]) -> Config:
    raw: dict[str, Any] = {}
    try:
        if path.is_file():
            with path.open("rb") as f:
                raw = tomllib.load(f)
        return _decode(raw, env)
    except (ValueError, TypeError, OverflowError) as exc:
        # Parsing exceptions can contain raw configuration values.
        raise ValueError(
            f"Invalid configuration at {path}. Fix the file or use rdive init --force to reset it."
        ) from exc


def _decode(raw: dict[str, Any], env: Mapping[str, str]) -> Config:
    reflex = raw.get("reflex", {}) if isinstance(raw.get("reflex"), dict) else {}
    mlx = raw.get("mlx", {}) if isinstance(raw.get("mlx"), dict) else {}
    ollama = raw.get("ollama", {}) if isinstance(raw.get("ollama"), dict) else {}
    planner = raw.get("planner", {}) if isinstance(raw.get("planner"), dict) else {}
    vision = raw.get("vision", {}) if isinstance(raw.get("vision"), dict) else {}
    safety = raw.get("safety", {}) if isinstance(raw.get("safety"), dict) else {}
    voice = raw.get("voice", {}) if isinstance(raw.get("voice"), dict) else {}
    privacy = raw.get("privacy", {}) if isinstance(raw.get("privacy"), dict) else {}
    privacy_apps_raw = privacy.get("apps", {}) if isinstance(privacy.get("apps"), dict) else {}
    privacy_policies = {str(k): str(v) for k, v in privacy_apps_raw.items()}

    backend = (env.get("REFLEXDIVE_BACKEND") or str(reflex.get("backend") or "remote")).strip().lower()
    if backend not in ("remote", "mlx", "ollama", "auto"):
        backend = "remote"

    url = _first_env(env, _DECISION_URLS) or str(reflex.get("url") or DEFAULT_REFLEX_URL).strip()
    planner_url = env.get("REFLEXDIVE_PLANNER_URL", str(planner.get("url", ""))).strip()
    model = (
        env.get("REFLEXDIVE_MODEL")
        or env.get("APUS_REFLEX_MODEL")
        or str(reflex.get("model") or DEFAULT_REFLEX_MODEL)
    )
    # An explicit deployment URL + key is a pair. A URL alone must not pick up a
    # key saved for the previous service. Generic provider keys are host-specific.
    api_key = _decision_env_key(url, env) or _stored_key(reflex, DEFAULT_REFLEX_URL, url)
    planner_key = _first_env(env, ("REFLEXDIVE_PLANNER_API_KEY",))
    if not planner_key:
        if planner_url:
            planner_key = provider_env_key("openai", planner_url, env) or provider_env_key(
                "openrouter", planner_url, env
            )
        else:
            planner_key = _first_env(env, ("OPENAI_API_KEY", "OPENROUTER_API_KEY"))
    planner_key = planner_key or _stored_key(planner, "", planner_url)

    return Config(
        backend=backend,
        reflex_url=url.strip(),
        reflex_model=model.strip(),
        remote_protocol=env.get("REFLEXDIVE_PROTOCOL", str(reflex.get("protocol") or "auto")).strip().lower(),
        api_key=api_key or None,
        timeout=_env_float(env, "REFLEXDIVE_TIMEOUT", float(reflex.get("timeout", 25.0))),
        mlx_mode=env.get("REFLEXDIVE_MLX_MODE", str(mlx.get("mode", "auto"))).strip(),
        mlx_url=env.get("REFLEXDIVE_MLX_URL", str(mlx.get("url", DEFAULT_MLX_URL))).strip(),
        mlx_model=env.get("REFLEXDIVE_MLX_MODEL", str(mlx.get("model", DEFAULT_MLX_MODEL))).strip(),
        mlx_max_tokens=_env_int(env, "REFLEXDIVE_MLX_MAX_TOKENS", int(mlx.get("max_tokens", 192))),
        ollama_url=env.get("REFLEXDIVE_OLLAMA_URL", str(ollama.get("url", DEFAULT_OLLAMA_URL))).strip(),
        ollama_model=env.get(
            "REFLEXDIVE_OLLAMA_MODEL", str(ollama.get("model", DEFAULT_OLLAMA_MODEL))
        ).strip(),
        planner_provider=env.get("REFLEXDIVE_PLANNER", str(planner.get("provider", "auto"))).strip().lower(),
        planner_url=planner_url,
        planner_model=env.get("REFLEXDIVE_PLANNER_MODEL", str(planner.get("model", ""))).strip(),
        planner_api_key=planner_key or None,
        max_edge=_env_int(env, "REFLEXDIVE_MAX_EDGE", int(vision.get("max_edge", 1280))),
        jpeg_quality=_env_int(env, "REFLEXDIVE_JPEG_QUALITY", int(vision.get("jpeg_quality", 78))),
        draw_som_tags=_env_bool(env, "REFLEXDIVE_DRAW_SOM", bool(vision.get("draw_som_tags", True))),
        use_ocr=_env_bool(env, "REFLEXDIVE_USE_OCR", bool(vision.get("use_ocr", True))),
        incremental_ocr=_env_bool(
            env, "REFLEXDIVE_INCREMENTAL_OCR", bool(vision.get("incremental_ocr", False))
        ),
        stream_capture=_env_bool(env, "REFLEXDIVE_STREAM_CAPTURE", bool(vision.get("stream_capture", False))),
        risk_threshold=_env_float(
            env, "REFLEXDIVE_RISK_THRESHOLD", float(safety.get("risk_threshold", 0.45))
        ),
        block_threshold=_env_float(
            env, "REFLEXDIVE_BLOCK_THRESHOLD", float(safety.get("block_threshold", 0.78))
        ),
        allow_mouse_fallback=_env_bool(
            env, "REFLEXDIVE_ALLOW_MOUSE", bool(safety.get("allow_mouse_fallback", False))
        ),
        speech_model=env.get(
            "REFLEXDIVE_SPEECH_MODEL", str(voice.get("speech_model", "whisper-small-quantized"))
        ),
        include_default_privacy_guards=_env_bool(
            env, "REFLEXDIVE_DEFAULT_PRIVACY_GUARDS", bool(privacy.get("include_default_guards", True))
        ),
        privacy_policies=privacy_policies,
    )


def validate_origin_credentials(
    previous: Config, cfg: Config, *, explicit_keys: Collection[str] = ()
) -> None:
    """Refuse reusing a saved or process API key when switching an endpoint's origin."""
    for url_field, key, urls, keys in (
        ("reflex_url", "api_key", _DECISION_URLS, _DECISION_KEYS),
        ("planner_url", "planner_api_key", ("REFLEXDIVE_PLANNER_URL",), ("REFLEXDIVE_PLANNER_API_KEY",)),
    ):
        before, after = getattr(previous, url_field), getattr(cfg, url_field)
        if before == after or same_origin(before, after):
            continue
        if (
            key not in explicit_keys
            and getattr(cfg, key)
            and getattr(cfg, key).strip() == getattr(previous, key)
        ):
            raise ValueError(f"Changing {url_field} origin requires replacing or clearing its saved API key")
        if _first_env(os.environ, keys) and not _first_env(os.environ, urls):
            raise ValueError(
                f"Pair the environment API key with {urls[0]} or unset it before changing {url_field}"
            )


def save_config(cfg: Config, path: Path | None = None, *, explicit_keys: Collection[str] = ()) -> Path:
    """Save the profile. Only mark keys explicitly entered or cleared by the user."""
    selected = config_path(path)
    previous = load_stored_config(selected)
    validate_origin_credentials(previous, cfg, explicit_keys=explicit_keys)
    return _replace_config(cfg, selected)


def _replace_config(cfg: Config, selected: Path) -> Path:
    """Replace a complete, private TOML file atomically in its own directory."""
    target = selected.resolve() if selected.is_symlink() else selected
    target.parent.mkdir(parents=True, exist_ok=True)
    data = render_config_toml(cfg)
    tomllib.loads(data)
    stream = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False
    )
    pending = Path(stream.name)
    try:
        with stream:
            pending.chmod(0o600)
            stream.write(data)
            stream.flush()
            fsync(stream.fileno())
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    return selected


def write_default_config(path: Path | None = None, *, overwrite: bool = False) -> Path:
    """Initialize the selected profile. A damaged file requires an explicit reset."""
    selected = config_path(path)
    if selected.exists() and not overwrite:
        load_stored_config(selected)
        return selected
    return _replace_config(Config(), selected)
