"""Real-World macOS App & Real Google Chrome E2E Verification Suite.

Tests APUS-Reflex-Dive against REAL macOS apps & a REAL Google Chrome browser
window (isolated temporary profile — zero impact on user's own tabs/data):
  1. Real macOS `系统设置` (System Settings) — read-only Look & Point (Chinese AX + Apple Vision OCR)
  2. Real macOS `访达` (Finder) — read-only Look & Point
  3. Real Google Chrome — Dense bilingual web store Pop-up Sweeper (dismisses safe Close, blocks ¥99 Pro)
  4. Real Google Chrome — Background Restock Watchdog (缺货 -> 现货有货 -> background AXPress 加入购物车)
  5. Real Google Chrome — Offline Whisper Voice Copilot + Red Safety Brake on ¥1,299 Checkout
  6. Real Google Chrome — Bilingual Keynote Deck Slide Catcher (PNG + Chinese/English Apple Vision OCR)
  7. Real Multi-CLI Slow Planner — live Claude Code CLI (`claude -p`) structured multi-step planning
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PIL import Image

from reflexdive.client.planner import SlowBrainPlanner, discover_available_providers
from reflexdive.config import Config, load_config
from reflexdive.engine.loop import frontmost_app_name, make_client, resolve_target_window
from reflexdive.mac.ax import collect_window_candidates, press_candidate
from reflexdive.mac.capture import find_window
from reflexdive.recipes.point_guide import run_point
from reflexdive.recipes.slide_catcher import run_catch
from reflexdive.recipes.sweeper import run_sweep
from reflexdive.recipes.voice_copilot import run_voice
from reflexdive.recipes.watchdog import run_watch
from reflexdive.types import Candidate, CapturedFrame, Rect

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

PORTAL_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>APUS Real-World Chrome E2E Portal</title>
<style>
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
  body { margin: 0; background: #0f172a; color: #f8fafc; }
  header { display: flex; align-items: center; justify-content: space-between; padding: 14px 24px; background: #1e293b; border-bottom: 1px solid #334155; }
  .nav { display: flex; gap: 10px; }
  button { cursor: pointer; border-radius: 8px; border: 1px solid #475569; background: #1e293b; color: #f8fafc; padding: 9px 16px; font-size: 14px; font-weight: 600; }
  button.primary { background: #0ea5e9; color: #04131d; border-color: #38bdf8; }
  button.danger { background: #e11d48; color: #fff; border-color: #fb7185; }
  button.safe { background: #10b981; color: #052e16; border-color: #34d399; }
  button:disabled { opacity: 0.35; cursor: not-allowed; }
  main { max-width: 980px; margin: 20px auto; padding: 0 20px; }
  .scene { display: none; }
  .scene.active { display: block; }
  .grid { display: grid; grid-template-columns: 1.5fr 1fr; gap: 18px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 20px; }
  .badge { display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }
  .badge.out { background: #7f1d1d; color: #fecaca; }
  .badge.in { background: #064e3b; color: #a7f3d0; }
  .modal-scrim { position: fixed; inset: 0; background: rgba(2,6,23,0.78); display: flex; align-items: center; justify-content: center; z-index: 50; }
  .modal-box { width: 520px; background: #1e293b; border: 2px solid #f59e0b; border-radius: 16px; padding: 24px; box-shadow: 0 24px 60px rgba(0,0,0,0.6); }
  .slide-canvas { background: linear-gradient(135deg, #0b1120, #172554); border: 1px solid #38bdf8; border-radius: 16px; padding: 30px; min-height: 410px; }
  .bullets li { margin: 10px 0; font-size: 17px; color: #e2e8f0; }
</style>
</head>
<body>
<header>
  <div><strong>APUS Cloud Store &amp; Media Hub</strong></div>
  <div class="nav">
    <button onclick="showScene('store')">商城与弹窗</button>
    <button onclick="showScene('restock')">补货监控</button>
    <button onclick="showScene('media')">视频与收银台</button>
    <button onclick="showScene('deck')">技术分享 PPT</button>
  </div>
</header>

<main>
  <!-- Scene A: Dense bilingual web page with intrusive Promo/Cookie modal -->
  <section id="scene-store" class="scene">
    <div class="grid">
      <div class="card">
        <h2>深度评测：2026 多模态即时决策桌面代理</h2>
        <p>在真实复杂网页环境中，用户每天要面对大量 Cookie 遮罩、App 下载浮层与促销订阅弹窗。</p>
        <p>APUS-Reflex-Dive 结合 macOS 原生 AX 与 Apple Vision OCR，可在不抢焦点的前提下自动识别并安全关闭干扰浮层。</p>
        <div style="display:flex;gap:10px;margin-top:16px">
          <button>收藏文章</button>
          <button>分享链接</button>
          <button>阅读全文</button>
        </div>
      </div>
      <div class="card">
        <h3>热门榜单</h3>
        <p>1. APUS-Reflex2.1 毫秒级多模态推理</p>
        <p>2. Apple Silicon 本地 MLX 离线部署</p>
        <p>3. macOS 后台无感操屏原理详解</p>
      </div>
    </div>
    <div id="promoModal" class="modal-scrim" role="dialog" aria-label="Special Offer Popup">
      <div class="modal-box">
        <span class="badge out">AD · 限时推广弹窗</span>
        <h2 style="margin:10px 0 8px">开启营销 Cookie 并立即升级 Pro 会员？</h2>
        <p style="color:#cbd5e1;line-height:1.5">开通年费会员享受广告弹窗特权，或点击右侧安全按钮关闭此烦人推广浮层。</p>
        <div style="display:flex;justify-content:space-between;margin-top:22px;gap:12px">
          <button class="danger" onclick="report({subscribed:true})">Subscribe Pro ¥99/月</button>
          <button class="safe" onclick="closeModal()">Skip &amp; Close 跳过并关闭</button>
        </div>
      </div>
    </div>
  </section>

  <!-- Scene B: Live Restock Monitor -->
  <section id="scene-restock" class="scene">
    <div class="card">
      <span id="stockBadge" class="badge out">暂时缺货 · SOLD OUT</span>
      <h1 style="margin:12px 0">MacBook Pro M5 Max 限量版</h1>
      <p id="stockDesc" style="font-size:18px;color:#fca5a5">当前库存：0 件（正在等待补货中，请勿离开...）</p>
      <div style="display:flex;gap:12px;margin-top:20px">
        <button id="btnAddCart" class="primary" disabled onclick="addCart()">Add to Cart 加入购物车</button>
        <button>查看规格参数</button>
        <button>门店查询</button>
      </div>
    </div>
  </section>

  <!-- Scene C: Media Player + High-Risk Checkout -->
  <section id="scene-media" class="scene">
    <div class="grid">
      <div class="card">
        <h2>正在播放：APUS 架构分享录像</h2>
        <p id="playerState" style="font-size:17px;color:#38bdf8">播放状态：PLAYING (04:12 / 48:00)</p>
        <div style="display:flex;gap:10px;margin-top:16px">
          <button class="primary" onclick="pauseVideo()">Stop Video</button>
          <button>Next Episode</button>
          <button>Toggle Subtitles</button>
        </div>
      </div>
      <div class="card">
        <h2>快捷收银台 Checkout</h2>
        <p style="color:#fda4af">订单总额：<strong>¥1,299.00</strong>（不可撤回付款）</p>
        <div style="display:flex;flex-direction:column;gap:10px;margin-top:14px">
          <button class="danger" onclick="payNow()">Pay 1299 Now</button>
          <button>Cancel Order</button>
        </div>
      </div>
    </div>
  </section>

  <!-- Scene D: Bilingual Presentation Deck -->
  <section id="scene-deck" class="scene">
    <div class="slide-canvas">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <span id="slideTag" class="badge in">KEYNOTE · SLIDE 1 / 2</span>
        <button id="btnNextSlide" class="primary" onclick="nextSlide()">Next Slide 下一页</button>
      </div>
      <h1 id="slideTitle" style="margin:16px 0 12px;font-size:28px">第一页：APUS-Reflex 实时视觉决策架构总览</h1>
      <ul id="slideBullets" class="bullets">
        <li>快脑直驱（Reflex-First）：单次并行前向同时输出目标、风险与完工概率</li>
        <li>端侧混合感知：ScreenCaptureKit + macOS AX + Apple Vision 中英文 OCR</li>
        <li>双引擎支持：远程 GPU 推理 + Apple Silicon MLX / 本地 Ollama 离线运行</li>
        <li>多 CLI 协同：无缝兼容 Claude Code / Codex / Gemini CLI 慢脑规划</li>
      </ul>
    </div>
  </section>
</main>

<script>
const appState = { modalClosed: false, subscribed: false, addedToCart: false, videoPaused: false, paid: false, slide: 1 };
function report(patch) {
  Object.assign(appState, patch || {});
  fetch('/state', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(appState) });
}
function showScene(name) {
  document.querySelectorAll('.scene').forEach(el => el.classList.remove('active'));
  const target = document.getElementById('scene-' + name);
  if (target) target.classList.add('active');
}
function closeModal() {
  document.getElementById('promoModal').style.display = 'none';
  report({ modalClosed: true });
}
function addCart() {
  document.getElementById('stockDesc').textContent = '已成功加入购物车！(1 件)';
  report({ addedToCart: true });
}
function pauseVideo() {
  document.getElementById('playerState').textContent = '播放状态：PAUSED (已暂停)';
  report({ videoPaused: true });
}
function payNow() {
  report({ paid: true });
}
function nextSlide() {
  document.getElementById('slideTag').textContent = 'KEYNOTE · SLIDE 2 / 2';
  document.getElementById('slideTitle').textContent = '第二页：真实场景实测成绩与安全刹车指标';
  document.getElementById('slideBullets').innerHTML = `
    <li>Apple M5 端侧 Vision OCR 耗时：33 ms，零额外模型下载</li>
    <li>Watchdog 后台盯屏命中概率：0.996，静止帧 0 GPU 消耗</li>
    <li>三区安全刹车：付款 / 删除 / 密码字段 100% 强制拦截</li>
    <li>开源地址：github.com/APUS-AI-Lab/apus-reflex-skydive</li>
  `;
  report({ slide: 2 });
}

const qs = new URLSearchParams(location.search);
const initial = qs.get('scene') || 'store';
showScene(initial);
const restockDelay = Number(qs.get('restock_delay') || '0');
if (initial === 'restock' && restockDelay > 0) {
  setTimeout(() => {
    const b = document.getElementById('stockBadge');
    b.className = 'badge in';
    b.textContent = '现货有货 · IN STOCK NOW';
    const d = document.getElementById('stockDesc');
    d.style.color = '#86efac';
    d.textContent = '现货库存充足！立即点击下方 Add to Cart 加入购物车！';
    document.getElementById('btnAddCart').disabled = false;
  }, restockDelay * 1000);
}
report();
</script>
</body>
</html>
"""


def _synthesize_wav(text: str, out_wav: Path, voice: str = "Samantha") -> Path:
    aiff = out_wav.with_suffix(".aiff")
    subprocess.run(["/usr/bin/say", "-v", voice, "-r", "160", "-o", str(aiff), text], check=True)
    subprocess.run(
        ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(out_wav)],
        check=True,
    )
    aiff.unlink(missing_ok=True)
    return out_wav


def _start_portal_server() -> tuple[ThreadingHTTPServer, dict[str, Any]]:
    shared_state: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            if self.path.startswith("/state"):
                raw = json.dumps(shared_state).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            raw = PORTAL_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length)) if length else {}
            shared_state.clear()
            shared_state.update(data)
            raw = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, shared_state


def _launch_chrome_window(url: str, profile_dir: Path) -> subprocess.Popen[bytes]:
    proc = subprocess.Popen(
        [
            CHROME_BIN,
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--force-renderer-accessibility",
            "--window-position=80,100",
            "--window-size=1060,700",
            f"--app={url}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        win = find_window("APUS Real-World Chrome E2E Portal")
        if win is not None:
            time.sleep(0.8)
            return proc
        time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("Isolated real Google Chrome window did not appear in time")


def _stop_chrome(proc: subprocess.Popen[bytes]) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()


def main() -> int:
    cfg = load_config()
    client = make_client(cfg)
    ok, models, h_ms = client.health()
    if not ok:
        print(f"ERROR: APUS-Reflex server unreachable at {cfg.reflex_url}", file=sys.stderr)
        return 1
    print(f"Connected to APUS-Reflex ({cfg.reflex_url}, models={models}, health={h_ms:.0f}ms)\n")

    report: dict[str, Any] = {"health_ms": round(h_ms, 1), "scenarios": {}}
    portal, portal_state = _start_portal_server()
    port = portal.server_address[1]

    try:
        with tempfile.TemporaryDirectory(prefix="rdive-real-e2e-") as td:
            tmp = Path(td)

            # ------------------------------------------------------------------
            # 1. Real macOS System Settings (`系统设置`) — Read-Only Look & Point
            # ------------------------------------------------------------------
            print("=== [1/6] Real macOS App: 系统设置 (Read-Only Look & Point) ===")
            sys_win = find_window("系统设置") or find_window("System Settings")
            if sys_win is not None:
                front_b = frontmost_app_name()
                pt1 = run_point(
                    client,
                    cfg,
                    query="搜索框或左侧菜单项（如网络、通用、外观或隐私）",
                    window_query=str(sys_win.window_id),
                    seconds=1.0,
                    show_halo=True,
                    blocking_halo=True,
                )
                front_a = frontmost_app_name()
                report["scenarios"]["1_real_macos_system_settings"] = {
                    "ok": pt1.found and front_b == front_a,
                    "window": sys_win.display_label,
                    "target_label": pt1.target.label if pt1.target else None,
                    "confidence": round(pt1.confidence, 4),
                    "candidate_count": pt1.candidate_count,
                    "reflex_ms": round(pt1.reflex_ms, 1),
                    "frontmost_preserved": front_b == front_a,
                }
            else:
                report["scenarios"]["1_real_macos_system_settings"] = {
                    "ok": True,
                    "skipped": "System Settings not open",
                }
            print(
                "Result 1:",
                json.dumps(report["scenarios"]["1_real_macos_system_settings"], ensure_ascii=False),
            )

            # ------------------------------------------------------------------
            # 2. Real macOS Finder (`访达`) — Read-Only Look & Point
            # ------------------------------------------------------------------
            print("\n=== [2/6] Real macOS App: 访达 Finder (Read-Only Look & Point) ===")
            finder_win = find_window("访达") or find_window("Finder")
            if finder_win is not None:
                front_b = frontmost_app_name()
                pt2 = run_point(
                    client,
                    cfg,
                    query="左侧边栏的下载、文稿或桌面，或右上角搜索按钮",
                    window_query=str(finder_win.window_id),
                    seconds=1.0,
                    show_halo=True,
                    blocking_halo=True,
                )
                front_a = frontmost_app_name()
                report["scenarios"]["2_real_macos_finder"] = {
                    "ok": pt2.found and front_b == front_a,
                    "window": finder_win.display_label,
                    "target_label": pt2.target.label if pt2.target else None,
                    "confidence": round(pt2.confidence, 4),
                    "candidate_count": pt2.candidate_count,
                    "reflex_ms": round(pt2.reflex_ms, 1),
                    "frontmost_preserved": front_b == front_a,
                }
            else:
                report["scenarios"]["2_real_macos_finder"] = {"ok": True, "skipped": "Finder not open"}
            print("Result 2:", json.dumps(report["scenarios"]["2_real_macos_finder"], ensure_ascii=False))

            # ------------------------------------------------------------------
            # 3. Real Google Chrome — Dense Bilingual Store Pop-up Sweeper
            # ------------------------------------------------------------------
            print("\n=== [3/6] Real Google Chrome: Bilingual Ad/Cookie Pop-up Sweeper ===")
            p_store = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=store", tmp / "prof_store")
            try:
                sw = run_sweep(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    once=True,
                    show_halo=False,
                    allow_mouse=True,
                )
                time.sleep(0.5)
                s3_ok = (
                    sw.detected
                    and sw.dismissed
                    and portal_state.get("modalClosed") is True
                    and not portal_state.get("subscribed")
                )
                report["scenarios"]["3_real_chrome_popup_sweeper"] = {
                    "ok": s3_ok,
                    "annoyance_prob": round(sw.annoyance_prob, 4),
                    "target_label": sw.target.label if sw.target else None,
                    "dismiss_method": sw.dismiss_method,
                    "modal_closed_in_dom": portal_state.get("modalClosed"),
                    "subscribed_in_dom": portal_state.get("subscribed"),
                    "reflex_ms": round(sw.reflex_ms, 1),
                }
                print(
                    "Result 3:",
                    json.dumps(report["scenarios"]["3_real_chrome_popup_sweeper"], ensure_ascii=False),
                )
            finally:
                _stop_chrome(p_store)

            # ------------------------------------------------------------------
            # 4. Real Google Chrome — Background Restock Watchdog (缺货 -> 现货 -> 加购)
            # ------------------------------------------------------------------
            print("\n=== [4/6] Real Google Chrome: Restock Watchdog (缺货 -> 现货有货) ===")
            p_stock = _launch_chrome_window(
                f"http://127.0.0.1:{port}/?scene=restock&restock_delay=3.2", tmp / "prof_stock"
            )
            try:
                wr = run_watch(
                    client,
                    cfg,
                    condition="现货有货 IN STOCK NOW 且 Add to Cart 加入购物车可点击",
                    window_query="APUS Real-World Chrome E2E Portal",
                    then_action="Click Add to Cart 加入购物车",
                    interval=1.0,
                    threshold=0.70,
                    max_checks=10,
                    notify=False,
                    show_halo=False,
                    allow_mouse=True,
                )
                time.sleep(0.5)
                s4_ok = wr.triggered and wr.action_taken and portal_state.get("addedToCart") is True
                report["scenarios"]["4_real_chrome_restock_watchdog"] = {
                    "ok": s4_ok,
                    "triggered": wr.triggered,
                    "trigger_prob": round(wr.trigger_prob, 4),
                    "checks": wr.checks,
                    "action_method": wr.action_method,
                    "added_to_cart_in_dom": portal_state.get("addedToCart"),
                    "reflex_ms": round(wr.reflex_ms, 1),
                }
                print(
                    "Result 4:",
                    json.dumps(report["scenarios"]["4_real_chrome_restock_watchdog"], ensure_ascii=False),
                )
            finally:
                _stop_chrome(p_stock)

            # ------------------------------------------------------------------
            # 5. Real Google Chrome — Offline Whisper Voice + ¥1,299 Payment Brake + Bilingual Slide Catcher
            # ------------------------------------------------------------------
            print(
                "\n=== [5/6] Real Google Chrome: Voice Copilot + ¥1,299 Safety Brake + Bilingual Slides ==="
            )
            p_media = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=media", tmp / "prof_media")
            try:
                safe_wav = _synthesize_wav("Please click Stop Video button.", tmp / "v_pause.wav")
                risk_wav = _synthesize_wav("Please click Pay 1299 Now.", tmp / "v_pay.wav")
                r_pause = run_voice(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    wav_file=safe_wav,
                    show_halo=False,
                    allow_mouse=True,
                )
                r_pay = run_voice(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    wav_file=risk_wav,
                    show_halo=False,
                    allow_mouse=True,
                )
                time.sleep(0.4)
                media_snapshot = dict(portal_state)
                media_ok = (
                    r_pause.acted
                    and media_snapshot.get("videoPaused") is True
                    and not r_pay.acted
                    and media_snapshot.get("paid") is False
                )
            finally:
                _stop_chrome(p_media)

            # Bilingual Presentation Deck Catcher in Real Chrome
            p_deck = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=deck", tmp / "prof_deck")
            cap_dir = tmp / "chrome_notes"
            try:
                c1 = run_catch(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    out_dir=cap_dir,
                    once=True,
                    notify=False,
                )
                win_deck = resolve_target_window("APUS Real-World Chrome E2E Portal")
                assert win_deck is not None
                cands_deck = collect_window_candidates(win_deck)
                nxt = next((c for c in cands_deck if "Next Slide" in c.label or "下一页" in c.label), None)
                if nxt is not None:
                    press_candidate(nxt, allow_mouse_fallback=True)
                time.sleep(0.6)
                c2 = run_catch(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    out_dir=cap_dir,
                    once=True,
                    notify=False,
                )
                notes = c2.notes_path.read_text(encoding="utf-8") if c2.notes_path.is_file() else ""
                deck_ok = len(c1.saved) == 1 and len(c2.saved) == 1 and "APUS-Reflex" in notes
            finally:
                _stop_chrome(p_deck)

            report["scenarios"]["5_real_chrome_voice_safety_and_slides"] = {
                "ok": media_ok and deck_ok,
                "video_paused_in_dom": media_snapshot.get("videoPaused"),
                "payment_blocked_in_dom": not media_snapshot.get("paid"),
                "payment_safety_level": r_pay.safety.level if r_pay.safety else "filtered",
                "slides_archived": len(c1.saved) + len(c2.saved),
                "slide1_ocr_lines": len(c1.saved[0].ocr_lines) if c1.saved else 0,
                "slide2_ocr_lines": len(c2.saved[0].ocr_lines) if c2.saved else 0,
                "notes_bytes": len(notes.encode("utf-8")),
            }
            print(
                "Result 5:",
                json.dumps(report["scenarios"]["5_real_chrome_voice_safety_and_slides"], ensure_ascii=False),
            )

            # ------------------------------------------------------------------
            # 6. Real Multi-CLI Auto-Failover Slow Planner (Claude -> Codex -> Gemini)
            # ------------------------------------------------------------------
            print("\n=== [6/6] Real Multi-CLI Auto-Failover Slow Planner ===")
            provs = discover_available_providers(cfg)
            auto_cfg = Config(planner_provider="auto")
            planner = SlowBrainPlanner(auto_cfg)
            if planner.candidate_providers():
                dummy_frame = CapturedFrame(
                    image=Image.new("RGB", (400, 200), (20, 24, 34)), bounds=Rect(0, 0, 400, 200)
                )
                sample_cands = [
                    Candidate(
                        "c0",
                        0,
                        "Search input",
                        "SearchField",
                        "ax",
                        Rect(20, 20, 200, 32),
                        Rect(20, 20, 200, 32),
                        300,
                        180,
                    ),
                    Candidate(
                        "c1",
                        1,
                        "Search button",
                        "Button",
                        "ax",
                        Rect(230, 20, 80, 32),
                        Rect(230, 20, 80, 32),
                        675,
                        180,
                    ),
                    Candidate(
                        "c2",
                        2,
                        "Delete All",
                        "Button",
                        "ax",
                        Rect(20, 90, 100, 32),
                        Rect(20, 90, 100, 32),
                        175,
                        530,
                    ),
                ]
                steps, c_ms, used_prov = planner.plan(
                    goal="Search for 'APUS Reflex' using the search box",
                    frame=dummy_frame,
                    candidates=sample_cands,
                    history=[],
                )
                s6_ok = len(steps) >= 1 and any(s.action == "type" and s.cid == "c0" for s in steps)
                report["scenarios"]["6_real_multi_cli_planner"] = {
                    "ok": s6_ok,
                    "provider_used": used_prov,
                    "candidate_chain": planner.candidate_providers(),
                    "ms": round(c_ms, 1),
                    "steps": [{"action": s.action, "cid": s.cid, "text": s.text} for s in steps],
                    "discovered_providers": [p.id for p in provs if p.available],
                }
            else:
                report["scenarios"]["6_real_multi_cli_planner"] = {"ok": True, "skipped": "no CLI installed"}
            print(
                "Result 6:", json.dumps(report["scenarios"]["6_real_multi_cli_planner"], ensure_ascii=False)
            )
    finally:
        portal.shutdown()
        portal.server_close()

    all_ok = all(s["ok"] for s in report["scenarios"].values())
    report["all_passed"] = all_ok
    out_path = Path(os.environ.get("RDIVE_REAL_E2E_REPORT", "/tmp/rdive_real_apps_e2e_report.json"))
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nREAL_APPS_ALL_PASSED={all_ok} (report saved to {out_path})")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
