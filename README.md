# ORBI-ARCH (v0.3.5)

> See what changed since your last commit: local-first, 0-token deterministic HLD/LLD architecture mapper, cross-layer API route linker, `.orbiarch.toml` rules enforcer, and Git commit diff tool for local repositories and GitHub URLs.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

**English** | [简体中文](docs/i18n/README.zh-CN.md) | [日本語](docs/i18n/README.ja.md) | [한국어](docs/i18n/README.ko.md) | [Español](docs/i18n/README.es.md) | [Português](docs/i18n/README.pt-BR.md) | [Deutsch](docs/i18n/README.de.md)

</div>

![ORBI-ARCH High-Level Architecture](docs/screenshots/hld-overview-dark.png)

---

## Why ORBI-ARCH

- **See what changed since your last commit**: run `orbi-arch diff HEAD~1 HEAD` in the terminal or click **Diff Last Commit** in the session header to overlay added/removed edges directly on the canvas.
- **0-token offline Tree-sitter AST graph** across 10 on-demand language packs (Python, TypeScript/JS incl. Vue & Svelte SFC, C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart) with verified `file:line` evidence and an isolated `Tests` container.
- **0-token cross-layer Frontend <-> Backend API route linking**: deterministically matches frontend `/api/...` calls to FastAPI, Express/Fastify/Hono/Koa, and Go route handlers as verified edges rolling up from LLD to HLD.
- **Interactive HLD -> LLD canvas** with the lazy-loaded **Analysis / Rules / Diff** drawer (Tarjan cycles, `Ca`/`Ce`/`I` hotspots, Shortest Path, `.orbiarch.toml` violations, and Git worktree diff overlays).
- **Inspector & Coding-Agent Export**: **Highlight Blast Radius** (transitive downstream impact) and **Copy Refactor Context** (compact 1-hop verified Markdown + `file:line` evidence), plus **Mermaid**, **SVG**, **2x PNG**, and **JSON** export.
- **Stdlib-only `orbi-arch` CLI** (`scan`, `check`, `diff`) and drop-in GitHub Actions PR comment bot ([docs/ci-pr-comment.yml](docs/ci-pr-comment.yml)).
- **Optional 2-tier AI synthesis** (local Ollama `:11434` / `llama.cpp` `:8080`, or cloud OpenAI / Anthropic / Custom) for SHA-256 cached summaries and dashed inferred edges.
- **Loopback-only (`127.0.0.1`) security** with Origin CSRF guard, write-only OS keyring vault, hard secret/symlink blocks, safe Git ref validation, and local-only release archives.

---

## Quick Start (60 Seconds)

Prerequisites: Python **3.11+** (Git for `orbi-arch diff` and GitHub clones; Node.js **22+** only to build or develop the frontend).

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **Note:** `--open` requires the pre-built release archive (`orbi-arch-local-v0.3.5.zip`) or a built `frontend/dist` (`cd frontend && npm ci && npm run build`); a CLI-only GitHub `pip install` runs `scan`/`check`/`diff` in the terminal.

For the pre-built release archive (`orbi-arch-local-v0.3.5.zip`), direct GitHub install, and dev setup (`start-orbi.ps1` / `127.0.0.1:5173`), see [docs/getting-started.md](docs/getting-started.md).

---

## CLI & `.orbiarch.toml` At a Glance

All CLI commands use Python stdlib only and evaluate strictly **verified** AST edges (ignoring inferred AI edges and `c_tests`). Passing a bare path (`orbi-arch <path>`) defaults to `scan`.

```bash
# Scan a repository, install missing packs, print cycles & hotspots, and open the built UI
orbi-arch scan . --install-packs --open

# Check repo-root .orbiarch.toml rules (exit 0 pass, 1 violation, 2 error)
orbi-arch check . --install-packs

# Diff your last commit in temporary worktrees and emit PR comment Markdown
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

Place a `.orbiarch.toml` file at the repository root to enforce architectural boundaries locally and in CI:

```toml
[rules]
max_cycles = 0            # optional integer >= 0 (checked across HLD + LLD cycles)
max_fan_out = 12          # optional integer >= 1 (max efferent coupling Ce per node)

[[rules.forbid]]
from = "frontend"         # case-insensitive match on id, label, category, or file path
to = "db"
reason = "UI layer must not depend directly on DB layer"
```

See [docs/cli-and-ci.md](docs/cli-and-ci.md) for all flags, exit codes, and the PR comment bot, and [docs/rules-and-metrics.md](docs/rules-and-metrics.md) for the full rule schema and graph metrics.

---

## Documentation Index

| Guide | Coverage |
| :--- | :--- |
| [Getting Started](docs/getting-started.md) | Install options, release zip, dev servers, Web UI walkthrough, shortcuts, optional AI config |
| [CLI & CI](docs/cli-and-ci.md) | Full `orbi-arch` flags, exit codes (`0`/`1`/`2`), `--open`/`--port`, Git worktree diff, PR comment bot |
| [Rules & Metrics](docs/rules-and-metrics.md) | `.orbiarch.toml` schema & recipes, Tarjan SCC, `Ca`/`Ce`/`I`, blast radius, shortest path |
| [Architecture & Security](docs/architecture-and-security.md) | System diagram, 10-pack language matrix, cross-layer API linking, HLD/LLD rollup, security boundaries, bundle budget (`93.36 KiB` / `105 KiB`) |
| [PR Comment Workflow](docs/ci-pr-comment.yml) | Copy-paste GitHub Actions template (`orbi-arch check` + `diff --format markdown`) |

---

## UI Preview

| Launcher | Low-Level Design (LLD) | Export & Re-scan |
| :---: | :---: | :---: |
| ![Launcher](docs/screenshots/launcher.png) | ![LLD Drilldown](docs/screenshots/lld-drilldown-dark.png) | ![Export Menu](docs/screenshots/export-menu.png) |
| Local folder & GitHub URL scanner with live health status | Module drill-down with symbols, boundaries, and AST links | In-place re-scan plus Mermaid, SVG, 2x PNG, and JSON export |

---

## Development & Verification

```bash
# 1. Backend lint
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. Backend tests
cd backend && python -m pytest -v tests

# 3. Frontend typecheck & production build
cd frontend && npx tsc --noEmit && npm run build
```

Main entry chunk (`frontend/dist/assets/index-*.js`) is capped at **105 KiB gzipped** (currently **93.36 KiB**); see [docs/architecture-and-security.md](docs/architecture-and-security.md) for the full breakdown.

---

## Known Static-Linking Limits

- Aliased FastAPI router imports (e.g., `from api.users import router as users_router` passed to `include_router`).
- Generic custom HTTP client variable names (e.g., `instance.get('/api/...')` without an HTTP/API/client naming token).
- Dynamically constructed runtime URLs (concatenated variables, runtime config builders, or indirect helper chains).

---

## License

Licensed under the [MIT License](LICENSE).
