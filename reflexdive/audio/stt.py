"""On-device ONNX Whisper speech-to-text + hands-free microphone VAD.

Zero cloud audio upload: runs completely locally via `onnx-asr` + `onnxruntime`
and automatically reuses any existing `whisper-small-quantized` weights on this Mac.
"""

from __future__ import annotations

import os
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16_000


class SpeechError(RuntimeError):
    """Raised when local STT runtime or model weights are unavailable."""


DEFAULT_WHISPER_REPO = "onnx-community/whisper-small"
WHISPER_QUANTIZED_FILES: tuple[tuple[str, str], ...] = (
    ("config.json", "config.json"),
    ("vocab.json", "vocab.json"),
    ("added_tokens.json", "added_tokens.json"),
    ("onnx/encoder_model_quantized.onnx", "encoder_model_quantized.onnx"),
    ("onnx/decoder_model_merged_quantized.onnx", "decoder_model_merged_quantized.onnx"),
)


def candidate_model_dirs(model_folder: str = "whisper-small-quantized") -> list[Path]:
    dirs: list[Path] = []
    env_dir = os.environ.get("REFLEXDIVE_MODELS_DIR")
    if env_dir:
        dirs.append(Path(env_dir).expanduser() / model_folder)
    dirs.append(Path.home() / ".reflexdive" / "models" / model_folder)
    if sys.platform == "darwin":
        dirs.append(Path.home() / "Library" / "Application Support" / "Freefall" / "models" / model_folder)
    return dirs


def _has_quantized_whisper_files(folder: Path) -> bool:
    required = ("config.json", "vocab.json", "encoder_model_quantized.onnx")
    return folder.is_dir() and all((folder / f).is_file() for f in required)


def _has_whisper_ort_files(folder: Path) -> bool:
    return (
        folder.is_dir()
        and (folder / "vocab.json").is_file()
        and (folder / "added_tokens.json").is_file()
        and any(folder.glob("whisper-*_beamsearch*.onnx"))
    )


def find_local_model_dir(model_folder: str = "whisper-small-quantized") -> Path | None:
    """Locate an already-installed quantized Whisper ONNX model folder."""
    for folder in candidate_model_dirs(model_folder):
        if _has_quantized_whisper_files(folder):
            return folder
    # Also detect legacy onnx-asr HuggingFace cache from earlier installs (`whisper-base`).
    if model_folder == "whisper-small-quantized":
        hf_snapshots = (
            Path.home()
            / ".cache"
            / "huggingface"
            / "hub"
            / "models--istupakov--whisper-base-onnx"
            / "snapshots"
        )
        if hf_snapshots.is_dir():
            for snap in sorted(hf_snapshots.iterdir(), reverse=True):
                if _has_whisper_ort_files(snap):
                    return snap
    return None


def download_local_whisper_model(
    model_folder: str = "whisper-small-quantized",
    target_dir: Path | None = None,
    *,
    repo_id: str = DEFAULT_WHISPER_REPO,
    timeout: float = 120.0,
) -> Path:
    """Download quantized Whisper ONNX weights directly into the persistent local models dir."""
    import shutil
    import urllib.request

    dest = target_dir or candidate_model_dirs(model_folder)[0]
    dest.mkdir(parents=True, exist_ok=True)
    endpoint = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    for remote_rel, local_name in WHISPER_QUANTIZED_FILES:
        final_path = dest / local_name
        if final_path.is_file() and final_path.stat().st_size > 0:
            continue
        url = f"{endpoint}/{repo_id}/resolve/main/{remote_rel}"
        req = urllib.request.Request(url, headers={"User-Agent": "APUS-Reflex-Dive/0.1"})
        tmp_path = dest / f".{local_name}.part"
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as out:
                shutil.copyfileobj(resp, out, length=256 * 1024)
            if tmp_path.stat().st_size <= 0:
                raise SpeechError(f"Downloaded empty Whisper file: {local_name}")
            tmp_path.replace(final_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise SpeechError(f"Failed to download {local_name} from {repo_id}: {exc}") from exc
    return dest


class LocalWhisperSTT:
    """Local CPU ONNX Whisper recognizer (`onnx-asr`)."""

    def __init__(self, model_folder: str = "whisper-small-quantized"):
        self.model_folder = model_folder
        self._asr: Any = None
        self._np: Any = None
        self.last_ms: float = 0.0

    def ensure_loaded(self) -> Path:
        if self._asr is not None:
            return find_local_model_dir(self.model_folder) or Path(".")
        try:
            import numpy as np
            import onnx_asr
            import onnxruntime as ort
        except ImportError as exc:
            raise SpeechError("Local voice extras not installed. Run: uv sync --extra voice") from exc

        model_dir = find_local_model_dir(self.model_folder)
        if model_dir is None:
            searched = ", ".join(str(p) for p in candidate_model_dirs(self.model_folder))
            raise SpeechError(
                f"Local Whisper ONNX model ({self.model_folder}) not found in: {searched}. "
                "Download onnx-community/whisper-small quantized files into ~/.reflexdive/models/whisper-small-quantized."
            )

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
        opts.log_severity_level = 3
        self._np = np
        if _has_quantized_whisper_files(model_dir):
            self._asr = onnx_asr.load_model(
                "whisper",
                str(model_dir),
                quantization="quantized",
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        else:
            self._asr = onnx_asr.load_model(
                "whisper-ort",
                str(model_dir),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        return model_dir

    def transcribe_pcm(self, pcm_int16: bytes, sample_rate: int = SAMPLE_RATE) -> str:
        self.ensure_loaded()
        np = self._np
        t0 = time.perf_counter()
        usable = len(pcm_int16) // 2 * 2
        wave_arr = np.frombuffer(pcm_int16[:usable], dtype=np.int16).astype(np.float32) / 32768.0
        if sample_rate != SAMPLE_RATE and len(wave_arr):
            idx = np.arange(int(len(wave_arr) * SAMPLE_RATE / sample_rate)) * (
                sample_rate / float(SAMPLE_RATE)
            )
            wave_arr = np.interp(idx, np.arange(len(wave_arr)), wave_arr).astype(np.float32)
        if len(wave_arr) < SAMPLE_RATE // 10:
            self.last_ms = 0.0
            return ""
        # Pad 250 ms of trailing silence so Whisper never clips the final syllable.
        pad = np.zeros(SAMPLE_RATE // 4, dtype=np.float32)
        wave_arr = np.concatenate([wave_arr, pad])
        text = str(self._asr.recognize(wave_arr, sample_rate=SAMPLE_RATE)).strip()
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        return text

    def transcribe_wav(self, wav_path: Path | str) -> str:
        path = Path(wav_path)
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            rate = wf.getframerate()
            sampwidth = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())
        if sampwidth != 2:
            raise SpeechError(f"Expected 16-bit PCM WAV, got {sampwidth * 8}-bit")
        if channels > 1:
            self.ensure_loaded()
            np = self._np
            arr = np.frombuffer(frames, dtype=np.int16).reshape(-1, channels).mean(axis=1)
            frames = arr.astype(np.int16).tobytes()
        return self.transcribe_pcm(frames, sample_rate=rate)


def record_utterance_vad(
    *,
    sample_rate: int = SAMPLE_RATE,
    energy_threshold: float = 0.015,
    silence_seconds: float = 0.75,
    max_seconds: float = 12.0,
    wait_timeout: float = 20.0,
    cancelled: Callable[[], bool] = lambda: False,
    on_speech_start: Callable[[], None] | None = None,
) -> bytes | None:
    """Listen to the default microphone and return 16 kHz int16 PCM for one spoken utterance.

    Automatically waits for speech onset and ends cleanly after `silence_seconds` of quiet.
    Cancellation closes the stream and discards partial audio. The optional onset
    callback runs once at the first above-threshold block, before transcription.
    """
    if cancelled():
        return None
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError as exc:
        raise SpeechError("Microphone capture requires sounddevice and numpy.") from exc

    block_ms = 50
    block_size = int(sample_rate * block_ms / 1000)
    pre_roll: list[Any] = []
    chunks: list[Any] = []
    speaking = False
    started_at = time.monotonic()
    speech_started_at = 0.0
    last_voice_at = 0.0

    if cancelled():
        return None
    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32", blocksize=block_size) as stream:
        while True:
            if cancelled():
                return None
            now = time.monotonic()
            if not speaking and now - started_at > wait_timeout:
                return None
            if speaking and now - speech_started_at > max_seconds:
                break

            data, _overflow = stream.read(block_size)
            if cancelled():
                return None
            rms = float(np.sqrt(np.mean(np.square(data))))
            if not speaking:
                pre_roll.append(data.copy())
                if len(pre_roll) > 6:  # 300ms pre-roll
                    pre_roll.pop(0)
                if rms >= energy_threshold:
                    if on_speech_start:
                        on_speech_start()
                    speaking = True
                    speech_started_at = now
                    last_voice_at = now
                    chunks.extend(pre_roll)
            else:
                chunks.append(data.copy())
                if rms >= energy_threshold:
                    last_voice_at = now
                elif now - last_voice_at >= silence_seconds:
                    break

    if cancelled() or not chunks:
        return None
    audio = np.concatenate(chunks, axis=0).reshape(-1)
    audio = np.clip(audio, -1.0, 1.0)
    return (audio * 32767.0).astype(np.int16).tobytes()


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Prepare local ONNX Whisper speech model files.")
    parser.add_argument("--download", dest="model_folder", default="whisper-small-quantized")
    args = parser.parse_args(argv)
    path = download_local_whisper_model(args.model_folder)
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
