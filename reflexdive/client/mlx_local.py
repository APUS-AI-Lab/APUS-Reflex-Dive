"""Apple Silicon Local MLX multimodal decision backend (`backend = "mlx"`).

Subclasses `ReflexClient` so ALL five toC recipes (`watch`, `voice`, `point`,
`sweep`, `catch`), `rdive do`, and `rdive bridge` run identically offline on
Apple Silicon without touching any recipe logic.

Supports two local MLX modes:
1. `openai_http`: Connects to any local MLX OpenAI-compatible VLM server
   (e.g. `mlx_vlm.server`, LM Studio MLX, Ollama MLX, or `mlx-omni-server` at
   `http://127.0.0.1:8080/v1`).
2. `inprocess`: Loads `mlx_vlm` directly on the Mac's Metal GPU in-process
   (install via `uv sync --extra mlx` or `./scripts/install.sh --mlx`).
"""

from __future__ import annotations

import base64
import http.client
import io
import json
import platform
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PIL import Image

from .reflex import ReflexClient, ReflexError, ReflexResponse


@dataclass(frozen=True)
class AppleSiliconProfile:
    is_apple_silicon: bool
    chip: str
    memory_gb: int
    mlx_installed: bool
    mlx_vlm_installed: bool
    recommended_model: str
    tier: str = "compact_16gb"  # "remote_only" | "compact_16gb" | "balanced_24_36gb" | "full_48gb_plus"
    memory_budget_gb: float = 3.5
    should_prefer_remote: bool = False
    tier_note: str = ""
    detected_local_caches: tuple[str, ...] = ()


def recommend_tier_for_hardware(
    *, is_apple_silicon: bool, memory_gb: int
) -> tuple[str, str, float, bool, str]:
    """Map Mac hardware to a safe local/remote inference tier leaving RAM headroom for daily apps.

    Returns `(tier, recommended_model, memory_budget_gb, should_prefer_remote, tier_note)`.
    """
    if not is_apple_silicon or memory_gb <= 12:
        return (
            "remote_only",
            "mlx-community/Qwen2.5-VL-3B-Instruct-4bit",
            1.5,
            True,
            "Intel or <=12 GB RAM: prefer Remote APUS-Reflex / Reflex Cloud to prevent swap lag; "
            "keep capture, 2ms diff, & Apple Vision OCR local.",
        )
    if memory_gb < 24:
        return (
            "compact_16gb",
            "mlx-community/Qwen2.5-VL-3B-Instruct-4bit",
            3.5,
            False,
            "16 GB Apple Silicon: safe <=3.5 GB budget for 3B–4B 4-bit MLX decision models "
            "alongside Chrome/Figma/WeChat.",
        )
    if memory_gb < 48:
        return (
            "balanced_24_36gb",
            "mlx-community/Qwen2.5-VL-7B-Instruct-4bit",
            7.5,
            False,
            "24–36 GB Apple Silicon: ideal local sweet spot for 7B–9B 4-bit MLX + offline Whisper.",
        )
    return (
        "full_48gb_plus",
        "mlx-community/Qwen2.5-VL-7B-Instruct-8bit",
        16.0,
        False,
        "48 GB+ Apple Silicon: full 8-bit Reflex + optional local Slow Planner & LAN Reflex Hub.",
    )


def discover_local_model_caches(home: Path | None = None) -> tuple[str, ...]:
    """Detect existing local VLM/MLX caches (HuggingFace, LM Studio, Ollama) to avoid re-downloads."""
    root = home or Path.home()
    found: list[str] = []
    candidates = [
        ("huggingface", root / ".cache" / "huggingface" / "hub"),
        ("lmstudio", root / ".lmstudio" / "models"),
        ("ollama", root / ".ollama" / "models"),
    ]
    for name, path in candidates:
        try:
            if path.is_dir():
                found.append(f"{name}:{path}")
        except OSError:
            pass
    return tuple(found)


def detect_apple_silicon_profile() -> AppleSiliconProfile:
    """Detect Mac Apple Silicon chip, unified memory, safe tier, and MLX package availability."""
    is_arm_mac = sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")
    chip = platform.processor() or platform.machine()
    mem_gb = 0
    if sys.platform == "darwin":
        try:
            chip = (
                subprocess.check_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], text=True)
                .strip()
            )
        except Exception:
            pass
        try:
            raw_mem = subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"], text=True).strip()
            mem_gb = int(round(int(raw_mem) / (1024**3)))
        except Exception:
            pass

    mlx_ok = False
    vlm_ok = False
    try:
        import mlx.core  # noqa: F401

        mlx_ok = True
    except Exception:
        pass
    try:
        import mlx_vlm  # noqa: F401

        vlm_ok = True
    except Exception:
        pass

    tier, rec, budget, prefer_remote, note = recommend_tier_for_hardware(
        is_apple_silicon=is_arm_mac, memory_gb=mem_gb
    )

    return AppleSiliconProfile(
        is_apple_silicon=is_arm_mac,
        chip=chip,
        memory_gb=mem_gb,
        mlx_installed=mlx_ok,
        mlx_vlm_installed=vlm_ok,
        recommended_model=rec,
        tier=tier,
        memory_budget_gb=budget,
        should_prefer_remote=prefer_remote,
        tier_note=note,
        detected_local_caches=discover_local_model_caches(),
    )


def _build_structured_prompt(state: Any, questions: dict[str, dict[str, Any]]) -> str:
    """Compile a `/v1/systemone` question bundle into a strict single-JSON VLM prompt."""
    q_specs: dict[str, Any] = {}
    for qid, spec in questions.items():
        qtype = spec.get("type")
        if qtype == "noul":
            q_specs[qid] = {
                "type": "probability",
                "instructions": spec.get("instructions", ""),
                "output_format": "number between 0.0 and 1.0",
            }
        elif qtype == "choice":
            q_specs[qid] = {
                "type": "choice",
                "instructions": spec.get("instructions", ""),
                "options": spec.get("criteria", {}),
                "output_format": '{"choice": "<exact option key>", "confidence": 0.0..1.0}',
            }
        elif qtype == "score":
            q_specs[qid] = {
                "type": "score",
                "instructions": spec.get("instructions", ""),
                "levels": spec.get("criteria", []),
                "output_format": "number between 0.0 and 1.0",
            }

    return (
        "You are an instant visual decision engine for macOS desktop control. "
        "Inspect the provided screenshot(s) and JSON state, then answer ALL questions "
        "in ONE strict JSON object with no markdown fences and no extra prose.\n\n"
        f"STATE:\n{json.dumps(state, ensure_ascii=False)}\n\n"
        f"QUESTIONS:\n{json.dumps(q_specs, ensure_ascii=False)}\n\n"
        "Respond ONLY with a valid JSON object mapping each question ID to:\n"
        '- for probability questions: {"noul": <float 0..1>}\n'
        '- for choice questions: {"choice": "<exact option key>", "confidence": <float 0..1>}\n'
        '- for score questions: {"score": <float 0..1>}\n'
    )


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    raise ReflexError("Local MLX model did not return a valid JSON decision object")


def _normalize_mlx_answers(
    raw: dict[str, Any], questions: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Normalize local MLX JSON output into strict `/v1/systemone` answer structure."""
    out: dict[str, dict[str, Any]] = {}
    for qid, spec in questions.items():
        qtype = spec.get("type")
        val = raw.get(qid)
        if qtype == "noul":
            if isinstance(val, dict):
                val = val.get("noul", val.get("probability", val.get("prob")))
            if isinstance(val, bool):
                prob = 0.95 if val else 0.05
            elif isinstance(val, (int, float)):
                prob = max(0.0, min(1.0, float(val)))
            else:
                raise ReflexError(f"Local MLX omitted finite probability for {qid!r}")
            out[qid] = {"noul": prob}
        elif qtype == "choice":
            criteria = spec.get("criteria") or {}
            keys = list(criteria.keys())
            if isinstance(val, dict):
                chosen = str(val.get("choice", ""))
                conf_raw = val.get("confidence", 0.85)
                conf = max(0.0, min(1.0, float(conf_raw))) if isinstance(conf_raw, (int, float)) else 0.85
            else:
                chosen = str(val or "")
                conf = 0.85
            if chosen not in keys:
                # Try case-insensitive fallback or fail-safe to NONE if present
                lower_map = {k.lower(): k for k in keys}
                if chosen.lower() in lower_map:
                    chosen = lower_map[chosen.lower()]
                elif "NONE" in keys:
                    chosen = "NONE"
                    conf = 0.25
                else:
                    raise ReflexError(f"Local MLX chose invalid option {chosen!r} for {qid!r}")
            rem = max(0.0, 1.0 - conf)
            other_p = rem / max(1, len(keys) - 1)
            probs = {k: (conf if k == chosen else other_p) for k in keys}
            out[qid] = {"choice": chosen, "probabilities": probs, "confidence": conf}
        elif qtype == "score":
            if isinstance(val, dict):
                val = val.get("score")
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise ReflexError(f"Local MLX omitted score for {qid!r}")
            score_val = max(0.0, min(1.0, float(val)))
            levels = spec.get("criteria") or ["0", "1"]
            n = max(2, len(levels))
            best_i = min(n - 1, int(round(score_val * (n - 1))))
            probs = {str(i): (0.85 if i == best_i else 0.15 / max(1, n - 1)) for i in range(n)}
            out[qid] = {"score": score_val, "probabilities": probs, "confidence": 0.85}
    return out


class MLXReflexClient(ReflexClient):
    """Local Apple Silicon MLX backend with drop-in `ReflexClient` compatibility."""

    _inproc_lock = threading.Lock()
    _inproc_cache: dict[str, tuple[Any, Any, Any]] = {}

    def __init__(
        self,
        *,
        mlx_url: str = "http://127.0.0.1:8080/v1",
        model: str = "mlx-community/Qwen2.5-VL-3B-Instruct-4bit",
        mode: str = "auto",
        max_tokens: int = 192,
        timeout: float = 45.0,
        max_edge: int = 1024,
        jpeg_quality: int = 75,
        draw_som_tags: bool = True,
    ):
        super().__init__(
            mlx_url,
            model=model,
            api_key=None,
            timeout=timeout,
            max_edge=max_edge,
            jpeg_quality=jpeg_quality,
            draw_som_tags=draw_som_tags,
        )
        self.mlx_url = mlx_url.rstrip("/")
        self.mlx_mode = mode  # "auto" | "openai_http" | "inprocess"
        self.max_tokens = max_tokens

    def _http_request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], float]:
        parts = urlsplit(self.mlx_url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or (443 if parts.scheme == "https" else 80)
        prefix = parts.path.rstrip("/")
        target = f"{prefix}{path}" if not path.startswith(prefix) else path

        headers = {"Accept": "application/json"}
        raw = None
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        t0 = time.perf_counter()
        conn: http.client.HTTPConnection
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(
                host, port, timeout=self.timeout, context=ssl.create_default_context()
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
        try:
            conn.request(method, target, body=raw, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            ms = (time.perf_counter() - t0) * 1000.0
            if resp.status >= 400:
                raise ReflexError(f"Local MLX HTTP server returned {resp.status}")
            parsed = json.loads(data) if data else {}
            if not isinstance(parsed, dict):
                raise ReflexError("Local MLX HTTP server returned non-object JSON")
            return parsed, ms
        except ReflexError:
            raise
        except Exception as exc:
            raise ReflexError(f"Local MLX HTTP server unreachable ({type(exc).__name__})") from exc
        finally:
            conn.close()

    def _http_models(self) -> tuple[bool, list[str], float]:
        try:
            data, ms = self._http_request("GET", "/models")
            models = [
                str(m.get("id"))
                for m in (data.get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            return True, models, ms
        except ReflexError:
            return False, [], 0.0

    def health(self) -> tuple[bool, list[str], float]:
        if self.mlx_mode in ("auto", "openai_http"):
            ok, models, ms = self._http_models()
            if ok:
                return True, models or [self.model], ms
            if self.mlx_mode == "openai_http":
                return False, [], 0.0
        # In-process Apple Silicon MLX availability check
        prof = detect_apple_silicon_profile()
        if prof.is_apple_silicon and prof.mlx_vlm_installed:
            return True, [f"mlx-inprocess:{self.model}"], 1.0
        return False, [], 0.0

    def _ask_openai_http(
        self, prompt: str, images: list[str] | None
    ) -> tuple[str, float, dict[str, Any]]:
        content: list[dict[str, Any]] = []
        for url in images or []:
            content.append({"type": "image_url", "image_url": {"url": url}})
        content.append({"type": "text", "text": prompt})
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.0,
            "max_tokens": self.max_tokens,
        }
        reply, ms = self._http_request("POST", "/chat/completions", body)
        choices = reply.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ReflexError("Local MLX chat/completions reply missing choices")
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "")
        usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        return text, ms, usage

    def _ask_inprocess(
        self, prompt: str, images: list[str] | None
    ) -> tuple[str, float, dict[str, Any]]:
        try:
            from mlx_vlm import generate, load
            from mlx_vlm.prompt_utils import apply_chat_template
            from mlx_vlm.utils import load_config as load_mlx_config
        except ImportError as exc:
            raise ReflexError(
                "Local in-process MLX requires `mlx-vlm`. Install via: uv sync --extra mlx"
            ) from exc

        t0 = time.perf_counter()
        with self._inproc_lock:
            cached = self._inproc_cache.get(self.model)
            if cached is None:
                model, processor = load(self.model)
                mcfg = load_mlx_config(self.model)
                cached = (model, processor, mcfg)
                self._inproc_cache[self.model] = cached
            model, processor, mcfg = cached

            tmp_paths: list[str] = []
            try:
                for data_url in images or []:
                    if "," in data_url:
                        raw_bytes = base64.b64decode(data_url.split(",", 1)[1])
                        pil = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
                        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
                            pil.save(tf.name, format="JPEG", quality=80)
                            tmp_paths.append(tf.name)
                formatted = apply_chat_template(
                    processor, mcfg, prompt, num_images=len(tmp_paths)
                )
                result = generate(
                    model,
                    processor,
                    formatted,
                    image=tmp_paths if tmp_paths else None,
                    max_tokens=self.max_tokens,
                    temperature=0.0,
                    verbose=False,
                )
                text = result.text if hasattr(result, "text") else str(result)
            finally:
                for p in tmp_paths:
                    try:
                        import os

                        os.unlink(p)
                    except OSError:
                        pass
        ms = (time.perf_counter() - t0) * 1000.0
        return text, ms, {}

    def ask(
        self,
        *,
        state: Any,
        questions: dict[str, dict[str, Any]],
        images: list[str] | None = None,
        cache_salt: str | None = None,
    ) -> ReflexResponse:
        prompt = _build_structured_prompt(state, questions)
        use_http = False
        if self.mlx_mode == "openai_http":
            use_http = True
        elif self.mlx_mode == "auto":
            ok, _, _ = self._http_models()
            use_http = ok

        if use_http:
            text, ms, usage = self._ask_openai_http(prompt, images)
        else:
            text, ms, usage = self._ask_inprocess(prompt, images)

        parsed = _extract_json_object(text)
        answers = _normalize_mlx_answers(parsed, questions)
        return ReflexResponse(
            answers=answers,
            latency_ms=ms,
            model=f"mlx:{self.model}",
            usage=usage,
        )
