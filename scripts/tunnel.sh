#!/usr/bin/env bash
# Open a persistent local SSH tunnel to your remote APUS-Reflex vLLM server.
# Configure via env vars or pass host/port:
#   REFLEX_SSH_HOST=root@<ip> REFLEX_SSH_PORT=<port> ./scripts/tunnel.sh
set -euo pipefail

SSH_KEY="${REFLEX_SSH_KEY:-$HOME/.ssh/id_ed25519}"
SSH_HOST="${REFLEX_SSH_HOST:-}"
SSH_PORT="${REFLEX_SSH_PORT:-22}"
LOCAL_PORT="${REFLEX_LOCAL_PORT:-8000}"
REMOTE_PORT="${REFLEX_REMOTE_PORT:-8000}"

if [[ -z "$SSH_HOST" ]]; then
  echo "Set REFLEX_SSH_HOST (e.g. REFLEX_SSH_HOST=root@1.2.3.4 REFLEX_SSH_PORT=11168 ./scripts/tunnel.sh)" >&2
  exit 1
fi

echo "Forwarding http://127.0.0.1:${LOCAL_PORT} -> ${SSH_HOST}:${REMOTE_PORT} (ssh port ${SSH_PORT})"
exec ssh -i "$SSH_KEY" -p "$SSH_PORT" \
  -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=20 \
  -o ServerAliveCountMax=3 \
  -N -L "127.0.0.1:${LOCAL_PORT}:127.0.0.1:${REMOTE_PORT}" \
  "$SSH_HOST"
