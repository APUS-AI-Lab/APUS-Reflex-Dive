#!/usr/bin/env python3
"""Generate a clean Apple-HIG Retina (1200x760 @2x) DMG background image."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/SFNS.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/SFNS.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size, index=1 if bold and path.endswith(".ttc") else 0)
            except OSError:
                try:
                    return ImageFont.truetype(path, size=size)
                except OSError:
                    continue
    return ImageFont.load_default()


def build_background(dst: Path) -> None:
    w, h = 1200, 760  # 600x380 logical points @ 2x Retina
    img = Image.new("RGB", (w, h), (247, 249, 252))
    draw = ImageDraw.Draw(img)

    # Soft vertical light gradient
    for y in range(h):
        t = y / float(h - 1)
        r = int(round(251 - 10 * t))
        g = int(round(252 - 9 * t))
        b = int(round(255 - 8 * t))
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    # Subtle rounded stage card
    draw.rounded_rectangle(
        [48, 44, w - 48, h - 44],
        radius=36,
        fill=(255, 255, 255),
        outline=(226, 232, 240),
        width=2,
    )

    # Top brand title + bilingual subtitle
    title_font = _load_font(40, bold=True)
    sub_font = _load_font(24)
    foot_font = _load_font(20)

    title = "APUS Reflex Dive"
    tb = draw.textbbox((0, 0), title, font=title_font)
    draw.text(((w - (tb[2] - tb[0])) // 2, 86), title, fill=(17, 24, 39), font=title_font)

    subtitle = "拖入「应用程序」即可直接打开 · Drag into Applications to install"
    sb = draw.textbbox((0, 0), subtitle, font=sub_font)
    draw.text(((w - (sb[2] - sb[0])) // 2, 146), subtitle, fill=(100, 116, 139), font=sub_font)

    # Subtle drop-zone pedestals aligned with Finder icon coordinates:
    # App icon at (175, 210) pt -> (350, 420) px; Applications at (425, 210) pt -> (850, 420) px
    for cx in (350, 850):
        draw.rounded_rectangle(
            [cx - 125, 275, cx + 125, 535],
            radius=32,
            fill=(248, 250, 252),
            outline=(226, 232, 240),
            width=2,
        )

    # Crisp arrow from App drop zone to Applications drop zone
    ay = 405
    arrow_color = (249, 115, 22)  # Warm APUS coral accent
    draw.line([(505, ay), (675, ay)], fill=arrow_color, width=10)
    draw.polygon([(698, ay), (656, ay - 26), (656, ay + 26)], fill=arrow_color)

    footer = "内嵌 Python 3.13 独立运行时 · 零命令行 · 开箱即用"
    fb = draw.textbbox((0, 0), footer, font=foot_font)
    draw.text(((w - (fb[2] - fb[0])) // 2, h - 108), footer, fill=(148, 163, 184), font=foot_font)

    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst, format="PNG", optimize=True)


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <output.png>", file=sys.stderr)
        return 2
    build_background(Path(sys.argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
