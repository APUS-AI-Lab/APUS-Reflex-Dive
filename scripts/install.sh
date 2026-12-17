#!/usr/bin/env bash
# APUS-Reflex-Dive One-Click Installer for macOS (Consumer Simple + Pro Developer)
#
# Usage:
#   ./scripts/install.sh                                  # Smart default (auto-detects CLIs & local stack)
#   ./scripts/install.sh --mlx --with-app                 # Apple Silicon offline MLX + Menu Bar App
#   ./scripts/install.sh --planner claude                 # Prefer local Claude Code CLI
#   ./scripts/install.sh --remote-url https://... --api-key ...
set -euo pipefail

REPO_URL="${REFLEXDIVE_REPO_URL:-https://github.com/APUS-AI-Lab/apus-reflex-skydive.git}"
INSTALL_DIR=""
WITH_MLX=0
WITH_VOICE=0
WITH_APP=0
REMOTE_URL=""
REMOTE_MODEL=""
REMOTE_KEY=""
OLLAMA_URL=""
OLLAMA_MODEL=""
BACKEND=""
PLANNER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mlx) WITH_MLX=1; shift ;;
    --voice) WITH_VOICE=1; shift ;;
    --with-app) WITH_APP=1; shift ;;
    --dir) INSTALL_DIR="$2"; shift 2 ;;
    --backend) BACKEND="$2"; shift 2 ;;
    --planner) PLANNER="$2"; shift 2 ;;
    --remote-url) REMOTE_URL="$2"; shift 2 ;;
    --remote-model) REMOTE_MODEL="$2"; shift 2 ;;
    --api-key) REMOTE_KEY="$2"; shift 2 ;;
    --ollama-url) OLLAMA_URL="$2"; shift 2 ;;
    --ollama-model) OLLAMA_MODEL="$2"; shift 2 ;;
    -h|--help)
      cat <<'EOF'
APUS-Reflex-Dive One-Click Installer
  --mlx                   Install Apple Silicon local MLX VLM support (arm64 macOS)
  --voice                 Pre-install offline Whisper voice extra (also installable on-demand inside the app)
  --with-app              Build and install APUS Reflex Dive.app into ~/Applications
  --backend MODE          Set fast backend: remote | mlx | ollama | auto
  --planner PROVIDER      Set slow planner: auto | claude | codex | gemini | ollama | mlx | openai | none
  --remote-url URL        Configure remote APUS-Reflex endpoint URL
  --remote-model ID       Configure remote APUS-Reflex model ID
  --api-key KEY           Configure remote Bearer API key
  --ollama-url URL        Configure local Ollama URL (default http://127.0.0.1:11434)
  --ollama-model ID       Configure local Ollama vision model
  --dir PATH              Custom installation directory
EOF
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

echo "==> Installing APUS-Reflex-Dive..."

# 1. Ensure uv is installed
if ! command -v uv >/dev/null 2>&1; then
  echo "==> Installing uv package manager..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

# 2. Resolve source directory (use current repo if present, else clone)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
if [[ -n "$INSTALL_DIR" ]]; then
  APP_DIR="$INSTALL_DIR"
elif [[ -f "$SCRIPT_DIR/../pyproject.toml" ]] && grep -q 'name = "apus-reflex-dive"' "$SCRIPT_DIR/../pyproject.toml" 2>/dev/null; then
  APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  APP_DIR="$HOME/.local/share/apus-reflex-dive"
fi

if [[ ! -f "$APP_DIR/pyproject.toml" ]]; then
  echo "==> Cloning APUS-Reflex-Dive into $APP_DIR..."
  mkdir -p "$(dirname "$APP_DIR")"
  git clone --depth 1 "$REPO_URL" "$APP_DIR"
fi

# 3. Auto-detect installed local CLIs / Apple Silicon capabilities
DETECTED=()
command -v claude >/dev/null 2>&1 && DETECTED+=("Claude Code CLI")
command -v codex >/dev/null 2>&1 && DETECTED+=("Codex CLI")
command -v gemini >/dev/null 2>&1 && DETECTED+=("Gemini CLI")
command -v ollama >/dev/null 2>&1 && DETECTED+=("Ollama")
if [[ ${#DETECTED[@]} -gt 0 ]]; then
  echo "==> Detected ready local engines: ${DETECTED[*]}"
fi

# 4. Sync lean Python 3.13 environment (voice & MLX are optional and installable on-demand inside the app)
EXTRAS=()
if [[ "$WITH_VOICE" -eq 1 ]]; then
  echo "==> Enabling offline Whisper Voice extra..."
  EXTRAS+=(--extra voice)
fi
if [[ "$WITH_MLX" -eq 1 ]]; then
  if [[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "arm64" ]]; then
    echo "==> Enabling Apple Silicon Local MLX extra..."
    EXTRAS+=(--extra mlx)
  else
    echo "WARN: --mlx requires Apple Silicon macOS (arm64); skipping MLX extra." >&2
  fi
fi

echo "==> Syncing Python runtime & dependencies in $APP_DIR..."
uv sync --project "$APP_DIR" --python 3.13 "${EXTRAS[@]}"

# 5. Link `rdive` CLI into ~/.local/bin
mkdir -p "$HOME/.local/bin"
ln -sf "$APP_DIR/.venv/bin/rdive" "$HOME/.local/bin/rdive"
echo "==> Linked CLI: $HOME/.local/bin/rdive"

# 6. Bootstrap & configure ~/.reflexdive/config.toml
RDIVE="$APP_DIR/.venv/bin/rdive"
"$RDIVE" init >/dev/null

CONFIG_ARGS=()
[[ -n "$REMOTE_URL" ]] && CONFIG_ARGS+=(--remote-url "$REMOTE_URL")
[[ -n "$REMOTE_MODEL" ]] && CONFIG_ARGS+=(--remote-model "$REMOTE_MODEL")
[[ -n "$REMOTE_KEY" ]] && CONFIG_ARGS+=(--remote-key "$REMOTE_KEY")
[[ -n "$OLLAMA_URL" ]] && CONFIG_ARGS+=(--ollama-url "$OLLAMA_URL")
[[ -n "$OLLAMA_MODEL" ]] && CONFIG_ARGS+=(--ollama-model "$OLLAMA_MODEL")
[[ -n "$PLANNER" ]] && CONFIG_ARGS+=(--planner "$PLANNER")
if [[ ${#CONFIG_ARGS[@]} -gt 0 ]]; then
  "$RDIVE" config set "${CONFIG_ARGS[@]}"
fi

if [[ -n "$BACKEND" ]]; then
  "$RDIVE" config use "$BACKEND"
elif [[ "$WITH_MLX" -eq 1 && -z "$REMOTE_URL" ]]; then
  "$RDIVE" config use auto
fi

# 7. Optional native macOS Menu Bar app build
if [[ "$WITH_APP" -eq 1 && "$(uname -s)" == "Darwin" ]]; then
  echo "==> Building APUS Reflex Dive.app (Native Menu Bar Popover)..."
  bash "$APP_DIR/scripts/build_dmg.sh" --app-only
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/APUS Reflex Dive.app"
  cp -R "$APP_DIR/dist/APUS Reflex Dive.app" "$HOME/Applications/APUS Reflex Dive.app"
  echo "==> Installed app: $HOME/Applications/APUS Reflex Dive.app"
fi

echo ""
echo "==> Installation complete! Running diagnostics:"
"$RDIVE" doctor || true

if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
  echo ""
  echo "TIP: Add ~/.local/bin to your shell PATH:"
  echo '  echo '\''export PATH="$HOME/.local/bin:$PATH"'\'' >> ~/.zshrc && source ~/.zshrc'
fi

echo ""
echo "Quick start:"
echo "  rdive ui                              # Open APUS Reflex Dive Control Center"
echo "  rdive config use remote|mlx|ollama|auto"
echo "  rdive config set --planner claude|codex|gemini|ollama|mlx|openai"
echo "  rdive watch -w Chrome -u '有货/通过'   # Background Watchdog"
echo "  rdive point '导出' -w Figma            # Look & Point pulsing reticle"
