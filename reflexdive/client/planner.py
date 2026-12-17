"""Multi-provider Slow-Brain Planner & local CLI/model auto-discovery (`rdive do`).

Supports ALL major Coding CLIs and local/cloud VLM backends — never locked to Codex:
- `claude`  : Claude Code CLI (`claude -p`, zero API key if signed in)
- `codex`   : OpenAI Codex CLI (`codex exec`, zero API key if signed in)
- `gemini`  : Google Gemini CLI (`gemini -p`, zero API key if signed in)
- `ollama`  : Local Ollama server (`http://127.0.0.1:11434/v1`, offline local VLM)
- `mlx`     : Local Apple Silicon MLX VLM (`mlx-vlm` / `:8080`, offline local)
- `openai`  : Any OpenAI-compatible VLM API (OpenRouter, Gemini Flash, Qwen, DeepSeek, LM Studio)
- `none`    : Reflex-Only mode (never invokes a slow planner)
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..config import Config
from ..types import Candidate, CapturedFrame
from .mlx_local import detect_apple_silicon_profile
from .reflex import encode_image_data_url

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


class PlannerError(RuntimeError):
    """Raised when the Slow-Brain Planner cannot produce a valid action plan."""


@dataclass
class PlannedAction:
    action: str  # "click" | "type" | "done" | "wait"
    cid: str = ""
    text: str = ""
    submit: bool = False
    reason: str = ""


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    kind: str  # "cli" | "local" | "cloud"
    available: bool
    detail: str
    path_or_url: str = ""


def _probe_ollama(base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 0.7) -> tuple[bool, list[str]]:
    parts = urlsplit(base_url.rstrip("/"))
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 11434
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", "/api/tags", headers={"Accept": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
        if resp.status != 200:
            return False, []
        parsed = json.loads(data)
        models = [
            str(m.get("name"))
            for m in (parsed.get("models") or [])
            if isinstance(m, dict) and m.get("name")
        ]
        return True, models
    except Exception:
        return False, []
    finally:
        conn.close()


def _probe_http_models(base_url: str, timeout: float = 0.7) -> tuple[bool, list[str]]:
    parts = urlsplit(base_url.rstrip("/"))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False, []
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    prefix = parts.path.rstrip("/")
    target = f"{prefix}/models" if not prefix.endswith("/models") else prefix
    conn: http.client.HTTPConnection
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ssl.create_default_context()
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", target, headers={"Accept": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
        if resp.status >= 400:
            return False, []
        parsed = json.loads(data) if data else {}
        models = [
            str(m.get("id"))
            for m in (parsed.get("data") or [])
            if isinstance(m, dict) and m.get("id")
        ]
        return True, models
    except Exception:
        return False, []
    finally:
        conn.close()


def discover_available_providers(cfg: Config) -> list[ProviderInfo]:
    """Discover all installed Coding CLIs and local/cloud model backends on this Mac."""
    providers: list[ProviderInfo] = []

    # 1. Claude Code CLI
    claude_bin = shutil.which("claude")
    providers.append(
        ProviderInfo(
            id="claude",
            name="Claude Code CLI",
            kind="cli",
            available=bool(claude_bin),
            detail="本机已就绪 · 免 API Key" if claude_bin else "未安装 (claude)",
            path_or_url=claude_bin or "",
        )
    )

    # 2. Codex CLI
    codex_bin = shutil.which("codex")
    providers.append(
        ProviderInfo(
            id="codex",
            name="Codex CLI",
            kind="cli",
            available=bool(codex_bin),
            detail="本机已就绪 · 免 API Key" if codex_bin else "未安装 (codex)",
            path_or_url=codex_bin or "",
        )
    )

    # 3. Gemini CLI
    gemini_bin = shutil.which("gemini")
    providers.append(
        ProviderInfo(
            id="gemini",
            name="Gemini CLI",
            kind="cli",
            available=bool(gemini_bin),
            detail="本机已就绪 · 免 API Key" if gemini_bin else "未安装 (gemini)",
            path_or_url=gemini_bin or "",
        )
    )

    # 4. Local Apple Silicon MLX
    prof = detect_apple_silicon_profile()
    mlx_http_ok, mlx_models = _probe_http_models(cfg.mlx_url)
    mlx_ready = mlx_http_ok or (prof.is_apple_silicon and prof.mlx_vlm_installed)
    if mlx_http_ok:
        mlx_detail = f"本地服务在线 ({mlx_models[0] if mlx_models else cfg.mlx_model})"
    elif prof.is_apple_silicon and prof.mlx_vlm_installed:
        mlx_detail = f"进程内就绪 ({prof.chip} · {prof.memory_gb}GB)"
    elif prof.is_apple_silicon:
        mlx_detail = f"支持 {prof.chip} · 需安装 --mlx"
    else:
        mlx_detail = "仅限 Apple Silicon"
    providers.append(
        ProviderInfo(
            id="mlx",
            name="Apple Silicon MLX",
            kind="local",
            available=mlx_ready,
            detail=mlx_detail,
            path_or_url=cfg.mlx_url,
        )
    )

    # 5. Local Ollama
    ollama_url = getattr(cfg, "ollama_url", DEFAULT_OLLAMA_URL) or DEFAULT_OLLAMA_URL
    ollama_ok, ollama_models = _probe_ollama(ollama_url)
    ollama_bin = shutil.which("ollama")
    if ollama_ok:
        ol_detail = f"本地在线 ({len(ollama_models)} 个模型)" if ollama_models else "服务在线 (无模型)"
    elif ollama_bin:
        ol_detail = "已安装 · 服务未启动"
    else:
        ol_detail = "未安装 (ollama.com)"
    providers.append(
        ProviderInfo(
            id="ollama",
            name="Local Ollama",
            kind="local",
            available=ollama_ok and bool(ollama_models),
            detail=ol_detail,
            path_or_url=ollama_url,
        )
    )

    # 6. OpenAI-Compatible API (OpenRouter / Gemini / Qwen / DeepSeek / LM Studio)
    api_configured = bool(cfg.planner_url and cfg.planner_model)
    providers.append(
        ProviderInfo(
            id="openai",
            name="OpenAI / OpenRouter API",
            kind="cloud",
            available=api_configured,
            detail=f"{cfg.planner_model}" if api_configured else "填写任意兼容 VLM 接口",
            path_or_url=cfg.planner_url,
        )
    )
    return providers


def _parse_plan_json(raw: str) -> list[PlannedAction]:
    cleaned = (raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        data = json.loads(cleaned)
    except ValueError as exc:
        raise PlannerError(f"Slow planner returned invalid JSON: {cleaned[:140]!r}") from exc

    steps = data.get("steps") if isinstance(data, dict) else None
    if not isinstance(steps, list):
        raise PlannerError("Slow planner JSON missing `steps` array")

    actions: list[PlannedAction] = []
    for item in steps[:6]:
        if not isinstance(item, dict):
            continue
        act = str(item.get("action") or "").strip().lower()
        if act not in ("click", "type", "done", "wait"):
            continue
        actions.append(
            PlannedAction(
                action=act,
                cid=str(item.get("cid") or ""),
                text=str(item.get("text") or ""),
                submit=bool(item.get("submit", False)),
                reason=str(item.get("reason") or ""),
            )
        )
    return actions


def _build_planner_prompt(goal: str, candidates: list[Candidate], history: list[str]) -> str:
    cand_lines = "\n".join(f"  {c.cid}: {c.prompt_line()}" for c in candidates[:120])
    hist_lines = "\n".join(f"  - {h}" for h in history[-8:]) or "  (none)"
    return (
        "You are the Slow-Brain Planner inside APUS-Reflex-Dive (macOS background UI agent).\n"
        f"USER GOAL: {goal}\n"
        f"COMPLETED STEPS:\n{hist_lines}\n\n"
        f"VISIBLE UI CANDIDATES (each marked on screenshot as [index]):\n{cand_lines}\n\n"
        "Return ONLY a strict JSON object (no markdown, no explanation) with 1 to 4 atomic next steps "
        "using ONLY exact `cid` values from above:\n"
        '{"steps": [\n'
        '  {"action": "type", "cid": "c2", "text": "hello", "submit": true, "reason": "enter query"},\n'
        '  {"action": "click", "cid": "c5", "reason": "open result"}\n'
        "]}\n"
        'If the goal is already complete, return: {"steps": [{"action": "done", "reason": "completed"}]}.\n'
        "NEVER type into password/secure fields or click irreversible payment/send buttons unless explicitly asked."
    )


class SlowBrainPlanner:
    """Multi-provider Slow-Brain Planner invoked only when Reflex-First escalates."""

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def candidate_providers(self) -> list[str]:
        p = self.cfg.planner_provider
        if p != "auto":
            return [] if p == "none" else [p]
        order: list[str] = []
        if self.cfg.planner_url and self.cfg.planner_model:
            order.append("openai")
        if self.cfg.backend == "mlx":
            order.append("mlx")
        ollama_url = getattr(self.cfg, "ollama_url", DEFAULT_OLLAMA_URL) or DEFAULT_OLLAMA_URL
        ok_ol, ol_models = _probe_ollama(ollama_url)
        if ok_ol and ol_models:
            order.append("ollama")
        if shutil.which("claude"):
            order.append("claude")
        if shutil.which("codex"):
            order.append("codex")
        if shutil.which("gemini"):
            order.append("gemini")
        return order

    def resolved_provider(self) -> str:
        cands = self.candidate_providers()
        return cands[0] if cands else "none"

    def _run_provider(
        self, provider: str, prompt: str, frame: CapturedFrame
    ) -> str:
        if provider in ("openai", "mlx", "ollama"):
            if provider == "openai":
                url = self.cfg.planner_url
                model = self.cfg.planner_model
                api_key = self.cfg.planner_api_key
            elif provider == "mlx":
                url = self.cfg.mlx_url
                model = self.cfg.mlx_model
                api_key = None
            else:
                ollama_base = (
                    getattr(self.cfg, "ollama_url", DEFAULT_OLLAMA_URL) or DEFAULT_OLLAMA_URL
                ).rstrip("/")
                url = f"{ollama_base}/v1" if not ollama_base.endswith("/v1") else ollama_base
                model = getattr(self.cfg, "ollama_model", "") or self._pick_ollama_model(ollama_base)
                api_key = None
            return self._call_openai_vlm(url, model, api_key, prompt, frame)
        if provider == "claude":
            return self._call_claude_cli(prompt)
        if provider == "codex":
            return self._call_codex_cli(prompt, frame)
        if provider == "gemini":
            return self._call_gemini_cli(prompt)
        raise PlannerError(f"Unsupported planner provider: {provider!r}")

    def plan(
        self,
        *,
        goal: str,
        frame: CapturedFrame,
        candidates: list[Candidate],
        history: list[str],
    ) -> tuple[list[PlannedAction], float, str]:
        providers = self.candidate_providers()
        if not providers:
            raise PlannerError(
                "No Slow-Brain Planner available. Install Claude/Codex/Gemini CLI, "
                "start local MLX/Ollama, or configure an OpenAI-compatible API in Engines."
            )

        prompt = _build_planner_prompt(goal, candidates, history)
        errors: list[str] = []
        for provider in providers:
            t0 = time.perf_counter()
            try:
                raw = self._run_provider(provider, prompt, frame)
                ms = (time.perf_counter() - t0) * 1000.0
                return _parse_plan_json(raw), ms, provider
            except PlannerError as exc:
                errors.append(f"{provider}: {exc}")
                continue
        raise PlannerError("; ".join(errors))

    def _pick_ollama_model(self, ollama_base: str) -> str:
        _, models = _probe_ollama(ollama_base)
        if not models:
            return "qwen2.5vl:7b"
        for m in models:
            ml = m.lower()
            if any(k in ml for k in ("vl", "vision", "llava", "minicpm", "gemma3", "qwen3")):
                return m
        return models[0]

    def _call_openai_vlm(
        self,
        base_url: str,
        model: str,
        api_key: str | None,
        prompt: str,
        frame: CapturedFrame,
    ) -> str:
        parts = urlsplit(base_url.rstrip("/"))
        host = parts.hostname or "127.0.0.1"
        port = parts.port or (443 if parts.scheme == "https" else 80)
        prefix = parts.path.rstrip("/")
        target = f"{prefix}/chat/completions" if not prefix.endswith("/chat/completions") else prefix

        img_url = encode_image_data_url(
            frame.image, max_edge=self.cfg.max_edge, jpeg_quality=self.cfg.jpeg_quality
        )
        body = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": img_url}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "temperature": 0.0,
            "max_tokens": 320,
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        conn: http.client.HTTPConnection
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(
                host, port, timeout=45.0, context=ssl.create_default_context()
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=45.0)
        try:
            conn.request("POST", target, body=json.dumps(body).encode("utf-8"), headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            if resp.status >= 400:
                raise PlannerError(f"Slow planner HTTP {resp.status}")
            parsed = json.loads(data)
            return str(parsed["choices"][0]["message"]["content"])
        except PlannerError:
            raise
        except Exception as exc:
            raise PlannerError(f"Slow planner call failed ({type(exc).__name__})") from exc
        finally:
            conn.close()

    def _call_claude_cli(self, prompt: str) -> str:
        claude_bin = shutil.which("claude")
        if not claude_bin:
            raise PlannerError("`claude` CLI not found on PATH")
        cmd = [
            claude_bin,
            "-p",
            "--no-session-persistence",
            "--output-format",
            "text",
            "--tools",
            "",
        ]
        if self.cfg.planner_model and self.cfg.planner_provider == "claude":
            cmd += ["--model", self.cfg.planner_model]
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=60, env=env)
        if proc.returncode != 0 or not proc.stdout.strip():
            detail = (proc.stderr or proc.stdout).strip()[:180]
            raise PlannerError(f"claude CLI failed (rc={proc.returncode}): {detail}")
        return proc.stdout

    def _call_codex_cli(self, prompt: str, frame: CapturedFrame) -> str:
        codex_bin = shutil.which("codex")
        if not codex_bin:
            raise PlannerError("`codex` CLI not found on PATH")
        with tempfile.TemporaryDirectory(prefix="rdive-plan-") as td:
            img_path = Path(td) / "screen.jpg"
            out_path = Path(td) / "reply.txt"
            frame.image.convert("RGB").save(img_path, format="JPEG", quality=80)
            cmd = [
                codex_bin,
                "exec",
                "--skip-git-repo-check",
                "-i",
                str(img_path),
                "-o",
                str(out_path),
                prompt,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode != 0 or not out_path.is_file():
                raise PlannerError(f"codex exec failed (rc={proc.returncode})")
            return out_path.read_text(encoding="utf-8")

    def _call_gemini_cli(self, prompt: str) -> str:
        gemini_bin = shutil.which("gemini")
        if not gemini_bin:
            raise PlannerError("`gemini` CLI not found on PATH")
        cmd = [gemini_bin, "-p", prompt]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise PlannerError(f"gemini CLI failed (rc={proc.returncode})")
        return proc.stdout


def provider_dicts(cfg: Config) -> list[dict[str, Any]]:
    """Return JSON-serializable provider discovery list for the Control Center UI."""
    return [
        {
            "id": p.id,
            "name": p.name,
            "kind": p.kind,
            "available": p.available,
            "detail": p.detail,
            "path_or_url": p.path_or_url,
        }
        for p in discover_available_providers(cfg)
    ]
