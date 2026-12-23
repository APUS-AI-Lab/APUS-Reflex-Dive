"""校验本机语音模型。仅在没有可用副本时下载固定版本。"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HASHES = {
    "added_tokens.json": "9715fd2243b6f06a5858b5e32950d2853f73dd5bc201aafcf76f5082a2d8acd1",
    "config.json": "457854d452f17661e197d74aee12b8e74fb75ba30ebfaa7426d0d61ea1e08a18",
    "vocab.json": "50d6a919f0a0601d56a04eb583c780d18553aa388254ba3158eb6a00f13e2c1a",
    "decoder_model_merged_quantized.onnx": "ec07c3cbb64172c39791e26ee870a65ac22b458c36722bfe2776b3dbf741e0c9",
    "encoder_model_quantized.onnx": "a43a83f3c5361cd591cfa7c36f14b43cf7cb22f47a415cc14a8d557be800fa92",
}
URL = "https://huggingface.co/onnx-community/whisper-small/resolve/36050c46d777d46dc4b5f43f6d90574fc38f8732/"


QUICK_URL = "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/"
QUICK = {
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
}


def correct(p, hashes=HASHES):
    if not p.is_file():
        return False
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == hashes[p.name]


def ensure(quick=False):
    hashes = QUICK if quick else HASHES
    root = Path(os.environ["REFLEXDIVE_MODELS_DIR"]) / (
        "sensevoice-int8" if quick else "whisper-small-quantized"
    )
    root.mkdir(exist_ok=True, parents=True)
    for name in hashes:
        f = root / name
        if correct(f, hashes):
            continue
        if f.exists():
            raise RuntimeError(f"模型文件校验失败，已保留原文件。请检查 {f}")
        print("正在下载语音模型", name, flush=True)
        with TemporaryDirectory(dir=root) as tmp:
            target = Path(tmp) / name
            url = QUICK_URL + name if quick else URL + ("onnx/" if name.endswith(".onnx") else "") + name
            subprocess.run(
                [
                    "/usr/bin/curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--fail",
                    "--location",
                    "--retry",
                    "2",
                    "--connect-timeout",
                    "15",
                    "--max-time",
                    "600",
                    "--progress-bar",
                    url,
                    "-o",
                    str(target),
                ],
                check=True,
            )
            if not correct(target, hashes):
                raise RuntimeError(f"下载文件校验失败，未加载 {name}")
            target.replace(f)


if __name__ == "__main__":
    ensure("--quick" in sys.argv)
