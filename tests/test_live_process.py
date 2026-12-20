"""关闭桌面监控后分析进程必须退出，旧画面不能送入新会话。"""

import base64
import io
import time

import pytest
from PIL import Image

from reflexdive.ui.live_process import DesktopRuntime


def test_stop_reaps_worker_and_rejects_stale_frames():
    runtime = DesktopRuntime()
    image = io.BytesIO()
    Image.new("RGB", (224, 160), "#353939").save(image, "JPEG")
    frame = dict(t=0.0, jpeg=base64.b64encode(image.getvalue()).decode())
    args = {"source": "share", "tracker_mode": "motion"}
    try:
        assert not runtime.sim_live_status()["running"]
        old = runtime.start_sim_live(args)
        worker = runtime.worker
        assert worker.poll() is None
        runtime.submit_sim_frame(dict(frame, session=old["session"]))
        for _ in range(60):
            current = runtime.sim_live_status()["live"]
            if current["frames_processed"]:
                break
            time.sleep(0.05)
        assert current["frames_processed"] == 1
        new = runtime.start_sim_live(args)
        assert worker.poll() == 0
        assert new["session"] != old["session"]
        with pytest.raises(ValueError):
            runtime.submit_sim_frame(dict(frame, session=old["session"]))
        assert runtime.sim_live_status()["live"]["frames_processed"] == 0
        worker = runtime.worker
    finally:
        runtime.stop_sim_live()
    assert runtime.worker is None and worker.poll() == 0
    assert not runtime.sim_live_status()["running"]


def test_invalid_start_does_not_leave_a_process():
    runtime = DesktopRuntime()
    with pytest.raises(ValueError):
        runtime.start_sim_live({"source": "share", "plugin_id": "missing"})
    assert runtime.worker is None
