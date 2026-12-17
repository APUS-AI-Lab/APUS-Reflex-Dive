# TL;DR
持续流和增量 OCR 已在独立分支实现，默认关闭。
受控 Mac 窗口真实模型最终 4/4，自动测试 48 项通过。
微基准有延迟退化，不提升为默认配置。

## 本轮交付物
- docs/perception-stream/action-runs.json　32 行　试验数据
- docs/perception-stream/design.html　28 行　设计、验收与交接
- docs/perception-stream/final12.json　45 行　试验数据
- docs/perception-stream/fresh.json　21 行　试验数据
- docs/perception-stream/matrix.json　45 行　试验数据
- docs/perception-stream/usage.md　49 行　设计、验收与交接
- docs/perception-stream/verification.md　38 行　设计、验收与交接
- reflexdive/config.py　310 行　运行代码
- reflexdive/engine/incremental.py　105 行　运行代码
- reflexdive/engine/perception.py　202 行　运行代码
- reflexdive/mac/adapter.py　113 行　运行代码
- reflexdive/mac/ax.py　403 行　运行代码
- reflexdive/mac/capture.py　323 行　运行代码
- reflexdive/mac/stream.py　294 行　运行代码
- reflexdive/recipes/slide_catcher.py　173 行　运行代码
- reflexdive/recipes/sweeper.py　141 行　运行代码
- reflexdive/recipes/watchdog.py　161 行　运行代码
- scripts/verify_perception.py　302 行　真机验证脚本
- scripts/verify_window_action.py　227 行　真机验证脚本
- tasks/lessons.md　4 行　设计、验收与交接
- tasks/perception-stream/notes.md　7 行　设计、验收与交接
- tasks/todo.md　12 行　设计、验收与交接
- tests/test_incremental.py　87 行　回归测试
- tests/test_recipe_perception.py　243 行　回归测试
- tests/test_stream.py　182 行　回归测试
- tasks/perception-stream/handoff.md　50 行　交接入口

## 设计约束
帧缓存限制在单窗口，缓存中不可保留可执行的 AX 引用。动作输入与复核用同种截图源。重新采集不可重放动作。功能与性能分开验收。

## 已踩坑与真实行为
流帧和单次截图可能有全屏小色差，等稳定帧仍有拒绝。采集实验并行会产生干扰，必须串行。真机样例仅限脚本自己创建的 AppKit 窗口。

## 下一里程碑
- [ ] 记录实际画面提交时点与不同轮询相位，重测事件延迟
- [ ] 补 Chrome 遮挡、跨屏、撤权及 Sweep、Catch 真机验收
- [ ] 短测达标后做三小时长测和整机功耗对照

## 分支与部署
worktree-perception-stream 基于 1784cd4。合并准备中已单独提交全仓 Ruff 格式修复 d32dd4a，22 个文件语法树一致，合并候选与保留本地改动的预演各 48 项通过。用 git log 和 origin/main 核对最终合并情况。未部署。

## 冷启动 checklist
- [ ] 先读 docs/perception-stream/verification.md 和 usage.md
- [ ] 复核 git status、worktree 和分支进度，再按脚本串行验证
