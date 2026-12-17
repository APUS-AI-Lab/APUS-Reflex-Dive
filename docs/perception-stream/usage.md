# 持续窗口采集与增量 OCR

适用于 macOS 上按窗口运行的后台配方。两个选项默认关闭。要求屏幕录制权限，读取和操作 AX 控件还需要辅助功能权限。只在信任且已授权的窗口上使用。

## 如何使用

在现有 ~/.reflexdive/config.toml 的 [vision] 段内增加以下键。不要重复创建该段。

```toml
stream_capture = true
incremental_ocr = true
```

也可以临时使用环境变量。用本分支源码运行时，在 worktree 根目录使用装好项目依赖的 Python。

```sh
python -m reflexdive windows
REFLEXDIVE_STREAM_CAPTURE=1 REFLEXDIVE_INCREMENTAL_OCR=1 python -m reflexdive watch -w "窗口标题" -u "导出完成" --dry-run
```

将变量设成 0 或删掉这两项配置，重启配方即可回到原路径。后台进程不会动态重载开关。

| 配方 | 持续采集 | 增量识别 |
| --- | --- | --- |
| Watch 仅提醒 | 新帧 | 无需候选，原本就没有 OCR |
| Watch 带动作、Sweep | 新帧 | 差分后提取 AX 和 OCR，每次重新合并与编号 |
| Catch | 按顺序读取仍在有效期内的缓存 | 归档图片做全页 OCR |
| 全屏、单次 once、Point、Voice、Do | 原路径 | 原路径 |

## 行为边界

- 新路径限单个窗口，每个配方进程独立缓存，最多 4 帧，按 32 MiB 限制环内像素。系统视频缓冲、取出的帧及 OCR 参考图另计。原始环形缓存不落盘。Catch 按原行为写截图和笔记。
- Watch、Sweep 要求采样开始之后的新帧。Catch 只消费一秒内、仍在环内的历史帧。过期或缺失时尝试同窗截图。丢帧、窗口变化或重新绑定会使旧状态无效。持续捕获无法修复浏览器自身停止渲染，也无法保证归档瞬时页面。
- 复用依据是同窗口、几何、比例下的完整 RGB 像素差分。局部变化以带上下文的全宽横带重识别。存在跨界文字、大范围变化、空结果、候选截断风险时全量复查。增量识别依赖 use_ocr=true。
- 带动作的 Watch 和 Sweep 以流帧检测变化。进入候选决策时补一张同窗截图，与执行前的单窗复核使用相同采集路径。若已从流退回截图，直接使用回退结果。额外截图会增加决策前耗时。
- 新路径的点击只对重新核验的唯一可访问控件执行。目标窗口、完整画面、位置、标签、控件角色、敏感状态或可用性无法核对时取消。动态画面可能导致保守拒绝。此时允许鼠标回退也不会绕过限制。
- 首次授权、进程退出和窗口隐藏会影响采集。窗口不可观察、身份校验失败或权限失效时停止，重新选择窗口后再启动。受本地策略限制的窗口仅允许明确配置的进程内 MLX 路径。屏幕上出现敏感内容时，应先停止配方。
- 模型频率仍由配方控制。默认远端配置可能发送所选画面及候选数据。区别于模型检测，帧缓存本身不产生网络请求。

## 复现

串行运行，避免多个录屏任务相互影响。第一项只使用脚本自己的 AppKit 窗口与 Apple Vision。第二项使用当前实际模型配置，把专用测试窗口的合成内容送入模型，通过 AXPress 操作该子进程里的预览按钮，核对按下计数和后续状态。勿对第三方业务窗口运行自动动作测试。

```sh
PYTHONPATH=. python scripts/verify_perception.py --seconds 6 --rounds 3 --interval 0.5 --output /tmp/rdive-matrix.json
PYTHONPATH=. python scripts/verify_window_action.py --output /tmp/rdive-action.json
```

长测参数为 --seconds 300 --rounds 3 --interval 1，四组、三种场景合计约 3 小时。短测能检查读帧、识别和复用行为，不能代替长测稳定性和能耗验收。
