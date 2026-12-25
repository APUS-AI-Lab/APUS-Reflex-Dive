"""接收浏览器经用户选择后发送的单窗画面。只保留最新一帧。"""

import base64
import io
import math
import secrets
from threading import Condition

from PIL import Image


class BrowserFrameFeed:
    def __init__(self, *, idle_timeout: float | None = 10.0) -> None:
        self._idle_timeout = idle_timeout
        self.session = secrets.token_hex(16)
        self._ready = Condition()
        self._frame: tuple[float, Image.Image, bytes, int] | None = None
        self._latest_time = -1.0
        self._closed = False

    def submit(self, session: str, t: float, jpeg: str) -> None:
        if session != self.session or self._closed:
            raise ValueError("共享已结束，请重新选择窗口。")
        if not math.isfinite(t) or t < 0 or not isinstance(jpeg, str) or len(jpeg) > 1_048_576:
            raise ValueError("共享画面的时间或大小无效。")
        try:
            raw = base64.b64decode(jpeg, validate=True)
            with Image.open(io.BytesIO(raw), formats=["JPEG"]) as im:
                if max(im.size) > 640 or min(im.size) < 2:
                    raise ValueError("共享画面的尺寸超出限制。")
                image = im.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError("无法读取共享画面。") from exc
        with self._ready:
            if self._closed:
                raise ValueError("共享已结束，请重新选择窗口。")
            if t > self._latest_time:
                self._frame = t, image, b"", 0
                self._latest_time = t
                self._ready.notify()

    def __call__(self) -> tuple[float, Image.Image, bytes, int] | None:
        with self._ready:
            # 浏览器异常离开时自行释放等待线程。
            self._ready.wait_for(lambda: self._frame is not None or self._closed, timeout=self._idle_timeout)
            frame, self._frame = self._frame, None
            return frame

    def close(self) -> None:
        with self._ready:
            self._closed = True
            self._frame = None
            self._ready.notify_all()
