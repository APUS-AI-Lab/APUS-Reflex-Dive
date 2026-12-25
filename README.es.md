<div align="center">

# APUS Reflex Dive

**Copiloto de escritorio macOS de código abierto: supervisión de ventanas en segundo plano, comandos de voz y tareas de escritorio verificadas**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#inicio-rápido)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#funciones-clave)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | **Español**

</div>

---

APUS Reflex Dive es un agente macOS local-first. Vigila una ventana elegida, lee lo que hay en pantalla mediante ScreenCaptureKit, el árbol de accesibilidad de macOS y Apple Vision OCR, decide en una sola pasada rápida y actúa a través de la API de accesibilidad sin robar el foco.

Es neutral respecto al motor: ejecútalo totalmente sin conexión con MLX u Ollama en Apple Silicon, o conecta cualquier endpoint de decisión en la nube con tu propia clave de API. También funciona de fábrica con los modelos de decisión de código abierto **APUS Reflex** — ver [Construido con APUS Reflex](#apus-reflex-models).

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="220" /><br/>
      <sub><b>Inicio tipo lista</b><br/>Toca un círculo para vigilar</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="220" /><br/>
      <sub><b>Selector universal de modelos</b><br/>MLX local, Ollama y API en la nube</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="220" /><br/>
      <sub><b>Tour guiado Spotlight</b><br/>6 pasos en 4 idiomas</sub>
    </td>
  </tr>
</table>

<sub>Popover nativo Swift + WebKit en la barra de menús con un entorno Python 3.13 autónomo integrado — sin Electron ni dependencia de navegador. Preselecciona el documento visible en primer plano, mantiene separados URL, ID de modelo y claves de API de decisión y planificador, y ofrece un tour de 6 pasos en 简体中文 / English / 日本語 / 한국어.</sub>

<br/>

**Demo (19 s)** — Reflex Dive frente al cliente Mac oficial de Skydive en el mismo Mac y la misma página de iPad Pro en Chrome, compitiendo por elegir cinco opciones de configuración. Reflex Dive termina en 8,7 s frente a 11,2 s de Skydive — 2,485 s (22,2 %) más rápido.

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Demo Reflex Dive vs. Skydive — carrera de configuración de iPad Pro con 5 opciones en Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ Ver la demo de 19 segundos Reflex Dive vs. Skydive (MP4, 1,8 MB)</a>

</div>

<a id="funciones-clave"></a>

## Funciones clave

- **App nativa en la barra de menús** — popover Swift + WebKit con un entorno Python 3.13 autónomo dentro del `.app`; sin Electron ni dependencia de navegador
- **Percepción de ventana única** — captura ScreenCaptureKit, árbol de accesibilidad y Apple Vision OCR; la captura continua y el OCR incremental son opcionales
- **Cero robo de foco** — la entrada en segundo plano usa controles de accesibilidad retenidos (`AXPress`) sin mover el cursor
- **Freno de seguridad fail-closed** — pagos, suscripciones, borrados y campos de contraseña se bloquean salvo confianza alta
- **Cinco escenarios integrados** — vigilancia de reposición (`watch`), limpieza de pop-ups (`sweep`), halo de solo lectura (`point`), captura de diapositivas (`catch`), copiloto de voz (`voice`), más tareas de ventana única verificadas con `rdive do`
- **Libertad total de motor** — MLX local en Apple Silicon, Ollama local o API de decisión en la nube (APUS-Reflex, TypeSafe, Google Gemini, OpenAI, OpenRouter)
- **Escalado multi-CLI** — detecta automáticamente Claude Code CLI, OpenAI Codex CLI, Google Gemini CLI, Ollama o MLX
- **Vigilancia y archivado locales** — los fotogramas estáticos se omiten con un diff local para no llamar al modelo repetidamente
- **Cuatro idiomas de interfaz** — 简体中文 / English / 日本語 / 한국어

<a id="inicio-rápido"></a>

## Inicio rápido

### Opción 1 — Instalar la app de macOS (`.pkg` o `.dmg`)

Descarga `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg` (instalador de doble clic) o `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg` (arrastrar a Aplicaciones) desde [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases).

Inicia **APUS Reflex Dive** desde `Applications`. La app incluye un entorno Python 3.13 + visión básica reubicable, sin configuración de terminal ni descarga de PyPI en el primer arranque. Elige un modelo desde el icono de la barra de menús, concede **Grabación de pantalla**, **Accesibilidad** y opcionalmente **Micrófono** en **Ajustes del Sistema → Privacidad y seguridad**, y reinicia la app.

Las compilaciones locales tienen firma ad-hoc y no están notarizadas. Verifica siempre el origen de la versión y el checksum SHA-256. Si Gatekeeper muestra *«Apple no pudo verificar...»*, pulsa **Listo** y aprueba la app en **Ajustes del Sistema → Privacidad y seguridad → Seguridad → Abrir de todos modos** — o compila desde el código fuente de abajo.

### Opción 2 — Instalar la CLI desde un checkout

Requiere macOS 14+, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/) y Xcode o Command Line Tools con `swiftc`.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # añade --voice, o --mlx --with-app
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765 (URL con token impresa)
```

Volver a ejecutar el instalador desde un checkout actualizado cambia la CLI a esa fuente, conserva los ajustes existentes y guarda la app anterior en una carpeta oculta `.rdive-previous.*`. Ctrl+C detiene el centro de control web; la app de la barra de menús es el equivalente de escritorio.

<a id="apus-reflex-models"></a>

## Construido con APUS Reflex

Dive es neutral respecto al motor y se combina de forma natural con **APUS Reflex** — una familia de modelos de decisión de código abierto (Apache-2.0) de APUS AI Lab. Los dos checkpoints publicados se conectan a Dive mediante el protocolo `apus` (`/v1/systemone`):

- **Sin bucle** — [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · lectura de una pasada, ID de modelo servido `APUS-Reflex2.1`
- **Con bucle** — [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · Loop Transformer de profundidad adaptativa, ID de modelo servido `APUS-Reflex-2.1-Loop`

APUS Reflex 4 es un **MoE disperso 35B-A3B** desplegable en local, con **Loop Transformer** y el motor de caché KV en SSD **APUS-FlashKV**. Funciona en local sin coste de API — desde un **Mac de 16 GB** — con **contexto nativo de 1M tokens** ampliable a **10,48M**, y cubre chat/código y puntuación de decisiones en milisegundos en un solo modelo.

En AutomationBench 1.5 (30/30 público, QSA en la misma máquina), APUS Reflex obtiene **90,00 % de aprobados (27/30)** con **98,50 % avg_score**, frente a **80,0 % (24/30)** y **95,25 %** de [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B). El póster oficial del Model Card de Qwen4 (`score.png`) indica AutomationBench-AA **57,9 %** de Artificial Analysis, que incluye un conjunto privado no publicado y no es directamente comparable con las cifras públicas de 30 preguntas. Los benchmarks completos y los pesos están en la [organización de Hugging Face de APUS AI Lab](https://huggingface.co/apus-ailab).

```bash
# 1. Descargar un checkpoint e iniciar el servidor /v1/systemone (puerto 8000)
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# O vLLM sin bucle (APUS-Reflex2.1, con Docker o entorno CUDA existente):
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # sin --docker en un venv CUDA
# Si el servidor GPU es remoto, reenviar el puerto 8000 por SSH:
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. Apuntar Dive al endpoint /v1/systemone
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# (Use --remote-model APUS-Reflex2.1 al servir APUS-Reflex2.1)

# O ejecutar el GGUF localmente con Ollama (backend `ollama` independiente):
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

Los detalles del endpoint y las opciones `passes` / `tau_loop` están en las model cards [APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) y [APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1).

## Escenarios

| Escena / CLI | Qué hace |
| :--- | :--- |
| `rdive watch` | Vigila en silencio reposiciones, entradas, builds de CI, descargas o colas; avisa por notificación/voz y lanza opcionalmente un `AXPress` seguro |
| `rdive sweep` | Cierra modales de cookies, banners promocionales y «Saltar anuncio» bloqueando `Subscribe / Pay / Install / Delete` |
| `rdive point` | Modo solo lectura: localiza cualquier ajuste o botón enterrado y dibuja un halo pulsante, **cero clics** |
| `rdive catch` | Vigila clases, webinars o reuniones y archiva diapositivas PNG y OCR bilingüe en `notes.md` |
| `rdive voice` | Whisper local transcribe la voz; el servicio de decisión comprueba intención y completitud antes de pasar un comando |
| `rdive do` | Localiza un control, desplaza, hace clic o escribe y verifica el resultado (4 turnos por defecto, hasta 16) |

### Vista previa de una tarea de ventana única

Desde una compilación local, lista las ventanas disponibles y sustituye `12345` por el ID de una ventana de prueba aprobada. Este ejemplo requiere Codex CLI con sesión iniciada y un motor de decisión Reflex configurado.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

Un dry run propone la primera acción y termina sin entrada; puede enviar el objetivo, la captura y las etiquetas de controles visibles a los servicios elegidos. Una vista previa devuelve un código de salida distinto de cero porque el objetivo sigue pendiente. Quita `--dry-run` solo tras comprobar el objetivo. Consulta [Controles de tarea y verificación](docs/feat-task-loop/使用与复验.md) para alcance y recuperación.

## Requisitos

- macOS 14 Sonoma o posterior en Apple Silicon
- Para instalación desde código: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/) y Xcode o Command Line Tools con `swiftc`; Node.js es opcional y habilita las pruebas de UI de interacción del menú
- Permisos: **Grabación de pantalla** (captura), **Accesibilidad** (acciones), **Micrófono** (voz, opcional)

<a id="model-setup"></a>

## Configuración de modelo y motor

La configuración vive en `~/.reflexdive/config.toml`.

```bash
rdive doctor              # hardware, permisos, backend activo, CLIs locales
rdive config use mlx      # 100 % sin conexión Apple Silicon MLX
rdive config use ollama   # 100 % sin conexión Ollama local
rdive config use remote   # APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter remoto
rdive config use auto     # remoto si es alcanzable, failover local automático

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # gateway local compatible con OpenAI Decisions
```

Los valores de `--remote-protocol` son `auto`, `apus`, `typesafe`, `google`, `openai` y `openrouter`; con `auto` el protocolo se infiere de la URL del endpoint y el ID del modelo. El protocolo `apus` usa por defecto `http://127.0.0.1:8100` con el modelo `APUS-Reflex2.1` en esta versión.

## Referencia de CLI

| Comando | Propósito |
| :--- | :--- |
| `rdive doctor` | Muestra hardware, permisos, backend activo y planificadores locales detectados |
| `rdive init` | Crea un archivo de configuración nuevo en `~/.reflexdive/config.toml` |
| `rdive config` | Muestra o cambia backends y actualiza ajustes remoto / MLX / Ollama / planificador |
| `rdive ui` | Ejecuta el centro de control web local |
| `rdive menubar` | Lanza el popover nativo de la barra de menús de macOS |
| `rdive mlx` | Comprueba Apple Silicon MLX o sirve MLX local en `:8100` |
| `rdive watch` | Vigilancia en segundo plano de reposiciones, builds, descargas y colas |
| `rdive sweep` | Cierra superposiciones seguras bloqueando pagos e instalaciones |
| `rdive point` | Halo visual de solo lectura sobre un objetivo localizado |
| `rdive catch` | Archiva diapositivas y resaltados al vigilar una ventana |
| `rdive voice` | Bucle de comandos de voz con Whisper local |
| `rdive do` | Ejecuta una tarea de ventana única con planificador y verificación Reflex |
| `rdive bridge` | Gateway local `/v1/decisions` y `/v1/systemone` compatible con OpenAI Decisions |
| `rdive recipe` | Lista, muestra, importa o ejecuta recipes YAML de la comunidad |
| `rdive windows` | Lista las ventanas capturables y sus ID |

Ejecuta `rdive <comando> --help` para la lista completa de opciones.

## Documentación

- [Controles de tarea y verificación](docs/feat-task-loop/使用与复验.md) · [Arquitectura](docs/ARCHITECTURE.md) · [Escenarios](docs/SCENARIOS.md) · [Principios del proyecto](docs/PROJECT_PRINCIPLES.md)
- [Captura continua y OCR incremental](docs/perception-stream/usage.md) · [Informe de verificación L1–L4 en Mac real](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [Firma y notarización de macOS](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [Recipes de la comunidad](recipes/community/) — paquetes YAML listos para vigilancia de reposiciones, limpieza de pop-ups, vigilancia de builds de CI y notas de diapositivas de reuniones

## Verificación

`scripts/verify_user_mac.py` ejecuta una comprobación de extremo a extremo sobre una app o DMG compilada e informa de latencia, preservación del foco y comportamiento del freno de seguridad:

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

Cubre percepción nativa (enumeración de ventanas, ScreenCaptureKit, árbol AX, Vision OCR), latencia de decisión (P50 / P95 / media), limpieza de pop-ups y vigilancia de reposiciones sin robar foco, el halo de solo lectura y un freno fail-closed sobre controles de pago. Registra en cada versión el commit, la versión de macOS, la arquitectura, la configuración del modelo y el informe JSON.

> **Consejo práctico de macOS**: al vigilar pestañas de Chromium/Edge en segundo plano, deja visible un pequeño borde de la ventana del navegador (pantalla dividida o esquina). Una ventana de Chromium oculta al 100 % tras una ventana opaca pausa los repintados de GPU y los temporizadores JS mediante el Window Occlusion Tracker de macOS.

<a id="local-builds-for-every-pr"></a>

## Desarrollo

Compila y verifica la wheel, la app autónoma, el DMG y el instalador `.pkg` en `dist/` sin tocar tu app ni tu configuración instaladas:

```bash
./scripts/check_local_build.sh
```

La configuración de desarrollo, los comandos de compilación paso a paso y la checklist de PR están en [CONTRIBUTING.md](CONTRIBUTING.md) (English) y [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) (简体中文).

## Solución de problemas

| Síntoma | Solución |
| :--- | :--- |
| Faltan títulos de ventana o la captura sale en blanco | Elimina la entrada antigua en **Ajustes del Sistema → Privacidad y seguridad → Grabación de pantalla y audio del sistema**, vuelve a añadir la única app instalada y reiníciala |
| Las acciones en segundo plano no hacen nada | Confirma que **Accesibilidad** está activada para la app; algunas apps se activan solas al pulsar un control |
| `rdive doctor` no encuentra planificador | Instala e inicia sesión en una CLI compatible (Claude Code, Codex, Gemini) o elige Ollama / MLX como planificador |
| Una pestaña de Chromium en segundo plano deja de actualizarse | Deja visible parte de la ventana del navegador; las ventanas de Chromium totalmente ocultas pausan los repintados |
| Gatekeeper bloquea una compilación local | Pulsa **Listo** y aprueba la app en **Ajustes del Sistema → Privacidad y seguridad → Seguridad → Abrir de todos modos** |

## Participa

- **Recipes de la comunidad** — los paquetes YAML compartibles están en [`recipes/community/`](recipes/community/) y se importan desde **Ajustes → Avanzado y YAML** o con `rdive recipe import <archivo>`
- **Issues** — informa de errores o pide funciones en [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues)
- **Discussions** — haz preguntas y comparte flujos en [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions)

## Contribuir

Las contribuciones son bienvenidas — consulta [CONTRIBUTING.md](CONTRIBUTING.md) y [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md). Antes de abrir una pull request, ejecuta `./scripts/check_local_build.sh` y adjunta los resultados.

- Commits convencionales y enfocados
- Mantén los textos del popover en los cuatro locales (`zh`, `en`, `ja`, `ko`)
- Añade o actualiza pruebas para cambios de comportamiento
- No subas credenciales, endpoints personales ni capturas de pantalla privadas

## Licencia

Con licencia **Apache License 2.0** — consulta [LICENSE](LICENSE).
