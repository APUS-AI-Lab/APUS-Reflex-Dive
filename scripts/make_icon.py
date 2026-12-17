"""Generate a clean native macOS AppIcon.icns for APUS Reflex Dive.app."""

from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw


def draw_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)
    # Midnight slate gradient-like layered rounded tile
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(11, 18, 34, 255),
        outline=(18, 194, 245, 220),
        width=max(2, size // 64),
    )

    cx = size / 2.0
    cy = size / 2.0

    # Concentric radar rings (Watchdog / Look & Point motif)
    for frac, alpha in ((0.35, 90), (0.25, 165)):
        r = size * frac
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=(14, 212, 255, alpha),
            width=max(2, int(size * 0.025)),
        )

    # Stylized electric cyan dive-bolt in center
    pts = [
        (cx + size * 0.05, cy - size * 0.24),
        (cx - size * 0.14, cy + size * 0.02),
        (cx - size * 0.01, cy + size * 0.02),
        (cx - size * 0.07, cy + size * 0.24),
        (cx + size * 0.15, cy - size * 0.03),
        (cx + size * 0.02, cy - size * 0.03),
    ]
    draw.polygon(pts, fill=(34, 234, 255, 255))

    # Crisp highlight dot
    dot_r = max(2.0, size * 0.035)
    angle = -math.pi / 4.0
    dx = cx + size * 0.35 * math.cos(angle)
    dy = cy + size * 0.35 * math.sin(angle)
    draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(56, 242, 168, 255))
    return img


def build_icns(output_icns: Path) -> Path:
    output_icns.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rdive-icon-") as td:
        iconset = Path(td) / "AppIcon.iconset"
        iconset.mkdir()
        master = draw_icon(1024)
        for pt in (16, 32, 128, 256, 512):
            master.resize((pt, pt), Image.Resampling.LANCZOS).save(
                iconset / f"icon_{pt}x{pt}.png"
            )
            px2 = pt * 2
            master.resize((px2, px2), Image.Resampling.LANCZOS).save(
                iconset / f"icon_{pt}x{pt}@2x.png"
            )
        subprocess.run(
            ["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(output_icns)],
            check=True,
        )
    return output_icns


if __name__ == "__main__":
    dst = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dist/AppIcon.icns")
    build_icns(dst)
    print(f"Generated {dst}")
