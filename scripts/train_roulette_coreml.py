#!/usr/bin/env python3
"""Train 2-class (`ball`, `zero_pocket`) YOLOv8n on Apple Silicon MPS and export FP16 CoreML `.mlpackage`.

Run inside the isolated training venv (NEVER bundles torch/ultralytics into `.app`!):
  /tmp/yolo-train-venv/bin/python scripts/train_roulette_coreml.py
"""

from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path

import torch
from ultralytics import YOLO

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DATA = Path("/tmp/roulette-yolo-dataset/data.yaml")
DEFAULT_RUN_DIR = Path("/tmp/roulette-yolo-runs")
DEFAULT_INSTALL_DIR = Path.home() / ".reflexdive" / "models"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train YOLOv8n 2-class roulette detector & export CoreML FP16"
    )
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--epochs", type=int, default=35)
    parser.add_argument("--imgsz", type=int, default=512)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--weights", default="yolov8n.pt")
    parser.add_argument(
        "--install-user", action="store_true", help="Copy exported .mlpackage to ~/.reflexdive/models/"
    )
    parser.add_argument(
        "--install-repo", action="store_true", help="Copy exported .mlpackage to reflexdive/sim/models/"
    )
    args = parser.parse_args()

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    print(f"[train] device={device} imgsz={args.imgsz} epochs={args.epochs} batch={args.batch}")

    t0 = time.perf_counter()
    model = YOLO(args.weights)
    model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=device,
        project=str(DEFAULT_RUN_DIR),
        name="roulette_2cls_v1",
        exist_ok=True,
        workers=4,
        patience=12,
        hsv_h=0.025,
        hsv_s=0.55,
        hsv_v=0.45,
        degrees=18.0,
        translate=0.12,
        scale=0.35,
        fliplr=0.5,
        flipud=0.15,
        mosaic=0.65,
        close_mosaic=8,
        verbose=True,
    )
    train_s = time.perf_counter() - t0
    best_pt = DEFAULT_RUN_DIR / "roulette_2cls_v1" / "weights" / "best.pt"
    print(f"[train] finished in {train_s:.1f}s -> {best_pt}")

    # Evaluate validation metrics cleanly
    best = YOLO(str(best_pt))
    metrics = best.val(data=args.data, imgsz=args.imgsz, device=device, verbose=False)
    print(
        f"[val] mAP50={metrics.box.map50:.4f} | mAP50-95={metrics.box.map:.4f} | "
        f"P={metrics.box.mp:.4f} | R={metrics.box.mr:.4f} | per_cls_ap50={metrics.box.ap50.tolist()}"
    )

    # Export FP16 CoreML `.mlpackage` with fused NMS for zero-dep native Apple Vision inference!
    exported = Path(
        best.export(
            format="coreml",
            imgsz=args.imgsz,
            half=True,
            nms=True,
        )
    )
    size_mb = sum(p.stat().st_size for p in exported.rglob("*") if p.is_file()) / (1024 * 1024)
    print(f"[export] CoreML package -> {exported} ({size_mb:.2f} MB)")

    targets = []
    if args.install_user:
        targets.append(DEFAULT_INSTALL_DIR / "roulette_yolov8n.mlpackage")
    if args.install_repo:
        targets.append(REPO / "reflexdive" / "sim" / "models" / "roulette_yolov8n.mlpackage")
    for dst in targets:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(exported, dst)
        print(f"[install] copied -> {dst}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
