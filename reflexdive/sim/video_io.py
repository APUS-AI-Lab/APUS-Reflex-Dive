"""Native macOS AVFoundation (with ffmpeg fallback) video/audio decoding and causal audio DSP.

Zero external binary dependencies on macOS: uses Apple's native AVFoundation + CoreMedia +
Quartz VideoToolbox decoder to read MP4/MOV/M4V frames at full native FPS with exact PTS
timestamps and 16 kHz mono PCM audio for physical acoustic feature extraction.
"""

from __future__ import annotations

import array
import math
import shutil
import subprocess
import sys
import tempfile
import wave
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image


@dataclass(frozen=True)
class VideoMetadata:
    path: str
    width: int
    height: int
    fps: float
    duration_s: float
    frame_count: int
    has_audio: bool
    audio_sample_rate: int


@dataclass
class DecodedVideo:
    meta: VideoMetadata
    frames: list[tuple[float, Image.Image]]
    audio_pcm: bytes
    audio_rate: int


@dataclass(frozen=True)
class AudioFrameFeatures:
    rms: float = 0.0
    hf_ratio: float = 0.0
    impulse: float = 0.0
    cadence_hz: float = 0.0


def _resize_fit(img: Image.Image, max_edge: int) -> Image.Image:
    if max_edge <= 0:
        return img
    w, h = img.size
    longest = max(w, h)
    if longest <= max_edge:
        return img
    ratio = max_edge / float(longest)
    return img.resize(
        (max(2, int(round(w * ratio))), max(2, int(round(h * ratio)))), Image.Resampling.BILINEAR
    )


def _crop_normalized(img: Image.Image, crop_box: tuple[float, float, float, float] | None) -> Image.Image:
    if crop_box is None:
        return img
    x0, y0, x1, y1 = crop_box
    w, h = img.size
    left = max(0, min(w - 2, int(round(x0 * w))))
    top = max(0, min(h - 2, int(round(y0 * h))))
    right = max(left + 2, min(w, int(round(x1 * w))))
    bottom = max(top + 2, min(h, int(round(y1 * h))))
    return img.crop((left, top, right, bottom))


def _decode_avfoundation(
    video_path: Path,
    *,
    max_edge: int = 512,
    max_frames: int = 900,
    target_fps: float = 30.0,
    crop_box: tuple[float, float, float, float] | None = None,
    audio_rate: int = 16_000,
) -> DecodedVideo:
    import CoreMedia as CM
    import objc
    import Quartz as Q
    from Foundation import NSURL

    avf: dict[str, Any] = {}
    objc.loadBundle(
        "AVFoundation",
        avf,
        bundle_path="/System/Library/Frameworks/AVFoundation.framework",
        scan_classes=False,
    )
    av_url_asset = objc.lookUpClass("AVURLAsset")
    av_reader = objc.lookUpClass("AVAssetReader")
    av_track_out = objc.lookUpClass("AVAssetReaderTrackOutput")

    url = NSURL.fileURLWithPath_(str(video_path.resolve()))
    asset = av_url_asset.URLAssetWithURL_options_(url, None)
    duration_s = float(CM.CMTimeGetSeconds(asset.duration()))
    if not math.isfinite(duration_s) or duration_s < 0:
        duration_s = 0.0

    vtracks = list(asset.tracksWithMediaType_("vide") or [])
    if not vtracks:
        raise RuntimeError(f"No video track found in {video_path}")
    vt = vtracks[0]
    nominal_fps = float(vt.nominalFrameRate() or 30.0)
    if not math.isfinite(nominal_fps) or nominal_fps <= 0:
        nominal_fps = 30.0

    vreader = av_reader.alloc().initWithAsset_error_(asset, None)
    if isinstance(vreader, tuple):
        vreader = vreader[0]
    if vreader is None:
        raise RuntimeError(f"AVAssetReader could not open {video_path}")
    vout = av_track_out.alloc().initWithTrack_outputSettings_(
        vt, {str(Q.kCVPixelBufferPixelFormatTypeKey): Q.kCVPixelFormatType_32BGRA}
    )
    vreader.addOutput_(vout)
    if not vreader.startReading():
        raise RuntimeError(f"AVAssetReader failed to start video decoding: {vreader.error()}")

    min_dt = (1.0 / target_fps) * 0.85 if target_fps > 0 else 0.0
    frames: list[tuple[float, Image.Image]] = []
    last_kept_pts = -1e9
    out_w = out_h = 0

    while len(frames) < max_frames:
        sb = vout.copyNextSampleBuffer()
        if sb is None:
            break
        pts = float(CM.CMTimeGetSeconds(CM.CMSampleBufferGetPresentationTimeStamp(sb)))
        if not math.isfinite(pts):
            continue
        if min_dt > 0 and (pts - last_kept_pts) < min_dt:
            continue
        buf = CM.CMSampleBufferGetImageBuffer(sb)
        if buf is None:
            continue
        flag = Q.kCVPixelBufferLock_ReadOnly
        if Q.CVPixelBufferLockBaseAddress(buf, flag) != 0:
            continue
        try:
            w, h = int(Q.CVPixelBufferGetWidth(buf)), int(Q.CVPixelBufferGetHeight(buf))
            stride = int(Q.CVPixelBufferGetBytesPerRow(buf))
            pixels = Q.CVPixelBufferGetBaseAddress(buf).as_buffer(h * stride)
            img = Image.frombytes("RGB", (w, h), pixels, "raw", "BGRX", stride, 1)
        finally:
            Q.CVPixelBufferUnlockBaseAddress(buf, flag)
        img = _resize_fit(_crop_normalized(img, crop_box), max_edge)
        out_w, out_h = img.size
        frames.append((pts, img))
        last_kept_pts = pts

    # Extract mono 16-bit PCM audio track independently so it never blocks video buffers.
    audio_bytes = bytearray()
    atracks = list(asset.tracksWithMediaType_("soun") or [])
    if atracks:
        areader = av_reader.alloc().initWithAsset_error_(asset, None)
        if isinstance(areader, tuple):
            areader = areader[0]
        if areader is not None:
            aout = av_track_out.alloc().initWithTrack_outputSettings_(
                atracks[0],
                {
                    "AVFormatIDKey": 1819304813,  # kAudioFormatLinearPCM
                    "AVSampleRateKey": int(audio_rate),
                    "AVNumberOfChannelsKey": 1,
                    "AVLinearPCMBitDepthKey": 16,
                    "AVLinearPCMIsFloatKey": False,
                    "AVLinearPCMIsBigEndianKey": False,
                    "AVLinearPCMIsNonInterleaved": False,
                },
            )
            areader.addOutput_(aout)
            if areader.startReading():
                while True:
                    sb = aout.copyNextSampleBuffer()
                    if sb is None:
                        break
                    bb = CM.CMSampleBufferGetDataBuffer(sb)
                    if bb is None:
                        continue
                    length = int(CM.CMBlockBufferGetDataLength(bb))
                    if length <= 0:
                        continue
                    res = CM.CMBlockBufferCopyDataBytes(bb, 0, length, bytearray(length))
                    if isinstance(res, tuple):
                        status, data = res[0], res[1]
                        if status == 0 and data:
                            audio_bytes.extend(data)
                    elif res == 0:
                        pass

    effective_fps = nominal_fps
    if len(frames) >= 2 and (frames[-1][0] - frames[0][0]) > 0.05:
        effective_fps = (len(frames) - 1) / (frames[-1][0] - frames[0][0])
    if duration_s <= 0 and frames:
        duration_s = frames[-1][0]

    meta = VideoMetadata(
        path=str(video_path),
        width=out_w,
        height=out_h,
        fps=round(effective_fps, 2),
        duration_s=round(duration_s, 3),
        frame_count=len(frames),
        has_audio=len(audio_bytes) >= 320,
        audio_sample_rate=audio_rate if len(audio_bytes) >= 320 else 0,
    )
    return DecodedVideo(meta=meta, frames=frames, audio_pcm=bytes(audio_bytes), audio_rate=audio_rate)


def _decode_ffmpeg(
    video_path: Path,
    *,
    max_edge: int = 512,
    max_frames: int = 900,
    target_fps: float = 30.0,
    crop_box: tuple[float, float, float, float] | None = None,
    audio_rate: int = 16_000,
) -> DecodedVideo:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Neither macOS AVFoundation nor ffmpeg is available to decode video")
    with tempfile.TemporaryDirectory(prefix="rdive-vid-") as td:
        tmp = Path(td)
        fps = max(5.0, min(60.0, target_fps))
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps}",
                "-vframes",
                str(max_frames),
                str(tmp / "f_%05d.jpg"),
            ],
            check=True,
        )
        wav_path = tmp / "audio.wav"
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(audio_rate),
                "-f",
                "wav",
                str(wav_path),
            ],
            check=False,
        )
        frames: list[tuple[float, Image.Image]] = []
        out_w = out_h = 0
        for idx, p in enumerate(sorted(tmp.glob("f_*.jpg"))):
            with Image.open(p) as raw:
                img = _resize_fit(_crop_normalized(raw.convert("RGB"), crop_box), max_edge)
            out_w, out_h = img.size
            frames.append((idx / fps, img))
        audio_pcm = b""
        if wav_path.is_file():
            try:
                with wave.open(str(wav_path), "rb") as wf:
                    audio_pcm = wf.readframes(wf.getnframes())
            except wave.Error:
                audio_pcm = b""
        duration_s = frames[-1][0] if frames else 0.0
        meta = VideoMetadata(
            path=str(video_path),
            width=out_w,
            height=out_h,
            fps=round(fps, 2),
            duration_s=round(duration_s, 3),
            frame_count=len(frames),
            has_audio=len(audio_pcm) >= 320,
            audio_sample_rate=audio_rate if len(audio_pcm) >= 320 else 0,
        )
        return DecodedVideo(meta=meta, frames=frames, audio_pcm=audio_pcm, audio_rate=audio_rate)


def read_video(
    video_path: str | Path,
    *,
    max_edge: int = 512,
    max_frames: int = 900,
    target_fps: float = 30.0,
    crop_box: tuple[float, float, float, float] | None = None,
    audio_rate: int = 16_000,
) -> DecodedVideo:
    """Decode video frames and mono PCM audio using native AVFoundation (macOS) or ffmpeg."""
    path = Path(video_path)
    if not path.is_file():
        raise FileNotFoundError(f"Video file not found: {path}")
    if sys.platform == "darwin":
        try:
            return _decode_avfoundation(
                path,
                max_edge=max_edge,
                max_frames=max_frames,
                target_fps=target_fps,
                crop_box=crop_box,
                audio_rate=audio_rate,
            )
        except Exception:
            if shutil.which("ffmpeg"):
                return _decode_ffmpeg(
                    path,
                    max_edge=max_edge,
                    max_frames=max_frames,
                    target_fps=target_fps,
                    crop_box=crop_box,
                    audio_rate=audio_rate,
                )
            raise
    return _decode_ffmpeg(
        path,
        max_edge=max_edge,
        max_frames=max_frames,
        target_fps=target_fps,
        crop_box=crop_box,
        audio_rate=audio_rate,
    )


def analyze_audio_track(
    audio_pcm: bytes,
    sample_rate: int,
    frame_times: list[float],
) -> list[AudioFrameFeatures]:
    """Extract strictly causal physical acoustic features aligned to each frame timestamp `t`.

    Only uses samples in `[t - window, t]` (never peeks at `t' > t`), preserving causal integrity:
    - `rms`: normalized trailing 80 ms RMS energy
    - `hf_ratio`: high-frequency differential energy ratio (tracks ball rolling speed decay)
    - `impulse`: transient peak energy ratio vs trailing 0.6 s baseline (tracks seam ticks & deflector hits)
    - `cadence_hz`: dominant envelope modulation frequency in `[0.3, 4.5] Hz` (rolling revolution cadence)
    """
    if not frame_times:
        return []
    usable = (len(audio_pcm) // 2) * 2
    if usable < 4 or sample_rate <= 0:
        return [AudioFrameFeatures() for _ in frame_times]

    samples = array.array("h")
    samples.frombytes(audio_pcm[:usable])
    if sys.byteorder == "big":
        samples.byteswap()
    n_samples = len(samples)

    # Precompute 20 ms causal envelope bins (50 Hz envelope) for fast, zero-dependency DSP.
    hop = max(1, int(sample_rate * 0.02))
    n_bins = n_samples // hop
    if not n_bins:
        return [AudioFrameFeatures() for _ in frame_times]
    bin_ends = [(i + 1) * hop / sample_rate for i in range(n_bins)]
    bin_rms: list[float] = []
    bin_hf: list[float] = []
    inv_scale = 1.0 / 32768.0
    for b in range(n_bins):
        i0 = b * hop
        i1 = min(n_samples, i0 + hop)
        if i1 - i0 < 2:
            bin_rms.append(0.0)
            bin_hf.append(0.0)
            continue
        sum_sq = 0.0
        diff_sq = 0.0
        prev = samples[i0] * inv_scale
        sum_sq += prev * prev
        for idx in range(i0 + 1, i1):
            cur = samples[idx] * inv_scale
            sum_sq += cur * cur
            d = cur - prev
            diff_sq += d * d
            prev = cur
        count = float(i1 - i0)
        rms = math.sqrt(sum_sq / count)
        hf = math.sqrt(diff_sq / max(1.0, count - 1.0)) / (rms + 1e-5)
        bin_rms.append(rms)
        bin_hf.append(min(2.0, hf))

    # Normalize RMS causally using running max so far (never future global max!).
    out = [AudioFrameFeatures() for _ in frame_times]
    running_peak = 1e-4
    env_rate = sample_rate / float(hop)

    # 按时间顺序更新峰值，避免乱序查询把后续帧的音量带入早期帧。
    for index in sorted(range(len(frame_times)), key=frame_times.__getitem__):
        end_bin = bisect_right(bin_ends, frame_times[index]) - 1
        if end_bin < 0:
            continue
        w_start = max(0, end_bin - 3)  # ~80 ms causal trailing window
        local_rms = sum(bin_rms[w_start : end_bin + 1]) / float(end_bin - w_start + 1)
        local_hf = sum(bin_hf[w_start : end_bin + 1]) / float(end_bin - w_start + 1)
        if local_rms > running_peak:
            running_peak = local_rms

        # Trailing 0.6s baseline for impulse spike ratio
        b_start = max(0, end_bin - int(0.6 * env_rate))
        base_slice = sorted(bin_rms[b_start : end_bin + 1])
        med = base_slice[len(base_slice) // 2] if base_slice else 0.0
        cur_bin = bin_rms[end_bin]
        impulse = min(10.0, cur_bin / (med + 1e-4)) if cur_bin > 0.002 else 0.0

        # Causal envelope autocorrelation over trailing 2.2s to estimate rolling cadence in [0.35, 4.0] Hz
        cadence_hz = 0.0
        c_start = max(0, end_bin - int(2.2 * env_rate))
        seg = bin_rms[c_start : end_bin + 1]
        if len(seg) >= 30:
            mean_s = sum(seg) / len(seg)
            centered = [v - mean_s for v in seg]
            denom = sum(v * v for v in centered)
            if denom > 1e-8:
                min_lag = max(4, int(env_rate / 4.0))
                max_lag = min(len(centered) - 6, int(env_rate / 0.35))
                best_corr = 0.25
                best_lag = 0
                for lag in range(min_lag, max_lag + 1):
                    num = 0.0
                    limit = len(centered) - lag
                    for j in range(limit):
                        num += centered[j] * centered[j + lag]
                    corr = num / denom
                    if corr > best_corr:
                        best_corr = corr
                        best_lag = lag
                if best_lag > 0:
                    cadence_hz = env_rate / float(best_lag)

        out[index] = AudioFrameFeatures(
            rms=min(1.0, local_rms / (running_peak + 1e-6)),
            hf_ratio=local_hf,
            impulse=impulse,
            cadence_hz=cadence_hz,
        )
    return out
