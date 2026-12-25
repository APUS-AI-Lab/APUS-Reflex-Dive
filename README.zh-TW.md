<div align="center">

# APUS Reflex Dive

**開源 macOS 桌面副駕：背景視窗監控、語音指令與可驗證桌面任務**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#快速開始)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#核心特性)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | **繁體中文** | [日本語](README.ja.md) | [한국어](README.ko.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Español](README.es.md)

</div>

---

APUS Reflex Dive 是一個本地優先的 macOS 智慧代理。它監控指定視窗，透過 ScreenCaptureKit、macOS 輔助使用樹與 Apple Vision OCR 理解螢幕內容，在單次快速推論中做出決策，並透過輔助使用 API 執行操作而不搶奪焦點。

它保持引擎中立：可離線使用本地 Apple Silicon MLX 或 Ollama，也可使用自己的 API Key 連接任意雲端決策端點；同時也開箱即用相容開源的 **APUS Reflex** 決策模型 —— 詳見 [基於 APUS Reflex](#apus-reflex-models)。

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive 首頁清單" width="220" /><br/>
      <sub><b>清單式首頁</b><br/>點按圓圈即可守護</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive 設定與模型選擇" width="220" /><br/>
      <sub><b>通用模型選擇器</b><br/>本地 MLX、Ollama 與雲端 API</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive 聚光燈引導" width="220" /><br/>
      <sub><b>聚光燈引導</b><br/>4 種語言的 6 步上手</sub>
    </td>
  </tr>
</table>

<sub>原生 Swift + WebKit 選單列彈出視窗，內嵌自包含 Python 3.13 執行環境 —— 無 Electron，無瀏覽器依賴。選單彈出前自動預選目前視窗文件，決策與規劃器各自獨立設定 URL、模型 ID 與 API Key，並內建 简体中文 / English / 日本語 / 한국어 四種語言的 6 步引導。</sub>

<br/>

**示範（19 秒）** —— Reflex Dive 對比 Skydive 官方 Mac 用戶端：同一台 Mac、同一個 iPad Pro 頁面，各自在 Chrome 中競速完成五項設定。Reflex Dive 用時 8.7 秒，Skydive 用時 11.2 秒 —— 快 2.485 秒（22.2%）。

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive 對比 Skydive 示範 —— Chrome 中五項 iPad Pro 設定競速" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ 觀看 19 秒 Reflex Dive 對比 Skydive 示範影片（MP4，1.8 MB）</a>

</div>

<a id="核心特性"></a>

## 核心特性

- **原生 macOS 選單列應用** —— Swift + WebKit 彈出視窗，`.app` 內嵌自包含的 Python 3.13 執行環境；無 Electron，無瀏覽器依賴
- **單視窗感知** —— ScreenCaptureKit 擷取、輔助使用樹與 Apple Vision OCR；連續擷取與增量 OCR 需單獨開啟
- **零搶焦點** —— 背景輸入使用保留的輔助使用控制項（`AXPress`），不移動指標
- **失敗關閉式安全煞車** —— 付款、訂閱、刪除與密碼輸入等敏感操作在信心度不足時會被強制攔截
- **五大內建場景** —— 補貨監看（`watch`）、彈窗清理（`sweep`）、唯讀視覺光環（`point`）、簡報擷取（`catch`）與語音助手（`voice`），另有 `rdive do` 可驗證單視窗任務
- **通用引擎自由** —— 本地 Apple Silicon MLX、本地 Ollama，或雲端決策 API（APUS-Reflex、TypeSafe、Google Gemini、OpenAI、OpenRouter）
- **多 CLI 規劃器升級** —— 自動偵測 Claude Code CLI、OpenAI Codex CLI、Google Gemini CLI、Ollama 或 MLX
- **本地監控與歸檔** —— 場景靜止時透過本地畫面 diff 跳過重複模型呼叫
- **四種介面語言** —— 简体中文 / English / 日本語 / 한국어

<a id="快速開始"></a>

## 快速開始

### 方式一 —— 安裝 macOS 應用（`.pkg` 或 `.dmg`）

從 [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases) 下載 `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg`（雙擊安裝器）或 `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg`（拖曳安裝映像）。

從 `Applications` 啟動 **APUS Reflex Dive**。應用內嵌可重定位的 Python 3.13 與核心視覺執行環境，無需終端指令，也無需首次啟動時從 PyPI 下載。點擊選單列圖示選擇模型，並在 **系統設定 → 隱私權與安全性** 中開啟 **螢幕錄製**、**輔助使用** 以及可選的 **麥克風**，然後重新啟動應用。

本地建置僅使用臨時（ad-hoc）簽署，未經過 Apple 公證。請先核對發布來源與 SHA-256 校驗值。若 Gatekeeper 提示 *"Apple 無法驗證..."*，請點 **完成**，再到 **系統設定 → 隱私權與安全性 → 安全性 → 仍要開啟** 中允許該應用 —— 或從下方原始碼建置。

### 方式二 —— 從原始碼檢出安裝 CLI

需要 macOS 14+、Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/)，以及帶 `swiftc` 的 Xcode 或 Command Line Tools。

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # 可加 --voice，或 --mlx --with-app
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765（終端列印帶 token 的 URL）
```

從更新後的檢出再次執行安裝腳本即可將 CLI 切換到該原始碼，並保留現有設定；舊版應用會保留在隱藏目錄 `.rdive-previous.*` 中。按 Ctrl+C 停止 Web 控制中心；選單列應用是桌面等效形式。

<a id="apus-reflex-models"></a>

## 基於 APUS Reflex

Dive 保持引擎中立，同時也自然適配 **APUS Reflex** —— APUS AI Lab 開源的（Apache-2.0）決策模型系列。兩個已發布權重均可透過 `apus` 協定（`/v1/systemone`）接入 Dive：

- **無循環架構** —— [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · 單遍讀出，服務端模型 ID `APUS-Reflex2.1`
- **有循環架構** —— [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · 自適應深度 Loop Transformer，服務端模型 ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4 是一款面向本地部署的 **35B-A3B 稀疏 MoE** 決策模型，內建 **Loop Transformer** 與 **APUS-FlashKV** SSD KV-Cache 引擎。它可在本地零 API 費用獨立執行 —— 最低 **16 GB Mac** 即可，原生 **1M Token 上下文** 最高可擴展至 **1,048 萬**，聊天寫碼與毫秒級決策評分合於同一模型。

在 AutomationBench 1.5（公開 30/30 題，同機同口徑 QSA）上，APUS Reflex 通過率為 **90.00%（27/30）**、avg_score **98.50%**；相較之下 [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) 為 **80.0%（24/30）** 與 **95.25%**。Qwen4 官方 Model Card 海報（`score.png`）上的 AutomationBench-AA **57.9%** 引自 Artificial Analysis，包含未開源的 AA 私有評測集，與上述公開 30 題集不直接可比。完整評測與權重見 [APUS AI Lab Hugging Face 組織首頁](https://huggingface.co/apus-ailab)。

```bash
# 1. 下載權重並啟動 /v1/systemone 服務（預設監聽 8000 連接埠）
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# 或無循環 vLLM（APUS-Reflex2.1，支援 Docker 或現有 CUDA 環境）：
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # 本機 CUDA 環境可去掉 --docker
# 若服務部署在遠端 GPU 主機，可透過 SSH 隧道轉發 8000 連接埠：
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. 將 Dive 指向該 /v1/systemone 端點
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# （若啟動 APUS-Reflex2.1，請將 --remote-model 改為 APUS-Reflex2.1）

# 或透過 Ollama 本機執行 GGUF（走獨立的 ollama 後端）：
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

端點與 `passes` / `tau_loop` 參數詳見 [APUS-Reflex4-Loop 模型卡](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) 與 [APUS-Reflex2.1 模型卡](https://huggingface.co/apus-ailab/APUS-Reflex2.1)。

## 內建場景

| 場景 / CLI | 功能說明 |
| :--- | :--- |
| `rdive watch` | 靜默監控補貨、放票、CI 建置、下載或排隊；透過 macOS 通知 / 語音提醒，並可選觸發安全的後續 `AXPress` |
| `rdive sweep` | 自動關閉 Cookie 彈窗、促銷橫幅與「略過廣告」浮層，同時強制攔截 `Subscribe / Pay / Install / Delete` |
| `rdive point` | 唯讀模式：定位任意被遮擋的設定或按鈕，並在其上繪製半透明脈衝光環，**零點擊** |
| `rdive catch` | 背景監視課程、直播或會議，將清晰 PNG 簡報與雙語 OCR 歸檔到 `notes.md` |
| `rdive voice` | 本地 Whisper 轉寫語音；設定的決策服務在轉交指令前檢查意圖與完整性 |
| `rdive do` | 定位控制項、捲動、點擊或輸入，並檢查執行結果；預設 4 輪，長任務最多 16 輪 |

### 預覽單視窗任務

在本地建置中，先查看可用視窗，並將 `12345` 替換為已獲准測試視窗的 ID。此範例需要已登入的 Codex CLI 以及設定好的 Reflex 決策引擎。

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

dry run（`--dry-run`）只提出第一步動作後結束，不進行輸入；它可能會把目標、截圖與可見控制項標籤傳送給所選服務。由於目標尚未完成，預覽會回傳非零結束碼。核對目標後再移除 `--dry-run`。範圍與復原說明見 [任務控制與複驗](docs/feat-task-loop/使用与复验.md)。

## 環境需求

- macOS 14 Sonoma 或更高版本，Apple Silicon
- 原始碼安裝需要 Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/) 以及帶 `swiftc` 的 Xcode 或 Command Line Tools；Node.js 為可選，用於執行選單互動 UI 測試
- 權限：**螢幕錄製**（擷取）、**輔助使用**（操作）、**麥克風**（語音，可選）

<a id="model-setup"></a>

## 模型與引擎設定

設定位於 `~/.reflexdive/config.toml`。

```bash
rdive doctor              # 查看硬體、權限、目前後端與本地 CLI
rdive config use mlx      # 100% 離線 Apple Silicon MLX
rdive config use ollama   # 100% 離線本地 Ollama
rdive config use remote   # 遠端 APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # 遠端可達時優先，自動容錯移轉至本地

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # 相容 OpenAI Decisions 的本地閘道
```

`--remote-protocol` 支援 `auto`、`apus`、`typesafe`、`google`、`openai` 與 `openrouter`；設為 `auto` 時會依端點 URL 與模型 ID 自動推斷協定。`apus` 協定預設 `http://127.0.0.1:8100`，本版本模型為 `APUS-Reflex2.1`。

## 命令列參考

| 命令 | 用途 |
| :--- | :--- |
| `rdive doctor` | 顯示硬體、權限、目前後端與偵測到的本地規劃器 |
| `rdive init` | 在 `~/.reflexdive/config.toml` 產生新的設定檔 |
| `rdive config` | 查看或切換後端，更新遠端 / MLX / Ollama / 規劃器設定 |
| `rdive ui` | 啟動本地 Web 控制中心 |
| `rdive menubar` | 啟動原生 macOS 選單列面板 |
| `rdive mlx` | 檢查 Apple Silicon MLX，或在 `:8100` 啟動本地 MLX 服務 |
| `rdive watch` | 背景監視補貨、建置、下載與排隊 |
| `rdive sweep` | 關閉安全浮層，同時攔截付款與安裝操作 |
| `rdive point` | 在定位到的目標上繪製唯讀視覺光環 |
| `rdive catch` | 監視視窗並歸檔簡報與重點 |
| `rdive voice` | 本地 Whisper 語音指令迴圈 |
| `rdive do` | 透過規劃器與 Reflex 校驗執行單視窗任務 |
| `rdive bridge` | 提供相容 OpenAI Decisions 的本地 `/v1/decisions` 與 `/v1/systemone` 閘道 |
| `rdive recipe` | 列出、查看、匯入或執行社群 YAML recipe |
| `rdive windows` | 列出可擷取視窗及其 ID |

執行 `rdive <命令> --help` 查看完整參數。

## 文件

- [任務控制與複驗](docs/feat-task-loop/使用与复验.md) · [架構概覽](docs/ARCHITECTURE.md) · [場景說明](docs/SCENARIOS.md) · [專案原則](docs/PROJECT_PRINCIPLES.md)
- [連續擷取與增量 OCR](docs/perception-stream/usage.md) · [實機 L1–L4 驗證報告](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [macOS 簽署與公證指南](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [社群 Recipe](recipes/community/) —— 可直接執行的 YAML 套件：補貨監視、彈窗清理、CI 建置監視與會議簡報記錄

## 驗證

`scripts/verify_user_mac.py` 會針對建置好的應用或 DMG 執行端對端驗證，並回報延遲、焦點保持與安全煞車行為：

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

驗證涵蓋原生感知（視窗列舉、ScreenCaptureKit、AX 樹與 Vision OCR）、決策延遲（P50 / P95 / 平均）、不搶焦點的彈窗清理與補貨監看、唯讀光環，以及針對付款控制項的失敗關閉式安全煞車。每次發布請記錄提交號、macOS 版本、架構、模型設定及 JSON 報告。

> **macOS 實用提示**：監視背景 Chromium/Edge 分頁時，請讓瀏覽器視窗露出一小條（分割畫面或露出邊角）。當 Chromium 視窗被不透明視窗 100% 遮擋時，macOS 的 Window Occlusion Tracker 會暫停 GPU 重繪與 JS 計時器。

<a id="local-builds-for-every-pr"></a>

## 開發

建置並校驗 `dist/` 中的 wheel、自包含 App、DMG 與 `.pkg` 安裝器，不會改動已安裝的應用或設定：

```bash
./scripts/check_local_build.sh
```

開發環境、分步建置命令與 PR 檢查清單見 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)（简体中文）與 [CONTRIBUTING.md](CONTRIBUTING.md)（English）。

## 疑難排解

| 現象 | 處理方式 |
| :--- | :--- |
| 視窗標題缺失或擷取為空白 | 在 **系統設定 → 隱私權與安全性 → 螢幕與系統音訊錄製** 中刪除舊的應用記錄，重新加入唯一的已安裝應用並重新啟動 |
| 背景操作無效果 | 確認已為應用開啟 **輔助使用**；部分應用在控制項被按下時會自行啟用 |
| `rdive doctor` 未偵測到規劃器 | 安裝並登入受支援的 CLI（Claude Code、Codex、Gemini），或選擇 Ollama / MLX 作為規劃器 |
| 背景 Chromium 分頁停止重新整理 | 讓瀏覽器視窗露出一部分；完全被遮擋的 Chromium 視窗會暫停重繪 |
| Gatekeeper 攔截本地建置的應用 | 點 **完成**，再到 **系統設定 → 隱私權與安全性 → 安全性 → 仍要開啟** 允許 |

## 參與社群

- **社群 Recipe** —— 可分享的 YAML 套件位於 [`recipes/community/`](recipes/community/)，可在 **設定 → 進階選項與社群 YAML** 中匯入，或使用 `rdive recipe import <file>`
- **問題回報** —— 在 [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues) 回報問題或提出需求
- **討論區** —— 在 [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions) 提問或分享工作流程

## 參與貢獻

歡迎參與貢獻 —— 見 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) 與 [CONTRIBUTING.md](CONTRIBUTING.md)。提交 PR 前請執行 `./scripts/check_local_build.sh` 並附上結果。

- 提交保持聚焦、清晰
- 修改彈出視窗文案時同步維護全部四種語言（`zh`、`en`、`ja`、`ko`）
- 行為變更請補充或更新測試
- 不要提交憑證、個人端點或私密截圖

## 授權條款

本專案基於 **Apache License 2.0** 開源，完整條款見 [LICENSE](LICENSE)，或造訪 <http://www.apache.org/licenses/LICENSE-2.0>。
