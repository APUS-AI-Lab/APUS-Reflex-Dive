#!/bin/zsh
set -eu
cd "${0:A:h:h}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1
unset PYTHONPATH
if [[ ! -d "/Applications/Google Chrome.app" && ! -d "$HOME/Applications/Google Chrome.app" ]]; then
  echo '需要先安装 Google Chrome。'
  exit 1
fi
runtime="$PWD/.rail-runtime"
py="$runtime/venv/bin/python"
export REFLEXDIVE_MODELS_DIR="${REFLEXDIVE_MODELS_DIR:-$runtime/models}"
if [[ ! -x "$py" || ! -f "$runtime/requirements.txt" ]] || ! cmp -s rail_demo/requirements.txt "$runtime/requirements.txt"; then
  uvbin="$(command -v uv || true)"
  [[ -x "$uvbin" ]] || uvbin="$HOME/.local/bin/uv"
  if [[ ! -x "$uvbin" ]]; then echo '请先安装 uv，再双击本文件。'; exit 1; fi
  mkdir -p "$runtime"
  if [[ ! -x "$py" ]]; then "$uvbin" venv --python 3.13 "$runtime/venv"; fi
  "$uvbin" pip install --python "$py" -r rail_demo/requirements.txt
  cp rail_demo/requirements.txt "$runtime/requirements.txt"
fi
if ! "$py" -B rail_demo/prepare.py --quick; then
  echo '快速识别暂不可用，尝试本机 Whisper。'
fi
if ! "$py" -B rail_demo/prepare.py && ! "$py" -B -c 'from rail_demo.__main__ import Speech; s=Speech(); s.prepare(); assert s.quick is not None'; then
  echo '语音模型未就绪，可先通过文字操作。'
  [[ "${1:-}" != --check ]] || exit 1
  export RAIL_TEXT_ONLY=1
fi
if [[ "${RAIL_SYSTEM_VOICE:-0}" != 1 && "${RAIL_TEXT_ONLY:-0}" != 1 ]]; then
  if ! "$py" -B -m rail_demo.voice; then
    echo '自然语音未就绪，本次使用 Chrome 本机朗读。'
    export RAIL_SYSTEM_VOICE=1
  fi
fi
if [[ "${1:-}" == --check ]]; then
  exec "$py" -B -c 'from rail_demo.__main__ import Speech, Narrator; s=Speech(); s.prepare(); s.quick or s.engine.ensure_loaded(); voice=Narrator(); print("快速识别已就绪。" if s.quick else "Whisper 已就绪。", "自然语音已载入。" if voice.ready and voice.load() else "当前使用本机系统朗读。")'
fi
exec "$py" -B -m rail_demo
