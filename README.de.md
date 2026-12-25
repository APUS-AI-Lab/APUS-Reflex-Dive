<div align="center">

# APUS Reflex Dive

**Open-Source-macOS-Desktop-Copilot: Hintergrundfenster-Überwachung, Sprachbefehle und verifizierte Desktop-Aufgaben**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#schnellstart)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#kernfunktionen)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Français](README.fr.md) | **Deutsch** | [Español](README.es.md)

</div>

---

APUS Reflex Dive ist ein Local-First-macOS-Agent. Er beobachtet ein gewähltes Fenster, liest dessen Inhalt über ScreenCaptureKit, den macOS-Accessibility-Baum und Apple Vision OCR, entscheidet in einem schnellen Durchgang und handelt über die Accessibility-API, ohne den Fokus zu stehlen.

Er ist engine-neutral: vollständig offline mit lokalem Apple Silicon MLX oder Ollama betreiben oder jeden Cloud-Entscheidungsendpunkt mit eigenem API-Schlüssel anbinden. Auch die quelloffenen **APUS Reflex**-Entscheidungsmodelle funktionieren sofort — siehe [Mit APUS Reflex gebaut](#apus-reflex-models).

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="220" /><br/>
      <sub><b>Startbildschirm als Checkliste</b><br/>Kreis antippen zum Überwachen</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="220" /><br/>
      <sub><b>Universeller Modell-Picker</b><br/>Lokales MLX, Ollama &amp; Cloud-APIs</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="220" /><br/>
      <sub><b>Spotlight-Tour</b><br/>6 Schritte in 4 Sprachen</sub>
    </td>
  </tr>
</table>

<sub>Natives Swift-+-WebKit-Menüleisten-Popover mit eingebetteter eigenständiger Python-3.13-Laufzeit — kein Electron, keine Browser-Abhängigkeit. Es wählt das sichtbare vordere Dokument vorab aus, hält URL, Modell-ID und API-Schlüssel für Entscheidung und Planer getrennt, und bietet eine 6-Schritt-Tour in 简体中文 / English / 日本語 / 한국어.</sub>

<br/>

**Demo (19 s)** — Reflex Dive gegen den offiziellen Skydive-Mac-Client auf demselben Mac und derselben iPad-Pro-Seite in Chrome, jeweils im Wettrennen um fünf Konfigurationsoptionen. Reflex Dive ist in 8,7 s fertig, Skydive in 11,2 s — 2,485 s (22,2 %) schneller.

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive vs. Skydive Demo — 5-Optionen-iPad-Pro-Konfigurationsrennen in Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ 19-Sekunden-Demo Reflex Dive vs. Skydive ansehen (MP4, 1,8 MB)</a>

</div>

<a id="kernfunktionen"></a>

## Kernfunktionen

- **Native macOS-Menüleisten-App** — Swift-+-WebKit-Popover mit eigenständiger Python-3.13-Laufzeit im `.app`; kein Electron, keine Browser-Abhängigkeit
- **Einzelfenster-Wahrnehmung** — ScreenCaptureKit-Aufnahme, Accessibility-Baum und Apple Vision OCR; kontinuierliche Aufnahme und inkrementelles OCR sind Opt-ins
- **Kein Fokusklau** — Hintergrundeingaben nutzen festgehaltene Accessibility-Controls (`AXPress`) statt den Cursor zu bewegen
- **Fail-Closed-Sicherheitsbremse** — Zahlungen, Abos, Löschungen und Passwortfelder werden ohne hohe Konfidenz hart blockiert
- **Fünf integrierte Szenarien** — Nachschub-Wächter (`watch`), Pop-up-Räumer (`sweep`), Nur-Lese-Halo (`point`), Folienfänger (`catch`), Sprach-Copilot (`voice`), plus verifizierte Einzelfenster-Aufgaben mit `rdive do`
- **Universelle Engine-Freiheit** — lokales Apple Silicon MLX, lokales Ollama oder Cloud-Entscheidungs-APIs (APUS-Reflex, TypeSafe, Google Gemini, OpenAI, OpenRouter)
- **Multi-CLI-Planer-Eskalation** — erkennt automatisch Claude Code CLI, OpenAI Codex CLI, Google Gemini CLI, Ollama oder MLX
- **Lokales Überwachen und Archivieren** — statische Frames werden per lokalem Diff übersprungen, damit das Modell nicht wiederholt aufgerufen wird
- **Vier UI-Sprachen** — 简体中文 / English / 日本語 / 한국어

<a id="schnellstart"></a>

## Schnellstart

### Option 1 — macOS-App installieren (`.pkg` oder `.dmg`)

Laden Sie `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg` (Doppelklick-Installer) oder `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg` (in Programme ziehen) von [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases).

Starten Sie **APUS Reflex Dive** aus `Applications`. Die App enthält eine relokierbare Python-3.13-+-Vision-Laufzeit — keine Terminal-Einrichtung, kein PyPI-Download beim ersten Start. Wählen Sie ein Modell über das Menüleisten-Symbol, erteilen Sie unter **Systemeinstellungen → Datenschutz & Sicherheit** **Bildschirmaufnahme**, **Bedienungshilfen** und optional **Mikrofon**, und starten Sie die App neu.

Lokale Builds sind ad-hoc signiert und nicht notarisiert. Prüfen Sie immer Herkunft und SHA-256-Prüfsumme. Meldet Gatekeeper *„Apple konnte … nicht überprüfen“*, klicken Sie **Fertig**, dann **Systemeinstellungen → Datenschutz & Sicherheit → Sicherheit → Trotzdem öffnen** — oder bauen Sie aus dem Quellcode unten.

### Option 2 — CLI aus einem Checkout installieren

Erfordert macOS 14+, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/) und Xcode oder Command Line Tools mit `swiftc`.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # --voice oder --mlx --with-app ergänzen
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765 (URL mit Token wird ausgegeben)
```

Ein erneuter Installer-Lauf aus einem aktualisierten Checkout schaltet die CLI auf diese Quelle um, behält bestehende Einstellungen und bewahrt die alte App im versteckten Ordner `.rdive-previous.*`. Ctrl+C beendet das Web-Kontrollzentrum; die Menüleisten-App ist das Desktop-Äquivalent.

<a id="apus-reflex-models"></a>

## Mit APUS Reflex gebaut

Dive ist engine-neutral und passt natürlich zu **APUS Reflex** — einer quelloffenen (Apache-2.0) Entscheidungsmodell-Familie von APUS AI Lab. Beide veröffentlichten Checkpoints werden über das `apus`-Protokoll (`/v1/systemone`) angebunden:

- **Ohne Schleife** — [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · Single-Pass-Auslese, servierte Modell-ID `APUS-Reflex2.1`
- **Mit Schleife** — [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · Loop Transformer mit adaptiver Tiefe, servierte Modell-ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4 ist ein lokal einsetzbares **35B-A3B Sparse MoE** mit **Loop Transformer** und der **APUS-FlashKV**-SSD-KV-Cache-Engine. Es läuft lokal ohne API-Kosten — ab einem **16-GB-Mac** — mit nativem **1M-Token-Kontext**, erweiterbar auf **10,48M**, und vereint Chat/Code und Millisekunden-Entscheidungsbewertung in einem Modell.

Auf AutomationBench 1.5 (öffentlich 30/30, QSA auf derselben Maschine) erreicht APUS Reflex **90,00 % Bestehensquote (27/30)** mit **98,50 % avg_score**, gegenüber **80,0 % (24/30)** und **95,25 %** für [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B). Das offizielle Model-Card-Poster von Qwen4 (`score.png`) nennt AutomationBench-AA **57,9 %** von Artificial Analysis, das ein unveröffentlichtes privates Evaluationsset enthält und nicht direkt mit den öffentlichen 30-Fragen-Zahlen vergleichbar ist. Vollständige Benchmarks und Gewichte stehen auf der [Hugging-Face-Organisation von APUS AI Lab](https://huggingface.co/apus-ailab).

```bash
# 1. Checkpoint herunterladen und den /v1/systemone-Server starten (Port 8000)
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# Oder Non-Loop-vLLM (APUS-Reflex2.1, per Docker oder bestehender CUDA-Umgebung):
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # ohne --docker im CUDA-venv
# Bei entferntem GPU-Server Port 8000 per SSH weiterleiten:
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. Dive auf den /v1/systemone-Endpunkt zeigen lassen
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# (Bei APUS-Reflex2.1 bitte --remote-model APUS-Reflex2.1 verwenden)

# Oder das quantisierte GGUF lokal mit Ollama ausführen (separates `ollama`-Backend):
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

Endpunktdetails und `passes` / `tau_loop`-Optionen stehen in den Model Cards [APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) und [APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1).

## Szenarien

| Szene / CLI | Funktion |
| :--- | :--- |
| `rdive watch` | Überwacht still Nachschub, Ticketing, CI-Builds, Downloads oder Warteschlangen; meldet per Mitteilung/Sprache und löst optional ein sicheres `AXPress` aus |
| `rdive sweep` | Schließt Cookie-Modale, Promo-Banner und „Anzeige überspringen“ und blockiert `Subscribe / Pay / Install / Delete` hart |
| `rdive point` | Nur-Lese-Modus: findet jede verborgene Einstellung oder Schaltfläche und zeichnet einen pulsierenden Halo, **null Klicks** |
| `rdive catch` | Beobachtet Vorlesungen, Webinare oder Meetings und archiviert PNG-Folien plus zweisprachiges OCR in `notes.md` |
| `rdive voice` | Lokales Whisper transkribiert Sprache; der Entscheidungsdienst prüft Absicht und Vollständigkeit vor der Befehlsübergabe |
| `rdive do` | Findet ein Control, scrollt, klickt oder tippt und prüft das Ergebnis (standardmäßig 4 Runden, bis zu 16) |

### Einzelfenster-Aufgabe vorab ansehen

Aus einem lokalen Build verfügbare Fenster auflisten und `12345` durch die ID eines freigegebenen Testfensters ersetzen. Dieses Beispiel benötigt eine angemeldete Codex CLI und eine konfigurierte Reflex-Engine.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

Ein Dry Run schlägt die erste Aktion vor und beendet sich ohne Eingabe; er kann Ziel, Screenshot und sichtbare Control-Beschriftungen an die gewählten Dienste senden. Ein Vorschau-Lauf liefert einen Exit-Code ungleich null, weil das Ziel noch offen ist. `--dry-run` erst nach Prüfung des Ziels entfernen. Umfang und Wiederherstellung siehe [Aufgabensteuerung und Verifikation](docs/feat-task-loop/使用与复验.md).

## Voraussetzungen

- macOS 14 Sonoma oder neuer auf Apple Silicon
- Für Quellinstallationen: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/) und Xcode oder Command Line Tools mit `swiftc`; Node.js ist optional und aktiviert die Menü-Interaktions-UI-Tests
- Berechtigungen: **Bildschirmaufnahme** (Erfassung), **Bedienungshilfen** (Aktionen), **Mikrofon** (Sprache, optional)

<a id="model-setup"></a>

## Modell- und Engine-Konfiguration

Die Konfiguration liegt in `~/.reflexdive/config.toml`.

```bash
rdive doctor              # Hardware, Berechtigungen, aktives Backend, lokale CLIs
rdive config use mlx      # 100 % offline Apple Silicon MLX
rdive config use ollama   # 100 % offline lokales Ollama
rdive config use remote   # Remote APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # Remote bei Erreichbarkeit, automatischer lokaler Failover

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # lokales Gateway, kompatibel mit OpenAI Decisions
```

`--remote-protocol` unterstützt `auto`, `apus`, `typesafe`, `google`, `openai` und `openrouter`; bei `auto` wird das Protokoll aus Endpoint-URL und Modell-ID abgeleitet. Das `apus`-Protokoll nutzt standardmäßig `http://127.0.0.1:8100` mit Modell `APUS-Reflex2.1` in dieser Version.

## CLI-Referenz

| Befehl | Zweck |
| :--- | :--- |
| `rdive doctor` | Hardware, Berechtigungen, aktives Backend und erkannte lokale Planer anzeigen |
| `rdive init` | Neue Konfigurationsdatei unter `~/.reflexdive/config.toml` anlegen |
| `rdive config` | Backends anzeigen/wechseln und Remote-/MLX-/Ollama-/Planer-Einstellungen aktualisieren |
| `rdive ui` | Lokales Web-Kontrollzentrum starten |
| `rdive menubar` | Natives macOS-Menüleisten-Popover starten |
| `rdive mlx` | Apple Silicon MLX prüfen oder lokales MLX auf `:8100` servieren |
| `rdive watch` | Hintergrund-Überwachung von Nachschub, Builds, Downloads und Warteschlangen |
| `rdive sweep` | Sichere Overlays schließen und Zahlungs-/Installationsaktionen blockieren |
| `rdive point` | Nur-Lese-Halo über einem gefundenen Ziel zeichnen |
| `rdive catch` | Folien und Highlights beim Beobachten eines Fensters archivieren |
| `rdive voice` | Lokale Whisper-Sprachbefehlsschleife |
| `rdive do` | Einzelfenster-Aufgabe mit Planer und Reflex-Verifikation ausführen |
| `rdive bridge` | Lokale `/v1/decisions`- und `/v1/systemone`-Bridge, kompatibel mit OpenAI Decisions |
| `rdive recipe` | Community-YAML-Recipes auflisten, anzeigen, importieren oder ausführen |
| `rdive windows` | Aufnahmefähige Fenster und ihre IDs auflisten |

Vollständige Flags mit `rdive <command> --help`.

## Dokumentation

- [Aufgabensteuerung und Verifikation](docs/feat-task-loop/使用与复验.md) · [Architektur](docs/ARCHITECTURE.md) · [Szenarien](docs/SCENARIOS.md) · [Projektprinzipien](docs/PROJECT_PRINCIPLES.md)
- [Kontinuierliche Aufnahme und inkrementelles OCR](docs/perception-stream/usage.md) · [L1–L4-Verifikationsbericht auf echtem Mac](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [macOS-Signierung und Notarisierung](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [Community-Recipes](recipes/community/) — sofort ausführbare YAML-Pakete für Nachschub-Überwachung, Pop-up-Räumen, CI-Build-Wächter und Meeting-Foliennotizen

## Verifikation

`scripts/verify_user_mac.py` führt einen End-to-End-Check gegen eine gebaute App oder DMG aus und meldet Latenz, Fokus-Erhalt und Sicherheitsbremsen-Verhalten:

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

Geprüft werden native Wahrnehmung (Fensterzählung, ScreenCaptureKit, AX-Baum, Vision OCR), Entscheidungslatenz (P50 / P95 / Mittel), Pop-up-Räumen und Nachschub-Wächter ohne Fokusklau, der Nur-Lese-Halo sowie eine Fail-Closed-Bremse bei Zahlungs-Controls. Bei jeder Version Commit, macOS-Version, Architektur, Modellkonfiguration und JSON-Bericht festhalten.

> **Praktischer macOS-Tipp**: Beim Überwachen von Chromium/Edge-Tabs im Hintergrund einen schmalen Rand des Browserfensters sichtbar lassen (Split-Screen oder Ecke). Ein zu 100 % von einem undurchsichtigen Fenster verdecktes Chromium-Fenster pausiert GPU-Repaints und JS-Timer über den macOS Window Occlusion Tracker.

<a id="local-builds-for-every-pr"></a>

## Entwicklung

Wheel, eigenständige App, DMG und `.pkg`-Installer in `dist/` bauen und verifizieren, ohne die installierte App oder Konfiguration anzufassen:

```bash
./scripts/check_local_build.sh
```

Entwicklungssetup, schrittweise Build-Befehle und PR-Checkliste stehen in [CONTRIBUTING.md](CONTRIBUTING.md) (English) und [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) (简体中文).

## Fehlerbehebung

| Symptom | Lösung |
| :--- | :--- |
| Fenstertitel fehlen oder Aufnahme ist leer | Alten App-Eintrag unter **Systemeinstellungen → Datenschutz & Sicherheit → Bildschirm- & Systemaudioaufnahme** entfernen, die einzelne installierte App neu hinzufügen und neu starten |
| Hintergrundaktionen wirken nicht | **Bedienungshilfen** für die App prüfen; manche Apps aktivieren sich selbst, wenn ein Control gedrückt wird |
| `rdive doctor` findet keinen Planer | Unterstützte CLI (Claude Code, Codex, Gemini) installieren und anmelden oder Ollama / MLX als Planer wählen |
| Ein Chromium-Tab im Hintergrund aktualisiert nicht mehr | Einen Teil des Browserfensters sichtbar lassen; vollständig verdeckte Chromium-Fenster pausieren Repaints |
| Gatekeeper blockiert einen lokalen Build | **Fertig** klicken, dann **Systemeinstellungen → Datenschutz & Sicherheit → Sicherheit → Trotzdem öffnen** |

## Mitmachen

- **Community-Recipes** — teilbare YAML-Pakete liegen in [`recipes/community/`](recipes/community/) und lassen sich über **Einstellungen → Erweitert & YAML** oder `rdive recipe import <file>` importieren
- **Issues** — Bugs melden oder Features wünschen auf [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues)
- **Discussions** — Fragen stellen und Workflows teilen auf [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions)

## Beitragen

Beiträge sind willkommen — siehe [CONTRIBUTING.md](CONTRIBUTING.md) und [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md). Vor einer Pull Request `./scripts/check_local_build.sh` ausführen und Ergebnisse beilegen.

- Fokussierte, konventionelle Commits
- Popover-UI-Strings in allen vier Locales (`zh`, `en`, `ja`, `ko`) pflegen
- Tests für Verhaltensänderungen ergänzen oder aktualisieren
- Keine Zugangsdaten, persönlichen Endpunkte oder privaten Bildschirmaufnahmen committen

## Lizenz

Lizenziert unter der **Apache License 2.0** — siehe [LICENSE](LICENSE).
