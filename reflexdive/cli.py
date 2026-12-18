"""CLI entrypoint for `rdive` (APUS-Reflex-Dive)."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
from contextlib import nullcontext, redirect_stdout
from dataclasses import replace
from pathlib import Path

from . import __version__
from .audio.stt import find_local_model_dir
from .client.bridge import serve_bridge
from .client.mlx_local import MLXReflexClient, detect_apple_silicon_profile
from .client.planner import discover_available_providers, preferred_provider
from .config import (
    Config,
    config_path,
    display_endpoint,
    load_config,
    load_stored_config,
    render_config_toml,
    same_origin,
    save_config,
    write_default_config,
)
from .engine.loop import make_client
from .engine.session import TaskSession
from .mac.ax import is_trusted as ax_is_trusted
from .mac.capture import list_windows, screen_recording_granted
from .recipes.dual_brain import run_do
from .recipes.point_guide import run_point
from .recipes.slide_catcher import run_catch
from .recipes.sweeper import run_sweep
from .recipes.voice_copilot import run_voice
from .recipes.watchdog import run_watch
from .recipes.yaml_loader import (
    find_community_recipe,
    import_community_recipe,
    list_community_recipes,
    recipe_to_cli_args,
)


def _apply_common_overrides(cfg: Config, args: argparse.Namespace) -> Config:
    if getattr(args, "backend", None):
        cfg.backend = args.backend
    if getattr(args, "url", None):
        # The one-off destination needs its own explicit --api-key.
        if not same_origin(cfg.reflex_url, args.url):
            cfg.api_key = None
        cfg.reflex_url = args.url
    if getattr(args, "model", None):
        cfg.reflex_model = args.model
    if getattr(args, "api_key", None):
        cfg.api_key = args.api_key
    if getattr(args, "mlx_url", None):
        cfg.mlx_url = args.mlx_url
    if getattr(args, "mlx_model", None):
        cfg.mlx_model = args.mlx_model
    if getattr(args, "no_som", False):
        cfg.draw_som_tags = False
    if getattr(args, "no_ocr", False):
        cfg.use_ocr = False
    return cfg


def _cmd_doctor(cfg: Config) -> int:
    print(f"APUS-Reflex-Dive v{__version__}")
    print(f"  Active Backend : {cfg.backend}")
    print(f"  Remote Endpoint: {display_endpoint(cfg.reflex_url)} (model={cfg.reflex_model})")

    client = make_client(cfg)
    ok, models, ms = client.health()
    if ok:
        print(f"  Active Engine  : OK ({ms:.0f} ms, models={models})")
    else:
        print("  Active Engine  : UNREACHABLE (start SSH tunnel, configure remote URL, or enable MLX)")

    prof = detect_apple_silicon_profile()
    mlx_status = (
        f"Apple Silicon ({prof.chip}, {prof.memory_gb} GB) | "
        f"mlx-vlm={'installed' if prof.mlx_vlm_installed else 'not installed'} | "
        f"recommended={prof.recommended_model}"
        if prof.is_apple_silicon
        else f"Non-Apple-Silicon ({prof.chip})"
    )
    print(f"  Local MLX      : {mlx_status}")

    providers = discover_available_providers(cfg)
    selected = cfg.planner_provider
    preferred = preferred_provider(cfg, providers)
    choice = preferred if selected == "auto" else selected
    available = {p.id for p in providers if p.available}
    unavailable = selected not in ("none", "auto") and selected not in available
    if selected == "none":
        summary = "disabled"
    elif selected == "auto":
        summary = f"auto, preferred {preferred}" if preferred else "auto, no candidates detected"
    else:
        summary = f"selected {selected}"
    if choice and choice != "none" and choice not in available:
        summary += " (unavailable)"
    executables = ", ".join(p.id for p in providers if p.kind == "cli" and p.available)
    print(f"  Slow Planner   : {summary}")
    print(f"  Planner CLIs   : {executables or 'none on PATH'} (login not checked)")
    services = ", ".join(p.name for p in providers if p.kind != "cli" and p.available)
    if services:
        print(f"  Planner services: {services} (detected or configured, authentication not checked)")

    sr = screen_recording_granted()
    ax = ax_is_trusted()
    print(
        f"  Screen Record  : {'OK' if sr else 'MISSING (grant in System Settings > Privacy, then quit & reopen; after ad-hoc rebuild run: tccutil reset ScreenCapture ai.apus.reflexdive)'}"
    )
    print(f"  Accessibility  : {'OK' if ax else 'MISSING (grant in System Settings > Privacy)'}")

    try:
        import Vision  # noqa: F401

        vision_ok = True
    except Exception:
        vision_ok = False
    print(f"  Apple Vision   : {'OK (native OCR ready)' if vision_ok else 'UNAVAILABLE'}")

    stt_dir = find_local_model_dir(cfg.speech_model)
    if stt_dir:
        print(f"  Local Whisper  : OK ({stt_dir})")
    else:
        print(f"  Local Whisper  : NOT FOUND ({cfg.speech_model})")

    return 0 if (ok and sr and ax and not unavailable) else 1


def _cmd_windows() -> int:
    wins = list_windows(include_untitled=False)
    if not wins:
        print("No visible macOS windows found (check Screen Recording permission).")
        return 1
    print(f"{'ID':>7}  {'SIZE':>11}  {'APP':<22}  TITLE")
    print("-" * 78)
    for w in wins:
        size = f"{int(w.bounds.w)}x{int(w.bounds.h)}"
        app = w.app_name[:22]
        title = w.title[:48]
        print(f"{w.window_id:>7}  {size:>11}  {app:<22}  {title}")
    return 0


def _cmd_config(cfg: Config, args: argparse.Namespace) -> int:
    action = args.config_action
    if action == "show":
        print(f"# File: {config_path()}")
        public = replace(
            cfg,
            api_key="<redacted>" if cfg.api_key else None,
            planner_api_key="<redacted>" if cfg.planner_api_key else None,
            reflex_url=display_endpoint(cfg.reflex_url),
            planner_url=display_endpoint(cfg.planner_url),
            mlx_url=display_endpoint(cfg.mlx_url),
            ollama_url=display_endpoint(cfg.ollama_url),
        )
        print(render_config_toml(public))
        return 0
    if action == "use":
        cfg.backend = args.target_backend
        path = save_config(cfg)
        print(f"Switched active backend to {cfg.backend!r} ({path})")
        return 0
    if action == "set":
        changed = False
        explicit_keys = set()
        if args.remote_url is not None:
            cfg.reflex_url = args.remote_url
            changed = True
        if args.remote_model is not None:
            cfg.reflex_model = args.remote_model
            changed = True
        if args.remote_protocol is not None:
            cfg.remote_protocol = args.remote_protocol
            changed = True
        if args.remote_key is not None:
            cfg.api_key = args.remote_key or None
            explicit_keys.add("api_key")
            changed = True
        if args.set_mlx_url is not None:
            cfg.mlx_url = args.set_mlx_url
            changed = True
        if args.set_mlx_model is not None:
            cfg.mlx_model = args.set_mlx_model
            changed = True
        if args.set_mlx_mode is not None:
            cfg.mlx_mode = args.set_mlx_mode
            changed = True
        if args.set_ollama_url is not None:
            cfg.ollama_url = args.set_ollama_url
            changed = True
        if args.set_ollama_model is not None:
            cfg.ollama_model = args.set_ollama_model
            changed = True
        if args.planner is not None:
            cfg.planner_provider = args.planner
            changed = True
        if args.planner_url is not None:
            cfg.planner_url = args.planner_url
            changed = True
        if args.planner_model is not None:
            cfg.planner_model = args.planner_model
            changed = True
        if args.planner_key is not None:
            cfg.planner_api_key = args.planner_key or None
            explicit_keys.add("planner_api_key")
            changed = True
        if not changed:
            print("No fields provided. Use --help to see configurable flags.")
            return 1
        path = save_config(cfg, explicit_keys=explicit_keys)
        print(f"Updated configuration at {path}")
        return 0
    return 1


def _cmd_mlx(cfg: Config, args: argparse.Namespace) -> int:
    prof = detect_apple_silicon_profile()
    if args.mlx_action == "check":
        print(f"Chip              : {prof.chip}")
        print(f"Apple Silicon     : {prof.is_apple_silicon}")
        print(f"Unified Memory    : {prof.memory_gb} GB")
        print(f"mlx installed     : {prof.mlx_installed}")
        print(f"mlx-vlm installed : {prof.mlx_vlm_installed}")
        print(f"Recommended Model : {prof.recommended_model}")
        print(
            f"Configured MLX URL: {display_endpoint(cfg.mlx_url)} (mode={cfg.mlx_mode}, model={cfg.mlx_model})"
        )
        mlx_client = MLXReflexClient(mlx_url=cfg.mlx_url, model=cfg.mlx_model, mode=cfg.mlx_mode)
        ok, models, ms = mlx_client.health()
        print(f"MLX Backend Ready : {'YES (' + f'{ms:.0f}ms, {models})' if ok else 'NO'}")
        if not ok:
            print("\nTo enable local MLX inference on Apple Silicon:")
            print("  Option A (in-process): uv sync --extra mlx && rdive config use mlx")
            print(
                "  Option B (local server): start mlx_vlm.server / LM Studio MLX on :8080 "
                "&& rdive config use mlx"
            )
        return 0 if ok else 1

    if args.mlx_action == "serve":
        mlx_client = MLXReflexClient(
            mlx_url=cfg.mlx_url,
            model=args.serve_model or cfg.mlx_model,
            mode=args.serve_mode or cfg.mlx_mode,
            max_tokens=cfg.mlx_max_tokens,
        )
        srv = serve_bridge(mlx_client, host=args.host, port=args.port, quiet=args.quiet)
        h, p = srv.server_address[:2]
        print(
            f"[rdive mlx serve] Serving /v1/systemone & /v1/decisions at http://{h}:{p} "
            f"(model={mlx_client.model}, mode={mlx_client.mlx_mode})"
        )
        try:
            srv.serve_forever()
        finally:
            srv.server_close()
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rdive",
        description="APUS-Reflex-Dive — Reflex-First macOS multimodal copilot (Remote APUS-Reflex + Local Apple Silicon MLX).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--backend", choices=["remote", "mlx", "ollama", "auto"], help="Inference backend")
    parser.add_argument("--url", help="Override Remote APUS-Reflex base URL")
    parser.add_argument("--model", help="Override Remote APUS-Reflex model ID")
    parser.add_argument("--api-key", help="Optional Bearer token for remote endpoint")
    parser.add_argument("--mlx-url", help="Override Local MLX OpenAI-compatible URL")
    parser.add_argument("--mlx-model", help="Override Local MLX model ID")
    parser.add_argument("--no-som", action="store_true", help="Disable Set-of-Marks tag drawing")
    parser.add_argument("--no-ocr", action="store_true", help="Disable Apple Vision OCR")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Verify Remote/MLX backend, macOS permissions, OCR, and Whisper")
    sub.add_parser("windows", help="List open macOS windows you can target in the background")
    sub.add_parser("menubar", help="Launch lightweight PyObjC macOS Menu Bar app")

    p_ui = sub.add_parser("ui", help="Launch APUS Reflex Dive Control Center (browser / popover)")
    p_ui.add_argument("--host", default="127.0.0.1")
    p_ui.add_argument("--port", type=int, default=8765)
    p_ui.add_argument("--token", default="", help="Optional per-session auth token")
    p_ui.add_argument("--no-browser", action="store_true", help="Do not auto-open default browser")

    p_init = sub.add_parser("init", help="Write default ~/.reflexdive/config.toml")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config")

    # Config management (Remote & Local MLX)
    p_cfg = sub.add_parser("config", help="Configure Remote APUS-Reflex endpoint, Local MLX, & Planner")
    cfg_sub = p_cfg.add_subparsers(dest="config_action", required=True)
    cfg_sub.add_parser("show", help="Print current configuration")
    p_use = cfg_sub.add_parser("use", help="Switch active inference backend")
    p_use.add_argument("target_backend", choices=["remote", "mlx", "ollama", "auto"])
    p_set = cfg_sub.add_parser(
        "set", help="Update remote/MLX/Ollama/planner settings in ~/.reflexdive/config.toml"
    )
    p_set.add_argument("--remote-url", help="Remote decision endpoint base URL")
    p_set.add_argument("--remote-model", help="Remote decision model ID")
    p_set.add_argument(
        "--remote-protocol",
        choices=["auto", "apus", "typesafe", "google", "openai", "openrouter"],
        help="Remote decision wire protocol",
    )
    p_set.add_argument("--remote-key", help="Remote API key (pass '' to clear)")
    p_set.add_argument("--mlx-url", dest="set_mlx_url", help="Local MLX HTTP endpoint URL")
    p_set.add_argument("--mlx-model", dest="set_mlx_model", help="Local MLX model ID")
    p_set.add_argument("--mlx-mode", dest="set_mlx_mode", choices=["auto", "openai_http", "inprocess"])
    p_set.add_argument(
        "--ollama-url", dest="set_ollama_url", help="Local Ollama URL (default http://127.0.0.1:11434)"
    )
    p_set.add_argument("--ollama-model", dest="set_ollama_model", help="Local Ollama vision model ID")
    p_set.add_argument(
        "--planner", choices=["auto", "claude", "codex", "gemini", "ollama", "mlx", "openai", "none"]
    )
    p_set.add_argument("--planner-url", help="OpenAI-compatible Slow-Brain VLM URL")
    p_set.add_argument("--planner-model", help="Slow-Brain VLM model ID")
    p_set.add_argument("--planner-key", help="Slow-Brain VLM API key")

    # Local Apple Silicon MLX commands
    p_mlx = sub.add_parser("mlx", help="Inspect or serve Apple Silicon Local MLX inference")
    mlx_sub = p_mlx.add_subparsers(dest="mlx_action", required=True)
    mlx_sub.add_parser("check", help="Detect Apple Silicon RAM, MLX packages, and recommended model")
    p_mlx_srv = mlx_sub.add_parser("serve", help="Expose local MLX as /v1/systemone & /v1/decisions")
    p_mlx_srv.add_argument("--host", default="127.0.0.1")
    p_mlx_srv.add_argument("--port", type=int, default=8100)
    p_mlx_srv.add_argument("--model", dest="serve_model", help="Local MLX model ID")
    p_mlx_srv.add_argument("--mode", dest="serve_mode", choices=["auto", "openai_http", "inprocess"])
    p_mlx_srv.add_argument("--quiet", action="store_true")

    # 1. Watchdog
    p_watch = sub.add_parser("watch", help="Watch a background window until a visual condition holds")
    p_watch.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")
    p_watch.add_argument("-u", "--until", required=True, help="Condition to watch for")
    p_watch.add_argument("--then", default="", help="Optional safe click action when triggered")
    p_watch.add_argument("--interval", type=float, default=1.5, help="Poll interval seconds")
    p_watch.add_argument("--threshold", type=float, default=0.70, help="Trigger probability floor")
    p_watch.add_argument("--once", action="store_true", help="Check once and exit")
    p_watch.add_argument("--speak", action="store_true", help="Speak an alert via macOS say")
    p_watch.add_argument("--no-notify", action="store_true", help="Disable Notification Center alert")
    p_watch.add_argument("--no-halo", action="store_true", help="Disable floating overlay halo")
    p_watch.add_argument("--dry-run", action="store_true", help="Evaluate without clicking")
    p_watch.add_argument("--allow-mouse", action="store_true", help="Allow Quartz click fallback")

    p_watch.add_argument("--verify-file", help="Require a newly written, readable export")
    p_watch.add_argument("--failure-text", default="", help="Stop on this visible failure message")

    # 2. Voice Copilot
    p_voice = sub.add_parser("voice", help="Hands-free voice command -> background click / safety brake")
    p_voice.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")
    p_voice.add_argument("-f", "--file", "--wav", help="Transcribe a 16-bit WAV file instead of microphone")
    p_voice.add_argument("-t", "--text", help="Direct text command (skips microphone & STT)")
    p_voice.add_argument("--loop", action="store_true", help="Keep listening continuously")
    p_voice.add_argument("--point-only", action="store_true", help="Only highlight target without clicking")
    p_voice.add_argument("--no-halo", action="store_true", help="Disable floating overlay halo")
    p_voice.add_argument("--dry-run", action="store_true", help="Evaluate without clicking")
    p_voice.add_argument("--allow-mouse", action="store_true", help="Allow Quartz click fallback")

    # 3. Look & Point
    p_point = sub.add_parser("point", help="Highlight where a UI control is (Look & Point, zero click)")
    p_point.add_argument("query", help="What button/setting/control to locate")
    p_point.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")
    p_point.add_argument("--seconds", type=float, default=4.5, help="Halo display duration")
    p_point.add_argument("--no-halo", action="store_true", help="Print coordinates without overlay")

    # 4. Pop-up Sweeper
    p_sweep = sub.add_parser("sweep", help="Auto-dismiss annoying pop-ups, cookie banners, & Skip Ad")
    p_sweep.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")
    p_sweep.add_argument("--interval", type=float, default=1.5, help="Poll interval seconds")
    p_sweep.add_argument("--once", action="store_true", help="Inspect once and exit")
    p_sweep.add_argument("--no-halo", action="store_true", help="Disable floating overlay halo")
    p_sweep.add_argument("--dry-run", action="store_true", help="Detect without clicking")
    p_sweep.add_argument("--allow-mouse", action="store_true", help="Allow Quartz click fallback")

    # 5. Live Slide & Highlight Catcher
    p_catch = sub.add_parser("catch", help="Auto-capture new slides/diagrams/QR codes into Markdown notes")
    p_catch.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")
    p_catch.add_argument("-o", "--out", default="./captures", help="Output folder for PNGs + notes.md")
    p_catch.add_argument("--focus", default="", help="Optional hint (e.g. 'architecture slides & QR codes')")
    p_catch.add_argument("--interval", type=float, default=2.5, help="Poll interval seconds")
    p_catch.add_argument("--once", action="store_true", help="Check current frame once and exit")
    p_catch.add_argument("--no-notify", action="store_true", help="Disable Notification Center alerts")

    p_catch.add_argument(
        "--max-seconds", type=float, default=0, help="Stop after this duration (0 = unlimited)"
    )

    # 6. Dual-Brain Do (Freefall + Open Skydive unified task runner)
    p_do = sub.add_parser("do", help="Execute a single or multi-step UI goal (Reflex-First + Dual-Brain)")
    p_do.add_argument("goal", help="Natural language UI goal")
    p_do.add_argument("-w", "--window", help="Target window name, title substring, or numeric ID")

    for task_parser in (p_do, p_voice):
        task_parser.add_argument(
            "--max-turns",
            type=int,
            choices=range(1, 17),
            default=4,
            help="Planning budget (default 4, maximum 16)",
        )
        task_parser.add_argument(
            "--force-planner", action="store_true", help="Always consult the configured planner"
        )
        task_parser.add_argument(
            "--json", action="store_true", help="Print one JSON result to stdout, logs to stderr"
        )
        task_parser.add_argument(
            "--foreground",
            action="store_true",
            help="Explicitly authorize mouse and wheel for this selected foreground window",
        )
    p_do.add_argument("--no-halo", action="store_true", help="Disable floating overlay halo")
    p_do.add_argument("--dry-run", action="store_true", help="Plan and safety-check without executing")
    p_do.add_argument("--allow-mouse", action="store_true", help="Allow Quartz click fallback")

    # 7. Protocol bridge
    p_bridge = sub.add_parser("bridge", help="Run local /v1/decisions & /v1/systemone bridge")
    p_bridge.add_argument("--host", default="127.0.0.1")
    p_bridge.add_argument("--port", type=int, default=8787)
    p_bridge.add_argument("--quiet", action="store_true")

    # 8. Community YAML Recipes (`rdive recipe list|show|import|run`)
    p_rec = sub.add_parser("recipe", help="List, import, or launch shareable Community YAML recipes")
    rec_sub = p_rec.add_subparsers(dest="recipe_action", required=True)
    rec_sub.add_parser("list", help="List installed built-in & user YAML recipes")
    p_rshow = rec_sub.add_parser("show", help="Inspect a YAML recipe definition")
    p_rshow.add_argument("recipe_id", help="Recipe slug ID (e.g. restock-watcher)")
    p_rimp = rec_sub.add_parser("import", help="Import a local .yaml recipe into ~/.reflexdive/recipes/")
    p_rimp.add_argument("yaml_path", help="Path to a .yaml recipe file")
    p_rrun = rec_sub.add_parser("run", help="Execute a community YAML recipe")
    p_rrun.add_argument("recipe_id", help="Recipe slug ID")
    p_rrun.add_argument("-w", "--window", help="Override target window")
    p_rrun.add_argument("--once", action="store_true", help="Run a single inspection cycle and exit")

    return parser


def _run_task(args, client, cfg: Config) -> int:
    session = TaskSession(args.max_turns)
    voice = {}
    options = dict(
        window_query=args.window,
        max_turns=args.max_turns,
        show_halo=not args.no_halo,
        dry_run=args.dry_run,
        session=session,
        allow_mouse=args.foreground or args.allow_mouse,
        foreground=args.foreground,
        force_planner=args.force_planner,
        log=print,
    )
    try:
        with redirect_stdout(sys.stderr) if args.json else nullcontext():
            if args.command == "voice":
                turn = run_voice(
                    client,
                    cfg,
                    wav_file=Path(args.file) if args.file else None,
                    text_override=args.text,
                    loop=args.loop,
                    point_only=args.point_only,
                    **options,
                )
                result = turn.task
                voice = {
                    "transcript": turn.transcript,
                    "stt_ms": round(turn.stt_ms),
                    "speech_gate_ms": round(turn.speech_gate_ms),
                }
            else:
                result = run_do(client, cfg, goal=args.goal, **options)
        data = result.public() | voice
    except KeyboardInterrupt:
        session.cancel()
        data = session.snapshot()
    except Exception as exc:
        if not args.json:
            raise
        session.finish("failed", f"{type(exc).__name__}: task failed")
        data = session.snapshot()
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(f"[{args.command}] {data['status']} ({data['turns']}/{session.max_turns}) — {data['notes']}")
    if data["status"] == "cancelled":
        return 130
    return 0 if data["completed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            path = write_default_config(overwrite=args.force)
            print(f"Config ready at {path}")
            return 0
        if args.command == "config" and args.config_action in ("use", "set"):
            return _cmd_config(load_stored_config(), args)
        cfg = _apply_common_overrides(load_config(), args)
        if args.command == "config":
            return _cmd_config(cfg, args)
        if args.command == "mlx":
            return _cmd_mlx(cfg, args)
        if args.command == "menubar":
            from .mac.menubar import run_menubar_app

            return run_menubar_app()
        if args.command == "ui":
            import webbrowser

            from .ui.server import create_ui_server

            token = args.token or secrets.token_urlsafe(32)
            srv, runtime = create_ui_server(
                host=args.host,
                port=args.port,
                auth_token=token,
                quiet=True,
            )
            h, p = srv.server_address[:2]
            suffix = f"/?token={token}"
            url = f"http://{h}:{p}{suffix}"
            print(f"[rdive ui] APUS Reflex Dive Control Center -> {url}", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                srv.serve_forever()
            finally:
                runtime.stop_all()
                srv.server_close()
            return 0
        if args.command == "doctor":
            return _cmd_doctor(cfg)
        if args.command == "windows":
            return _cmd_windows()
        if args.command == "recipe":
            act = args.recipe_action
            if act == "list":
                recipes = list_community_recipes()
                if not recipes:
                    print("No YAML recipes found.")
                    return 0
                print(f"{'ID':<22} {'KIND':<7} {'SOURCE':<9} TITLE")
                print("-" * 76)
                for r in recipes:
                    src = "builtin" if r.builtin else "user"
                    print(f"{r.id:<22} {r.kind:<7} {src:<9} {r.title}")
                return 0
            if act == "show":
                rec = find_community_recipe(args.recipe_id)
                if rec is None:
                    print(f"Recipe not found: {args.recipe_id!r}", file=sys.stderr)
                    return 1
                print(f"id          : {rec.id}")
                print(f"title       : {rec.title}")
                print(f"kind        : {rec.kind}")
                print(f"description : {rec.description}")
                print(f"tags        : {', '.join(rec.tags)}")
                print(f"cli_args    : rdive {' '.join(recipe_to_cli_args(rec))}")
                print(f"source_path : {rec.source_path}")
                return 0
            if act == "import":
                rec = import_community_recipe(source_path=args.yaml_path)
                print(f"Imported recipe {rec.id!r} ({rec.title}) -> {rec.source_path}")
                return 0
            if act == "run":
                rec = find_community_recipe(args.recipe_id)
                if rec is None:
                    print(f"Recipe not found: {args.recipe_id!r}", file=sys.stderr)
                    return 1
                cli_args = recipe_to_cli_args(rec, window_override=args.window, once=args.once)
                return main(cli_args)
            return 1

        client = make_client(cfg)

        if args.command == "watch":
            res = run_watch(
                client,
                cfg,
                condition=args.until,
                verify_file=args.verify_file,
                failure_text=args.failure_text,
                window_query=args.window,
                then_action=args.then,
                interval=args.interval,
                threshold=args.threshold,
                once=args.once,
                notify=not args.no_notify,
                speak=args.speak,
                show_halo=not args.no_halo,
                dry_run=args.dry_run,
                allow_mouse=True if args.allow_mouse else None,
            )
            if res.reason:
                print(f"[watch] {res.reason}")
            if res.failed:
                return 1
            return 0 if res.triggered or not args.once else 2

        if args.command in ("voice", "do"):
            return _run_task(args, client, cfg)

        if args.command == "point":
            res = run_point(
                client,
                cfg,
                query=args.query,
                window_query=args.window,
                seconds=args.seconds,
                show_halo=not args.no_halo,
                blocking_halo=not args.no_halo,
            )
            return 0 if res.found else 1

        if args.command == "sweep":
            run_sweep(
                client,
                cfg,
                window_query=args.window,
                interval=args.interval,
                once=args.once,
                show_halo=not args.no_halo,
                dry_run=args.dry_run,
                allow_mouse=True if args.allow_mouse else None,
            )
            return 0

        if args.command == "catch":
            res = run_catch(
                client,
                cfg,
                window_query=args.window,
                out_dir=args.out,
                focus_hint=args.focus,
                max_seconds=args.max_seconds,
                interval=args.interval,
                once=args.once,
                notify=not args.no_notify,
            )
            print(
                f"[catch] Session summary: {len(res.saved)} capture(s), duplicates={res.skipped_duplicate}, ocr_gaps={res.ocr_gaps} -> {res.notes_path}"
            )
            return 0

        if args.command == "bridge":
            srv = serve_bridge(client, host=args.host, port=args.port, quiet=args.quiet)
            h, p = srv.server_address[:2]
            print(f"[rdive bridge] Listening on http://{h}:{p} -> {cfg.backend} ({client.model})")
            try:
                srv.serve_forever()
            finally:
                srv.server_close()
            return 0
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
