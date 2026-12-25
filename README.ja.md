<div align="center">

# APUS Reflex Dive

**オープンソースの macOS デスクトップ副操縦士：バックグラウンドウィンドウ監視、音声コマンド、検証可能なデスクトップタスク**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#クイックスタート)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#主な機能)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | **日本語** | [한국어](README.ko.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Español](README.es.md)

</div>

---

APUS Reflex Dive はローカルファーストの macOS エージェントです。指定したウィンドウを監視し、ScreenCaptureKit・macOS アクセシビリティツリー・Apple Vision OCR で画面内容を読み取り、1 回の高速推論で意思決定を行い、フォーカスを奪わずにアクセシビリティ API で操作します。

エンジン非依存です。ローカルの Apple Silicon MLX や Ollama で完全オフライン実行でき、独自の API キーで任意のクラウド意思決定エンドポイントにも接続できます。オープンソースの **APUS Reflex** 意思決定モデルもそのまま利用できます（[APUS Reflex 搭載](#apus-reflex-models)）。

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="220" /><br/>
      <sub><b>チェックリスト形式のホーム</b><br/>丸をタップして監視</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="220" /><br/>
      <sub><b>ユニバーサルモデルピッカー</b><br/>ローカル MLX・Ollama・クラウド API</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="220" /><br/>
      <sub><b>スポットライトツアー</b><br/>4 言語の 6 ステップガイド</sub>
    </td>
  </tr>
</table>

<sub>Swift + WebKit のネイティブなメニューバーポップオーバーに、自己完結型の Python 3.13 ランタイムを内蔵 —— Electron もブラウザ依存もありません。メニューを開く前に最前面のドキュメントを自動選択し、意思決定・プランナーの URL、モデル ID、API キーを個別に設定でき、简体中文 / English / 日本語 / 한국어 の 6 ステップツアーを備えています。</sub>

<br/>

**デモ（19 秒）** —— 同じ Mac、同じ iPad Pro ページで、Reflex Dive と Skydive 公式 Mac クライアントが Chrome 上で 5 項目の設定を競争。Reflex Dive は 8.7 秒、Skydive は 11.2 秒で完了 —— 2.485 秒（22.2%）高速です。

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive vs. Skydive demo — 5-option iPad Pro configuration race in Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ 19 秒の Reflex Dive vs. Skydive デモを見る（MP4、1.8 MB）</a>

</div>

<a id="主な機能"></a>

## 主な機能

- **ネイティブ macOS メニューバーアプリ** —— Swift + WebKit ポップオーバー、`.app` に自己完結型 Python 3.13 ランタイムを内蔵。Electron もブラウザ依存もなし
- **単一ウィンドウ知覚** —— ScreenCaptureKit キャプチャ、アクセシビリティツリー、Apple Vision OCR。連続キャプチャと増分 OCR はオプトイン
- **フォーカスを奪わない** —— バックグラウンド入力は保持したアクセシビリティコントロール（`AXPress`）を使用し、ポインタを動かしません
- **フェイルクローズ式セーフティブレーキ** —— 支払い・サブスク・削除・パスワード入力は信頼度が低い場合にハードブロック
- **5 つの内蔵シナリオ** —— 入荷監視（`watch`）、ポップアップ掃除（`sweep`）、読み取り専用ハロー（`point`）、スライド収集（`catch`）、音声コパイロット（`voice`）、および `rdive do` による検証可能な単一ウィンドウタスク
- **ユニバーサルなエンジン自由** —— ローカル Apple Silicon MLX、ローカル Ollama、クラウド意思決定 API（APUS-Reflex、TypeSafe、Google Gemini、OpenAI、OpenRouter）
- **マルチ CLI プランナー昇格** —— Claude Code CLI、OpenAI Codex CLI、Google Gemini CLI、Ollama、MLX を自動検出
- **ローカル監視とアーカイブ** —— 静止フレームはローカル差分でスキップし、モデルを無駄に呼び出しません
- **4 つの UI 言語** —— 简体中文 / English / 日本語 / 한국어

<a id="クイックスタート"></a>

## クイックスタート

### オプション 1 —— macOS アプリをインストール（`.pkg` または `.dmg`）

[GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases) から `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg`（ダブルクリックインストーラ）または `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg`（Applications にドラッグ）をダウンロードします。

`Applications` から **APUS Reflex Dive** を起動します。アプリには再配置可能な Python 3.13 + コアビジョンランタイムが内蔵され、ターミナル設定や初回の PyPI ダウンロードは不要です。メニューバーアイコンからモデルを選び、**システム設定 → プライバシーとセキュリティ** で **画面収録**、**アクセシビリティ**、必要なら **マイク** を許可してアプリを再起動します。

ローカルビルドは ad-hoc 署名で公証されていません。リリース元と SHA-256 チェックサムを必ず確認してください。Gatekeeper が *"Apple は検証できません..."* と表示した場合は **完了** をクリックし、**システム設定 → プライバシーとセキュリティ → セキュリティ → このまま開く** で許可するか、下のソースビルドを利用してください。

### オプション 2 —— チェックアウトから CLI をインストール

macOS 14+、Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/)、および `swiftc` を含む Xcode または Command Line Tools が必要です。

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # --voice、または --mlx --with-app を追加可能
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765（トークン付き URL を表示）
```

更新後のチェックアウトでインストーラを再実行すると CLI はそのソースに切り替わり、既存設定を保持し、旧アプリは隠しフォルダ `.rdive-previous.*` に残ります。Ctrl+C で Web コントロールセンターを停止できます。メニューバーアプリがデスクトップ版の相当物です。

<a id="apus-reflex-models"></a>

## APUS Reflex 搭載

Dive はエンジン非依存で、APUS AI Lab のオープンソース（Apache-2.0）意思決定モデルファミリー **APUS Reflex** と自然に組み合わせられます。公開済みの 2 つのチェックポイントは `apus` プロトコル（`/v1/systemone`）で Dive に接続できます：

- **非ループ** —— [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · 単一パス読み出し、サービングモデル ID `APUS-Reflex2.1`
- **ループ** —— [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · 適応深度 Loop Transformer、サービングモデル ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4 はローカル展開可能な **35B-A3B スパース MoE** で、**Loop Transformer** と **APUS-FlashKV** SSD KV キャッシュエンジンを搭載しています。**16 GB Mac** からローカルで API 費用ゼロで動作し、ネイティブ **1M トークンコンテキスト** を **10.48M** まで拡張でき、チャット・コーディングとミリ秒級の意思決定スコアリングを 1 つのモデルで担います。

AutomationBench 1.5（公開 30/30 問、同一マシン同一基準 QSA）では、APUS Reflex は **90.00%（27/30）**、avg_score **98.50%** を記録し、[Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) の **80.0%（24/30）**、**95.25%** を上回ります。Qwen4 公式 Model Card ポスター（`score.png`）の AutomationBench-AA **57.9%** は Artificial Analysis の非公開プライベート評価セットを含む数値で、上記公開 30 問セットとは直接比較できません。完全なベンチマークと重みは [APUS AI Lab Hugging Face 組織ページ](https://huggingface.co/apus-ailab) にあります。

```bash
# 1. チェックポイントを取得し、/v1/systemone サーバーを起動（既定ポート 8000）
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# または非ループ vLLM（APUS-Reflex2.1、Docker または既存 CUDA 環境）：
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # CUDA venv では --docker を省略
# リモート GPU サーバーの場合は SSH トンネルで 8000 を転送：
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. Dive を /v1/systemone エンドポイントに向ける
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# （APUS-Reflex2.1 の場合は --remote-model APUS-Reflex2.1 を指定）

# または Ollama でローカル GGUF を実行（独立した ollama バックエンド）：
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

エンドポイントと `passes` / `tau_loop` の詳細は [APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) と [APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) のモデルカードにあります。

## シナリオ

| シーン / CLI | 動作 |
| :--- | :--- |
| `rdive watch` | 入荷・チケット・CI ビルド・ダウンロード・待機列を静かに監視し、通知 / 音声で知らせ、安全な `AXPress` を任意で実行 |
| `rdive sweep` | Cookie モーダル・プロモバナー・「広告をスキップ」を閉じ、`Subscribe / Pay / Install / Delete` はハードブロック |
| `rdive point` | 読み取り専用：隠れた設定やボタンを特定し、パルス状のハローを描画、**クリックゼロ** |
| `rdive catch` | 講義・ウェビナー・会議を監視し、PNG スライドとバイリンガル OCR を `notes.md` にアーカイブ |
| `rdive voice` | ローカル Whisper が音声を文字起こし、意思決定サービスが意図と完全性を確認してからコマンドを引き継ぎ |
| `rdive do` | コントロールを特定、スクロール、クリック、入力し、結果を検証（既定 4 ターン、最大 16 ターン） |

### 単一ウィンドウタスクのプレビュー

ローカルビルドで利用可能なウィンドウを確認し、`12345` を承認済みテストウィンドウの ID に置き換えます。この例にはサインイン済みの Codex CLI と構成済みの Reflex 意思決定エンジンが必要です。

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

dry run（`--dry-run`）は最初のアクションだけを提案して入力せず終了します。目標・スクリーンショット・可視コントロールラベルが選択したサービスに送信される場合があります。目標が未完了のためプレビューは非ゼロ終了コードを返します。対象を確認してから `--dry-run` を外してください。範囲と復旧については [タスク制御と検証](docs/feat-task-loop/使用与复验.md) を参照してください。

## 必要環境

- macOS 14 Sonoma 以降、Apple Silicon
- ソースインストール：Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/)、`swiftc` を含む Xcode または Command Line Tools。Node.js は任意で、メニュー操作 UI テストを有効化
- 権限：**画面収録**（キャプチャ）、**アクセシビリティ**（操作）、**マイク**（音声、任意）

<a id="model-setup"></a>

## モデルとエンジンの設定

設定は `~/.reflexdive/config.toml` に保存されます。

```bash
rdive doctor              # ハードウェア、権限、現在のバックエンド、ローカル CLI
rdive config use mlx      # 100% オフライン Apple Silicon MLX
rdive config use ollama   # 100% オフライン ローカル Ollama
rdive config use remote   # リモート APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # リモート到達可能なら優先、自動でローカルにフェイルオーバー

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # OpenAI Decisions 互換のローカルゲートウェイ
```

`--remote-protocol` は `auto`、`apus`、`typesafe`、`google`、`openai`、`openrouter` に対応します。`auto` ではエンドポイント URL とモデル ID から自動推定します。`apus` プロトコルの既定は `http://127.0.0.1:8100`、本リリースのモデルは `APUS-Reflex2.1` です。

## CLI リファレンス

| コマンド | 目的 |
| :--- | :--- |
| `rdive doctor` | ハードウェア、権限、現在のバックエンド、検出されたローカルプランナーを表示 |
| `rdive init` | `~/.reflexdive/config.toml` に新しい設定ファイルを作成 |
| `rdive config` | バックエンドの表示・切替、リモート / MLX / Ollama / プランナー設定の更新 |
| `rdive ui` | ローカル Web コントロールセンターを起動 |
| `rdive menubar` | ネイティブ macOS メニューバーポップオーバーを起動 |
| `rdive mlx` | Apple Silicon MLX を確認、または `:8100` でローカル MLX を配信 |
| `rdive watch` | 入荷・ビルド・ダウンロード・待機列のバックグラウンド監視 |
| `rdive sweep` | 安全なオーバーレイを閉じ、支払い・インストール操作をブロック |
| `rdive point` | 特定した対象に読み取り専用のハローを描画 |
| `rdive catch` | ウィンドウを監視してスライドとハイライトをアーカイブ |
| `rdive voice` | ローカル Whisper 音声コマンドループ |
| `rdive do` | プランナーと Reflex 検証で単一ウィンドウタスクを実行 |
| `rdive bridge` | OpenAI Decisions 互換のローカル `/v1/decisions`・`/v1/systemone` ブリッジ |
| `rdive recipe` | コミュニティ YAML レシピの一覧・表示・インポート・実行 |
| `rdive windows` | キャプチャ可能なウィンドウと ID を一覧 |

完全なフラグ一覧は `rdive <command> --help` を参照してください。

## ドキュメント

- [タスク制御と検証](docs/feat-task-loop/使用与复验.md) · [アーキテクチャ](docs/ARCHITECTURE.md) · [シナリオ](docs/SCENARIOS.md) · [プロジェクト原則](docs/PROJECT_PRINCIPLES.md)
- [連続キャプチャと増分 OCR](docs/perception-stream/usage.md) · [実機 L1–L4 検証レポート](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [macOS 署名と公証ガイド](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [コミュニティレシピ](recipes/community/) —— 入荷監視、ポップアップ掃除、CI ビルド監視、会議スライドノート用のすぐ実行できる YAML パック

## 検証

`scripts/verify_user_mac.py` は構築済みアプリまたは DMG に対してエンドツーエンド検証を実行し、レイテンシ、フォーカス保持、セーフティブレーキ動作を報告します：

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

ネイティブ知覚（ウィンドウ列挙、ScreenCaptureKit、AX ツリー、Vision OCR）、意思決定レイテンシ（P50 / P95 / 平均）、フォーカスを奪わないポップアップ掃除と入荷監視、読み取り専用ハロー、支払いコントロールに対するフェイルクローズ式ブレーキを検証します。リリースごとにコミット、macOS バージョン、アーキテクチャ、モデル設定、JSON レポートを記録してください。

> **macOS 実用ヒント**：バックグラウンドの Chromium/Edge タブを監視する際は、ブラウザウィンドウの端を少し見える状態にしてください（分割画面や隅の覗き）。Chromium ウィンドウが不透明ウィンドウに 100% 隠れると、macOS の Window Occlusion Tracker が GPU 再描画と JS タイマーを停止します。

<a id="local-builds-for-every-pr"></a>

## 開発

インストール済みアプリや設定に触れずに、`dist/` の wheel、自己完結型アプリ、DMG、`.pkg` インストーラを構築・検証します：

```bash
./scripts/check_local_build.sh
```

開発環境、手順ごとのビルドコマンド、PR チェックリストは [CONTRIBUTING.md](CONTRIBUTING.md)（English）と [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)（简体中文）にあります。

## トラブルシューティング

| 症状 | 対処 |
| :--- | :--- |
| ウィンドウタイトルが欠ける、キャプチャが空白 | **システム設定 → プライバシーとセキュリティ → 画面とシステム音声の録音** で古いアプリ項目を削除し、唯一のインストール済みアプリを追加し直して再起動 |
| バックグラウンド操作が効かない | アプリの **アクセシビリティ** が有効か確認。一部アプリはコントロール押下時に自己アクティブ化します |
| `rdive doctor` がプランナーを検出しない | 対応 CLI（Claude Code、Codex、Gemini）をインストールしてサインインするか、Ollama / MLX をプランナーに選択 |
| バックグラウンドの Chromium タブが更新されない | ブラウザウィンドウの一部を見える状態に。完全に隠れた Chromium は再描画を停止します |
| Gatekeeper がローカルビルドをブロック | **完了** をクリックし、**システム設定 → プライバシーとセキュリティ → セキュリティ → このまま開く** で許可 |

## コミュニティ

- **コミュニティレシピ** —— 共有可能な YAML パックは [`recipes/community/`](recipes/community/) にあり、**設定 → 詳細と YAML** または `rdive recipe import <file>` でインポートできます
- **Issues** —— バグ報告や機能要望は [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues) へ
- **Discussions** —— 質問やワークフロー共有は [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions) へ

## コントリビュート

コントリビューションを歓迎します —— [CONTRIBUTING.md](CONTRIBUTING.md) と [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) を参照してください。PR を開く前に `./scripts/check_local_build.sh` を実行し結果を添えてください。

- コミットは焦点を絞り明確に
- ポップオーバー UI 文言は 4 言語（`zh`、`en`、`ja`、`ko`）すべてを維持
- 動作変更にはテストを追加・更新
- 認証情報、個人エンドポイント、プライベートな画面キャプチャをコミットしない

## ライセンス

**Apache License 2.0** でライセンスされています —— [LICENSE](LICENSE) を参照してください。
