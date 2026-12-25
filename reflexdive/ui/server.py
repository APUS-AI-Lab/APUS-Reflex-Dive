"""Lightweight loopback API & static server powering the native macOS Popover & `rdive ui`.

Binds strictly to 127.0.0.1 with an optional per-launch bearer token when hosted inside
the native Swift `WKWebView` popover shell. Manages live background recipes (`watch`,
`voice`, `sweep`, `catch`, `bridge`), one-shot actions (`point`, `do`), real-time
health & Apple Silicon MLX checks, and persistent `~/.reflexdive/config.toml` updates.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import math
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO
from urllib.parse import parse_qs, urlsplit

from .. import __version__
from ..audio.stt import find_local_model_dir
from ..client.mlx_local import MLXReflexClient, detect_apple_silicon_profile
from ..client.planner import provider_dicts
from ..config import (
    Config,
    config_path,
    display_endpoint,
    load_config,
    load_stored_config,
    save_config,
    validate_origin_credentials,
)
from ..core.privacy import PrivacyPolicy, evaluate_app_policy
from ..engine.loop import make_client
from ..engine.session import TaskSession, TaskStopped
from ..mac.ax import is_trusted as ax_is_trusted
from ..mac.capture import list_windows, screen_recording_granted
from ..recipes.dual_brain import run_do
from ..recipes.point_guide import run_point
from ..recipes.slide_catcher import run_catch
from ..recipes.sweeper import run_sweep
from ..recipes.voice_copilot import run_voice
from ..recipes.watchdog import run_watch
from ..recipes.yaml_loader import (
    find_community_recipe,
    import_community_recipe,
    list_community_recipes,
    recipe_to_cli_args,
)
from .tasks import Request, TaskConflict, TaskController

STATIC_DIR = Path(__file__).resolve().parent / "static"
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
}


def _capture_target(query: str | None) -> str:
    """A missing picker value must never widen a menu recipe to the entire display."""
    value = (query or "").strip().casefold()
    if not value:
        raise ValueError("Select a visible target window")
    windows = [w for w in list_windows(include_untitled=True) if w.on_screen]
    if value.isdecimal():
        matches = [w for w in windows if w.window_id == int(value)]
    else:
        # Preserve named targets saved in community recipes only when unambiguous.
        matches = [w for w in windows if value in (w.app_name.casefold(), w.title.casefold())]
    if len(matches) != 1:
        raise ValueError("Select one visible target window")
    TaskSession().authorize(matches[0], load_config())
    return str(matches[0].window_id)


class UIRuntime:
    """Thread-safe controller for active background recipes and live event feed."""

    def __init__(self, *, auth_token: str | None = None):
        self.auth_token = auth_token
        path = config_path()
        self._tour_installation_id = os.environ.get("REFLEXDIVE_MACOS_INSTALLATION_ID") or None
        suffix = "macos-tour-on-launch" if self._tour_installation_id else "tour-on-launch"
        self._tour_preference_path = path.with_name(f"{path.name}.{suffix}")
        self.tasks = TaskController(
            self._execute_task,
            lambda: list_windows(include_untitled=True),
            lambda: "voice" in self.active_recipes(),
        )
        self._health_busy = False
        self._permissions_ready = threading.Event()
        self._permissions_busy = False
        self._permission_cache: dict[str, bool | None] = {
            "screen_recording": None,
            "accessibility": None,
            "apple_vision": None,
        }
        self._permissions_at = 0.0
        self._lock = threading.Lock()
        self._procs: dict[str, dict[str, Any]] = {}
        self._events: collections.deque[dict[str, Any]] = collections.deque(maxlen=40)
        self._last_health: dict[str, Any] = {"ok": False, "ms": 0.0, "models": [], "checked_at": 0.0}
        self._voice_install: dict[str, Any] = {"status": "idle", "detail": ""}
        self._log_event("system", "green", "Reflex Dive 已就绪", f"v{__version__}")

    def _execute_task(self, session, request: Request):
        cfg = load_config()
        # A queued worker must honor the original selection even if its title has since changed.
        session.authorize(session.target, cfg, write=not request.voice)
        client = make_client(cfg)
        options = dict(
            window_query=str(request.window_id),
            session=session,
            max_turns=request.max_turns,
            force_planner=request.force_planner,
            foreground=request.foreground,
            allow_mouse=request.allow_mouse,
            show_halo=True,
            log=lambda _m: None,
        )
        if request.voice:
            session.update("listening", "Listening for one command")
            result = run_voice(client, cfg, **options).task
        else:
            result = run_do(client, cfg, goal=request.goal, **options)
        level = "green" if result.completed else "red" if result.stopped_by_safety else "amber"
        self._log_event(
            "voice" if request.voice else "do", level, session.status, result.notes, ms=result.total_ms
        )
        return result

    def _log_event(
        self,
        source: str,
        level: str,
        title: str,
        detail: str = "",
        ms: float | None = None,
    ) -> None:
        item = {
            "id": secrets.token_hex(4),
            "time": dt.datetime.now().strftime("%H:%M:%S"),
            "source": source,
            "level": level,  # "green" | "amber" | "red" | "cyan"
            "title": title,
            "detail": detail,
            "ms": round(ms, 1) if ms is not None else None,
        }
        with self._lock:
            self._events.appendleft(item)

    def _prune_procs(self) -> None:
        dead: list[str] = []
        for name, info in self._procs.items():
            proc = info.get("proc")
            if proc is not None and proc.poll() is not None:
                dead.append(name)
        for name in dead:
            info = self._procs.pop(name, None)
            if info:
                self._events.appendleft(
                    {
                        "id": secrets.token_hex(4),
                        "time": dt.datetime.now().strftime("%H:%M:%S"),
                        "source": name,
                        "level": "cyan",
                        "title": f"{name} finished",
                        "detail": info.get("summary", ""),
                        "ms": None,
                    }
                )

    def active_recipes(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            self._prune_procs()
            return {
                name: {
                    "started_at": info["started_at"],
                    "summary": info["summary"],
                    "pid": info["proc"].pid,
                }
                for name, info in self._procs.items()
            }

    def start_background(self, name: str, args: list[str], summary: str) -> dict[str, Any]:
        # Serialize process launch, registration and stop acknowledgements.
        with self.tasks.launch_lock:
            self.stop_background(name, silent=True)
            env = os.environ.copy()
            proc = subprocess.Popen(
                [sys.executable, "-m", "reflexdive", *args],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                self._procs[name] = {
                    "proc": proc,
                    "started_at": dt.datetime.now().strftime("%H:%M:%S"),
                    "summary": summary,
                }
            self._log_event(name, "green", f"Started {name}", summary)
            return {"ok": True, "name": name, "pid": proc.pid, "summary": summary}

    def stop_background(self, name: str, *, silent: bool = False) -> dict[str, Any]:
        # Serialize process launch, registration and stop acknowledgements.
        with self.tasks.launch_lock:
            with self._lock:
                info = self._procs.pop(name, None)
            if info is not None:
                proc = info["proc"]
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                if not silent:
                    self._log_event(name, "cyan", f"Stopped {name}", info.get("summary", ""))
                return {"ok": True, "stopped": name}
            return {"ok": True, "stopped": None}

    def stop_all(self) -> dict[str, Any]:
        with self.tasks.launch_lock:
            return self._stop_all()

    def _stop_all(self) -> dict[str, Any]:
        self.tasks.stop()
        with self._lock:
            names = list(self._procs.keys())
        for name in names:
            self.stop_background(name, silent=True)
        if names:
            self._log_event("system", "cyan", "Stopped all recipes", ", ".join(names))
        return {"ok": True, "stopped": names}

    def _permission_status(self) -> dict:
        # A cold PyObjC import can take seconds. The UI may report "checking"
        # while that happens. Actual access remains gated at each operation.
        def probe():
            screen = accessibility = vision = False
            try:
                screen = screen_recording_granted()
                accessibility = ax_is_trusted()
                import Vision  # noqa: F401

                vision = True
            except Exception:
                vision = False
            finally:
                with self._lock:
                    self._permission_cache = {
                        "screen_recording": screen,
                        "accessibility": accessibility,
                        "apple_vision": vision,
                    }
                    self._permissions_at = time.monotonic()
                    self._permissions_busy = False
                    self._permissions_ready.set()

        with self._lock:
            if not self._permissions_busy and (
                not self._permissions_ready.is_set() or time.monotonic() - self._permissions_at > 3
            ):
                self._permissions_busy = True
                threading.Thread(target=probe, name="rdive-permissions", daemon=True).start()
            return self._permission_cache | {"checking": not self._permissions_ready.is_set()}

    def get_status(self, *, check_health: bool = False) -> dict[str, Any]:
        cfg = load_config()
        now = time.monotonic()

        # Status polling must not block pause/cancel or the first render on a model timeout.
        def refresh_health():
            try:
                ok, models, ms = make_client(cfg).health()
            except Exception:
                ok, models, ms = False, [], 0
            with self._lock:
                self._last_health = {
                    "ok": ok,
                    "models": models,
                    "ms": round(ms, 1),
                    "checked_at": time.monotonic(),
                }
                self._health_busy = False

        with self._lock:
            start_health = not self._health_busy and (
                check_health or now - self._last_health["checked_at"] > 12
            )
            if start_health:
                self._health_busy = True
        if start_health:
            if check_health:
                refresh_health()
            else:
                threading.Thread(target=refresh_health, daemon=True, name="rdive-health").start()

        prof = detect_apple_silicon_profile()
        stt_dir = find_local_model_dir(cfg.speech_model)
        import importlib.util

        voice_runtime_ok = (
            importlib.util.find_spec("onnx_asr") is not None
            and importlib.util.find_spec("sounddevice") is not None
        )
        with self._lock:
            self._prune_procs()
            events = list(self._events)
            voice_install = dict(self._voice_install)

        # The label and check mark must describe the same set of installed CLIs.
        providers = provider_dicts(cfg)
        resolved = cfg.planner_provider
        if resolved == "auto":
            resolved = next((p["id"] for p in providers if p.get("preferred")), "none")
        elif any(
            p["id"] == resolved and p.get("kind") == "cli" and not p.get("available") for p in providers
        ):
            resolved = "none"

        return {
            "version": __version__,
            "config_path": str(config_path()),
            "config": {
                "backend": cfg.backend,
                "reflex_url": display_endpoint(cfg.reflex_url),
                "reflex_model": cfg.reflex_model,
                "remote_protocol": cfg.remote_protocol,
                "has_api_key": bool(cfg.api_key),
                "has_planner_api_key": bool(cfg.planner_api_key),
                "mlx_mode": cfg.mlx_mode,
                "mlx_url": display_endpoint(cfg.mlx_url),
                "mlx_model": cfg.mlx_model,
                "ollama_url": display_endpoint(cfg.ollama_url),
                "ollama_model": cfg.ollama_model,
                "planner_provider": cfg.planner_provider,
                "planner_resolved": resolved,
                "planner_url": display_endpoint(cfg.planner_url),
                "planner_model": cfg.planner_model,
                "risk_threshold": cfg.risk_threshold,
                "block_threshold": cfg.block_threshold,
                "draw_som_tags": cfg.draw_som_tags,
                "use_ocr": cfg.use_ocr,
                "allow_mouse_fallback": cfg.allow_mouse_fallback,
            },
            "providers": [
                p | {"path_or_url": display_endpoint(p["path_or_url"])} if "path_or_url" in p else p
                for p in providers
            ],
            "health": {
                "ok": self._last_health["ok"],
                "models": self._last_health["models"],
                "ms": self._last_health["ms"],
            },
            "hardware": {
                "is_apple_silicon": prof.is_apple_silicon,
                "chip": prof.chip,
                "memory_gb": prof.memory_gb,
                "mlx_installed": prof.mlx_installed,
                "mlx_vlm_installed": prof.mlx_vlm_installed,
                "recommended_model": prof.recommended_model,
            },
            "permissions": {
                **self._permission_status(),
                "voice_runtime": voice_runtime_ok,
                "local_whisper": bool(voice_runtime_ok and stt_dir is not None),
                "whisper_weights": stt_dir is not None,
                "whisper_path": str(stt_dir) if stt_dir else "",
                "voice_install": voice_install,
            },
            "active": self.active_recipes(),
            "current_task": self.tasks.snapshot(),
            "events": events,
        }

    def get_tour_preference(self) -> bool | None:
        try:
            value = self._tour_preference_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return True if self._tour_installation_id else None
        if self._tour_installation_id:
            installation_id, _, value = value.partition("\n")
            return installation_id != self._tour_installation_id or value != "false"
        return {"true": True, "false": False}.get(value)

    def save_tour_preference(self, show_on_launch: bool) -> None:
        path = self._tour_preference_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            try:
                if self._tour_installation_id:
                    tmp.write(f"{self._tour_installation_id}\n")
                tmp.write("true\n" if show_on_launch else "false\n")
                tmp.close()
                tmp_path.replace(path)
            finally:
                tmp_path.unlink(missing_ok=True)

    def get_recipes(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in list_community_recipes()]

    def window_snapshot(self) -> dict[str, Any]:
        """Return menu choices and current owners eligible for a native focus hint."""
        cfg = load_config()
        choices, owners = [], {}
        for w in list_windows(include_untitled=False):
            if not w.on_screen or w.layer or w.pid <= 0 or w.bundle_id == "ai.apus.reflexdive":
                continue
            policy = evaluate_app_policy(
                w, cfg.privacy_policies, include_defaults=cfg.include_default_privacy_guards
            )
            if not policy.capture_allowed:
                continue
            choices.append(
                {
                    "window_id": w.window_id,
                    "app_name": w.app_name,
                    "title": w.title,
                    "label": w.display_label,
                    "width": int(w.bounds.w),
                    "height": int(w.bounds.h),
                }
            )
            if policy.policy == PrivacyPolicy.ALLOW:
                owners[str(w.window_id)] = w.pid
            if len(choices) == 18:
                break
        return {"windows": choices, "auto_owners": owners}

    @staticmethod
    def _apply_config_patch(base: Config, patch: dict[str, Any]) -> tuple[Config, set[str]]:
        from dataclasses import replace

        cfg = replace(base)
        explicit_keys: set[str] = set()
        for key in ("reflex_url", "mlx_url", "ollama_url", "planner_url"):
            if key not in patch:
                continue
            value = patch[key]
            if not isinstance(value, str) or display_endpoint(value) != value or value == "<redacted>":
                raise ValueError(f"Use a plain endpoint URL for {key} and a separate API key")
            endpoint = value.strip()
            if endpoint:
                try:
                    parts = urlsplit(endpoint)
                    if (
                        parts.scheme not in ("http", "https")
                        or not parts.hostname
                        or parts.port == 0
                        or any(c.isspace() for c in endpoint)
                    ):
                        raise ValueError
                except ValueError:
                    raise ValueError(f"Invalid HTTP endpoint for {key}") from None
        if "backend" in patch and patch["backend"] in ("remote", "mlx", "ollama", "auto"):
            cfg.backend = str(patch["backend"])
        if "reflex_url" in patch and str(patch["reflex_url"]).strip():
            cfg.reflex_url = str(patch["reflex_url"]).strip()
        if "reflex_model" in patch and str(patch["reflex_model"]).strip():
            cfg.reflex_model = str(patch["reflex_model"]).strip()
        if "remote_protocol" in patch and patch["remote_protocol"] in (
            "auto",
            "apus",
            "typesafe",
            "google",
            "openai",
            "openrouter",
        ):
            cfg.remote_protocol = str(patch["remote_protocol"])
        if "mlx_mode" in patch and patch["mlx_mode"] in ("auto", "openai_http", "inprocess"):
            cfg.mlx_mode = str(patch["mlx_mode"])
        if "mlx_url" in patch and str(patch["mlx_url"]).strip():
            cfg.mlx_url = str(patch["mlx_url"]).strip()
        if "mlx_model" in patch and str(patch["mlx_model"]).strip():
            cfg.mlx_model = str(patch["mlx_model"]).strip()
        if "ollama_url" in patch and str(patch["ollama_url"]).strip():
            cfg.ollama_url = str(patch["ollama_url"]).strip()
        if "ollama_model" in patch and str(patch["ollama_model"]).strip():
            cfg.ollama_model = str(patch["ollama_model"]).strip()
        if "planner_provider" in patch and patch["planner_provider"] in (
            "auto",
            "claude",
            "codex",
            "gemini",
            "ollama",
            "mlx",
            "openai",
            "none",
        ):
            cfg.planner_provider = str(patch["planner_provider"])
        if "planner_url" in patch:
            cfg.planner_url = str(patch["planner_url"] or "").strip()
        if "planner_model" in patch:
            cfg.planner_model = str(patch["planner_model"] or "").strip()
        for key in ("api_key", "planner_api_key"):
            if patch.get(key) is None:
                continue
            value = str(patch[key]).strip()
            if value != "__KEEP__":
                setattr(cfg, key, value or None)
                explicit_keys.add(key)
        for key in ("risk_threshold", "block_threshold"):
            if key in patch:
                value = patch[key]
                if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
                    raise ValueError("Risk thresholds must be finite numbers in [0,1]")
                setattr(cfg, key, float(value))
        if (
            not 0.15 <= cfg.risk_threshold <= 0.75
            or not cfg.risk_threshold + 0.05 <= cfg.block_threshold <= 0.98
        ):
            raise ValueError(
                "Choose a risk threshold from 0.15 to 0.75 and a block threshold at least 0.05 higher, up to 0.98"
            )
        for key in ("draw_som_tags", "use_ocr", "allow_mouse_fallback"):
            if key in patch:
                if type(patch[key]) is not bool:
                    raise ValueError(f"{key} must be a JSON boolean")
                setattr(cfg, key, patch[key])
        return cfg, explicit_keys

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        cfg, explicit_keys = self._apply_config_patch(load_stored_config(), patch)
        path = save_config(cfg, explicit_keys=explicit_keys)
        self._last_health["checked_at"] = 0.0
        self._log_event("config", "cyan", "Saved configuration", f"backend={cfg.backend}")
        return {"ok": True, "path": str(path), "status": self.get_status(check_health=True)}

    def test_engine(self, target_or_payload: str | dict[str, Any]) -> dict[str, Any]:
        if isinstance(target_or_payload, dict):
            payload = target_or_payload
            has_draft = any(
                k in payload
                for k in (
                    "backend",
                    "reflex_url",
                    "reflex_model",
                    "remote_protocol",
                    "api_key",
                    "mlx_mode",
                    "mlx_url",
                    "mlx_model",
                    "ollama_url",
                    "ollama_model",
                )
            )
            if has_draft:
                previous = load_stored_config()
                cfg, explicit_keys = self._apply_config_patch(load_config(), payload)
                validate_origin_credentials(previous, cfg, explicit_keys=explicit_keys)
                target = str(payload.get("target") or cfg.backend or "remote")
            else:
                cfg = load_config()
                target = str(payload.get("target") or "remote")
        else:
            cfg = load_config()
            target = str(target_or_payload or "remote")

        if target == "mlx":
            client = MLXReflexClient(mlx_url=cfg.mlx_url, model=cfg.mlx_model, mode=cfg.mlx_mode)
        elif target == "ollama":
            ol_base = cfg.ollama_url.rstrip("/")
            ol_v1 = ol_base if ol_base.endswith("/v1") else f"{ol_base}/v1"
            client = MLXReflexClient(mlx_url=ol_v1, model=cfg.ollama_model, mode="openai_http")
        elif target == "auto":
            client = make_client(cfg)
        else:
            from dataclasses import replace

            client = make_client(replace(cfg, backend="remote"))
        ok, models, ms = client.health()
        self._log_event(
            "engine",
            "green" if ok else "red",
            f"Test {target}: {'Connected' if ok else 'Unreachable'}",
            ", ".join(models) if models else "Check endpoint URL or service",
            ms=ms if ok else None,
        )
        return {"ok": ok, "models": models, "ms": round(ms, 1), "target": target}

    def run_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "")
        window = str(payload.get("window") or "").strip() or None
        # Stopping, repairing a broken profile and opening system settings
        # must still work if model configuration is temporarily unusable.
        if action in ("watch_start", "watch_once", "sweep_once", "catch_once"):
            window = _capture_target(window)
        if action in ("point", "watch_once", "sweep_once", "catch_once"):
            cfg = load_config()
            client = make_client(cfg)

        if action == "point":
            if not window or not window.isdecimal():
                raise ValueError("Select a window before using Point")
            query = str(payload.get("query") or "").strip()
            if not query:
                return {"ok": False, "error": "Enter what to locate on screen."}
            res = run_point(
                client,
                cfg,
                query=query,
                window_query=window,
                seconds=float(payload.get("seconds", 4.5)),
                show_halo=True,
                blocking_halo=False,
                log=lambda _m: None,
            )
            label = res.target.label if res.target else "No match"
            self._log_event(
                "point",
                "cyan" if res.found else "amber",
                f"Look & Point: {label}",
                f"conf={res.confidence:.2f} · {res.candidate_count} candidates",
                ms=res.reflex_ms,
            )
            return {
                "ok": res.found,
                "found": res.found,
                "label": label,
                "confidence": round(res.confidence, 3),
                "ms": round(res.reflex_ms, 1),
            }

        if action == "do":
            if not window or not window.isdecimal():
                return {"ok": False, "error": "Select a window by ID before starting a task."}
            return self.tasks.start(
                {
                    "goal": payload.get("goal"),
                    "window_id": int(window),
                    "max_turns": payload.get("max_turns", 4),
                },
                synchronous=True,
            )

        if action == "watch_toggle":
            key = str(payload.get("key") or "watch").strip() or "watch"
            if key in self.active_recipes():
                return self.stop_background(key)
            window = _capture_target(window)
            condition = str(payload.get("until") or "").strip()
            if not condition:
                return {"ok": False, "error": "Enter a visual watch condition."}
            then_act = str(payload.get("then") or "").strip()
            args = ["watch", "--until", condition]
            if payload.get("verify_file"):
                args.extend(["--verify-file", str(payload["verify_file"])])
            if payload.get("failure_text"):
                args.extend(["--failure-text", str(payload["failure_text"])])
            args += ["--window", window]
            if then_act:
                args += ["--then", then_act]
            if payload.get("speak"):
                args.append("--speak")
            label = str(payload.get("label") or condition[:28])
            summary = f"{label} · {window}"
            return self.start_background(key, args, summary)

        if action == "watch_start":
            condition = str(payload.get("until") or "").strip()
            if not condition:
                return {"ok": False, "error": "Enter a visual watch condition."}
            then_act = str(payload.get("then") or "").strip()
            args = ["watch", "--until", condition]
            if payload.get("verify_file"):
                args.extend(["--verify-file", str(payload["verify_file"])])
            if payload.get("failure_text"):
                args.extend(["--failure-text", str(payload["failure_text"])])
            args += ["--window", window]
            if then_act:
                args += ["--then", then_act]
            if payload.get("speak"):
                args.append("--speak")
            summary = f"{window} · until {condition[:36]}"
            return self.start_background("watch", args, summary)

        if action == "watch_once":
            condition = str(payload.get("until") or "").strip()
            if not condition:
                return {"ok": False, "error": "Enter a visual watch condition."}
            res = run_watch(
                client,
                cfg,
                condition=condition,
                verify_file=payload.get("verify_file") or None,
                failure_text=str(payload.get("failure_text") or ""),
                window_query=window,
                then_action=str(payload.get("then") or "").strip(),
                once=True,
                notify=False,
                log=lambda _m: None,
            )
            self._log_event(
                "watch",
                "green" if res.triggered else "cyan",
                f"Watch check: {'MATCHED' if res.triggered else 'Not yet'} (p={res.trigger_prob:.2f})",
                condition[:48],
                ms=res.reflex_ms,
            )
            return {
                "ok": True,
                "triggered": res.triggered,
                "failed": res.failed,
                "reason": res.reason,
                "file_verified": res.file_verified,
                "prob": round(res.trigger_prob, 3),
                "ms": round(res.reflex_ms, 1),
            }

        if action == "voice_toggle":
            with self.tasks.launch_lock:
                if "voice" in self.active_recipes():
                    return self.stop_background("voice")
                current = self.tasks.snapshot()
                if current and not current["terminal"]:
                    raise TaskConflict("Stop the current task before listening")
                if not window or not window.isdecimal():
                    raise ValueError("Select a visible window to start listening")
                window = _capture_target(window)
                return self.start_background(
                    "voice", ["voice", "--loop", "--window", window], f"Listening -> {window}"
                )

        if action == "sweep_toggle":
            if "sweep" in self.active_recipes():
                return self.stop_background("sweep")
            window = _capture_target(window)
            return self.start_background("sweep", ["sweep", "--window", window], f"Guarding {window}")

        if action == "sweep_once":
            res = run_sweep(client, cfg, window_query=window, once=True, log=lambda _m: None)
            self._log_event(
                "sweep",
                "green" if res.dismissed else "cyan",
                f"Sweeper: {'Dismissed ' + (res.target.label if res.target else 'popup') if res.dismissed else 'Window clean'}",
                f"annoyance={res.annoyance_prob:.2f}",
                ms=res.reflex_ms,
            )
            return {
                "ok": True,
                "detected": res.detected,
                "dismissed": res.dismissed,
                "ms": round(res.reflex_ms, 1),
            }

        if action == "catch_toggle":
            if "catch" in self.active_recipes():
                return self.stop_background("catch")
            out = str(payload.get("out") or (Path.home() / "Desktop" / "ReflexDive-Captures"))
            window = _capture_target(window)
            args = ["catch", "--out", out, "--window", window]
            return self.start_background("catch", args, f"{window} -> {Path(out).name}")

        if action == "catch_once":
            out = str(payload.get("out") or (Path.home() / "Desktop" / "ReflexDive-Captures"))
            res = run_catch(client, cfg, window_query=window, out_dir=out, once=True, log=lambda _m: None)
            saved_n = len(res.saved)
            self._log_event(
                "catch",
                "green" if saved_n else "cyan",
                f"Slide Catcher: {saved_n} frame(s) archived",
                str(res.notes_path),
            )
            return {"ok": True, "saved": saved_n, "notes_path": str(res.notes_path)}

        if action == "run_recipe":
            recipe_id = str(payload.get("recipe_id") or "").strip()
            rec = find_community_recipe(recipe_id)
            if rec is None:
                return {"ok": False, "error": f"未找到社区场景：{recipe_id}"}
            if rec.kind in ("point", "do"):
                sub_payload = (
                    {"action": "point", "query": rec.query, "window": window or rec.window}
                    if rec.kind == "point"
                    else {"action": "do", "goal": rec.goal, "window": window or rec.window}
                )
                return self.run_action(sub_payload)
            proc_key = f"recipe:{rec.id}"
            if proc_key in self.active_recipes():
                return self.stop_background(proc_key)
            window = _capture_target(window or rec.window)
            cli_args = recipe_to_cli_args(rec, window_override=window)
            summary = f"{rec.title} · {window}"
            return self.start_background(proc_key, cli_args, summary)

        if action == "import_recipe":
            yaml_text = str(payload.get("yaml_text") or "").strip()
            if not yaml_text:
                return {"ok": False, "error": "请粘贴或选择有效的 YAML 场景内容"}
            rec = import_community_recipe(yaml_text=yaml_text)
            self._log_event("recipe", "green", f"已导入 YAML 场景：{rec.title}", rec.id)
            return {"ok": True, "recipe": rec.to_dict(), "recipes": self.get_recipes()}

        if action == "bridge_toggle":
            if "bridge" in self.active_recipes():
                return self.stop_background("bridge")
            port = int(payload.get("port", 8787))
            return self.start_background(
                "bridge", ["bridge", "--port", str(port)], f"127.0.0.1:{port}/v1/decisions"
            )

        if action == "stop_recipe":
            with self.tasks.launch_lock:
                return self.stop_background(str(payload.get("name") or ""))

        if action == "stop_all":
            return self.stop_all()

        if action == "open_privacy":
            pane = str(payload.get("pane") or "Privacy_ScreenCapture")
            # Register this bundle/process in macOS TCC Privacy list BEFORE opening System Settings
            # so the user immediately sees "APUS Reflex Dive" ready to toggle on.
            try:
                if pane == "Privacy_ScreenCapture":
                    import Quartz as Q

                    Q.CGRequestScreenCaptureAccess()
                elif pane == "Privacy_Accessibility":
                    import ApplicationServices as AS

                    AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True})
            except Exception:
                pass
            url = f"x-apple.systempreferences:com.apple.preference.security?{pane}"
            subprocess.Popen(["/usr/bin/open", url])
            with self._lock:
                self._permissions_at = 0.0
            return {"ok": True, "pane": pane}

        if action == "open_config":
            path = config_path()
            if not path.exists():
                save_config(load_stored_config())
            subprocess.Popen(["/usr/bin/open", str(path)])
            return {"ok": True}

        if action == "open_captures":
            cap_dir = Path.home() / "Desktop" / "ReflexDive-Captures"
            cap_dir.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(["/usr/bin/open", str(cap_dir)])
            return {"ok": True, "path": str(cap_dir)}

        if action == "install_cli":
            from ..mac.menubar import _install_cli_symlink

            dst = _install_cli_symlink()
            self._log_event("system", "green", "CLI installed", dst)
            return {"ok": True, "path": dst}

        if action == "install_voice":
            return self.start_voice_install()

        return {"ok": False, "error": f"Unknown action: {action!r}"}

    @staticmethod
    def _bundled_extras_dir() -> Path | None:
        if os.environ.get("REFLEXDIVE_BUNDLED_RUNTIME") != "1":
            return None
        py_tag = f"py{sys.version_info.major}.{sys.version_info.minor}"
        return Path.home() / ".local" / "share" / "apus-reflex-dive" / "extras" / py_tag

    @staticmethod
    def _find_uv_binary() -> str | None:
        import shutil

        return shutil.which("uv") or next(
            (
                p
                for p in (
                    str(Path.home() / ".local/bin/uv"),
                    "/opt/homebrew/bin/uv",
                    "/usr/local/bin/uv",
                )
                if Path(p).is_file()
            ),
            None,
        )

    def start_voice_install(self) -> dict[str, Any]:
        """Install optional offline Whisper voice dependencies (`onnx-asr` + `sounddevice`) on demand."""
        import importlib.util

        with self._lock:
            if self._voice_install.get("status") == "installing":
                return {"ok": True, "status": "installing", "detail": self._voice_install.get("detail", "")}
            self._voice_install = {"status": "installing", "detail": "Installing onnx-asr & sounddevice..."}

        def _worker() -> None:
            try:
                extras_dir = self._bundled_extras_dir()
                uv_bin = self._find_uv_binary()
                if extras_dir is not None:
                    # Signed .app bundles are read-only; install optional wheels into a user-writable extras dir.
                    extras_dir.mkdir(parents=True, exist_ok=True)
                    if uv_bin:
                        cmd = [
                            uv_bin,
                            "pip",
                            "install",
                            "--python",
                            sys.executable,
                            "--target",
                            str(extras_dir),
                            "onnx-asr>=0.13.0",
                            "onnxruntime>=1.20.0,<1.24",
                            "sounddevice>=0.5.0",
                        ]
                    elif importlib.util.find_spec("pip") is not None:
                        cmd = [
                            sys.executable,
                            "-m",
                            "pip",
                            "install",
                            "--target",
                            str(extras_dir),
                            "onnx-asr>=0.13.0",
                            "onnxruntime>=1.20.0,<1.24",
                            "sounddevice>=0.5.0",
                        ]
                    else:
                        msg = "Install uv first (brew install uv) to add optional offline voice packages"
                        with self._lock:
                            self._voice_install = {"status": "error", "detail": msg}
                        self._log_event("voice", "red", "离线语音安装失败", msg)
                        return
                elif uv_bin:
                    cmd = [
                        uv_bin,
                        "pip",
                        "install",
                        "--python",
                        sys.executable,
                        "onnx-asr>=0.13.0",
                        "onnxruntime>=1.20.0,<1.24",
                        "sounddevice>=0.5.0",
                    ]
                else:
                    cmd = [
                        sys.executable,
                        "-m",
                        "pip",
                        "install",
                        "onnx-asr>=0.13.0",
                        "onnxruntime>=1.20.0,<1.24",
                        "sounddevice>=0.5.0",
                    ]

                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
                if proc.returncode != 0:
                    err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [
                        "install failed"
                    ]
                    with self._lock:
                        self._voice_install = {"status": "error", "detail": err_tail[0][:140]}
                    self._log_event("voice", "red", "离线语音安装失败", err_tail[0][:100])
                    return

                # Verify importability & persist quantized Whisper model files where restart detects them
                if extras_dir is not None and str(extras_dir) not in sys.path:
                    sys.path.append(str(extras_dir))
                importlib.invalidate_caches()
                cfg = load_config()
                if find_local_model_dir(cfg.speech_model) is None:
                    with self._lock:
                        self._voice_install = {
                            "status": "installing",
                            "detail": f"Downloading {cfg.speech_model}...",
                        }
                    warm_kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 240}
                    if extras_dir is not None:
                        warm_env = os.environ.copy()
                        existing_py = warm_env.get("PYTHONPATH", "")
                        parts = [p for p in existing_py.split(":") if p]
                        if str(extras_dir) not in parts:
                            parts.append(str(extras_dir))
                        warm_env["PYTHONPATH"] = ":".join(parts)
                        warm_kwargs["env"] = warm_env
                    warm = subprocess.run(
                        [sys.executable, "-m", "reflexdive.audio.stt", "--download", cfg.speech_model],
                        **warm_kwargs,
                    )
                    if warm.returncode != 0:
                        err_tail = (warm.stderr or warm.stdout or "").strip().splitlines()[-1:] or [
                            "Whisper model download failed"
                        ]
                        with self._lock:
                            self._voice_install = {
                                "status": "error",
                                "detail": f"Runtime installed, but model download failed: {err_tail[0][:100]}",
                            }
                        self._log_event("voice", "red", "离线语音模型下载失败", err_tail[0][:100])
                        return

                with self._lock:
                    self._voice_install = {"status": "installed", "detail": "Offline Whisper ready"}
                self._log_event("voice", "green", "离线语音安装完成", "免唤醒词语音已就绪")
            except Exception as exc:
                with self._lock:
                    self._voice_install = {"status": "error", "detail": str(exc)[:140]}
                self._log_event("voice", "red", "离线语音安装异常", str(exc)[:100])

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "status": "installing"}

    def save_sim_upload(
        self, filename: str, data: bytes | BinaryIO, *, length: int | None = None
    ) -> dict[str, Any]:
        import tempfile
        from uuid import uuid4

        ext = Path(filename).suffix.lower()
        if ext not in (".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"):
            raise ValueError("请选择 MP4、MOV、M4V、WebM、AVI 或 MKV 视频。")
        with self._lock:
            if not hasattr(self, "_sim_dir"):
                self._sim_dir = tempfile.TemporaryDirectory(prefix="rdive-sim-uploads-")
                self._sim_uploads: dict[str, Path] = {}
            uid = uuid4().hex[:12]
            dst = Path(self._sim_dir.name) / f"{uid}{ext}"
        try:
            if isinstance(data, bytes):
                length = dst.write_bytes(data)
            else:
                remaining = length or 0
                with dst.open("xb") as output:
                    while remaining:
                        block = data.read(min(remaining, 1024 * 1024))
                        if not block:
                            raise ValueError("视频传输中断，请重新选择文件。")
                        output.write(block)
                        remaining -= len(block)
        except Exception:
            dst.unlink(missing_ok=True)
            raise
        with self._lock:
            self._sim_uploads[uid] = dst
        return {"ok": True, "upload_id": uid, "filename": Path(filename).name, "bytes": length}

    def get_sim_upload(self, upload_id: str) -> Path | None:
        with self._lock:
            uploads = getattr(self, "_sim_uploads", {})
            return uploads.get(upload_id)

    def run_sim_prediction(self, payload: dict[str, Any]) -> dict[str, Any]:
        from ..sim.pipeline import VideoPredictionPipeline
        from ..sim.roulette import RouletteParams, RouletteSimulator
        from ..sim.synthetic import generate_synthetic_spin
        from ..sim.view_normalizer import ViewNormalizer

        raw_params = payload.get("params") or {}
        if not isinstance(raw_params, dict):
            raise ValueError("params must be an object")
        params = RouletteParams(
            c0=float(raw_params.get("c0", 0.42)),
            c1=float(raw_params.get("c1", 0.015)),
            omega_drop=float(raw_params.get("omega_drop", 2.40)),
            drop_flight_s=float(raw_params.get("drop_flight_s", 1.15)),
            bounce_mean_pockets=float(raw_params.get("bounce_mean_pockets", 0.0)),
            bounce_std_pockets=float(raw_params.get("bounce_std_pockets", 1.25)),
            lock_lead_s=float(raw_params.get("lock_lead_s", 4.0)),
        )
        manual_pts = None
        raw_pts = payload.get("manual_outer_points")
        if isinstance(raw_pts, list) and len(raw_pts) >= 4:
            manual_pts = [(float(p[0]), float(p[1])) for p in raw_pts[:8]]

        use_reflex = payload.get("use_reflex", False)
        ranking = payload.get("rank_with_reflex", False)
        if type(use_reflex) is not bool or type(ranking) is not bool or (ranking and not use_reflex):
            raise ValueError("请明确选择是否启用画面确认及辅助排序。")
        tracker_mode = str(payload.get("tracker_mode") or "auto").strip().lower()
        if tracker_mode not in ("auto", "vision", "coreml", "classic", "motion"):
            tracker_mode = "auto"
        client = make_client(load_config()) if use_reflex else None
        pipe = VideoPredictionPipeline(
            simulator=RouletteSimulator(params),
            normalizer=ViewNormalizer(manual_outer_points=manual_pts, motion=tracker_mode == "motion"),
            reflex_client=client,
            use_reflex=use_reflex,
            rank_with_reflex=ranking,
            tracker_mode=tracker_mode,
        )

        upload_id = str(payload.get("upload_id") or "").strip()
        crop_mode = str(payload.get("crop") or "full")
        crop_box = (0.0, 0.0, 0.52, 1.0) if crop_mode == "left_half" else None

        if upload_id:
            vpath = self.get_sim_upload(upload_id)
            if vpath is None or not vpath.is_file():
                raise ValueError("Uploaded video expired or not found")
            if payload.get("full_view"):
                from ..sim.clip import prepare_clip

                media_id = secrets.token_hex(12)
                media = vpath.with_name(media_id + ".mp4")
                decoded, cut = prepare_clip(
                    vpath,
                    media,
                    float(payload.get("start_s", 0)),
                    float(payload.get("duration_s", 30)),
                    crop_box,
                )
                report, _ = pipe.run_decoded(decoded, source_label="本地视频")
                with self._lock:
                    self._sim_uploads[media_id] = media
                return {"ok": True, "report": report.to_dict(), "media_id": media_id, "trimmed": cut}
            report, previews = pipe.run_file(
                vpath,
                crop_box=crop_box,
                include_preview_frames=False,
            )
            return {"ok": True, "report": report.to_dict(), "previews": previews}

        preset = str(payload.get("preset") or "oblique_45")
        if preset not in ("overhead_90", "oblique_45", "steep_30", "camera_cut"):
            raise ValueError(f"Unknown simulation preset: {preset}")
        seed = int(payload.get("seed", 42))
        decoded, truth = generate_synthetic_spin(angle_preset=preset, seed=seed, true_params=params)
        report, previews = pipe.run_decoded(
            decoded,
            source_label=f"{preset} (seed={seed})",
            actual_outcome_hint=str(truth.actual_pocket),
            actual_drop_t_hint=truth.true_drop_t,
            include_preview_frames=True,
            max_preview_frames=48,
        )
        return {"ok": True, "report": report.to_dict(), "previews": previews}

    def run_sim_benchmark(self, payload: dict[str, Any]) -> dict[str, Any]:
        from ..sim.pipeline import run_multi_angle_benchmark

        spins = max(2, min(20, int(payload.get("spins_per_angle", 6))))
        return run_multi_angle_benchmark(spins_per_angle=spins)

    def _sim_window(self, payload: dict[str, Any]):
        win_raw = str(payload.get("window") or "").strip()
        if not win_raw:
            raise ValueError("请先选择一个可见的播放窗口。")
        windows = list_windows(include_untitled=False)
        target = None
        if win_raw.isdecimal():
            wid = int(win_raw)
            target = next((w for w in windows if w.window_id == wid), None)
        else:
            q = win_raw.lower()
            target = next(
                (w for w in windows if q in w.display_label.lower() or q in w.app_name.lower()), None
            )
        if target is None or not target.on_screen or target.layer:
            raise ValueError("窗口已关闭或不可见，请重新拖入。")
        if payload.get("source") == "drag" and (
            not win_raw.isdecimal() or target.pid <= 0 or target.pid != payload.get("pid")
        ):
            raise ValueError("窗口已变更，请重新拖入目标窗口。")
        cfg = load_config()
        policy = evaluate_app_policy(
            target, cfg.privacy_policies, include_defaults=cfg.include_default_privacy_guards
        )
        if not policy.capture_allowed or target.bundle_id == "ai.apus.reflexdive":
            raise ValueError("项目的隐私设置不允许采集这个窗口。")
        if payload.get("use_reflex") and not policy.remote_allowed:
            raise ValueError("该窗口仅允许本地分析，请关闭远程辅助判断。")

        return target

    def start_sim_live(self, payload: dict[str, Any]) -> dict[str, Any]:
        from ..sim.browser_feed import BrowserFrameFeed
        from ..sim.live_watch import LiveWindowPredictor
        from ..sim.roulette import RouletteParams
        from ..sim.view_normalizer import ViewNormalizer
        from ..types import Rect, WindowInfo

        source = payload.get("source")
        requested = payload.get("use_reflex", False)
        if not isinstance(requested, bool):
            raise ValueError("请明确选择是否启用画面确认。")
        use_reflex = requested and source != "share"
        ranking = payload.get("rank_with_reflex", False)
        if type(ranking) is not bool or (ranking and not use_reflex):
            raise ValueError("辅助排序需要明确启用单窗画面确认。")
        if source in ("drag", "share"):
            capture_audio = source == "drag" and payload.get("capture_audio") is True
        else:
            capture_audio = bool(payload.get("capture_audio", True))
        plugin_id = str(payload.get("plugin_id") or "roulette")
        if use_reflex and plugin_id != "roulette":
            raise ValueError("实时画面确认仅支持轮盘预测。")
        feed = None
        if source == "share":
            feed = BrowserFrameFeed()
            target = WindowInfo(0, 0, "浏览器", "", "用户共享画面", Rect(0, 0, 0, 0))
        else:
            target = self._sim_window(payload)
            # 上传的 JPEG 无法证明来自哪个窗口，也不含音频。选择辅助或声音时直接采集绑定窗口。
            if source == "drag" and not (use_reflex or capture_audio):
                feed = BrowserFrameFeed(idle_timeout=None)

        raw_params = payload.get("params") or {}
        params = RouletteParams(
            c0=float(raw_params.get("c0", 0.42)),
            c1=float(raw_params.get("c1", 0.015)),
            omega_drop=float(raw_params.get("omega_drop", 2.40)),
            drop_flight_s=float(raw_params.get("drop_flight_s", 1.15)),
            bounce_mean_pockets=float(raw_params.get("bounce_mean_pockets", 0.0)),
            bounce_std_pockets=float(raw_params.get("bounce_std_pockets", 1.25)),
            lock_lead_s=float(raw_params.get("lock_lead_s", 4.0)),
        )
        crop_mode = str(payload.get("crop") or "full")
        crop_box = (0.0, 0.0, 0.52, 1.0) if crop_mode == "left_half" else None
        tracker_mode = str(payload.get("tracker_mode") or "auto").strip().lower()
        if tracker_mode not in ("auto", "vision", "coreml", "classic", "motion"):
            tracker_mode = "auto"
        client = make_client(load_config()) if use_reflex else None

        self.stop_sim_live()
        live = LiveWindowPredictor(
            target,
            plugin_id=plugin_id,
            params=params,
            normalizer=ViewNormalizer(motion=tracker_mode == "motion"),
            reflex_client=client,
            use_reflex=use_reflex,
            rank_with_reflex=ranking,
            fps=int(payload.get("fps", 24)),
            capture_audio=capture_audio,
            desktop_drag=source == "drag",
            crop_box=crop_box,
            notify_on_lock=source not in ("share", "drag") and bool(payload.get("notify_on_lock", True)),
            full_view=source in ("share", "drag") or bool(payload.get("full_view", False)),
            frame_source=feed,
            tracker_mode=tracker_mode,
        )
        with self._lock:
            self._sim_live = live
        live.start()
        return {"ok": True, "live": live.snapshot(), "session": feed.session if feed else None}

    def submit_sim_frame(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            live = getattr(self, "_sim_live", None)
        if live is None or live.browser_feed is None:
            raise ValueError("没有正在接收画面的共享会话。")
        t = payload.get("t")
        if not isinstance(t, (int, float)):
            raise ValueError("共享画面缺少时间。")
        live.browser_feed.submit(payload.get("session"), t, payload.get("jpeg"))
        return {"ok": True}

    def stop_sim_live(self) -> dict[str, Any]:
        with self._lock:
            live = getattr(self, "_sim_live", None)
            self._sim_live = None
        if live is not None:
            live.stop()
        return {"ok": True, "running": False}

    def sim_live_status(self) -> dict[str, Any]:
        with self._lock:
            live = getattr(self, "_sim_live", None)
        if live is None:
            return {"ok": True, "running": False, "live": None}
        snap = live.snapshot()
        return {"ok": True, "running": snap["running"], "live": snap}


def create_ui_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    auth_token: str | None = None,
    quiet: bool = True,
    isolate_live: bool = False,
) -> tuple[ThreadingHTTPServer, UIRuntime]:
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("The UI must use a loopback address")
    if isolate_live:
        from .live_process import DesktopRuntime

        runtime = DesktopRuntime(auth_token=auth_token)
    else:
        runtime = UIRuntime(auth_token=auth_token)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            if not quiet:
                super().log_message(fmt, *args)

        def _local_request(self) -> bool:
            host = self.headers.get("Host", "").lower()
            port = self.server.server_address[1]
            origin = self.headers.get("Origin")
            if host not in (f"127.0.0.1:{port}", f"localhost:{port}") or (
                origin and origin != f"http://{host}"
            ):
                self.close_connection = True
                self._send_json(403, {"error": "Loopback origin required"})
                return False
            return True

        def _authorized(self, query_token: str | None = None) -> bool:
            if not runtime.auth_token:
                return True
            hdr = self.headers.get("X-ReflexDive-Token") or ""
            if hdr == runtime.auth_token or query_token == runtime.auth_token:
                return True
            return False

        def _send_json(self, status: int, body: Any) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            target = (STATIC_DIR / clean).resolve()
            if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
                self._send_json(404, {"error": "Not found"})
                return
            raw = target.read_bytes()
            mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 2 * 1024 * 1024:
                self.close_connection = True
                raise ValueError("Expected a JSON request body of at most 2 MiB")
            parsed = json.loads(self.rfile.read(length))
            if not isinstance(parsed, dict):
                raise ValueError("Expected a JSON object")
            return parsed

        def do_GET(self) -> None:
            if not self._local_request():
                return
            parts = urlsplit(self.path)
            path = parts.path
            qs = parse_qs(parts.query)
            qtok = qs.get("token", [None])[0]

            if path.startswith("/api/tasks/"):
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                try:
                    self._send_json(200, runtime.tasks.snapshot(path.removeprefix("/api/tasks/")))
                except KeyError:
                    self._send_json(404, {"error": "Unknown task"})
                return
            if path == "/api/tour-preference":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                try:
                    self._send_json(200, {"show_on_launch": runtime.get_tour_preference()})
                except (OSError, UnicodeError):
                    self._send_json(500, {"error": "Could not read the tour preference"})
                return
            if path == "/api/status":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                refresh = qs.get("refresh", ["0"])[0] == "1"
                try:
                    self._send_json(200, runtime.get_status(check_health=refresh))
                except ValueError:
                    self._send_json(
                        400, {"error": "Invalid configuration. Open the configuration file to repair it."}
                    )
                return
            if path == "/api/windows":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, runtime.window_snapshot())
                return
            if path == "/api/recipes":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, {"recipes": runtime.get_recipes()})
                return
            if path in ("/sim", "/sim.html"):
                self._send_static("sim.html")
                return
            if path == "/api/sim/plugins":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                from ..sim.live_watch import list_simulator_plugins

                self._send_json(200, {"plugins": list_simulator_plugins()})
                return
            if path == "/api/sim/live/status":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, runtime.sim_live_status())
                return
            if path == "/api/sim/video":
                if not self._authorized(qtok):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                upload_id = (qs.get("id") or [""])[0]
                vpath = runtime.get_sim_upload(upload_id)
                if vpath is None or not vpath.is_file():
                    self._send_json(404, {"error": "Unknown video upload"})
                    return
                raw = vpath.read_bytes()
                mime = (
                    "video/mp4"
                    if vpath.suffix.lower() in (".mp4", ".m4v")
                    else ("video/quicktime" if vpath.suffix.lower() == ".mov" else "video/webm")
                )
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Accept-Ranges", "none")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            if path in ("/", "/index.html"):
                self._send_static("index.html")
                return
            self._send_static(path)

        def do_POST(self) -> None:
            if not self._local_request():
                return
            parts = urlsplit(self.path)
            qs = parse_qs(parts.query)
            if not self._authorized(qs.get("token", [None])[0]):
                self._send_json(401, {"error": "Unauthorized"})
                return
            try:
                if parts.path == "/api/sim/upload":
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 4 * 1024**3:
                        self.close_connection = True
                        raise ValueError("视频为空或超过 4 GiB，请先截取一局。")
                    filename = (qs.get("filename") or ["upload.mp4"])[0]
                    self._send_json(200, runtime.save_sim_upload(filename, self.rfile, length=length))
                    return
                body = self._read_json()
                if parts.path == "/api/tasks":
                    self._send_json(202, runtime.tasks.start(body))
                elif parts.path.startswith("/api/tasks/"):
                    tid, _, command = parts.path.removeprefix("/api/tasks/").partition("/")
                    self._send_json(200, runtime.tasks.control(tid, command, body))
                elif parts.path == "/api/config":
                    self._send_json(200, runtime.update_config(body))
                elif parts.path == "/api/tour-preference":
                    show_on_launch = body.get("show_on_launch")
                    if not isinstance(show_on_launch, bool):
                        self._send_json(400, {"error": "Expected a boolean for show_on_launch"})
                        return
                    runtime.save_tour_preference(show_on_launch)
                    self._send_json(200, {"show_on_launch": show_on_launch})
                elif parts.path == "/api/test":
                    self._send_json(200, runtime.test_engine(body))
                elif parts.path == "/api/action":
                    self._send_json(200, runtime.run_action(body))
                elif parts.path == "/api/sim/run":
                    self._send_json(200, runtime.run_sim_prediction(body))
                elif parts.path == "/api/sim/benchmark":
                    self._send_json(200, runtime.run_sim_benchmark(body))
                elif parts.path == "/api/sim/live/start":
                    self._send_json(200, runtime.start_sim_live(body))
                elif parts.path == "/api/sim/live/frame":
                    self._send_json(200, runtime.submit_sim_frame(body))
                elif parts.path == "/api/sim/live/stop":
                    self._send_json(200, runtime.stop_sim_live())
                else:
                    self._send_json(404, {"error": "Not found"})
            except TaskStopped as exc:
                self._send_json(
                    403 if exc.status == "blocked" else 409,
                    {"error": str(exc), "status": exc.status, "ok": False},
                )
            except TaskConflict as exc:
                self._send_json(409, {"error": str(exc)})
            except KeyError:
                self._send_json(404, {"error": "Unknown task"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": type(exc).__name__})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server, runtime
