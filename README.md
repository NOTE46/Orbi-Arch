# ORBI-ARCH (`v0.2.0`)

> Local-first, 0-token deterministic HLD/LLD architecture mapper, CLI analyzer, `.orbiarch.toml` rules enforcer, and Git commit diff tool for local repositories and GitHub URLs.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.2.0-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

![ORBI-ARCH High-Level Architecture](docs/screenshots/hld-overview-dark.png)

---

## What's in v0.2.0

- **0-Token Deterministic AST Graph**: Offline Tree-sitter scanning across Python, TypeScript/JavaScript, C/C++, Java, Go, Rust, and C#. Verified edges cite exact `file:line` AST evidence; test files stay isolated in a standalone `Tests` container.
- **Interactive Web UI & Analysis Drawer**: HLD &rarr; LLD drill-down canvas (React Flow + Dagre) plus the lazy-loaded **Analysis / Rules / Diff** drawer:
  - **Analysis tab**: Tarjan circular dependencies (**Highlight Loop**), Hotspots table (`Ca`, `Ce`, Instability `I`, Blast Radius), and **Shortest Path** finder between any two nodes.
  - **Rules tab**: Evaluates repo-root `.orbiarch.toml` invariants with one-click canvas violation highlights.
  - **Diff tab**: Compares local Git refs (`HEAD~1` &rarr; `HEAD`) via temporary worktrees, overlays added edges on the canvas, and copies PR comment Markdown.
- **Inspector & Coding-Agent Export**: **Highlight Blast Radius** (transitive downstream impact) and **Copy Refactor Context** (compact 1-hop verified subgraph + `file:line` evidence Markdown for pasting into coding agents), alongside **Mermaid**, **SVG**, **2x PNG**, and **JSON** exports.
- **Local `orbi-arch` CLI**: Stdlib-only CLI (`scan`, `check`, `diff`) for terminal inspection, CI rule gates, and automated PR reports.
- **Optional 2-Tier AI Synthesis**: Works completely offline at 0 tokens; optionally connect local (**Ollama** `:11434`, **`llama.cpp` server** `:8080`) or cloud providers (OpenAI, Anthropic, Custom) for SHA-256 cached summaries and dashed amber **Inferred** edges.
- **Loopback-Only Security**: Binds strictly to `127.0.0.1`, enforces Origin CSRF checks, stores API keys write-only in the OS keyring, and hard-blocks `.env`, credentials, private keys, `node_modules`, and symlink escapes.

---

## Quick Start

### Prerequisites
- Python **3.11+** (uses stdlib `tomllib`)
- Node.js **22+** (for building or developing the frontend)
- Git (required for `orbi-arch diff` and GitHub URL clones)

### Option 1: Install the `orbi-arch` CLI

From a local clone (editable install, no extra third-party packages):

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
```

Then scan any repo and open it straight in the UI (if `frontend/dist` is built):

```bash
orbi-arch scan . --open
```

Or install directly from the tagged release on GitHub (used by the PR Action template):

```bash
pip install "git+https://github.com/NOTE46/Orbi-Arch.git@v0.2.0#subdirectory=backend"
```

### Option 2: Run the Local Release Archive

Download `orbi-arch-local-v0.2.0.zip` from GitHub Releases (pre-built `frontend/dist` + `backend/orbi` + `start-orbi.ps1`; excludes `web/`, `.venv/`, `.cache/`, and `node_modules/`), unzip, create `backend\.venv`, install `backend\requirements.txt`, and run `orbi-arch scan <path> --open` (or `.\start-orbi.ps1` after installing frontend deps).

### Option 3: Local Dev Servers

**Windows (`start-orbi.ps1`):**

```powershell
git clone https://github.com/NOTE46/Orbi-Arch.git
cd Orbi-Arch

python -m venv backend\.venv
.\backend\.venv\Scripts\pip install -r backend\requirements.txt
cd frontend; npm ci; cd ..

.\start-orbi.ps1
```

**Manual (Linux / macOS / Windows):**

```bash
# Terminal 1 — Backend (127.0.0.1:8000)
cd backend
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn orbi.server:app --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend (127.0.0.1:5173)
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173` (use `127.0.0.1`, not `localhost`, to match the loopback origin guard).

---

## CLI Reference

All subcommands use Python stdlib only and operate strictly on **verified** AST edges (ignoring `inferred` AI edges and `c_tests`). Passing a path directly (`orbi-arch <path>`) defaults to `orbi-arch scan <path>`.

```text
orbi-arch scan <path> [--scope hld|lld] [--json] [--open] [--port 8000] [--no-color]
orbi-arch check <path> [--config ...] [--scope hld|lld] [--json] [--no-color]
orbi-arch diff <ref_a> [ref_b] [--repo .] [--scope hld|lld] [--format text|markdown|json] [--no-color]
```

| Command | Behavior & Exit Codes |
| :--- | :--- |
| `scan` | Scans `<path>` and reports commit, file/edge counts, Tarjan SCC cycles (`(N nodes) a <-> b <-> c`), and top hotspots. `--open` persists the session locally, serves the built UI on `127.0.0.1:<port>`, and opens `/?session=<id>`. Exits `0` on success, `2` on invalid path/port. |
| `check` | Loads `<path>/.orbiarch.toml` (or `--config`) and checks all invariants. Exits **`0`** on pass (or when no default `.orbiarch.toml` exists), **`1`** on rule violation, and **`2`** on invalid/missing `--config` or scan error. |
| `diff` | Validates Git refs (rejects option injection and `..`), scans `<ref_a>` and `<ref_b>` (default `HEAD`) inside detached temporary `git worktree` directories (cleaned up in `finally`; working tree untouched), and emits text, PR Markdown (Mermaid capped at 25 edges), or JSON. Exits `0` on success, `2` on invalid ref/Git/scan error. |

---

## Architecture Rules (`.orbiarch.toml`)

Place a `.orbiarch.toml` file at the repository root to enforce architectural invariants locally and in CI:

```toml
[rules]
max_cycles = 0            # optional integer >= 0 (checked across HLD + LLD cycles)
max_fan_out = 12          # optional integer >= 1 (max efferent coupling Ce per node)

[[rules.forbid]]
from = "frontend"         # case-insensitive exact or substring match on id, label, category, or file path
to = "db"
reason = "UI layer must not depend directly on DB layer"
```

---

## GitHub Actions PR Comment Bot

Copy [docs/ci-pr-comment.yml](docs/ci-pr-comment.yml) to `.github/workflows/orbi-arch-pr.yml` in your repository. On every pull request it:

1. Checks out full history (`fetch-depth: 0`) so `git worktree` diffs can read both base and head SHAs.
2. Installs `orbi-arch` from `git+https://github.com/NOTE46/Orbi-Arch.git@v0.2.0#subdirectory=backend`.
3. Runs `orbi-arch check . --no-color` and `orbi-arch diff "$BASE_SHA" "$HEAD_SHA" --format markdown --no-color`.
4. Creates or updates a single PR comment marked `<!-- orbi-arch-report -->` using `GITHUB_TOKEN` (automatically skipped on fork PRs).
5. Fails the check if `orbi-arch check .` exited non-zero.

---

## Web UI Features & Shortcuts

| Screen | Preview |
| :--- | :--- |
| **Launcher**<br/>Local folder / GitHub scanner with real-time health indicator | ![Launcher](docs/screenshots/launcher.png) |
| **Low-Level Design (LLD)**<br/>Module drill-down with symbols, boundaries, and AST import links | ![LLD Drilldown](docs/screenshots/lld-drilldown-dark.png) |
| **Export & Re-scan**<br/>One-click in-place re-scan and Mermaid / SVG / PNG / JSON exports | ![Export Menu](docs/screenshots/export-menu.png) |

- **Analysis / Rules / Diff Drawer**: Toggle from the session header to inspect cycles, coupling hotspots, shortest paths, `.orbiarch.toml` checks, and Git ref diffs with canvas overlays.
- **Inspector Actions**: Use **Blast Radius** to highlight transitive downstream dependents and **Copy Refactor Context** to copy a 1-hop verified Markdown context snippet for coding agents.
- **Shortcuts**: <kbd>F</kbd> fit graph, <kbd>Shift</kbd>+<kbd>F</kbd> full-screen, <kbd>I</kbd> toggle Inspector, <kbd>Esc</kbd> clear / exit LLD / exit full-screen, **Double-click** drill into LLD or jump to boundary node, **Drag** reposition nodes (persisted across re-scans).

---

## Architecture & Security

```mermaid
flowchart LR
  subgraph Client ["Browser UI (127.0.0.1:5173 or served dist)"]
    UI["React 19 + Tailwind<br/>React Flow + Dagre + Analysis Drawer"]
  end

  subgraph Host ["Local Host (127.0.0.1)"]
    Server["FastAPI Loopback Server<br/>(REST + SSE + Static UI)"]
    CLI["orbi-arch CLI<br/>(scan / check / diff)"]
    AST["Tree-sitter AST Engine<br/>(metrics, rules, git worktree diff)"]
    DB[("SQLite Database<br/>~/.orbi/orbi.db")]
    Vault["OS Credential Manager<br/>(Write-Only Keyring)"]
  end

  subgraph External ["Optional AI Providers"]
    LocalLLM["Local: Ollama (:11434)<br/>llama.cpp server (:8080)"]
    CloudLLM["Cloud: OpenAI / Anthropic<br/>(Structural metadata only)"]
  end

  UI <-->|"HTTP / SSE"| Server
  Server --> AST
  CLI --> AST
  Server <--> DB
  Server <--> Vault
  Server -.->|"Optional Tier 1 & 2"| LocalLLM
  Server -.->|"Optional Tier 1 & 2"| CloudLLM
```

- **Loopback-Only Isolation**: FastAPI binds exclusively to `127.0.0.1` and enforces an Origin CSRF guard (allowing the Vite dev origin `http://127.0.0.1:5173` and exact same-origin `http://127.0.0.1:<port>` requests).
- **Zero-Trust File & Ref Handling**: `.env`, `*.key`, `*.pem`, credential files, `node_modules`, `.git`, and symlink escapes are blocked. Git diff refs reject option injection (`-`), `..`, whitespace, and shell metacharacters; subprocess calls never use `shell=True`.
- **Write-Only Secrets & Metadata-Only AI**: API keys live exclusively in the OS keyring (`keyring`). Optional cloud AI tiers receive only structural metadata (paths, symbol names, import targets) — never raw source code.
- **Local-Only Release Archives**: Tagging `v*.*.*` triggers [release.yml](.github/workflows/release.yml), which verifies lint, tests, and bundle budget before publishing `orbi-arch-local-<tag>.zip` containing only local runtime files (`.gitattributes` also marks `/web` as `export-ignore`).

---

## Project Structure

```text
Orbi-Arch/
├── .gitattributes                 # Excludes /web from source archives
├── .github/workflows/
│   ├── ci.yml                     # Backend (Python 3.13) & frontend (Node 22) CI
│   └── release.yml                # Tag-triggered local-only release archive
├── backend/
│   ├── orbi/
│   │   ├── api_models.py          # Pydantic request/response/settings models
│   │   ├── cli.py                 # Stdlib CLI (scan, check, diff)
│   │   ├── db.py                  # SQLite session/settings storage (~/.orbi/orbi.db)
│   │   ├── diff.py                # Verified graph diff, git worktree runner, PR Markdown
│   │   ├── extractors.py          # Multi-language Tree-sitter AST extractors
│   │   ├── graph_builder.py       # Subsystem grouping & dependency graph builder
│   │   ├── lang_packs.py          # Offline grammar pack manager
│   │   ├── llm.py                 # LLM client (Ollama, llama.cpp, OpenAI, Anthropic)
│   │   ├── metrics.py             # Tarjan SCC cycles, Ca/Ce/I, blast radius, shortest path
│   │   ├── repo_adapter.py        # Local folder & GitHub repo reader
│   │   ├── rules.py               # .orbiarch.toml loader & rule evaluator
│   │   ├── scanner.py             # Repository AST scanner
│   │   ├── schema.py              # RenderSession & graph validation models
│   │   ├── security.py            # Path validation & secret guards
│   │   ├── server.py              # FastAPI app, REST/SSE API, static UI serving
│   │   ├── synthesizer.py         # Optional two-tier AI synthesis
│   │   └── vault.py               # OS Credential Manager keyring wrapper
│   ├── tests/                     # Pytest suite (60 tests)
│   ├── pyproject.toml             # Packaging (orbi-arch CLI), Ruff & pytest config
│   └── requirements.txt           # Backend dependencies
├── docs/
│   ├── ci-pr-comment.yml          # Copy-paste PR check & diff comment workflow
│   └── screenshots/               # Documentation screenshots
├── frontend/
│   ├── src/
│   │   ├── components/            # AnalysisDrawer, SessionOverview, Launcher, Settings, Help
│   │   ├── components/graph/      # ArchitectureCanvas, ArchNodes, InspectorPanel
│   │   ├── lib/                   # API client, graph math, Dagre layout, export, refactorContext
│   │   └── types/                 # TypeScript schema, analysis, and UI types
│   ├── package.json
│   └── vite.config.ts
└── start-orbi.ps1                 # Windows convenience launcher
```

---

## Performance & Bundle Budget

- **Frontend Bundle Budget**: Main entry chunk (`frontend/dist/assets/index-*.js`) is strictly capped at **<= 105 KiB (107,520 bytes) gzipped** (currently **93.02 KiB** / 95,249 bytes gzip level 9).
- **Code Splitting**: `ArchitectureCanvas`, `AnalysisDrawer`, `refactorContext`, `SettingsView`, `HelpView`, `exportGraph`, and `layout` are loaded on demand in separate chunks.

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

---

## License

This project is licensed under the [MIT License](LICENSE).
