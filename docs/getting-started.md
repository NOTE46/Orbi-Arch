[README](../README.md) · **Getting Started** · [CLI & CI](cli-and-ci.md) · [Rules & Metrics](rules-and-metrics.md) · [Architecture & Security](architecture-and-security.md)

# Getting Started

This guide covers installing ORBI-ARCH `v0.3.5`, launching the local workspace, downloading AST language packs, and running your first architecture scan.

## Prerequisites

- **Python `3.11+`** (uses stdlib `tomllib` for `.orbiarch.toml` parsing)
- **Node.js `22+`** (required only for frontend development or building `frontend/dist`)
- **Git** (required for `orbi-arch diff` and cloning HTTPS GitHub repository URLs)

## Installation Options

Choose the workflow that matches how you run ORBI-ARCH:

### 1. Local Editable Install (CLI + Source Checkout)

Install backend dependencies and register the `orbi-arch` CLI from your checkout:

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
```

### 2. CLI Directly From GitHub Release Tag

Install just the `orbi-arch` CLI without cloning the repository (ideal for CI or standalone terminal checks):

```bash
pip install "git+https://github.com/NOTE46/Orbi-Arch.git@v0.3.5#subdirectory=backend"
```

### 3. Local Release Archive

Download `orbi-arch-local-v0.3.5.zip` from the `v0.3.5` release if you want a pre-built frontend bundle (`frontend/dist/`) alongside the Python backend (`backend/orbi/`, `backend/requirements.txt`, `backend/pyproject.toml`), `start-orbi.ps1`, `README.md`, `LICENSE`, and `docs/ci-pr-comment.yml`. The archive excludes `web/`, `.venv/`, `.cache/`, `node_modules/`, `__pycache__/`, `.git/`, and `*.pyc`.

## Running the Local Workspace

### Option A: Windows Dev Launcher (`start-orbi.ps1`)

Create the virtual environment and install frontend dependencies once:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
cd frontend
npm ci
cd ..
```

Then start both the FastAPI backend (`http://127.0.0.1:8000`) and the Vite dev server (`http://127.0.0.1:5173`):

```powershell
.\start-orbi.ps1
```

Press `Ctrl+C` in the launcher terminal to stop both processes cleanly.

### Option B: Manual Dev Servers (Any OS)

Run the backend and frontend in separate terminals:

```bash
# Terminal 1 (from backend/)
uvicorn orbi.server:app --host 127.0.0.1 --port 8000

# Terminal 2 (from frontend/)
npm run dev
```

Open `http://127.0.0.1:5173` in your browser.

> **Important:** Use `http://127.0.0.1:5173`, **not** `http://localhost:5173`. The backend Origin CSRF guard only permits `http://127.0.0.1:5173` and exact same-origin `http://127.0.0.1:<port>` requests.

### Option C: Single-Port CLI Launch (`--open`)

If `frontend/dist/` is built (included in `orbi-arch-local-v0.3.5.zip`, or run `cd frontend && npm ci && npm run build`), scan and open any local repository in one step:

```bash
orbi-arch scan /path/to/repo --install-packs --open --port 8000
```

> **Note:** A CLI-only GitHub `pip install` does not include `frontend/dist/index.html`; it runs `scan`/`check`/`diff` in the terminal and exits `2` if `--open` is passed without a built UI.

This persists the session to `~/.orbi/orbi.db`, serves both the API and static UI on `http://127.0.0.1:<port>`, and opens `http://127.0.0.1:<port>/?session=<session_id>`. Custom `--port` values work automatically because the frontend resolves `window.location.origin` outside Vite dev port `5173` and the server allows exact same-origin loopback requests.

## Install On-Demand Language Packs

ORBI-ARCH ships **zero** bundled grammars and performs **no** silent background downloads. All 10 AST language packs are downloaded on demand and cached offline under `backend/.cache/treesitter`.

Open **Settings -> Languages** in the UI to install or remove packs:

| Pack ID | Language | Extensions | Tree-sitter Grammar(s) |
| --- | --- | --- | --- |
| `python` | Python | `.py` | `python` |
| `ts_js` | TypeScript / JavaScript (incl. Vue & Svelte SFC) | `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`, `.vue`, `.svelte` | `typescript`, `tsx`, `javascript` |
| `c_cpp` | C / C++ | `.c`, `.h`, `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx` | `c`, `cpp` |
| `java` | Java | `.java` | `java` |
| `go` | Go | `.go` | `go` |
| `rust` | Rust | `.rs` | `rust` |
| `csharp` | C# | `.cs` | `c_sharp` |
| `kotlin` | Kotlin | `.kt`, `.kts` | `kotlin` |
| `php` | PHP | `.php` | `php` |
| `dart` | Dart | `.dart` | `dart` |

If a scanned repository contains files for an uninstalled pack, AST edge extraction is skipped for those files and the scan reports a warning pointing to **Settings -> Languages**.

## First Scan Walkthrough

1. Open the launcher at `http://127.0.0.1:5173` (or the `--open` URL).
2. Choose a local repository directory or an HTTPS GitHub URL (`https://github.com/owner/repo`).

![ORBI-ARCH launcher screen](screenshots/launcher.png)

3. Run the scan to open the High-Level Design (**HLD**) overview showing verified module containers and dependencies.

![ORBI-ARCH HLD overview in dark mode](screenshots/hld-overview-dark.png)

4. Double-click any container to drill down into its Low-Level Design (**LLD**) file and symbol dependency view.

![ORBI-ARCH LLD drill-down in dark mode](screenshots/lld-drilldown-dark.png)

5. Use the 1-click **Diff Last Commit** button in the session header (for local non-demo repos) to compare `HEAD~1` to `HEAD`, use the export menu to save diagrams and reports, or open the analysis panel to inspect cycles, coupling hotspots, blast radius, shortest paths, `.orbiarch.toml` rules, and custom git ref diffs.

![ORBI-ARCH export menu](screenshots/export-menu.png)

## Canvas Controls & Shortcuts

| Input | Action |
| --- | --- |
| `F` | Fit graph to viewport |
| `Shift+F` | Toggle full-screen canvas |
| `I` | Toggle Inspector panel |
| `Esc` | Clear selection, then exit LLD, then exit full-screen |
| `Double-click` | Drill into LLD container or jump to an external boundary node |
| `Drag` | Reposition nodes (saved and preserved across re-scans for surviving IDs) |

## Troubleshooting

- **403 `Forbidden origin` on POST/PUT/PATCH/DELETE:** Verify your browser URL uses `127.0.0.1` instead of `localhost`.
- **Missing language pack warning during scan:** Install the matching pack in **Settings -> Languages** and re-scan the session.
- **Re-scan disabled for demo sessions:** Demo sessions are read-only snapshots and cannot be rescanned via `/api/sessions/{session_id}/rescan`.
- **No AST edges for `.rb`, `.swift`, `.scala`, `.lua`, `.html`, `.css`, `.sql`, `.sh`:** Those 8 secondary extensions are only indexed when zero primary files are found, with `language="other"` and no AST symbol/import extraction.
- **Need to verify the backend version?** Check `GET http://127.0.0.1:8000/api/health`, which returns `"version": "0.3.5"` (internal `RenderSession.schema_version` remains `"0.1"`).

## Next Steps

- Run headless scans, rule gates, and git diffs in [CLI & CI](cli-and-ci.md).
- Configure `.orbiarch.toml` governance checks in [Rules & Metrics](rules-and-metrics.md).
- Review scanner guardrails, API endpoints, and pack details in [Architecture & Security](architecture-and-security.md).
