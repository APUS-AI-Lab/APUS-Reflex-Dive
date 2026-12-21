<div align="center">

# APUS Reflex Dive

**开源 macOS 桌面副驾：后台窗口监控、语音指令与可验证桌面任务**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#快速开始)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#核心特性)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | **简体中文**

</div>

---

APUS Reflex Dive 是一个本地优先的 macOS 智能体。它可以监视指定窗口，通过 ScreenCaptureKit、macOS 辅助功能树与 Apple Vision OCR 理解屏幕内容，在单次快速推理中做出决策，并通过辅助功能 API 执行操作而不抢占焦点。

它保持引擎中立：可离线使用本地 Apple Silicon MLX 或 Ollama，也可使用自己的 API Key 连接任意云端决策端点；同时也开箱即用兼容开源的 **APUS Reflex** 决策模型 —— 详见 [基于 APUS Reflex](#apus-reflex-models)。

<div align="center">

**演示（19 秒）** —— Reflex Dive 对比 Skydive 官方 Mac 客户端：同一台 Mac、同一个 iPad Pro 页面，各自在 Chrome 中竞速完成五项配置。Reflex Dive 用时 8.7 秒，Skydive 用时 11.2 秒 —— 快 2.485 秒（22.2%）。

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive 对比 Skydive 演示 —— Chrome 中五项 iPad Pro 配置竞速" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ 观看 19 秒 Reflex Dive 对比 Skydive 演示视频（MP4，1.8 MB）</a> · 在 macOS 的 Chrome 中以 1280×720 实录

</div>

## 核心特性

- **原生 macOS 菜单栏应用** —— Swift + WebKit 弹窗，`.app` 内嵌自包含的 Python 3.13 运行时；无 Electron，无浏览器依赖
- **单窗口感知** —— ScreenCaptureKit 截屏、辅助功能树与 Apple Vision OCR；连续截屏与增量 OCR 需单独开启
- **零抢焦点** —— 后台输入使用保留的辅助功能控件（`AXPress`），不移动指针
- **失败关闭式安全刹车** —— 支付、订阅、删除与密码输入等敏感操作在置信度不足时会被硬拦截
- **五大内置场景** —— 补货看门狗（`watch`）、弹窗清理（`sweep`）、只读视觉光环（`point`）、幻灯片捕捉（`catch`）与语音助手（`voice`）
- **可验证的单窗口任务** —— `rdive do` 定位、滚动、点击或输入，并在所选窗口中检查执行结果
- **通用引擎自由** —— 本地 Apple Silicon MLX、本地 Ollama，或云端决策 API（APUS-Reflex、TypeSafe、Google Gemini、OpenAI、OpenRouter）
- **多 CLI 规划器升级** —— 自动检测 Claude Code CLI、OpenAI Codex CLI、Google Gemini CLI、Ollama 或 MLX
- **本地监视与归档** —— 场景静止时通过本地画面 diff 跳过重复模型调用
- **四种界面语言** —— 简体中文 / English / 日本語 / 한국어，内置 6 步聚光灯引导

## 快速开始

### 方式一 —— 安装 macOS 应用（`.pkg` 或 `.dmg`）

从 [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases) 下载 `APUS-Reflex-Dive-0.1.0-arm64.pkg`（原生双击安装器）或 `APUS-Reflex-Dive-0.1.0-arm64.dmg`（拖拽安装镜像）：

```bash
open APUS-Reflex-Dive-0.1.0-arm64.pkg
# 或：open APUS-Reflex-Dive-0.1.0-arm64.dmg，然后将 "APUS Reflex Dive.app" 拖入 Applications
```

从 `Applications` 启动 **APUS Reflex Dive**。应用内嵌可重定位的 Python 3.13 与核心视觉运行时，无需终端命令，也无需首次启动时从 PyPI 下载。点击菜单栏图标选择模型，并在 **系统设置 → 隐私与安全性** 中开启 **屏幕录制**（截屏）、**辅助功能**（操作）以及可选的 **麦克风**，然后重启应用。

本地构建仅使用临时（ad-hoc）签名，未经过 Apple 公证。请先核对发布来源与 SHA-256 校验值。若 Gatekeeper 提示 *"Apple 无法验证..."*，请点 **完成**，再到 **系统设置 → 隐私与安全性 → 安全性 → 仍要打开** 中放行该应用 —— 或从下方源码构建。

### 方式二 —— 从源码检出安装 CLI

需要 macOS 14+、Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/)，以及带 `swiftc` 的 Xcode 或 Command Line Tools。

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh
~/.local/bin/rdive --version
~/.local/bin/rdive ui
```

如需离线语音依赖，使用 `--voice`；如需 Apple Silicon MLX 及安装到 `~/Applications` 的原生应用，使用 `--mlx --with-app`。从更新后的检出再次运行安装脚本即可将 CLI 切换到该源码，并保留现有设置；旧版应用会保留在隐藏目录 `.rdive-previous.*` 中。

在浏览器中打开 **http://127.0.0.1:8765**（终端会打印带 token 的 URL）即可访问本地控制中心。按 Ctrl+C 停止；菜单栏应用是桌面等价形式。

### 方式三 —— 检查环境

```bash
rdive doctor
```

打印硬件、权限、当前后端与检测到的本地规划器。随后在 [模型与引擎配置](#model-setup) 中选择引擎。

<a id="apus-reflex-models"></a>

## 基于 APUS Reflex

Dive 保持引擎中立，同时也自然适配 **APUS Reflex** —— APUS AI Lab 开源的（Apache-2.0）决策模型系列。两个已发布权重均可通过 `apus` 协议（`/v1/systemone`）接入 Dive：

- **无循环架构** —— [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · 单遍读出，服务端模型 ID `APUS-Reflex2.1`
- **有循环架构** —— [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · 自适应深度 Loop Transformer，服务端模型 ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4 是一款面向本地部署的 **35B-A3B 稀疏 MoE** 决策模型，内置 **Loop Transformer** 与 **APUS-FlashKV** SSD KV-Cache 引擎。它可在本地零 API 费用独立运行 —— 最低 **16 GB Mac** 即可，原生 **1M Token 上下文** 最高可扩展至 **1,048 万**，聊天写码与毫秒级决策评分合于同一模型。

在 AutomationBench 1.5（公开 30/30 题，同机同口径 QSA）上，APUS Reflex 通过率为 **90.00%（27/30）**、avg_score **98.50%**；相比之下 [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) 为 **80.0%（24/30）** 与 **95.25%**。Qwen4 官方 Model Card 海报（`score.png`）上的 AutomationBench-AA **57.9%** 引自 Artificial Analysis，包含未开源的 AA 私有评测集，与上述公开 30 题集不直接可比。

完整评测与权重（Apache-2.0）见 [APUS AI Lab Hugging Face 组织主页](https://huggingface.co/apus-ailab)。

```bash
# 下载并在 :8000 启动服务
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
# 或：hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
# 或：ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false

# 然后将 Dive 指向该端点
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
```

端点与 `passes` / `tau_loop` 参数详见 [APUS-Reflex4-Loop 模型卡](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) 与 [APUS-Reflex2.1 模型卡](https://huggingface.co/apus-ailab/APUS-Reflex2.1)。其他引擎配置见 [模型与引擎配置](#model-setup)。

## 内置场景

| 场景 / CLI | 功能说明 |
| :--- | :--- |
| `rdive watch` | 静默监控补货、放票、CI 构建、下载或排队；通过 macOS 通知 / 语音提醒，并可选触发安全的后续 `AXPress` |
| `rdive sweep` | 自动关闭 Cookie 弹窗、促销横幅与「跳过广告」浮层，同时硬拦截 `Subscribe / Pay / Install / Delete` |
| `rdive point` | 只读模式：定位任意被遮挡的设置或按钮，并在其上绘制半透明脉冲光环，**零点击** |
| `rdive catch` | 后台监视课程、直播或会议，将清晰 PNG 幻灯片与双语 OCR 归档到 `notes.md` |
| `rdive voice` | 本地 Whisper 转写语音；配置的决策服务在转交命令前检查意图与完整性 |
| `rdive do` | 定位控件、滚动、点击或输入，并检查执行结果；默认 4 轮，长任务最多 16 轮 |

### 预览单窗口任务

在本地构建中，先查看可用窗口，并将 `12345` 替换为已获准测试窗口的 ID。此示例需要已登录的 Codex CLI 以及配置好的 Reflex 决策引擎。

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

dry run（`--dry-run`）只提出第一步动作后退出，不进行输入；它可能会把目标、截图和可见控件标签发送给所选服务。由于目标尚未完成，预览会返回非零退出码。核对目标后再移除 `--dry-run`。可在菜单中暂停或取消任务。范围与恢复说明见 [任务控制与复验](docs/feat-task-loop/使用与复验.md)。

## 原生 macOS 菜单栏应用

菜单弹出前会识别当前窗口并预选，你也可以手动改选。设置中可分别配置决策与规划器的 URL、模型 ID 和 API Key。通过本地 CLI 按钮选择规划器后保存即可。已安装的二进制可能仍需登录；运行 `rdive doctor` 可查看当前选择。

菜单栏弹窗是 Swift + WebKit 外壳，`.app` 内嵌自包含的 Python 3.13 + PyObjC 运行时。首页可像 Apple 提醒事项一样勾选任意后台场景，支持 **简体中文 / English / 日本語 / 한국어** 切换、内置 6 步聚光灯引导，以及按需安装离线 Whisper 语音。

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive 首页清单" width="240" /><br/>
      <sub><b>清单式首页</b><br/>点按圆圈即可守护</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive 设置与模型选择" width="240" /><br/>
      <sub><b>通用模型选择器</b><br/>本地 MLX、Ollama 与云端 API</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive 聚光灯引导" width="240" /><br/>
      <sub><b>聚光灯引导</b><br/>4 种语言的 6 步上手</sub>
    </td>
  </tr>
</table>

</div>

## 环境要求

- macOS 14 Sonoma 或更高版本，Apple Silicon
- 源码安装需要 Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/) 以及带 `swiftc` 的 Xcode 或 Command Line Tools
- Node.js 为可选项，用于运行菜单交互 UI 测试
- 权限：**屏幕录制**（截屏）、**辅助功能**（操作）、**麦克风**（语音，可选）

<a id="model-setup"></a>

## 模型与引擎配置

配置位于 `~/.reflexdive/config.toml`。

```bash
# 查看硬件、权限、当前后端与本地 CLI
rdive doctor

# 随时切换推理后端
rdive config use mlx      # 100% 离线 Apple Silicon MLX
rdive config use ollama   # 100% 离线本地 Ollama
rdive config use remote   # 远程 APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # 远程可达时优先，自动故障转移至本地

# 配置任意 BYOK 云端决策端点
rdive config set \
  --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

# 在 :8787 启动兼容 OpenAI Decisions 的本地网关
rdive bridge --port 8787
```

`--remote-protocol` 支持 `auto`、`apus`、`typesafe`、`google`、`openai` 与 `openrouter`。设为 `auto` 时会根据端点 URL 与模型 ID 自动推断协议。

`apus` 协议面向 **APUS Reflex** 端点（本版本默认 `http://127.0.0.1:8100`，模型 `APUS-Reflex2.1`）。将 `--remote-url` / `--remote-model` 指向 Reflex 2.1 或 Reflex 4 Loop 服务，或任意本地 MLX 部署，即可将其作为决策引擎。模型地址与服务示例见 [基于 APUS Reflex](#apus-reflex-models)。

## 命令行参考

| 命令 | 用途 |
| :--- | :--- |
| `rdive doctor` | 显示硬件、权限、当前后端与检测到的本地规划器 |
| `rdive init` | 在 `~/.reflexdive/config.toml` 生成新的配置文件 |
| `rdive config` | 查看或切换后端，更新远程 / MLX / Ollama / 规划器设置 |
| `rdive ui` | 启动本地 Web 控制中心 |
| `rdive menubar` | 启动原生 macOS 菜单栏面板 |
| `rdive mlx` | 检查 Apple Silicon MLX，或在 `:8100` 启动本地 MLX 服务 |
| `rdive watch` | 后台监视补货、构建、下载与排队 |
| `rdive sweep` | 关闭安全浮层，同时拦截支付与安装操作 |
| `rdive point` | 在定位到的目标上绘制只读视觉光环 |
| `rdive catch` | 监视窗口并归档幻灯片与高亮 |
| `rdive voice` | 本地 Whisper 语音指令循环 |
| `rdive do` | 通过规划器与 Reflex 校验执行单窗口任务 |
| `rdive bridge` | 提供兼容 OpenAI Decisions 的本地 `/v1/decisions` 与 `/v1/systemone` 网关 |
| `rdive recipe` | 列出、查看、导入或运行社区 YAML recipe |
| `rdive windows` | 列出可截屏窗口及其 ID |

运行 `rdive <命令> --help` 查看完整参数。

## 文档

- [任务控制与复验](docs/feat-task-loop/使用与复验.md)
- [架构概览](docs/ARCHITECTURE.md)
- [场景说明](docs/SCENARIOS.md)
- [项目原则](docs/PROJECT_PRINCIPLES.md)
- [macOS 签名与公证指南](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [真机 L1–L4 验证报告](docs/testing/REAL_MAC_VERIFICATION_REPORT.md)
- [持续采集与增量 OCR](docs/perception-stream/usage.md)

## 教程

- [社区 Recipe](recipes/community/) —— 可直接运行的 YAML 包：补货监视、弹窗清理、CI 构建监视与会议幻灯片记录
- [场景说明](docs/SCENARIOS.md) —— 何时使用 `watch`、`sweep`、`point`、`catch`、`voice` 与 `do`
- [任务控制与复验](docs/feat-task-loop/使用与复验.md) —— `rdive do` 的范围、限制与恢复

## 验证

`scripts/verify_user_mac.py` 会针对构建好的应用或 DMG 执行端到端验证，并报告延迟、焦点保持与安全刹车行为：

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.0-arm64.dmg
```

验证内容包括但不限于：

- 原生感知：窗口枚举、ScreenCaptureKit 截屏、AX 树与 Vision OCR
- 决策延迟：所选决策后端的 P50 / P95 / 平均延迟
- 不抢焦点的弹窗清理，并记录指针位移
- 后台补货看门狗与静默 `AXPress`
- 只读 Look & Point 光环，零点击
- 离线语音以及针对支付控件的失败关闭式红灯安全刹车

每次发布请记录提交号、macOS 版本、架构、模型配置及生成的 JSON 报告。

> **macOS 实用提示**：监视后台 Chromium/Edge 标签页时，请让浏览器窗口露出一小条（分屏或露出边角）。当 Chromium 窗口被不透明窗口 100% 遮挡时，macOS 的 Window Occlusion Tracker 会暂停 GPU 重绘与 JS 计时器。

<a id="local-builds-for-every-pr"></a>

## 开发

构建并校验 `dist/` 中的 wheel、自包含 App、DMG 与 `.pkg` 安装器，不会改动已安装的应用或配置：

```bash
./scripts/check_local_build.sh
```

完整的开发环境、分步构建命令与 PR 检查清单见 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)。

## 故障排查

| 现象 | 处理方式 |
| :--- | :--- |
| 窗口标题缺失或截屏为空白 | 在 **系统设置 → 隐私与安全性 → 屏幕与系统音频录制** 中删除旧的应用记录，重新添加唯一的已安装应用并重启 |
| 后台操作无效果 | 确认已为应用开启 **辅助功能**；部分应用在控件被按下时会自行激活 |
| `rdive doctor` 未检测到规划器 | 安装并登录受支持的 CLI（Claude Code、Codex、Gemini），或选择 Ollama / MLX 作为规划器 |
| 后台 Chromium 标签页停止刷新 | 让浏览器窗口露出一部分；完全被遮挡的 Chromium 窗口会暂停重绘 |
| Gatekeeper 拦截本地构建的应用 | 点 **完成**，再到 **系统设置 → 隐私与安全性 → 安全性 → 仍要打开** 放行 |

## 参与社区

- **社区 Recipe** —— 可分享的 YAML 包位于 [`recipes/community/`](recipes/community/)，可在 **设置 → 高级选项与社区 YAML** 中导入，或使用 `rdive recipe import <file>`
- **问题反馈** —— 在 [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues) 报告问题或提出需求
- **讨论区** —— 在 [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions) 提问或分享工作流

## 参与贡献

欢迎参与贡献。开发环境、PR 检查清单与编码约定见 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)，英文版见 [CONTRIBUTING.md](CONTRIBUTING.md)。提交 PR 前请运行 `./scripts/check_local_build.sh` 并附上结果。

- 提交保持聚焦、清晰
- 修改弹窗文案时同步维护全部四种语言（`zh`、`en`、`ja`、`ko`）
- 行为变更请补充或更新测试
- 不要提交凭据、个人端点或私密截图

## 许可证

本项目基于 **Apache License 2.0** 开源，完整条款见 [LICENSE](LICENSE)，或访问 <http://www.apache.org/licenses/LICENSE-2.0>。
