<div align="center">

# APUS Reflex Dive

**Copilote de bureau macOS open source : surveillance de fenêtres en arrière-plan, commandes vocales et tâches de bureau vérifiées**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#démarrage-rapide)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#fonctionnalités-clés)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | **Français** | [Deutsch](README.de.md) | [Español](README.es.md)

</div>

---

APUS Reflex Dive est un agent macOS local-first. Il surveille une fenêtre choisie, lit son contenu via ScreenCaptureKit, l'arbre d'accessibilité macOS et Apple Vision OCR, décide en une seule passe rapide, puis agit via l'API d'accessibilité sans voler le focus.

Il est indépendant du moteur : exécutez-le entièrement hors ligne avec MLX ou Ollama sur Apple Silicon, ou connectez n'importe quel point de terminaison de décision cloud avec votre propre clé API. Il fonctionne aussi prêt à l'emploi avec les modèles de décision open source **APUS Reflex** — voir [Construit avec APUS Reflex](#apus-reflex-models).

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="220" /><br/>
      <sub><b>Accueil type liste</b><br/>Touchez un cercle pour surveiller</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="220" /><br/>
      <sub><b>Sélecteur universel de modèles</b><br/>MLX local, Ollama et API cloud</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="220" /><br/>
      <sub><b>Visite guidée Spotlight</b><br/>6 étapes en 4 langues</sub>
    </td>
  </tr>
</table>

<sub>Popover natif Swift + WebKit dans la barre des menus, avec un environnement Python 3.13 autonome intégré — sans Electron ni dépendance navigateur. Il présélectionne le document visible au premier plan, configure séparément les URL, ID de modèle et clés API de décision et de planificateur, et propose une visite de 6 étapes en 简体中文 / English / 日本語 / 한국어.</sub>

<br/>

**Démo (19 s)** — Reflex Dive contre le client Mac officiel Skydive sur le même Mac et la même page iPad Pro dans Chrome, chacun en course pour choisir cinq options de configuration. Reflex Dive termine en 8,7 s contre 11,2 s pour Skydive — 2,485 s (22,2 %) plus rapide.

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Démo Reflex Dive vs Skydive — course de configuration iPad Pro à 5 options dans Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ Regarder la démo Reflex Dive vs Skydive de 19 secondes (MP4, 1,8 Mo)</a>

</div>

<a id="fonctionnalités-clés"></a>

## Fonctionnalités clés

- **Application native dans la barre des menus** — popover Swift + WebKit avec un environnement Python 3.13 autonome dans le `.app` ; sans Electron ni dépendance navigateur
- **Perception mono-fenêtre** — capture ScreenCaptureKit, arbre d'accessibilité et Apple Vision OCR ; la capture continue et l'OCR incrémental sont des options
- **Zéro vol de focus** — les entrées en arrière-plan utilisent les contrôles d'accessibilité conservés (`AXPress`) sans déplacer le curseur
- **Frein de sécurité à sécurité intégrée** — paiements, abonnements, suppressions et champs de mot de passe sont bloqués sauf confiance élevée
- **Cinq scénarios intégrés** — veille de réassort (`watch`), nettoyage de pop-ups (`sweep`), halo en lecture seule (`point`), capture de diapositives (`catch`), copilote vocal (`voice`), plus des tâches mono-fenêtre vérifiées avec `rdive do`
- **Liberté totale sur le moteur** — MLX local Apple Silicon, Ollama local, ou API de décision cloud (APUS-Reflex, TypeSafe, Google Gemini, OpenAI, OpenRouter)
- **Escalade multi-CLI** — détecte automatiquement Claude Code CLI, OpenAI Codex CLI, Google Gemini CLI, Ollama ou MLX
- **Surveillance et archivage locaux** — les images fixes sont ignorées par un diff local pour éviter des appels répétés au modèle
- **Quatre langues d'interface** — 简体中文 / English / 日本語 / 한국어

<a id="démarrage-rapide"></a>

## Démarrage rapide

### Option 1 — Installer l'application macOS (`.pkg` ou `.dmg`)

Téléchargez `APUS-Reflex-Dive-0.1.1rc1-arm64.pkg` (installateur par double-clic) ou `APUS-Reflex-Dive-0.1.1rc1-arm64.dmg` (glisser vers Applications) depuis [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases).

Lancez **APUS Reflex Dive** depuis `Applications`. L'application embarque un environnement Python 3.13 + vision de base relocalisable : aucun réglage terminal ni téléchargement PyPI au premier lancement. Choisissez un modèle depuis l'icône de la barre des menus, accordez **Enregistrement de l'écran**, **Accessibilité** et éventuellement **Micro** dans **Réglages Système → Confidentialité et sécurité**, puis redémarrez l'application.

Les builds locaux sont signés ad hoc et non notariés. Vérifiez toujours l'origine de la version et la somme SHA-256. Si Gatekeeper affiche *« Apple n'a pas pu vérifier... »*, cliquez sur **Terminé**, puis autorisez l'application dans **Réglages Système → Confidentialité et sécurité → Sécurité → Ouvrir quand même** — ou compilez depuis les sources ci-dessous.

### Option 2 — Installer la CLI depuis un dépôt cloné

Nécessite macOS 14+, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), et Xcode ou Command Line Tools avec `swiftc`.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh          # ajoutez --voice, ou --mlx --with-app
~/.local/bin/rdive doctor
~/.local/bin/rdive ui         # http://127.0.0.1:8765 (URL avec jeton imprimée)
```

Relancer l'installateur depuis un dépôt mis à jour bascule la CLI vers cette source, conserve les réglages existants et garde l'ancienne application dans un dossier caché `.rdive-previous.*`. Ctrl+C arrête le centre de contrôle web ; l'application de barre des menus en est l'équivalent bureau.

<a id="apus-reflex-models"></a>

## Construit avec APUS Reflex

Dive est indépendant du moteur et s'associe naturellement à **APUS Reflex** — une famille de modèles de décision open source (Apache-2.0) d'APUS AI Lab. Les deux checkpoints publiés se connectent à Dive via le protocole `apus` (`/v1/systemone`) :

- **Sans boucle** — [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · lecture en une passe, ID de modèle servi `APUS-Reflex2.1`
- **Avec boucle** — [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · Loop Transformer à profondeur adaptative, ID de modèle servi `APUS-Reflex-2.1-Loop`

APUS Reflex 4 est un **MoE épars 35B-A3B** déployable localement, doté d'un **Loop Transformer** et du moteur de cache KV SSD **APUS-FlashKV**. Il tourne localement sans coût d'API — dès un **Mac 16 Go** — avec un **contexte natif de 1M jetons** extensible à **10,48M**, et gère chat/code et notation de décision en millisecondes dans un seul modèle.

Sur AutomationBench 1.5 (30/30 public, QSA même machine), APUS Reflex obtient **90,00 % de réussite (27/30)** avec **98,50 % avg_score**, contre **80,0 % (24/30)** et **95,25 %** pour [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B). L'affiche officielle du Model Card de Qwen4 (`score.png`) indique AutomationBench-AA **57,9 %** d'Artificial Analysis, qui inclut un ensemble privé non publié et n'est pas directement comparable aux chiffres publics sur 30 questions. Les benchmarks complets et poids sont sur l'[organisation Hugging Face APUS AI Lab](https://huggingface.co/apus-ailab).

```bash
# 1. Télécharger un checkpoint et démarrer le serveur /v1/systemone (port 8000)
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
export APUS_TOKEN="replace-with-your-secret-token"
./scripts/serve_vllm.sh --model-dir ./APUS-Reflex4-Loop
# Ou vLLM sans boucle (APUS-Reflex2.1, via Docker ou environnement CUDA existant) :
#   hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
#   ./scripts/serve_vllm.sh --model-dir ./APUS-Reflex2.1 --docker   # sans --docker dans un venv CUDA
# Si le serveur GPU est distant, transférer le port 8000 via SSH :
#   REFLEX_SSH_HOST=root@<gpu-host> ./scripts/tunnel.sh

# 2. Pointer Dive vers le point de terminaison /v1/systemone
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
# (Utilisez --remote-model APUS-Reflex2.1 pour APUS-Reflex2.1)

# Ou exécuter le GGUF en local avec Ollama (backend `ollama` distinct) :
ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false
rdive config use ollama
```

Les détails du point de terminaison et les options `passes` / `tau_loop` figurent dans les model cards [APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) et [APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1).

## Scénarios

| Scène / CLI | Rôle |
| :--- | :--- |
| `rdive watch` | Surveille silencieusement réassorts, billets, builds CI, téléchargements ou files ; alerte par notification/voix et déclenche éventuellement un `AXPress` sûr |
| `rdive sweep` | Ferme les modales de cookies, bannières promo et « Ignorer l'annonce » tout en bloquant `Subscribe / Pay / Install / Delete` |
| `rdive point` | Mode lecture seule : localise tout réglage ou bouton enfoui et dessine un halo pulsant, **zéro clic** |
| `rdive catch` | Surveille cours, webinaires ou réunions et archive diapositives PNG et OCR bilingue dans `notes.md` |
| `rdive voice` | Whisper local transcrit la voix ; le service de décision vérifie l'intention et la complétude avant de transmettre une commande |
| `rdive do` | Localise un contrôle, fait défiler, clique ou saisit, puis vérifie le résultat (4 tours par défaut, jusqu'à 16) |

### Aperçu d'une tâche mono-fenêtre

Depuis un build local, listez les fenêtres disponibles et remplacez `12345` par l'ID d'une fenêtre de test approuvée. Cet exemple nécessite une CLI Codex connectée et un moteur de décision Reflex configuré.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

Un dry run propose la première action puis se termine sans saisie ; il peut transmettre l'objectif, la capture et les libellés de contrôles visibles aux services choisis. Un aperçu renvoie un code de sortie non nul car l'objectif reste en attente. Retirez `--dry-run` seulement après vérification de la cible. Voir [Contrôles de tâche et vérification](docs/feat-task-loop/使用与复验.md) pour le périmètre et la reprise.

## Prérequis

- macOS 14 Sonoma ou ultérieur sur Apple Silicon
- Pour l'installation depuis les sources : Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), et Xcode ou Command Line Tools avec `swiftc` ; Node.js est optionnel et active les tests d'interface du menu
- Autorisations : **Enregistrement de l'écran** (capture), **Accessibilité** (actions), **Micro** (voix, optionnel)

<a id="model-setup"></a>

## Configuration du modèle et du moteur

La configuration réside dans `~/.reflexdive/config.toml`.

```bash
rdive doctor              # matériel, autorisations, backend actif, CLI locales
rdive config use mlx      # 100 % hors ligne Apple Silicon MLX
rdive config use ollama   # 100 % hors ligne Ollama local
rdive config use remote   # APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter distant
rdive config use auto     # distant si joignable, bascule locale automatique

rdive config set --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

rdive bridge --port 8787  # passerelle locale compatible OpenAI Decisions
```

Les valeurs de `--remote-protocol` sont `auto`, `apus`, `typesafe`, `google`, `openai` et `openrouter` ; avec `auto`, le protocole est déduit de l'URL et de l'ID de modèle. Le protocole `apus` utilise par défaut `http://127.0.0.1:8100` avec le modèle `APUS-Reflex2.1` dans cette version.

## Référence CLI

| Commande | Rôle |
| :--- | :--- |
| `rdive doctor` | Affiche matériel, autorisations, backend actif et planificateurs locaux détectés |
| `rdive init` | Crée un nouveau fichier de configuration dans `~/.reflexdive/config.toml` |
| `rdive config` | Affiche ou bascule les backends et met à jour les réglages distant / MLX / Ollama / planificateur |
| `rdive ui` | Lance le centre de contrôle web local |
| `rdive menubar` | Lance le popover natif de la barre des menus macOS |
| `rdive mlx` | Vérifie Apple Silicon MLX ou sert MLX localement sur `:8100` |
| `rdive watch` | Surveillance en arrière-plan des réassorts, builds, téléchargements et files |
| `rdive sweep` | Ferme les surcouches sûres en bloquant paiement et installation |
| `rdive point` | Halo visuel en lecture seule sur une cible localisée |
| `rdive catch` | Archive diapositives et points clés pendant la surveillance d'une fenêtre |
| `rdive voice` | Boucle de commandes vocales Whisper locale |
| `rdive do` | Exécute une tâche mono-fenêtre avec planificateur et vérification Reflex |
| `rdive bridge` | Passerelle locale `/v1/decisions` et `/v1/systemone` compatible OpenAI Decisions |
| `rdive recipe` | Liste, affiche, importe ou exécute des recipes YAML communautaires |
| `rdive windows` | Liste les fenêtres capturables et leurs ID |

Exécutez `rdive <commande> --help` pour la liste complète des options.

## Documentation

- [Contrôles de tâche et vérification](docs/feat-task-loop/使用与复验.md) · [Architecture](docs/ARCHITECTURE.md) · [Scénarios](docs/SCENARIOS.md) · [Principes du projet](docs/PROJECT_PRINCIPLES.md)
- [Capture continue et OCR incrémental](docs/perception-stream/usage.md) · [Rapport de vérification L1–L4 sur Mac réel](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) · [Signature et notarisation macOS](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [Recipes communautaires](recipes/community/) — packs YAML prêts à l'emploi pour surveillance de réassort, nettoyage de pop-ups, veille de builds CI et notes de diapositives de réunion

## Vérification

`scripts/verify_user_mac.py` exécute un contrôle de bout en bout sur une application ou un DMG construit et rapporte latence, préservation du focus et comportement du frein de sécurité :

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
```

Il couvre la perception native (énumération de fenêtres, ScreenCaptureKit, arbre AX, Vision OCR), la latence de décision (P50 / P95 / moyenne), le nettoyage de pop-ups et la veille de réassort sans vol de focus, le halo en lecture seule, et un frein à sécurité intégrée sur les contrôles de paiement. Consignez à chaque version le commit, la version macOS, l'architecture, la configuration du modèle et le rapport JSON.

> **Astuce macOS pratique** : pour surveiller des onglets Chromium/Edge en arrière-plan, laissez visible un petit bord de la fenêtre du navigateur (écran partagé ou coin visible). Une fenêtre Chromium entièrement masquée par une fenêtre opaque met en pause les reprises GPU et les minuteurs JS via le Window Occlusion Tracker de macOS.

<a id="local-builds-for-every-pr"></a>

## Développement

Construisez et vérifiez la wheel, l'application autonome, le DMG et l'installateur `.pkg` dans `dist/` sans toucher à votre application ni à votre configuration installées :

```bash
./scripts/check_local_build.sh
```

La configuration de développement, les commandes de build étape par étape et la checklist de PR sont dans [CONTRIBUTING.md](CONTRIBUTING.md) (English) et [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) (简体中文).

## Dépannage

| Symptôme | Solution |
| :--- | :--- |
| Titres de fenêtre manquants ou capture vide | Supprimez l'ancienne entrée dans **Réglages Système → Confidentialité et sécurité → Enregistrement de l'écran et de l'audio du système**, rajoutez la seule application installée, puis redémarrez-la |
| Les actions en arrière-plan ne font rien | Vérifiez que **Accessibilité** est activée pour l'application ; certaines applications s'activent lorsqu'un contrôle est pressé |
| `rdive doctor` ne trouve aucun planificateur | Installez et connectez une CLI prise en charge (Claude Code, Codex, Gemini) ou choisissez Ollama / MLX comme planificateur |
| Un onglet Chromium en arrière-plan ne se met plus à jour | Laissez visible une partie de la fenêtre du navigateur ; une fenêtre Chromium totalement masquée met en pause les reprises |
| Gatekeeper bloque un build local | Cliquez sur **Terminé**, puis autorisez l'application dans **Réglages Système → Confidentialité et sécurité → Sécurité → Ouvrir quand même** |

## Participer

- **Recipes communautaires** — les packs YAML partageables résident dans [`recipes/community/`](recipes/community/) et s'importent depuis **Réglages → Avancé et YAML** ou avec `rdive recipe import <fichier>`
- **Issues** — signalez des bugs ou demandez des fonctionnalités sur [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues)
- **Discussions** — posez des questions et partagez vos flux sur [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions)

## Contribuer

Les contributions sont bienvenues — voir [CONTRIBUTING.md](CONTRIBUTING.md) et [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md). Avant d'ouvrir une pull request, exécutez `./scripts/check_local_build.sh` et joignez les résultats.

- Commits conventionnels et ciblés
- Maintenez les chaînes du popover dans les quatre locales (`zh`, `en`, `ja`, `ko`)
- Ajoutez ou mettez à jour les tests pour tout changement de comportement
- Ne committez pas d'identifiants, de points de terminaison personnels ni de captures d'écran privées

## Licence

Distribué sous **Apache License 2.0** — voir [LICENSE](LICENSE).
