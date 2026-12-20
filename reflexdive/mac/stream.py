"""Single-consumer window stream. Only the output callback runs on a producer queue."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from functools import cache

from PIL import Image

from ..types import CapturedFrame, Rect, WindowInfo
from . import capture
from .capture import CaptureError, ScreenRecordingPermissionError

_LOG = logging.getLogger(__name__)
_MAX_BYTES = 32 * 1024 * 1024
_MAX_AGE = 1.0


@dataclass(frozen=True)
class StreamFrame:
    frame: CapturedFrame
    seq: int
    generation: int
    gap: bool  # ordered history loss or screenshot fallback; latest mode coalesces normally
    captured_at: float  # host monotonic seconds; frame.captured_at stays wall time
    fallback: bool = False


def _live(window: WindowInfo) -> tuple[WindowInfo, float]:
    import Quartz as Q

    capture.require_desktop()
    if not capture.screen_recording_granted():
        raise ScreenRecordingPermissionError("Screen Recording permission unavailable")
    rows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionIncludingWindow, window.window_id)
    if (
        not rows
        or rows[0]["kCGWindowOwnerPID"] != window.pid
        or rows[0]["kCGWindowNumber"] != window.window_id
    ):
        raise CaptureError("Window closed or changed owner")
    row = rows[0]
    b = row["kCGWindowBounds"]
    rect = Rect(b["X"], b["Y"], b["Width"], b["Height"])
    if not row.get("kCGWindowIsOnscreen", False) or min(rect.w, rect.h) <= 0:
        raise CaptureError("Window not observable")
    return replace(
        window, bounds=rect, title=str(row.get("kCGWindowName", window.title) or "")
    ), capture.primary_display_bounds()[1]


def _copy_pixels(buffer) -> Image.Image:
    import Quartz as Q

    flag = Q.kCVPixelBufferLock_ReadOnly
    if Q.CVPixelBufferGetPixelFormatType(buffer) != Q.kCVPixelFormatType_32BGRA:
        raise CaptureError("Unexpected stream pixel format")
    if Q.CVPixelBufferLockBaseAddress(buffer, flag):
        raise CaptureError("Pixel buffer unavailable")
    try:
        w, h = Q.CVPixelBufferGetWidth(buffer), Q.CVPixelBufferGetHeight(buffer)
        stride = Q.CVPixelBufferGetBytesPerRow(buffer)
        pixels = Q.CVPixelBufferGetBaseAddress(buffer).as_buffer(h * stride)
        return Image.frombytes("RGB", (w, h), pixels, "raw", "BGRX", stride, 1)
    finally:
        Q.CVPixelBufferUnlockBaseAddress(buffer, flag)


@cache
def _output_class():
    # Register the Objective-C class once, keeping native imports out of portable tests.
    import CoreMedia as CM
    import objc
    import ScreenCaptureKit as SCK
    from Foundation import NSObject

    class ReflexWindowOutput(NSObject, protocols=[objc.protocolNamed("SCStreamOutput")]):
        def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
            try:
                if not CM.CMSampleBufferIsValid(sample):
                    return
                if kind == SCK.SCStreamOutputTypeScreen:
                    entries = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
                    if (
                        not entries
                        or entries[0].get(SCK.SCStreamFrameInfoStatus) != SCK.SCFrameStatusComplete
                    ):
                        return
                    pts = CM.CMTimeGetSeconds(CM.CMSampleBufferGetPresentationTimeStamp(sample))
                    self.publish(_copy_pixels(CM.CMSampleBufferGetImageBuffer(sample)), pts)
                elif kind == getattr(SCK, "SCStreamOutputTypeAudio", 1):
                    cb = getattr(self, "publish_audio", None)
                    if cb is None:
                        return
                    bb = CM.CMSampleBufferGetDataBuffer(sample)
                    if bb is None:
                        return
                    length = int(CM.CMBlockBufferGetDataLength(bb))
                    if length <= 0:
                        return
                    res = CM.CMBlockBufferCopyDataBytes(bb, 0, length, bytearray(length))
                    if isinstance(res, tuple) and res[0] == 0 and res[1]:
                        pts = CM.CMTimeGetSeconds(CM.CMSampleBufferGetPresentationTimeStamp(sample))
                        cb(bytes(res[1]), pts)
            except Exception:
                _LOG.exception("Invalid ScreenCaptureKit sample")

    return ReflexWindowOutput


class WindowStream:
    def __init__(
        self,
        window: WindowInfo,
        max_edge: int = 1280,
        *,
        fps: int = 12,
        capture_audio: bool = False,
        audio_sample_rate: int = 16_000,
    ):
        self.window = window
        self.max_edge = max_edge
        self.fps = max(1, min(60, int(fps)))
        self.capture_audio = bool(capture_audio)
        self.audio_sample_rate = int(audio_sample_rate)
        self._cv = threading.Condition()
        self._frames: deque[StreamFrame] = deque(maxlen=4)
        self._audio_chunks: deque[tuple[float, bytes]] = deque(maxlen=1024)
        self._generation = self._seq = 0
        self._closed = False
        self._scale = None
        self._stream = self._output = None
        self._last_time = -math.inf

    def start(self):
        if self._closed:
            raise CaptureError("Closed window stream")
        if self._scale is None:
            self._reset(*_live(self.window))
        return self

    def _reset(self, window, scale):
        self._stop()
        if self._closed:
            raise CaptureError("Closed window stream")
        self.window, self._scale = window, scale
        b = window.bounds
        self._size = capture._fit_size(int(b.w * scale), int(b.h * scale), self.max_edge)
        w, h = self._size
        # PIL RGB stores four bytes per pixel internally.
        count = min(4, _MAX_BYTES // (w * h * 4))
        if not count:
            return
        self._frames = deque(maxlen=count)
        try:
            self._open()
        except Exception as error:
            if isinstance(error, ScreenRecordingPermissionError):
                self.close()
                raise
            if capture._is_screen_recording_permission_error(error):
                self.close()
                raise ScreenRecordingPermissionError(str(error)) from error
            self._stop()
            _LOG.warning("Stream unavailable; using single-window screenshots", exc_info=True)

    def _open(self):
        import CoreMedia as CM
        import Quartz as Q
        import ScreenCaptureKit as SCK

        windows = capture._get_shareable_content().windows()
        target = next((w for w in windows if w.windowID() == self.window.window_id), None)
        if (
            not target
            or not target.isOnScreen()
            or not target.owningApplication()
            or target.owningApplication().processID() != self.window.pid
        ):
            raise CaptureError("Window identity mismatch")
        filt = SCK.SCContentFilter.alloc().initWithDesktopIndependentWindow_(target)
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(self._size[0])
        cfg.setHeight_(self._size[1])
        cfg.setScalesToFit_(True)
        cfg.setShowsCursor_(False)
        cfg.setPixelFormat_(Q.kCVPixelFormatType_32BGRA)
        # Bound delay to the next presentation without changing inference cadence.
        cfg.setMinimumFrameInterval_(CM.CMTimeMake(1, self.fps))
        cfg.setQueueDepth_(3)
        if self.capture_audio and hasattr(cfg, "setCapturesAudio_"):
            cfg.setCapturesAudio_(True)
            if hasattr(cfg, "setSampleRate_"):
                cfg.setSampleRate_(self.audio_sample_rate)
            if hasattr(cfg, "setChannelCount_"):
                cfg.setChannelCount_(1)
        output = _output_class().alloc().init()
        generation = self._generation
        output.publish = lambda image, pts: self._publish(image, pts, generation)
        if self.capture_audio:
            output.publish_audio = lambda raw, pts: self._publish_audio(raw, generation, pts)
        stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(filt, cfg, None)
        ok, error = stream.addStreamOutput_type_sampleHandlerQueue_error_(
            output, SCK.SCStreamOutputTypeScreen, None, None
        )
        if not ok:
            raise CaptureError(str(error))
        if self.capture_audio and hasattr(SCK, "SCStreamOutputTypeAudio"):
            try:
                stream.addStreamOutput_type_sampleHandlerQueue_error_(
                    output, SCK.SCStreamOutputTypeAudio, None, None
                )
            except Exception:
                _LOG.warning("Window audio capture unavailable; continuing with video stream only")
        with self._cv:
            if self._closed:
                raise CaptureError("Closed window stream")
            self._stream, self._output = stream, output
        (error,) = capture._wait_completion(stream.startCaptureWithCompletionHandler_)
        if error:
            raise CaptureError(str(error))

    def _publish(self, image, pts, generation):
        with self._cv:
            age = time.monotonic() - pts
            if (
                generation != self._generation
                or self._closed
                or not 0 <= age <= _MAX_AGE
                or pts <= self._last_time
                or image.size != self._size
            ):
                return
            b = self.window.bounds
            frame = CapturedFrame(
                image, b, self.window, image.width / b.w, image.height / b.h, time.time() - age
            )
            self._seq += 1
            self._last_time = pts
            self._frames.append(StreamFrame(frame, self._seq, generation, False, pts))
            self._cv.notify_all()

    def _publish_audio(self, raw_float_or_pcm: bytes, generation: int, pts: float) -> None:
        # ScreenCaptureKit delivers 32-bit float PCM by default; convert to int16 mono for DSP.
        import array as _arr
        import struct

        if not self.capture_audio or not raw_float_or_pcm or not math.isfinite(pts):
            return
        usable = (len(raw_float_or_pcm) // 4) * 4
        if usable <= 0:
            return
        floats = struct.unpack(f"<{usable // 4}f", raw_float_or_pcm[:usable])
        pcm = _arr.array("h", (max(-32767, min(32767, int(v * 32767.0))) for v in floats))
        with self._cv:
            if generation != self._generation or self._closed:
                return
            rate = self.audio_sample_rate
            chunks = self._audio_chunks
            if chunks:
                last, block = chunks[-1]
                if pts <= last:
                    return
                if pts - (last + len(block) / (2 * rate)) > 0.05:
                    chunks.clear()
            chunks.append((pts, pcm.tobytes()))
            while chunks and chunks[0][0] < pts - 4:
                chunks.popleft()

    def recent_audio_pcm(
        self, max_seconds: float = 2.5, *, through: float | None = None
    ) -> tuple[bytes, int]:
        """以视频帧的采集时刻为截止点，避免把排队期间到达的声音送回早期帧。"""
        rate = self.audio_sample_rate
        with self._cv:
            if not self._audio_chunks or (through is not None and not math.isfinite(through)):
                return b"", rate
            last, block = self._audio_chunks[-1]
            end = last + len(block) / (2 * rate)
            if through is None:
                through = end
            if through - end > 0.25:
                return b"", rate
            start = through - max_seconds
            parts = []
            for pts, raw in self._audio_chunks:
                if pts >= through:
                    break
                left = max(0, math.ceil((start - pts) * rate))
                right = len(raw) // 2
                if pts + right / rate > through:
                    right = int((through - pts) * rate)
                    if pts + (right + 1) / rate <= through:
                        right += 1
                if left < right:
                    parts.append(raw[2 * left : 2 * right])
            return b"".join(parts), rate

    def read(self, after_seq=0, timeout=0.35, *, ordered=False) -> StreamFrame:
        # A previously unread frame may still predate the current poll. Only
        # archival consumers deliberately request historical pixels.
        requested = time.monotonic()
        self.start()
        try:
            window, scale = _live(self.window)
            if (window, scale) != (self.window, self._scale):
                self._reset(window, scale)
            with self._cv:
                if self._stream:

                    def ready():
                        return self._closed or (
                            self._seq > after_seq
                            and self._frames
                            and (ordered or self._frames[-1].captured_at >= requested)
                        )

                    self._cv.wait_for(ready, timeout)
                if self._closed:
                    raise CaptureError("Closed window stream")
                now = time.monotonic()
                items = iter(self._frames) if ordered else reversed(self._frames)
                selected = next(
                    (
                        f
                        for f in items
                        if f.seq > after_seq
                        and now - f.captured_at <= _MAX_AGE
                        and (ordered or f.captured_at >= requested)
                    ),
                    None,
                )
            current, current_scale = _live(window)
            if (current, current_scale) != (window, scale):
                # A title/geometry change during a wait invalidates queued pixels.
                # Rebind once and take a same-window snapshot, never retry in a loop.
                window, scale = current, current_scale
                self._reset(window, scale)
                selected = None
            with self._cv:
                if self._closed:
                    raise CaptureError("Closed window stream")
                if selected and time.monotonic() - selected.captured_at <= _MAX_AGE:
                    return replace(selected, gap=ordered and selected.seq != after_seq + 1)
            # Static streams may emit no complete frames. Never replay a stale image.
            for attempt in range(2):
                started = time.monotonic()
                try:
                    frame = capture.capture_window(window, max_edge=self.max_edge)
                except capture.CaptureTimeoutError:
                    # 仅刷新实时画面。历史帧缺失时须让调用方知情。
                    if ordered or attempt or self._closed:
                        raise
                    current, current_scale = _live(window)
                    if (
                        current.pid != window.pid
                        or current.window_id != window.window_id
                        or current.title != window.title
                        or current.bundle_id != window.bundle_id
                        or not current.on_screen
                    ):
                        raise CaptureError("Window changed during capture timeout") from None
                    window, scale = current, current_scale
                    self._reset(window, scale)
                    if self._closed:
                        raise CaptureError("Closed window stream") from None
                    continue
                current, current_scale = _live(window)
                if (
                    not frame.window
                    or frame.window.pid != window.pid
                    or frame.window.window_id != window.window_id
                ):
                    raise CaptureError("Window owner changed during screenshot")
                if (
                    (current, current_scale) == (window, scale)
                    and frame.bounds == window.bounds
                    and frame.window.on_screen
                ):
                    break
                if attempt or self._closed:
                    raise CaptureError("Window changed during screenshot")
                # A moving window may straddle two layouts. Drop the sample and
                # rebind once, never reuse a screenshot or retry an action.
                window, scale = current, current_scale
                self._reset(window, scale)
            with self._cv:
                if self._closed:
                    raise CaptureError("Closed window stream")
                self._frames.clear()
                self._last_time = time.monotonic()
                self._seq += 1
                return StreamFrame(frame, self._seq, self._generation, True, started, True)
        except Exception:
            self.close()
            raise

    def _stop(self):
        with self._cv:
            self._generation += 1
            self._frames.clear()
            self._audio_chunks.clear()
            stream, output = self._stream, self._output
            self._stream = self._output = None
            self._cv.notify_all()
        if stream is not None:
            try:
                capture._wait_completion(stream.stopCaptureWithCompletionHandler_, timeout=1)
            except Exception:
                _LOG.warning("SCStream stop timed out", exc_info=True)
            finally:
                output.publish = lambda *_: None

    def close(self):
        if not self._closed:
            self._closed = True
            self._stop()
