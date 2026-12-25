"""桌面监控在独立进程中运行，停止时释放视觉库、采集缓冲和全部追踪状态。"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
from pathlib import Path

from .server import UIRuntime

_IDLE = {"ok": True, "running": False, "live": None}


class DesktopRuntime(UIRuntime):
    def __init__(self, *, auth_token=None):
        super().__init__(auth_token=auth_token)
        self._monitor_lock = threading.RLock()
        self.worker = None
        self._channel = None

    def _call(self, op, payload=None):
        with self._monitor_lock:
            if self._channel is None:
                raise ValueError("监控已结束，请重新选择窗口。")
            try:
                self._channel.write(json.dumps([op, payload], allow_nan=False).encode() + b"\n")
                self._channel.flush()
                line = self._channel.readline()
                if not line:
                    raise EOFError
                reply = json.loads(line)
            except (OSError, EOFError, json.JSONDecodeError) as exc:
                self.stop_sim_live()
                raise ValueError("监控进程已中断，请重新拖入窗口。") from exc
            if "error" in reply:
                raise ValueError(reply["error"])
            return reply

    def start_sim_live(self, payload):
        with self._monitor_lock:
            self.stop_sim_live()
            try:
                host, child = socket.socketpair()
                with host, child:
                    host.settimeout(8)
                    self.worker = subprocess.Popen(
                        [sys.executable, "-B", "-m", "reflexdive.ui.live_process", str(child.fileno())],
                        pass_fds=(child.fileno(),),
                        cwd=Path(__file__).resolve().parents[2],
                        stdin=subprocess.DEVNULL,
                    )
                    self._channel = host.makefile("rwb")
                return self._call("start", payload)
            except Exception:
                self.stop_sim_live()
                raise

    def submit_sim_frame(self, payload):
        return self._call("frame", payload)

    def sim_live_status(self):
        with self._monitor_lock:
            if self.worker is None:
                return dict(_IDLE)
            result = self._call("status")
            if not result["running"]:
                self.stop_sim_live()
            return result

    def stop_sim_live(self):
        with self._monitor_lock:
            worker, self.worker = self.worker, None
            if self._channel is not None:
                try:
                    self._channel.close()
                except OSError:
                    pass
                self._channel = None
            if worker is not None:
                try:
                    worker.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    worker.terminate()
                    try:
                        worker.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait()
            return dict(_IDLE)


def _serve(fd):
    runtime = UIRuntime()
    try:
        with socket.socket(fileno=fd) as s, s.makefile("rwb") as channel:
            for line in channel:
                command, payload = json.loads(line)
                try:
                    if command == "start":
                        reply = runtime.start_sim_live(payload)
                    elif command == "frame":
                        reply = runtime.submit_sim_frame(payload)
                    elif command == "status":
                        reply = runtime.sim_live_status()
                    else:
                        raise ValueError("无法识别监控请求。")
                except ValueError as error:
                    reply = {"error": str(error)}
                except Exception:
                    reply = {"error": "窗口分析失败，请检查权限和视频播放状态。"}
                channel.write(json.dumps(reply, allow_nan=False).encode() + b"\n")
                channel.flush()
    finally:
        runtime.stop_sim_live()


if __name__ == "__main__":
    _serve(int(sys.argv[1]))
