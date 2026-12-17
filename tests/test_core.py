"""Unit & local HTTP integration tests for APUS-Reflex-Dive."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from reflexdive.client.bridge import decisions_to_systemone, serve_bridge
from reflexdive.client.mlx_local import (
    MLXReflexClient,
    detect_apple_silicon_profile,
    recommend_tier_for_hardware,
)
from reflexdive.client.planner import _parse_plan_json, discover_available_providers
from reflexdive.client.reflex import (
    ReflexClient,
    annotate_candidates_som,
    detect_remote_protocol,
    encode_image_data_url,
)
from reflexdive.config import Config, load_config, save_config, write_default_config
from reflexdive.core.events import CompanionInput, ReflexState, StateEventBus
from reflexdive.core.privacy import PrivacyPolicy, evaluate_app_policy
from reflexdive.engine.loop import execute_safe_click, make_client
from reflexdive.engine.safety import evaluate_safety
from reflexdive.mac.capture import frame_diff_score
from reflexdive.mac.ocr import merge_candidates
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo
from reflexdive.ui.server import create_ui_server


def _make_candidate(
    idx: int,
    label: str,
    *,
    role: str = "Button",
    source: str = "ax",
    x: float = 20,
    y: float = 20,
    w: float = 80,
    h: float = 30,
    is_secure: bool = False,
) -> Candidate:
    r = Rect(x, y, w, h)
    return Candidate(
        cid=f"c{idx}",
        index=idx,
        label=label,
        role=role,
        source=source,
        local_rect=r,
        global_rect=r,
        norm_x=int(r.cx),
        norm_y=int(r.cy),
        is_secure=is_secure,
    )


def test_config_roundtrip_remote_mlx_and_env_override(tmp_path: Path, monkeypatch: Any) -> None:
    cfg_file = write_default_config(tmp_path / "config.toml")
    cfg = load_config(cfg_file)
    assert cfg.backend == "remote"
    assert cfg.reflex_url == "http://127.0.0.1:8100"
    assert cfg.reflex_model == "APUS-Reflex2.1"
    assert cfg.risk_threshold == 0.45

    cfg.backend = "mlx"
    cfg.mlx_model = "mlx-community/Qwen2.5-VL-7B-Instruct-4bit"
    cfg.planner_provider = "openai"
    cfg.planner_url = "https://openrouter.ai/api/v1"
    cfg.planner_model = "google/gemini-2.5-flash"
    save_config(cfg, cfg_file)

    reloaded = load_config(cfg_file)
    assert reloaded.backend == "mlx"
    assert reloaded.mlx_model == "mlx-community/Qwen2.5-VL-7B-Instruct-4bit"
    assert reloaded.planner_provider == "openai"
    assert reloaded.planner_model == "google/gemini-2.5-flash"

    monkeypatch.setenv("REFLEXDIVE_BACKEND", "remote")
    monkeypatch.setenv("REFLEXDIVE_URL", "http://127.0.0.1:9999")
    monkeypatch.setenv("REFLEXDIVE_RISK_THRESHOLD", "0.52")
    cfg2 = load_config(cfg_file)
    assert cfg2.backend == "remote"
    assert cfg2.reflex_url == "http://127.0.0.1:9999"
    assert cfg2.risk_threshold == 0.52


def test_safety_three_zone_and_hard_guards() -> None:
    safe_btn = _make_candidate(0, "Pause Video")
    send_btn = _make_candidate(1, "Send to All")
    pwd_field = _make_candidate(2, "Password", role="SecureTextField", is_secure=True)
    sub_btn = _make_candidate(3, "Subscribe $9.99/mo")

    assert evaluate_safety(risk_prob=0.12, candidate=safe_btn).level == "green"
    assert evaluate_safety(risk_prob=0.55, candidate=safe_btn).level == "yellow"
    assert evaluate_safety(risk_prob=0.85, candidate=safe_btn).level == "red"

    v_kw = evaluate_safety(risk_prob=0.05, candidate=send_btn)
    assert v_kw.level == "yellow" and not v_kw.allowed and v_kw.hard_guard_triggered

    v_pwd = evaluate_safety(risk_prob=0.01, candidate=pwd_field)
    assert v_pwd.level == "red" and not v_pwd.allowed

    v_sweep = evaluate_safety(risk_prob=0.02, candidate=sub_btn, sweeper_mode=True)
    assert v_sweep.level == "red" and not v_sweep.allowed

    assert evaluate_safety(risk_prob=float("nan"), candidate=safe_btn).level == "red"
    assert evaluate_safety(risk_prob=None, candidate=safe_btn).level == "red"


def test_merge_candidates_enriches_ax_and_deduplicates() -> None:
    ax = [
        _make_candidate(0, "", x=10, y=10, w=100, h=40),
        _make_candidate(1, "Archive", x=130, y=10, w=80, h=40),
    ]
    ocr = [
        _make_candidate(0, "Skip Ad", source="ocr", x=20, y=18, w=60, h=20),
        _make_candidate(1, "Close", source="ocr", x=300, y=10, w=50, h=30),
    ]
    merged = merge_candidates(ax, ocr)
    assert len(merged) == 3
    assert merged[0].label == "Skip Ad" and merged[0].source == "merged"
    assert merged[1].label == "Archive" and merged[1].source == "ax"
    assert merged[2].label == "Close" and merged[2].source == "ocr"
    assert [c.cid for c in merged] == ["c0", "c1", "c2"]


def test_localized_frame_diff_detects_small_button_change() -> None:
    base = Image.new("RGB", (800, 500), (248, 248, 250))
    same = base.copy()
    small_change = base.copy()
    draw = ImageDraw.Draw(small_change)
    # Draw just one small green button in the corner (like "Skip Ad" or "Build Passed")
    draw.rectangle([40, 220, 210, 265], fill=(20, 150, 60))

    assert frame_diff_score(base, same) == 0.0
    assert frame_diff_score(base, small_change) > 0.10

    frame = CapturedFrame(image=base, bounds=Rect(0, 0, 800, 500))
    tagged = annotate_candidates_som(frame, [_make_candidate(0, "Play")])
    assert tagged.size == base.size
    assert encode_image_data_url(tagged).startswith("data:image/jpeg;base64,")


def test_mlx_local_http_backend_and_profile() -> None:
    prof = detect_apple_silicon_profile()
    assert prof.recommended_model.startswith("mlx-community/")

    class FakeMLXHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": "mlx-community/Qwen2.5-VL-3B-Instruct-4bit"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            _body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            decision_json = {
                "target": {"choice": "c0", "confidence": 0.93},
                "risk": {"noul": 0.06},
                "already_done": {"noul": 0.04},
            }
            reply = {
                "choices": [{"message": {"content": json.dumps(decision_json)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25},
            }
            raw = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeMLXHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = Config(backend="mlx", mlx_mode="openai_http", mlx_url=f"http://127.0.0.1:{port}/v1")
        client = make_client(cfg)
        assert isinstance(client, MLXReflexClient)
        ok, models, _ = client.health()
        assert ok and models

        frame = CapturedFrame(
            image=Image.new("RGB", (320, 200), (240, 240, 240)), bounds=Rect(0, 0, 320, 200)
        )
        cands = [_make_candidate(0, "Pause Video"), _make_candidate(1, "Pay Now")]
        cand, conf, risk, done, resp = client.decide_target(frame=frame, goal="Pause Video", candidates=cands)
        assert cand is not None and cand.cid == "c0" and conf > 0.9 and risk < 0.1 and done < 0.1
        assert resp.model.startswith("mlx:")
    finally:
        srv.shutdown()
        srv.server_close()


def test_slow_planner_json_parser() -> None:
    raw = """```json
    {"steps": [
      {"action": "type", "cid": "c1", "text": "Reflex", "submit": true, "reason": "search"},
      {"action": "click", "cid": "c4", "reason": "open second item"}
    ]}
    ```"""
    steps = _parse_plan_json(raw)
    assert len(steps) == 2
    assert (
        steps[0].action == "type" and steps[0].cid == "c1" and steps[0].text == "Reflex" and steps[0].submit
    )
    assert steps[1].action == "click" and steps[1].cid == "c4"


def test_reflex_client_and_bridge_http_roundtrip() -> None:
    class FakeReflexHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            raw = json.dumps({"data": [{"id": "APUS-Reflex2.1"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            answers: dict[str, Any] = {}
            for qid, spec in body["questions"].items():
                if spec["type"] == "noul":
                    high = qid in (
                        "triggered",
                        "addressed",
                        "complete",
                        "has_annoyance",
                        "changed_slide",
                        "high_value",
                    )
                    answers[qid] = {"noul": 0.91 if high else 0.08}
                elif spec["type"] == "choice":
                    keys = list(spec["criteria"].keys())
                    pick = keys[1] if len(keys) > 1 and keys[0] == "NONE" else keys[0]
                    probs = {k: (0.92 if k == pick else 0.08 / max(1, len(keys) - 1)) for k in keys}
                    answers[qid] = {"choice": pick, "probabilities": probs, "confidence": 0.92}
            raw = json.dumps(
                {
                    "model": "APUS-Reflex2.1",
                    "answers": answers,
                    "usage": {"input_tokens": 120, "output_tokens": 3},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeReflexHandler)
    u_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()

    client = ReflexClient(f"http://127.0.0.1:{u_port}", model="APUS-Reflex2.1")
    bridge = serve_bridge(client, host="127.0.0.1", port=0, quiet=True)
    b_port = bridge.server_address[1]
    threading.Thread(target=bridge.serve_forever, daemon=True).start()

    try:
        ok, models, _ms = client.health()
        assert ok and "APUS-Reflex2.1" in models

        img = Image.new("RGB", (400, 240), (245, 245, 250))
        frame = CapturedFrame(image=img, bounds=Rect(0, 0, 400, 240))
        cands = [_make_candidate(0, "Skip Ad"), _make_candidate(1, "Pay Now")]

        cand, conf, risk, done, _ = client.decide_target(frame=frame, goal="Skip Ad", candidates=cands)
        assert cand is not None and cand.cid == "c0" and conf > 0.9 and risk < 0.2 and done < 0.2

        trig, t_prob, w_cand, _, _, _ = client.decide_watch(
            frame=frame, condition="Ready", auto_action="Click Skip Ad", candidates=cands
        )
        assert trig and t_prob > 0.9 and w_cand is not None and w_cand.cid == "c0"

        addr, comp, intent, _, _ = client.decide_speech(transcript="Skip the ad")
        assert addr > 0.9 and comp > 0.9 and intent == "click_ui"

        annoy, s_cand, s_conf, s_risk, _ = client.decide_sweep(frame=frame, candidates=cands)
        assert annoy > 0.9 and s_cand is not None and s_cand.cid == "c0" and s_conf > 0.9 and s_risk < 0.2

        chg, val, cat, _, _ = client.decide_slide(curr_frame=frame, prev_frame=frame)
        assert chg > 0.9 and val > 0.9 and cat == "slide"

        req_body = {
            "model": "valen-decision",
            "input": [{"role": "user", "content": [{"type": "input_text", "text": "test"}]}],
            "questions": [
                {"name": "addressed", "type": "predicate", "instructions": "addressed?"},
                {
                    "name": "target",
                    "type": "choice",
                    "instructions": "pick",
                    "choices": [{"value": "NONE"}, {"value": "c0"}],
                },
            ],
        }
        sys_body, _meta = decisions_to_systemone(req_body, upstream_model="APUS-Reflex2.1")
        assert sys_body["questions"]["addressed"]["type"] == "noul"

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{b_port}/v1/decisions",
            data=json.dumps(req_body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=5) as resp:
            out = json.loads(resp.read())
        assert out["answers"][0]["probability"] > 0.9
        assert out["answers"][1]["choice"] == "c0"
    finally:
        bridge.shutdown()
        bridge.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_ui_control_center_server_and_token_auth() -> None:
    srv, runtime = create_ui_server(host="127.0.0.1", port=0, auth_token="secret-tok-123", quiet=True)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # Static assets load cleanly
        with opener.open(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert "Reflex Dive" in html and "panel-engines" in html
        with opener.open(f"http://127.0.0.1:{port}/styles.css", timeout=5) as resp:
            css = resp.read().decode("utf-8")
            assert "--bg-canvas" in css and "prefers-reduced-motion" in css

        # Unauthenticated API call rejected (401)
        try:
            opener.open(f"http://127.0.0.1:{port}/api/status", timeout=5)
            raise AssertionError("Expected 401 without token")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        # Authenticated API call returns full hardware & config snapshot
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/status",
            headers={"X-ReflexDive-Token": "secret-tok-123"},
        )
        with opener.open(req, timeout=5) as resp:
            st = json.loads(resp.read())
        assert st["version"] == "0.1.0"
        assert "hardware" in st and "permissions" in st and "config" in st and "providers" in st
        prov_ids = {p["id"] for p in st["providers"]}
        assert {"claude", "codex", "gemini", "mlx", "ollama", "openai"}.issubset(prov_ids)

        provs = discover_available_providers(Config())
        assert len(provs) >= 6
        ol_client = make_client(Config(backend="ollama", ollama_url="http://127.0.0.1:11434"))
        assert isinstance(ol_client, MLXReflexClient)
    finally:
        runtime.stop_all()
        srv.shutdown()
        srv.server_close()


def test_multi_protocol_decision_services_typesafe_google_openai_openrouter() -> None:
    assert detect_remote_protocol("https://api.typesafe.ai/v1", "jev-latest") == "typesafe"
    assert (
        detect_remote_protocol("https://generativelanguage.googleapis.com/v1beta", "gemini-decision-1")
        == "google"
    )
    assert detect_remote_protocol("https://api.openai.com/v1", "gpt-6-luna") == "openai"
    assert detect_remote_protocol("https://openrouter.ai/api/v1", "typesafe/jev-1.14") == "openrouter"
    assert detect_remote_protocol("http://127.0.0.1:8100", "APUS-Reflex2.1") == "apus"

    captured: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    class MultiProtoHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            captured.append((self.path, hdrs, body))
            if self.path == "/v1/decisions" and isinstance(body.get("questions"), list):
                # OpenAI Decisions list-style answers
                reply = {
                    "model": body["model"],
                    "answers": [
                        {"name": "ok", "type": "predicate", "probability": 0.94},
                        {
                            "name": "pick",
                            "type": "choice",
                            "choice": "a",
                            "confidence": 0.91,
                            "probabilities": [
                                {"value": "a", "probability": 0.91},
                                {"value": "b", "probability": 0.09},
                            ],
                        },
                    ],
                }
            else:
                # TypeSafe / Google Decisions / OpenRouter map-style answers
                reply = {
                    "model": body["model"],
                    "answers": {
                        "ok": {"type": "noul", "noul": 0.96},
                        "pick": {
                            "type": "choice",
                            "choice": "a",
                            "confidence": 0.93,
                            "probabilities": {"a": 0.93, "b": 0.07},
                        },
                    },
                }
            raw = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), MultiProtoHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    qs = {
        "ok": {"type": "noul", "instructions": "ready?"},
        "pick": {"type": "choice", "instructions": "pick", "criteria": {"a": "first", "b": "second"}},
    }
    img_url = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="
    try:
        # 1. TypeSafe Jev (assets + TypeSafe-Danger-Zone-Images header)
        ts = ReflexClient(f"http://127.0.0.1:{port}", model="jev-latest", protocol="typesafe", api_key="ts-k")
        r_ts = ts.ask(state={"msg": "hi"}, questions=qs, images=[img_url])
        assert r_ts.prob("ok") == 0.96 and r_ts.choice("pick")[0] == "a"
        path, hdrs, body = captured[-1]
        assert path == "/v1/systemone"
        assert hdrs.get("typesafe-danger-zone-images") == "true"
        assert hdrs.get("authorization") == "Bearer ts-k"
        assert "assets" in body and len(body["assets"]) == 1

        # 2. Google Gemini Decisions API (/v1beta/decisions + x-goog-api-key + multimodal input array)
        gg = ReflexClient(
            f"http://127.0.0.1:{port}", model="gemini-decision-1", protocol="google", api_key="gg-k"
        )
        r_gg = gg.ask(state={"msg": "hi"}, questions=qs, images=[img_url])
        assert r_gg.prob("ok") == 0.96 and r_gg.choice("pick")[0] == "a"
        path, hdrs, body = captured[-1]
        assert path == "/v1beta/decisions"
        assert hdrs.get("x-goog-api-key") == "gg-k"
        assert isinstance(body["input"], list) and body["input"][0]["type"] == "image"

        # 3. OpenAI Decisions API (/v1/decisions + list answers normalization)
        oa = ReflexClient(f"http://127.0.0.1:{port}", model="gpt-6-luna", protocol="openai", api_key="oa-k")
        r_oa = oa.ask(state={"msg": "hi"}, questions=qs, images=[img_url])
        assert r_oa.prob("ok") == 0.94 and r_oa.choice("pick")[0] == "a"
        path, hdrs, body = captured[-1]
        assert path == "/v1/decisions" and isinstance(body["questions"], list)

        # 4. OpenRouter Decisions API (/v1/decisions + state array)
        orr = ReflexClient(
            f"http://127.0.0.1:{port}", model="typesafe/jev-1.14", protocol="openrouter", api_key="or-k"
        )
        r_or = orr.ask(state={"msg": "hi"}, questions=qs, images=[img_url])
        assert r_or.prob("ok") == 0.96
        path, hdrs, body = captured[-1]
        assert path == "/v1/decisions" and isinstance(body["state"], list)
    finally:
        srv.shutdown()
        srv.server_close()


def test_event_bus_emergency_brake_and_privacy_policies() -> None:
    bus = StateEventBus()
    seen: list[ReflexState] = []
    unsub = bus.subscribe_state(lambda ev: seen.append(ev.state))
    try:
        cfg = Config()
        safe_btn = _make_candidate(0, "Pause Video")

        # Engaging physical E-Stop blocks even a 0.01-risk click (fail-closed)
        bus.emit_input(CompanionInput.E_STOP, source="reflex_puck")
        assert bus.brake.is_engaged
        ok, _msg, verdict = execute_safe_click(
            safe_btn, risk_prob=0.01, action_text="Pause", cfg=cfg, dry_run=True, event_bus=bus
        )
        assert not ok and verdict.level == "red" and verdict.hard_guard_triggered
        assert ReflexState.E_STOP in seen

        # Releasing brake allows dry-run execution again
        bus.emit_input(CompanionInput.E_STOP_RELEASE, source="reflex_puck")
        ok2, _msg2, verdict2 = execute_safe_click(
            safe_btn, risk_prob=0.05, action_text="Pause", cfg=cfg, dry_run=True, event_bus=bus
        )
        assert ok2 and verdict2.level == "green"

        # Default privacy guards protect WeChat (READ_ONLY) & 1Password (EXCLUDE)
        wechat_win = WindowInfo(1, 100, "WeChat", "com.tencent.xinWeChat", "Chat", Rect(0, 0, 800, 600))
        pw_win = WindowInfo(2, 101, "1Password", "com.1password.1password", "Vault", Rect(0, 0, 800, 600))
        p_wechat = evaluate_app_policy(wechat_win)
        p_pw = evaluate_app_policy(pw_win)
        assert (
            p_wechat.policy == PrivacyPolicy.READ_ONLY
            and p_wechat.capture_allowed
            and not p_wechat.act_allowed
        )
        assert p_pw.policy == PrivacyPolicy.EXCLUDE and not p_pw.capture_allowed

        ok3, _msg3, verdict3 = execute_safe_click(
            safe_btn,
            risk_prob=0.05,
            action_text="Click chat",
            cfg=cfg,
            dry_run=True,
            event_bus=bus,
            window=wechat_win,
        )
        assert not ok3 and verdict3.level == "red" and verdict3.hard_guard_triggered
    finally:
        unsub()


def test_hardware_tier_recommendations() -> None:
    t8 = recommend_tier_for_hardware(is_apple_silicon=True, memory_gb=8)
    assert t8[0] == "remote_only" and t8[3] is True
    t_intel = recommend_tier_for_hardware(is_apple_silicon=False, memory_gb=32)
    assert t_intel[0] == "remote_only" and t_intel[3] is True
    t16 = recommend_tier_for_hardware(is_apple_silicon=True, memory_gb=16)
    assert t16[0] == "compact_16gb" and t16[3] is False and t16[2] <= 4.0
    t32 = recommend_tier_for_hardware(is_apple_silicon=True, memory_gb=32)
    assert t32[0] == "balanced_24_36gb" and "7B" in t32[1]
    t64 = recommend_tier_for_hardware(is_apple_silicon=True, memory_gb=64)
    assert t64[0] == "full_48gb_plus" and "8bit" in t64[1]


def test_community_yaml_recipe_engine_and_cli(tmp_path: Path, monkeypatch: Any) -> None:
    from reflexdive.cli import build_parser
    from reflexdive.recipes.yaml_loader import (
        find_community_recipe,
        import_community_recipe,
        list_community_recipes,
        parse_recipe_yaml,
        recipe_to_cli_args,
    )

    monkeypatch.setenv("REFLEXDIVE_RECIPES_DIR", str(tmp_path / "user_recipes"))

    # 1. Bundled 4 starter recipes load cleanly
    bundled = list_community_recipes()
    ids = {r.id for r in bundled}
    assert {"restock-watcher", "meeting-slide-notes", "ad-popup-quiet", "ci-build-watcher"}.issubset(ids)

    restock = find_community_recipe("restock-watcher")
    assert restock is not None and restock.kind == "watch" and restock.speak is True
    cli_args = recipe_to_cli_args(restock, window_override="Chrome", once=True)
    assert cli_args[0] == "watch" and "--window" in cli_args and "Chrome" in cli_args and "--once" in cli_args

    # 2. Import custom YAML recipe into user directory
    custom_yaml = """
id: stock-dip-alert
title: 行情异动提醒
description: 盯着监控窗口出现目标价位时语音提醒
kind: watch
until: 价格突破或跌破设定预警线
speak: true
tags: [finance, alert]
"""
    parsed = parse_recipe_yaml(custom_yaml)
    assert parsed.id == "stock-dip-alert" and parsed.tags == ("finance", "alert")

    installed = import_community_recipe(yaml_text=custom_yaml)
    assert Path(installed.source_path).is_file()
    found = find_community_recipe("stock-dip-alert")
    assert found is not None and found.builtin is False

    # 3. CLI parser accepts `rdive recipe list|show|import|run`
    parser = build_parser()
    assert parser.parse_args(["recipe", "list"]).command == "recipe"
    ns_run = parser.parse_args(["recipe", "run", "restock-watcher", "--once"])
    assert ns_run.recipe_action == "run" and ns_run.recipe_id == "restock-watcher" and ns_run.once is True


def test_merge_candidates_does_not_swallow_ocr_inside_large_containers() -> None:
    from reflexdive.mac.ocr import merge_candidates

    # Simulates a Chrome viewport container (`Group`, `LandmarkMain`, `Row`, `Cell`) plus a real button.
    big_group = Candidate(
        "c0", 0, "", "Group", "ax", Rect(0, 87, 1280, 773), Rect(0, 87, 1280, 773), 500, 550
    )
    big_landmark = Candidate(
        "c1", 1, "", "LandmarkMain", "ax", Rect(0, 143, 1280, 717), Rect(0, 143, 1280, 717), 500, 580
    )
    table_cell = Candidate(
        "c2", 2, "", "Cell", "ax", Rect(600, 200, 320, 30), Rect(600, 200, 320, 30), 600, 250
    )
    real_btn = Candidate(
        "c3", 3, "Play", "Button", "ax", Rect(20, 400, 80, 32), Rect(20, 400, 80, 32), 46, 480
    )
    ocr_items = [
        Candidate(
            "ocr0",
            0,
            "Big Buck Bunny",
            "VisibleText",
            "ocr",
            Rect(100, 200, 240, 28),
            Rect(100, 200, 240, 28),
            170,
            248,
        ),
        Candidate(
            "ocr1",
            1,
            "Export",
            "VisibleText",
            "ocr",
            Rect(720, 205, 60, 20),
            Rect(720, 205, 60, 20),
            585,
            250,
        ),
        Candidate(
            "ocr2", 2, "Play", "VisibleText", "ocr", Rect(30, 406, 50, 18), Rect(30, 406, 50, 18), 43, 482
        ),
    ]
    merged = merge_candidates([big_group, big_landmark, table_cell, real_btn], ocr_items)
    labels = [c.label for c in merged]
    # Inner OCR text inside Group/LandmarkMain/Cell must be preserved; OCR inside real Button is deduped.
    assert "Big Buck Bunny" in labels
    assert "Export" in labels
    assert labels.count("Play") == 1


def test_build_candidate_criteria_disambiguates_duplicate_row_buttons() -> None:
    from reflexdive.client.reflex import _build_candidate_criteria

    cands = [
        Candidate(
            "c0", 0, "ORD-9407", "VisibleText", "ocr", Rect(20, 200, 90, 20), Rect(20, 200, 90, 20), 50, 250
        ),
        Candidate(
            "c1", 1, "Berlin", "VisibleText", "ocr", Rect(140, 200, 70, 20), Rect(140, 200, 70, 20), 150, 250
        ),
        Candidate(
            "c2", 2, "Export", "Button", "ax", Rect(680, 198, 60, 24), Rect(680, 198, 60, 24), 680, 250
        ),
        Candidate(
            "c3", 3, "ORD-9415", "VisibleText", "ocr", Rect(20, 260, 90, 20), Rect(20, 260, 90, 20), 50, 320
        ),
        Candidate(
            "c4", 4, "Tokyo", "VisibleText", "ocr", Rect(140, 260, 70, 20), Rect(140, 260, 70, 20), 150, 320
        ),
        Candidate(
            "c5", 5, "Export", "Button", "ax", Rect(680, 258, 60, 24), Rect(680, 258, 60, 24), 680, 320
        ),
        Candidate("c6", 6, "Refresh", "Button", "ax", Rect(20, 40, 70, 24), Rect(20, 40, 70, 24), 45, 50),
    ]
    criteria = _build_candidate_criteria(cands, "None found")
    assert "[row: ORD-9407 | Berlin]" in criteria["c2"]
    assert "[row: ORD-9415 | Tokyo]" in criteria["c5"]
    # Unique buttons should remain concise without extraneous row annotations.
    assert "[row:" not in criteria["c6"]


def test_reflex_client_strict_schema_cache_salt_422_fallback() -> None:
    seen_payloads: list[dict[str, Any]] = []

    class StrictApusHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen_payloads.append(body)
            if "cache_salt" in body:
                raw = json.dumps({"detail": "Invalid request"}).encode()
                self.send_response(422)
            else:
                raw = json.dumps(
                    {
                        "model": body["model"],
                        "answers": {
                            "ok": {
                                "type": "noul",
                                "noul": 0.99,
                                "probabilities": {"false": 0.01, "true": 0.99},
                            }
                        },
                        "usage": {"latency_ms": 62.1},
                    }
                ).encode()
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), StrictApusHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        client = ReflexClient(f"http://127.0.0.1:{port}", model="APUS-Reflex-2.1-Think-S", protocol="apus")
        q = {"ok": {"type": "noul", "instructions": "Is this ready?"}}
        r1 = client.ask(state="ready", questions=q, cache_salt="salt-1")
        assert r1.prob("ok") == 0.99
        assert client._supports_cache_salt is False
        assert (
            len(seen_payloads) == 2
            and "cache_salt" in seen_payloads[0]
            and "cache_salt" not in seen_payloads[1]
        )

        # Subsequent call remembers incompatibility and omits cache_salt directly (1 round-trip).
        r2 = client.ask(state="ready", questions=q, cache_salt="salt-2")
        assert r2.prob("ok") == 0.99
        assert len(seen_payloads) == 3 and "cache_salt" not in seen_payloads[2]
    finally:
        srv.shutdown()
        srv.server_close()
