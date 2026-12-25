<div align="center">

# APUS Reflex Dive

**오픈소스 macOS 데스크톱 부조종사: 백그라운드 창 모니터링, 음성 명령, 검증 가능한 데스크톱 작업**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#빠른-시작)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#주요-기능)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | **한국어** | [Français](README.fr.md) | [Deutsch](README.de.md) | [Español](README.es.md)

</div>

---

APUS Reflex Dive는 로컬 우선 macOS 에이전트입니다. 선택한 창을 모니터링하고 ScreenCaptureKit, macOS 접근성 트리, Apple Vision OCR로 화면 내용을 읽고, 한 번의 빠른 추론으로 결정을 내린 뒤 포커스를 빼앗지 않고 접근성 API로 동작합니다.

엔진 중립적입니다. 로컬 Apple Silicon MLX 또는 Ollama로 완전 오프라인 실행이 가능하며, 자체 API 키로 임의의 클라우드 결정 엔드포인트에 연결할 수 있습니다. 오픈소스 **APUS Reflex** 결정 모델도 바로 사용할 수 있습니다([APUS Reflex 기반](#apus-reflex-models)).

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="220" /><br/>
      <sub><b>체크리스트 홈</b><br/>원을 눌러 감시 시작</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="220" /><br/>
      <sub><b>범용 모델 선택기</b><br/>로컬 MLX, Ollama, 클라우드 API</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="220" /><br/>
      <sub><b>스포트라이트 투어</b><br/>4개 언어 6단계 가이드</sub>
    </td>
  </tr>
</table>

<sub>Swift + WebKit 네이티브 메뉴 바 팝오버에 자체 완결형 Python 3.13 런타임을 내장 —— Electron도 브라우저 의존도 없습니다. 메뉴를 열기 전에 최전면 문서를 자동 선택하며, 결정·플래너의 URL, 모델 ID, API 키를 각각 설정할 수 있고 简体中文 / English / 日本語 / 한국어 6단계 투어를 제공합니다.</sub>

<br/>

**데모(19초)** —— 같은 Mac, 같은 iPad Pro 페이지에서 Reflex Dive와 Skydive 공식 Mac 클라이언트가 Chrome에서 5개 구성 항목을 경쟁합니다. Reflex Dive는 8.7초, Skydive는 11.2초에 완료 —— 2.485초(22.2%) 더 빠릅니다.

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive vs. Skydive demo — 5-option iPad Pro configuration race in Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ 19초 Reflex Dive vs. Skydive 데모 보기 (MP4, 1.8 MB)</a>

</div>

<a id="주요-기능"></a>

## 주요 기능

- **네이티브 macOS 메뉴 바 앱** —— Swift + WebKit 팝오버, `.app`에 자체 완결형 Python 3.13 런타임 내장; Electron 없음, 브라우저 의존 없음
- **단일 창 지각** —— ScreenCaptureKit 캡처, 접근성 트리, Apple Vision OCR; 연속 캡처와 증분 OCR은 선택 사항
- **포커스 탈취 없음** —— 백그라운드 입력은 유지된 접근성 컨트롤(`AXPress`)을 사용해 포인터를 움직이지 않습니다
- **실패 시 차단 안전 브레이크** —— 결제, 구독, 삭제, 비밀번호 필드는 신뢰도가 낮으면 강제 차단
- **5가지 내장 시나리오** —— 재입고 감시(`watch`), 팝업 정리(`sweep`), 읽기 전용 후광(`point`), 슬라이드 수집(`catch`), 음성 코파일럿(`voice`), 그리고 `rdive do` 검증 가능한 단일 창 작업
- **범용 엔진 자유** —— 로컬 Apple Silicon MLX, 로컬 Ollama, 클라우드 결정 API(APUS-Reflex, TypeSafe, Google Gemini, OpenAI, OpenRouter)
- **다중 CLI 플래너 승격** —— Claude Code CLI, OpenAI Codex CLI, Google Gemini CLI, Ollama, MLX 자동 감지
- **로컬 감시와 아카이브** —— 정지 프레임은 로컬 diff로 건너뛰어 모델 호출을 반복하지 않습니다
- **4개 UI 언어** —— 简体中文 / English / 日本語 / 한국어

<a id="빠른-시작"></a>

## 빠른 시작

### 옵션 1 —— macOS 앱 설치 (`.pkg` 또는 `.dmg`)

[GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases)에서 `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg`(더블 클릭 설치 프로그램) 또는 `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg`(Applications로 드래그)를 다운로드합니다.

`Applications`에서 **APUS Reflex Dive**를 실행합니다. 앱에 재배치 가능한 Python 3.13 + 핵심 비전 런타임이 내장되어 터미널 설정이나 첫 실행 시 PyPI 다운로드가 필요 없습니다. 메뉴 바 아이콘에서 모델을 선택하고 **시스템 설정 → 개인정보 보호 및 보안**에서 **화면 기록**, **손쉬운 사용**, 선택적으로 **마이크**를 허용한 뒤 앱을 재시작합니다.

로컬 빌드는 ad-hoc 서명이며 공증되지 않았습니다. 릴리스 출처와 SHA-256 체크섬을 반드시 확인하세요. Gatekeeper가 *"Apple에서 확인할 수 없음..."*을 표시하면 **완료**를 클릭한 뒤 **시스템 설정 → 개인정보 보호 및 보안 → 보안 → 그래도 열기**에서 승인하거나 아래 소스 빌드를 이용하세요.

### 옵션 2 —— 체크아웃에서 CLI 설치

macOS 14+, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), 그리고 `swiftc`를 포함한 Xcode 또는 Command Line Tools가 필요합니다.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # --voice 또는 --mlx --with-app 추가 가능
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765 (토큰 포함 URL 출력)
```

업데이트된 체크아웃에서 설치 프로그램을 다시 실행하면 CLI가 해당 소스로 전환되고 기존 설정을 보존하며, 이전 앱은 숨김 폴더 `.rdive-previous.*`에 남습니다. Ctrl+C로 웹 제어 센터를 중지할 수 있습니다. 메뉴 바 앱이 데스크톱에 해당합니다.

<a id="apus-reflex-models"></a>

## APUS Reflex 기반

Dive는 엔진 중립적이며 APUS AI Lab의 오픈소스(Apache-2.0) 결정 모델 제품군 **APUS Reflex**와 자연스럽게 연동됩니다. 공개된 두 체크포인트 모두 `apus` 프로토콜(`/v1/systemone`)로 Dive에 연결됩니다:

- **비루프** —— [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · 단일 패스 판독, 서빙 모델 ID `APUS-Reflex2.1`
- **루프** —— [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · 적응 깊이 Loop Transformer, 서빙 모델 ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4는 로컬 배포 가능한 **35B-A3B 희소 MoE**로, **Loop Transformer**와 **APUS-FlashKV** SSD KV 캐시 엔진을 갖췄습니다. **16GB Mac**에서도 API 비용 없이 로컬 실행되며, 네이티브 **1M 토큰 컨텍스트**를 **10.48M**까지 확장할 수 있고 채팅·코딩과 밀리초급 결정 점수를 한 모델에서 처리합니다.

AutomationBench 1.5(공개 30/30 문항, 동일 머신 동일 기준 QSA)에서 APUS Reflex는 통과율 **90.00%(27/30)**, avg_score **98.50%**를 기록하며 [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B)의 **80.0%(24/30)**, **95.25%**를 앞섭니다. Qwen4 공식 Model Card 포스터(`score.png`)의 AutomationBench-AA **57.9%**는 Artificial Analysis의 비공개 평가 세트를 포함한 수치로, 위 공개 30문항 세트와 직접 비교할 수 없습니다. 전체 벤치마크와 가중치는 [APUS AI Lab Hugging Face 조직 페이지](https://huggingface.co/apus-ailab)에 있습니다.

```bash
# 1. 체크포인트를 다운로드하고 /v1/systemone 서버 실행(기본 포트 8000)
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# 또는 비루프 vLLM(APUS-Reflex2.1, Docker 또는 기존 CUDA 환경):
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # CUDA venv에서는 --docker 생략
# 원격 GPU 서버인 경우 SSH 터널로 8000 포트 포워딩:
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. Dive를 /v1/systemone 엔드포인트로 지정
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# (APUS-Reflex2.1 실행 시 --remote-model APUS-Reflex2.1 사용)

# 또는 Ollama로 로컬 GGUF 실행(독립된 ollama 백엔드):
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

엔드포인트와 `passes` / `tau_loop` 옵션은 [APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) 및 [APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) 모델 카드를 참고하세요.

## 시나리오

| 씬 / CLI | 동작 |
| :--- | :--- |
| `rdive watch` | 재입고, 티켓, CI 빌드, 다운로드, 대기열을 조용히 감시하고 알림/음성으로 알리며 안전한 `AXPress`를 선택 실행 |
| `rdive sweep` | 쿠키 모달, 프로모 배너, "광고 건너뛰기"를 닫고 `Subscribe / Pay / Install / Delete`는 강제 차단 |
| `rdive point` | 읽기 전용: 숨겨진 설정이나 버튼을 찾아 펄스 후광을 그리고 **클릭 0회** |
| `rdive catch` | 강의, 웨비나, 회의를 감시해 PNG 슬라이드와 이중 언어 OCR을 `notes.md`에 아카이브 |
| `rdive voice` | 로컬 Whisper가 음성을 전사하고 결정 서비스가 의도와 완결성을 확인한 뒤 명령을 전달 |
| `rdive do` | 컨트롤을 찾아 스크롤, 클릭, 입력하고 결과를 검증(기본 4턴, 최대 16턴) |

### 단일 창 작업 미리 보기

로컬 빌드에서 사용 가능한 창을 확인하고 `12345`를 승인된 테스트 창 ID로 바꿉니다. 이 예제는 로그인된 Codex CLI와 구성된 Reflex 결정 엔진이 필요합니다.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

dry run(`--dry-run`)은 첫 동작만 제안하고 입력 없이 종료합니다. 목표, 스크린샷, 보이는 컨트롤 라벨이 선택한 서비스로 전송될 수 있습니다. 목표가 아직 미완료이므로 미리 보기는 0이 아닌 종료 코드를 반환합니다. 대상을 확인한 후 `--dry-run`을 제거하세요. 범위와 복구 방법은 [작업 제어와 검증](docs/feat-task-loop/使用与复验.md)을 참고하세요.

## 요구 사항

- macOS 14 Sonoma 이상, Apple Silicon
- 소스 설치: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), `swiftc`가 포함된 Xcode 또는 Command Line Tools; Node.js는 선택 사항이며 메뉴 상호작용 UI 테스트를 활성화
- 권한: **화면 기록**(캡처), **손쉬운 사용**(동작), **마이크**(음성, 선택)

<a id="model-setup"></a>

## 모델 및 엔진 구성

구성은 `~/.reflexdive/config.toml`에 저장됩니다.

```bash
rdive doctor              # 하드웨어, 권한, 현재 백엔드, 로컬 CLI
rdive config use mlx      # 100% 오프라인 Apple Silicon MLX
rdive config use ollama   # 100% 오프라인 로컬 Ollama
rdive config use remote   # 원격 APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # 원격 도달 가능 시 우선, 자동 로컬 페일오버

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # OpenAI Decisions 호환 로컬 게이트웨이
```

`--remote-protocol`은 `auto`, `apus`, `typesafe`, `google`, `openai`, `openrouter`를 지원합니다. `auto`는 엔드포인트 URL과 모델 ID에서 프로토콜을 자동 추론합니다. `apus` 프로토콜 기본값은 `http://127.0.0.1:8100`이며 이 릴리스의 모델은 `APUS-Reflex2.1`입니다.

## CLI 참조

| 명령 | 용도 |
| :--- | :--- |
| `rdive doctor` | 하드웨어, 권한, 현재 백엔드, 감지된 로컬 플래너 표시 |
| `rdive init` | `~/.reflexdive/config.toml`에 새 구성 파일 생성 |
| `rdive config` | 백엔드 표시/전환, 원격 / MLX / Ollama / 플래너 설정 업데이트 |
| `rdive ui` | 로컬 웹 제어 센터 실행 |
| `rdive menubar` | 네이티브 macOS 메뉴 바 팝오버 실행 |
| `rdive mlx` | Apple Silicon MLX 확인 또는 `:8100`에서 로컬 MLX 서빙 |
| `rdive watch` | 재입고, 빌드, 다운로드, 대기열 백그라운드 감시 |
| `rdive sweep` | 안전한 오버레이를 닫고 결제·설치 동작 차단 |
| `rdive point` | 찾은 대상 위에 읽기 전용 후광 표시 |
| `rdive catch` | 창을 감시하며 슬라이드와 하이라이트 아카이브 |
| `rdive voice` | 로컬 Whisper 음성 명령 루프 |
| `rdive do` | 플래너와 Reflex 검증으로 단일 창 작업 실행 |
| `rdive bridge` | OpenAI Decisions 호환 로컬 `/v1/decisions`·`/v1/systemone` 브리지 |
| `rdive recipe` | 커뮤니티 YAML 레시피 목록, 보기, 가져오기, 실행 |
| `rdive windows` | 캡처 가능한 창과 ID 목록 |

전체 플래그는 `rdive <command> --help`를 참고하세요.

## 문서

- [작업 제어와 검증](docs/feat-task-loop/使用与复验.md) · [아키텍처](docs/ARCHITECTURE.md) · [시나리오](docs/SCENARIOS.md) · [프로젝트 원칙](docs/PROJECT_PRINCIPLES.md)
- [연속 캡처와 증분 OCR](docs/perception-stream/usage.md) · [실기 L1–L4 검증 보고서](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [macOS 서명과 공증 가이드](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [커뮤니티 레시피](recipes/community/) —— 재입고 감시, 팝업 정리, CI 빌드 감시, 회의 슬라이드 노트용 즉시 실행 YAML 팩

## 검증

`scripts/verify_user_mac.py`는 빌드된 앱 또는 DMG에 대해 엔드투엔드 검증을 실행하고 지연 시간, 포커스 보존, 안전 브레이크 동작을 보고합니다:

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

네이티브 지각(창 열거, ScreenCaptureKit, AX 트리, Vision OCR), 결정 지연(P50 / P95 / 평균), 포커스 비탈취 팝업 정리와 재입고 감시, 읽기 전용 후광, 결제 컨트롤에 대한 실패 시 차단 브레이크를 검증합니다. 릴리스마다 커밋, macOS 버전, 아키텍처, 모델 구성, JSON 보고서를 기록하세요.

> **macOS 실용 팁**: 백그라운드 Chromium/Edge 탭을 감시할 때는 브라우저 창의 가장자리를 조금 보이게 유지하세요(분할 화면 또는 모서리 엿보기). Chromium 창이 불투명 창에 100% 가려지면 macOS Window Occlusion Tracker가 GPU 다시 그리기와 JS 타이머를 중지합니다.

<a id="local-builds-for-every-pr"></a>

## 개발

설치된 앱이나 구성을 건드리지 않고 `dist/`의 wheel, 자체 완결형 앱, DMG, `.pkg` 설치 프로그램을 빌드하고 검증합니다:

```bash
./scripts/check_local_build.sh
```

개발 환경, 단계별 빌드 명령, PR 체크리스트는 [CONTRIBUTING.md](CONTRIBUTING.md)(English)와 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)(简体中文)에 있습니다.

## 문제 해결

| 증상 | 해결 |
| :--- | :--- |
| 창 제목이 없거나 캡처가 빈 화면 | **시스템 설정 → 개인정보 보호 및 보안 → 화면 및 시스템 오디오 기록**에서 오래된 앱 항목을 제거하고 유일한 설치 앱을 다시 추가한 뒤 재시작 |
| 백그라운드 동작이 안 됨 | 앱의 **손쉬운 사용**이 활성화되어 있는지 확인. 일부 앱은 컨트롤을 누르면 스스로 활성화됩니다 |
| `rdive doctor`가 플래너를 감지하지 못함 | 지원 CLI(Claude Code, Codex, Gemini)를 설치하고 로그인하거나 Ollama / MLX를 플래너로 선택 |
| 백그라운드 Chromium 탭이 갱신되지 않음 | 브라우저 창 일부를 보이게 유지. 완전히 가려진 Chromium은 다시 그리기를 중지합니다 |
| Gatekeeper가 로컬 빌드를 차단 | **완료**를 클릭한 뒤 **시스템 설정 → 개인정보 보호 및 보안 → 보안 → 그래도 열기**에서 승인 |

## 커뮤니티

- **커뮤니티 레시피** —— 공유 가능한 YAML 팩은 [`recipes/community/`](recipes/community/)에 있으며 **설정 → 고급 및 YAML** 또는 `rdive recipe import <file>`로 가져올 수 있습니다
- **Issues** —— 버그 신고나 기능 요청은 [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues)
- **Discussions** —— 질문과 워크플로 공유는 [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions)

## 기여

기여를 환영합니다 —— [CONTRIBUTING.md](CONTRIBUTING.md)와 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)를 참고하세요. PR을 열기 전에 `./scripts/check_local_build.sh`를 실행하고 결과를 첨부하세요.

- 커밋은 간결하고 집중적으로
- 팝오버 UI 문구는 4개 언어(`zh`, `en`, `ja`, `ko`) 모두 유지
- 동작 변경 시 테스트 추가 또는 갱신
- 자격 증명, 개인 엔드포인트, 비공개 화면 캡처를 커밋하지 마세요

## 라이선스

**Apache License 2.0**으로 라이선스됩니다 —— [LICENSE](LICENSE)를 참조하세요.
