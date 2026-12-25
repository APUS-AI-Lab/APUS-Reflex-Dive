"""将用户选的一局转为浏览器可播放的全景片段，单独裁切送给追踪器的帧。"""

from __future__ import annotations

import math
import subprocess
from dataclasses import replace
from pathlib import Path
from statistics import median

from PIL import Image, ImageChops, ImageStat

from .video_io import DecodedVideo, _crop_normalized, read_video


class ShotDetector:
    """用当前全景和前一帧的差异识别切镜。"""

    def __init__(self) -> None:
        self.previous: Image.Image | None = None
        self.history: list[float] = []

    def changed(self, frame: Image.Image) -> bool:
        small = frame.resize((64, 36), Image.Resampling.BILINEAR)
        previous, self.previous = self.previous, small
        if previous is None:
            return False
        diff = ImageChops.difference(previous, small)
        change = sum(ImageStat.Stat(diff).mean) / 3
        normal = median(self.history) if self.history else 6
        self.history = [*self.history[-19:], change]
        if change <= max(12, min(36, 3 * normal)):
            return False

        # 重复帧会降低阈值，随后转动的红黑格足以触发误切。
        # 若大半画面保持原样，再核对分区均值。格子交替的差异会抵消，
        # 局部播放器切到加载页时，整块区域的颜色仍会改变。
        if change > 36 or ImageStat.Stat(diff.convert("L")).median[0] >= 10:
            return True
        before = previous.resize((8, 6), Image.Resampling.BILINEAR)
        after = small.resize((8, 6), Image.Resampling.BILINEAR)
        coarse = ImageChops.difference(before, after)
        return sum(ImageStat.Stat(coarse).mean) / 3 >= change * 0.25


def first_cut(frames: list[tuple[float, Image.Image]]) -> int | None:
    detector = ShotDetector()
    return next((i for i, (_, frame) in enumerate(frames) if detector.changed(frame)), None)


def _encode(source: Path, target: Path, start: float, duration: float) -> None:
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
    except ImportError as exc:
        raise ValueError("请在项目目录运行 uv sync --extra sim 安装本地视频解码组件。") from exc

    # 限制读取本地媒体，不解析网络播放列表。保留原始画幅，适配浏览器不支持的编码。
    args = [
        get_ffmpeg_exe(),
        "-nostdin",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "mov,matroska,avi,webm,mpegts",
        "-ss",
        str(start),
        "-i",
        str(source),
        "-t",
        str(duration),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-map_metadata",
        "-1",
        "-vf",
        "scale='min(1280,iw)':'min(960,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-fpsmax",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-c:a",
        "aac",
        "-ac",
        "1",
        "-movflags",
        "+faststart",
        str(target),
    ]
    result = subprocess.run(args, capture_output=True, timeout=120)
    if result.returncode or not target.exists() or target.stat().st_size < 1024:
        raise ValueError("未读到可用画面，请检查视频格式和片段起点。")


def prepare_clip(
    source: Path,
    target: Path,
    start: float,
    duration: float,
    crop: tuple[float, float, float, float] | None,
) -> tuple[DecodedVideo, bool]:
    if not math.isfinite(start) or start < 0 or not 0 < duration <= 30:
        raise ValueError("起点不能为负数，每次可分析最长 30 秒的片段。")
    _encode(source, target, start, duration)
    decoded = read_video(target, max_frames=1000, target_fps=0)
    if not decoded.frames:
        raise ValueError("片段中没有可用画面，请调整开始时间。")
    cut = first_cut(decoded.frames)
    if cut is not None:
        # 直接从播放文件中去掉特写，拖动、重播和浏览器掉帧都无法越过边界。
        boundary = decoded.frames[cut][0]
        if cut < 2:
            raise ValueError("片段一开始就切换了镜头，请将起点移到轮盘全景。")
        shortened = target.with_suffix(".short.mp4")
        _encode(target, shortened, 0, boundary)
        shortened.replace(target)
        decoded.frames = decoded.frames[:cut]
        decoded.audio_pcm = decoded.audio_pcm[: round(boundary * decoded.audio_rate) * 2]
        decoded.meta = replace(decoded.meta, frame_count=cut, duration_s=round(boundary, 3))
    if crop:
        decoded.frames = [(t, _crop_normalized(img, crop)) for t, img in decoded.frames]
        width, height = decoded.frames[0][1].size
        decoded.meta = replace(decoded.meta, width=width, height=height)
    return decoded, cut is not None
