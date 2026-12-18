## Branch & Review Policy

- **Routine feature / bugfix PRs**: target **`dev`** (default branch).
- **Release merges into `main`**: open a PR from **`dev` → `main`** (or approved hotfix), attach real-Mac verification evidence below, and wait for maintainer approval (`@cryptoSUN2049`) before merging. Do not push directly to `main`.

## Change

Describe the user-visible issue, its cause, and the fix.

## Local build and verification

Follow [Local builds for every PR](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/blob/main/README.md#local-builds-for-every-pr). Run `./scripts/check_local_build.sh` from the reviewed checkout. Record any command differences and explain skipped checks.

- [ ] Target branch confirmed (`dev` for feature/fix PRs; `dev` → `main` with maintainer approval for release).
- [ ] Identify the tested commit, macOS version, architecture, Python, uv and Swift versions.
- [ ] Confirm the editable install imports this checkout. Include Ruff, formatting and pytest results.
- [ ] Build and check the wheel, app and DMG. Include artifact names, SHA-256 hashes and signing mode.
- [ ] Run the bundled CLI, verify its signature again and check the upgraded app contains the changed files.
- [ ] Reproduce the original issue and verify the fix in the affected workflow. Summarize evidence without private data.

## Risks and recovery

Describe remaining limitations, impact on existing installations and how to return to the prior version.
