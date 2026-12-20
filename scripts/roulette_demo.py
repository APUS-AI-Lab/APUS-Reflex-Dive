"""在 macOS 桌面打开支持真实窗口拖入的轮盘演示。"""

import argparse
import platform
import secrets
import subprocess
import tempfile
import threading
import webbrowser
from pathlib import Path

from reflexdive.ui.server import create_ui_server


def build_desktop(output: Path) -> None:
    source = Path(__file__).with_name("roulette_window.swift")
    target = f"{platform.machine()}-apple-macosx14.0"
    subprocess.run(
        ["/usr/bin/xcrun", "swiftc", "-parse-as-library", "-target", target, str(source), "-o", str(output)],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="在浏览器中打开，使用手动共享")
    args = parser.parse_args()
    token = secrets.token_urlsafe(32)
    server, runtime = create_ui_server(port=0, auth_token=token, isolate_live=True)
    url = f"http://127.0.0.1:{server.server_port}/sim?token={token}"
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        if args.browser:
            webbrowser.open(url)
            print(
                "网页版只接收视频文件拖放。要拖入窗口，请去掉 --browser 重新启动。按 Control+C 停止。",
                flush=True,
            )
            worker.join()
            return
        with tempfile.TemporaryDirectory(prefix="apus-roulette-") as folder:
            executable = Path(folder) / "APUS-Roulette"
            print("正在启动桌面演示…", flush=True)
            try:
                build_desktop(executable)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise SystemExit("桌面版需要 macOS 14 及以上版本和 Xcode 命令行工具。") from exc
            print("请使用没有地址栏的“APUS Reflex Dive · 轮盘落点预测”独立窗口。", flush=True)
            print("把播放窗口的标题栏拖到左屏，出现青色边框后松手。关窗或按 Control+C 退出。", flush=True)
            subprocess.run([str(executable)], input=url + "\n", text=True, check=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        runtime.stop_sim_live()
        server.server_close()


if __name__ == "__main__":
    main()
