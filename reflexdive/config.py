"""Configuration loader & writer for APUS-Reflex-Dive (~/.reflexdive/config.toml).

Supports seamless switching between:
- Remote APUS-Reflex / vLLM endpoint (`backend = "remote"`)
- Apple Silicon Local MLX inference (`backend = "mlx"`)
- Automatic failover (`backend = "auto"`, prefers Remote when reachable, else Local MLX)
Plus optional Slow-Brain Planner config for multi-step Dual-Brain tasks (`rdive do`).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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

    # Edition & hardware companion hooks (used by edition/software-pro & edition/hardware-companion)
    edition_tier: str = "free"  # "free" | "pro" | "family" | "lifetime_byok"
    license_key: str | None = None
    hardware_port: str = ""  # e.g. "/dev/cu.usbmodem..." or "ws://127.0.0.1:8790"
    hardware_mode: str = "none"  # "none" | "puck" | "dock"


def _toml_str(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def render_config_toml(cfg: Config) -> str:
    """Serialize Config into a clean, human-editable TOML file."""
    lines = [
        "# APUS-Reflex-Dive configuration (~/.reflexdive/config.toml)",
        "# Switch backends anytime via `rdive config use remote|mlx|auto` or the Menu Bar app.",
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
    if cfg.edition_tier != "free" or cfg.license_key:
        lines.extend(
            [
                "",
                "[edition]",
                f"tier = {_toml_str(cfg.edition_tier)}",
                f"license_key = {_toml_str(cfg.license_key or '')}",
            ]
        )
    if cfg.hardware_mode != "none" or cfg.hardware_port:
        lines.extend(
            [
                "",
                "[hardware]",
                f"mode = {_toml_str(cfg.hardware_mode)}       # none | puck | dock",
                f"port = {_toml_str(cfg.hardware_port)}",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def _env_float(name: str, fallback: float) -> float:
    val = os.environ.get(name)
    if not val:
        return fallback
    try:
        return float(val)
    except ValueError:
        return fallback


def _env_int(name: str, fallback: int) -> int:
    val = os.environ.get(name)
    if not val:
        return fallback
    try:
        return int(val)
    except ValueError:
        return fallback


def _env_bool(name: str, fallback: bool) -> bool:
    val = os.environ.get(name)
    if not val:
        return fallback
    return val.strip().lower() in ("1", "true", "yes", "on")


def load_config(path: Path | None = None) -> Config:
    """Load config from TOML file (if present) and override with environment variables."""
    cfg_path = path or Path(os.environ.get("REFLEXDIVE_CONFIG", str(DEFAULT_CONFIG_PATH))).expanduser()
    raw: dict[str, Any] = {}
    if cfg_path.is_file():
        with cfg_path.open("rb") as f:
            raw = tomllib.load(f)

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
    edition = raw.get("edition", {}) if isinstance(raw.get("edition"), dict) else {}
    hardware = raw.get("hardware", {}) if isinstance(raw.get("hardware"), dict) else {}

    backend = (os.environ.get("REFLEXDIVE_BACKEND") or str(reflex.get("backend") or "remote")).strip().lower()
    if backend not in ("remote", "mlx", "ollama", "auto"):
        backend = "remote"

    url = (
        os.environ.get("REFLEXDIVE_URL")
        or os.environ.get("APUS_UPSTREAM_URL")
        or str(reflex.get("url") or DEFAULT_REFLEX_URL)
    )
    model = (
        os.environ.get("REFLEXDIVE_MODEL")
        or os.environ.get("APUS_REFLEX_MODEL")
        or str(reflex.get("model") or DEFAULT_REFLEX_MODEL)
    )
    api_key = (
        os.environ.get("REFLEXDIVE_API_KEY")
        or os.environ.get("APUS_API_KEY")
        or os.environ.get("APUS_REFLEX_API_KEY")
        or (str(reflex["api_key"]).strip() if reflex.get("api_key") else None)
    )

    planner_key = (
        os.environ.get("REFLEXDIVE_PLANNER_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
        or (str(planner["api_key"]).strip() if planner.get("api_key") else None)
    )

    return Config(
        backend=backend,
        reflex_url=url.strip(),
        reflex_model=model.strip(),
        remote_protocol=os.environ.get("REFLEXDIVE_PROTOCOL", str(reflex.get("protocol") or "auto"))
        .strip()
        .lower(),
        api_key=api_key or None,
        timeout=_env_float("REFLEXDIVE_TIMEOUT", float(reflex.get("timeout", 25.0))),
        mlx_mode=os.environ.get("REFLEXDIVE_MLX_MODE", str(mlx.get("mode", "auto"))).strip(),
        mlx_url=os.environ.get("REFLEXDIVE_MLX_URL", str(mlx.get("url", DEFAULT_MLX_URL))).strip(),
        mlx_model=os.environ.get("REFLEXDIVE_MLX_MODEL", str(mlx.get("model", DEFAULT_MLX_MODEL))).strip(),
        mlx_max_tokens=_env_int("REFLEXDIVE_MLX_MAX_TOKENS", int(mlx.get("max_tokens", 192))),
        ollama_url=os.environ.get(
            "REFLEXDIVE_OLLAMA_URL", str(ollama.get("url", DEFAULT_OLLAMA_URL))
        ).strip(),
        ollama_model=os.environ.get(
            "REFLEXDIVE_OLLAMA_MODEL", str(ollama.get("model", DEFAULT_OLLAMA_MODEL))
        ).strip(),
        planner_provider=os.environ.get("REFLEXDIVE_PLANNER", str(planner.get("provider", "auto")))
        .strip()
        .lower(),
        planner_url=os.environ.get("REFLEXDIVE_PLANNER_URL", str(planner.get("url", ""))).strip(),
        planner_model=os.environ.get("REFLEXDIVE_PLANNER_MODEL", str(planner.get("model", ""))).strip(),
        planner_api_key=planner_key or None,
        max_edge=_env_int("REFLEXDIVE_MAX_EDGE", int(vision.get("max_edge", 1280))),
        jpeg_quality=_env_int("REFLEXDIVE_JPEG_QUALITY", int(vision.get("jpeg_quality", 78))),
        draw_som_tags=_env_bool("REFLEXDIVE_DRAW_SOM", bool(vision.get("draw_som_tags", True))),
        use_ocr=_env_bool("REFLEXDIVE_USE_OCR", bool(vision.get("use_ocr", True))),
        incremental_ocr=_env_bool("REFLEXDIVE_INCREMENTAL_OCR", bool(vision.get("incremental_ocr", False))),
        stream_capture=_env_bool("REFLEXDIVE_STREAM_CAPTURE", bool(vision.get("stream_capture", False))),
        risk_threshold=_env_float("REFLEXDIVE_RISK_THRESHOLD", float(safety.get("risk_threshold", 0.45))),
        block_threshold=_env_float("REFLEXDIVE_BLOCK_THRESHOLD", float(safety.get("block_threshold", 0.78))),
        allow_mouse_fallback=_env_bool(
            "REFLEXDIVE_ALLOW_MOUSE", bool(safety.get("allow_mouse_fallback", False))
        ),
        speech_model=os.environ.get(
            "REFLEXDIVE_SPEECH_MODEL", str(voice.get("speech_model", "whisper-small-quantized"))
        ),
        include_default_privacy_guards=_env_bool(
            "REFLEXDIVE_DEFAULT_PRIVACY_GUARDS", bool(privacy.get("include_default_guards", True))
        ),
        privacy_policies=privacy_policies,
        edition_tier=os.environ.get("REFLEXDIVE_EDITION_TIER", str(edition.get("tier", "free")))
        .strip()
        .lower(),
        license_key=(
            os.environ.get("REFLEXDIVE_LICENSE_KEY")
            or (str(edition["license_key"]).strip() if edition.get("license_key") else None)
        ),
        hardware_mode=os.environ.get("REFLEXDIVE_HARDWARE_MODE", str(hardware.get("mode", "none")))
        .strip()
        .lower(),
        hardware_port=os.environ.get("REFLEXDIVE_HARDWARE_PORT", str(hardware.get("port", ""))).strip(),
    )


def save_config(cfg: Config, path: Path | None = None) -> Path:
    """Persist Config to ~/.reflexdive/config.toml cleanly."""
    cfg_path = path or Path(os.environ.get("REFLEXDIVE_CONFIG", str(DEFAULT_CONFIG_PATH))).expanduser()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(render_config_toml(cfg), encoding="utf-8")
    return cfg_path


def write_default_config(path: Path | None = None, *, overwrite: bool = False) -> Path:
    """Create ~/.reflexdive/config.toml if missing."""
    cfg_path = (path or DEFAULT_CONFIG_PATH).expanduser()
    if cfg_path.exists() and not overwrite:
        return cfg_path
    return save_config(Config(), cfg_path)
