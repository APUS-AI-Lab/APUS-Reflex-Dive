# TL;DR
从 8a2fc85 开发 API 设置与自动窗口选择。
原生前后对照通过。完整依赖 921 项通过，覆盖率约 84%。
开源主目录与 Pro 分离，回退时保留用户最新配置。

## 本轮交付物
- `README.md`，255 行，使用说明和验收入口
- `docs/fix-endpoint-settings/design.md`，30 行，设计与验收方法
- `docs/fix-endpoint-settings/evidence/endpoint-en.png`，60599 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/evidence/endpoint-ja.png`，62164 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/evidence/endpoint-ko.png`，57394 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/evidence/endpoint-zh.png`，63627 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/evidence/native-after.json`，33 行，原生 WKWebView 测试结果
- `docs/fix-endpoint-settings/evidence/native-before.json`，26 行，原生 WKWebView 测试结果
- `docs/fix-endpoint-settings/evidence/updated-active.png`，62785 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/evidence/updated-home.png`，57200 字节，独立测试配置，菜单截图
- `docs/fix-endpoint-settings/verification.md`，29 行，设计与验收方法
- `reflexdive/cli.py`，672 行，doctor 真实 CLI 诊断
- `reflexdive/client/planner.py`，655 行，统一发现和执行路径
- `reflexdive/ui/server.py`，1035 行，自动目标许可范围和服务状态
- `reflexdive/ui/static/app.js`，2003 行，端点草稿、CLI 状态和自动窗口
- `reflexdive/ui/static/index.html`，479 行，两套服务配置和 CLI 开关
- `reflexdive/ui/static/styles.css`，1146 行，紧凑布局与勾选状态
- `reflexdive/ui/static/task-panel.js`，356 行，已绑定任务的选择保护
- `scripts/macos_app_main.swift`，514 行，标准编辑响应链、焦点快照和 Finder PATH
- `tasks/lessons.md`，8 行，计划与复核
- `tasks/todo.md`，33 行，计划与复核
- `tests/test_macos_editing.py`，60 行，回归与边界验证
- `tests/test_planner_discovery.py`，162 行，回归与边界验证
- `tests/test_task_ui_assets.py`，706 行，回归与边界验证
- `tests/test_ui_workflows.py`，807 行，回归与边界验证
- `tests/test_window_autoselect.py`，59 行，回归与边界验证
- `tasks/fix-endpoint-settings/handoff.md`，51 行，工作树交接。

## 设计约束
输入命令仅交给原生响应链。保留手选和任务绑定，目标消失不能换窗继续。禁止把地址、密钥、用户名或剪贴板内容写入日志。

## 已踩坑与真实行为
菜单与终端的 PATH 可能不同。Finder 默认无法发现用户安装的 CLI。系统权限与 CLI 可执行、模型登录是不同的信号。原先 4.5 秒状态刷新会重置已失焦的草稿。只看浏览器测试无法覆盖原生粘贴。

## 下一里程碑任务清单
- [ ] 多机检查不同 Node 安装方式及辅助功能权限。
- [ ] 验证多桌面切换与用户修改权限后的交互。

## 分支与部署状态
worktree-fix-endpoint-settings，基线 8a2fc85。开源 main 快进交付，保留 Pro 副本。当前切换情况以 GitHub、实际进程、CLI 和签名复查为准。未运行云端 CI 或公证。

## 冷启动 checklist
- [ ] 先看 docs/fix-endpoint-settings/verification.md 及原生对照，再核对 git status、分支和远端。
- [ ] 核实实际启动的 App 路径和 rdive doctor，勿向公共 issue 分享服务 URL 或密钥。
- [ ] 本机构建用 ./scripts/check_local_build.sh。
