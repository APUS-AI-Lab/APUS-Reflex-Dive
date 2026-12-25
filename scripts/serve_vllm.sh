#!/usr/bin/env bash
# Start an APUS-Reflex /v1/systemone decision server from a downloaded Hugging Face snapshot.
#
# Supports both official APUS AI Lab checkpoints:
#   1. apus-ailab/APUS-Reflex4-Loop  (Loop Transformer -> served model ID: APUS-Reflex-2.1-Loop)
#   2. apus-ailab/APUS-Reflex2.1     (vLLM single-pass -> served model ID: APUS-Reflex2.1)
#
# Usage:
#   APUS_TOKEN="<secret>" ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --port 8000
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker --gpus '"device=0,1"'
set -euo pipefail

MODEL_DIR=""
VARIANT="auto"
HOST="${REFLEX_HOST:-127.0.0.1}"
PORT="${REFLEX_PORT:-8000}"
GPU_MEM_UTIL="${REFLEX_GPU_MEMORY_UTILIZATION:-0.85}"
USE_DOCKER=0
APPLY_BACKPORT=0
DOCKER_GPUS='"device=0,1"'
DOCKER_IMAGE="apus-reflex21"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: ./scripts/serve_vllm.sh --model-dir <path> [options]

Options:
  --model-dir <path>              Downloaded APUS-Reflex4-Loop or APUS-Reflex2.1 directory (required)
  --variant auto|loop|vllm        Override snapshot auto-detection (default: auto)
  --host <addr>                   Bind address (default: 127.0.0.1)
  --port <port>                   Listen port for /v1/systemone (default: 8000)
  --gpu-memory-utilization <f>    vLLM GPU memory fraction for APUS-Reflex2.1 (default: 0.85)
  --apply-backport                Run third_party/vllm/install_backport.py --apply before vLLM launch
  --docker                        Build & launch APUS-Reflex2.1 via Docker instead of local Python
  --gpus <spec>                   Docker --gpus argument (default: '"device=0,1"')
  --image <name>                  Docker image tag (default: apus-reflex21)
  --dry-run                       Print the resolved launch command without executing it
  -h, --help                      Show this help message

Environment:
  APUS_TOKEN                      Required Bearer token for APUS-Reflex4-Loop (/v1/systemone)
  PYTHON_BIN                      Python executable for APUS-Reflex2.1 vLLM deploy.sh
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --model-dir) MODEL_DIR="${2:-}"; shift 2 ;;
    --variant) VARIANT="${2:-}"; shift 2 ;;
    --host) HOST="${2:-}"; shift 2 ;;
    --port) PORT="${2:-}"; shift 2 ;;
    --gpu-memory-utilization) GPU_MEM_UTIL="${2:-}"; shift 2 ;;
    --apply-backport) APPLY_BACKPORT=1; shift ;;
    --docker) USE_DOCKER=1; shift ;;
    --gpus) DOCKER_GPUS="${2:-}"; shift 2 ;;
    --image) DOCKER_IMAGE="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      if [[ -z "$MODEL_DIR" && "$1" != -* ]]; then
        MODEL_DIR="$1"
        shift
      else
        echo "Unknown option: $1" >&2
        usage >&2
        exit 2
      fi
      ;;
  esac
done

if [[ -z "$MODEL_DIR" ]]; then
  echo "Missing --model-dir. Download a checkpoint first:" >&2
  echo "  hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop" >&2
  echo "  hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1" >&2
  exit 2
fi

if [[ ! -d "$MODEL_DIR" ]]; then
  echo "Model directory not found: $MODEL_DIR" >&2
  exit 1
fi

MODEL_DIR="$(cd "$MODEL_DIR" && pwd -P)"

if [[ ! "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1 || PORT > 65535 )); then
  echo "Invalid port: $PORT" >&2
  exit 2
fi

if [[ "$VARIANT" == "auto" ]]; then
  if [[ -f "$MODEL_DIR/loop_config.json" ]]; then
    VARIANT="loop"
  elif [[ -f "$MODEL_DIR/third_party/vllm/install_backport.py" || -f "$MODEL_DIR/Dockerfile" ]]; then
    VARIANT="vllm"
  elif [[ -f "$MODEL_DIR/deploy.sh" ]]; then
    VARIANT="loop"
  else
    echo "Could not detect APUS-Reflex snapshot layout in $MODEL_DIR (missing deploy.sh / Dockerfile)." >&2
    exit 1
  fi
fi

case "$VARIANT" in
  loop)
    if [[ ! -f "$MODEL_DIR/deploy.sh" ]]; then
      echo "Missing deploy.sh in Loop snapshot: $MODEL_DIR" >&2
      exit 1
    fi
    if [[ -z "${APUS_TOKEN:-}" ]]; then
      echo "Set APUS_TOKEN before starting APUS-Reflex4-Loop (required for Bearer auth on /v1/systemone)." >&2
      exit 1
    fi
    echo "==> Launching APUS-Reflex4-Loop (/v1/systemone, model=APUS-Reflex-2.1-Loop) at http://${HOST}:${PORT}"
    if [[ "$DRY_RUN" -eq 1 ]]; then
      printf 'cd %q && HOST=%q PORT=%q bash deploy.sh\n' "$MODEL_DIR" "$HOST" "$PORT"
      exit 0
    fi
    cd "$MODEL_DIR"
    HOST="$HOST" PORT="$PORT" exec bash deploy.sh
    ;;

  vllm)
    if [[ "$USE_DOCKER" -eq 1 ]]; then
      if [[ ! -f "$MODEL_DIR/Dockerfile" ]]; then
        echo "Missing Dockerfile in vLLM snapshot: $MODEL_DIR" >&2
        exit 1
      fi
      echo "==> Building & running APUS-Reflex2.1 vLLM Docker container at http://${HOST}:${PORT}"
      if [[ "$DRY_RUN" -eq 1 ]]; then
        printf 'docker build -t %q %q\n' "$DOCKER_IMAGE" "$MODEL_DIR"
        printf 'docker run --rm --gpus %s --ipc=host -p %s:%s:8000 -v %q:/model:ro %q\n' \
          "$DOCKER_GPUS" "$HOST" "$PORT" "$MODEL_DIR" "$DOCKER_IMAGE"
        exit 0
      fi
      docker build -t "$DOCKER_IMAGE" "$MODEL_DIR"
      exec docker run --rm --gpus "$DOCKER_GPUS" --ipc=host \
        -p "${HOST}:${PORT}:8000" \
        -v "${MODEL_DIR}:/model:ro" \
        "$DOCKER_IMAGE"
    fi

    if [[ ! -f "$MODEL_DIR/deploy.sh" ]]; then
      echo "Missing deploy.sh in vLLM snapshot: $MODEL_DIR" >&2
      exit 1
    fi
    PY_BIN="${PYTHON_BIN:-$(command -v python || command -v python3 || true)}"
    if [[ -z "$PY_BIN" ]]; then
      echo "Python executable not found. Activate your CUDA/vLLM virtual environment or set PYTHON_BIN." >&2
      exit 1
    fi
    echo "==> Launching APUS-Reflex2.1 vLLM server (/v1/systemone, model=APUS-Reflex2.1) at http://${HOST}:${PORT}"
    if [[ "$DRY_RUN" -eq 1 ]]; then
      if [[ "$APPLY_BACKPORT" -eq 1 ]]; then
        printf 'cd %q && %q third_party/vllm/install_backport.py --apply\n' "$MODEL_DIR" "$PY_BIN"
      fi
      printf 'cd %q && PYTHON_BIN=%q bash deploy.sh --host %q --port %q --gpu-memory-utilization %q\n' \
        "$MODEL_DIR" "$PY_BIN" "$HOST" "$PORT" "$GPU_MEM_UTIL"
      exit 0
    fi
    cd "$MODEL_DIR"
    if [[ "$APPLY_BACKPORT" -eq 1 ]]; then
      "$PY_BIN" third_party/vllm/install_backport.py --apply
    fi
    PYTHON_BIN="$PY_BIN" exec bash deploy.sh \
      --host "$HOST" \
      --port "$PORT" \
      --gpu-memory-utilization "$GPU_MEM_UTIL"
    ;;

  *)
    echo "Unsupported --variant: $VARIANT (expected auto, loop, or vllm)" >&2
    exit 2
    ;;
esac
