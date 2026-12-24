[README](../README.md) · [Getting Started](getting-started.md) · [CLI & CI](cli-and-ci.md) · [Rules & Metrics](rules-and-metrics.md) · **Architecture & Security**

# Architecture & Security

ORBI-ARCH `v0.3.5` is a strictly local, deterministic architecture analyzer pairing a Python FastAPI engine and stdlib CLI with a React/Vite canvas UI.

- **App version:** `v0.3.5` (`__version__ = "0.3.5"`, `FastAPI(version="0.3.5")`, `/api/health` returns `version: "0.3.5"`, `frontend/package.json` `"version": "0.3.5"`)
- **Internal session schema:** `RenderSession.schema_version` remains `"0.1"`

## System Overview

```mermaid
flowchart LR
    Repo["Local Repo or HTTPS GitHub URL"] --> Guard["security.py Guardrails"]
    Guard --> Scanner["scanner.py + extractors.py"]
    Cache["backend/.cache/treesitter"] -.-> Scanner
    Scanner --> Builder["graph_builder.py (HLD / LLD Rollup)"]
    Builder --> Metrics["metrics.py / rules.py / diff.py"]
    Builder --> DB["SQLite (~/.orbi/orbi.db)"]
    Metrics --> CLI["orbi-arch CLI"]
    Metrics --> Server["FastAPI (127.0.0.1)"]
    DB --> Server
    Vault["OS Credential Manager (keyring)"] -.-> Server
    Server --> UI["React/Vite UI (frontend/dist)"]
```

## Language Packs & AST Extraction

All 10 language packs (`backend/orbi/lang_packs.py`, `backend/orbi/extractors.py`) are **on-demand downloadable** offline grammars stored under `backend/.cache/treesitter`. There are zero silent background downloads; manage packs under **Settings -> Languages**.

| Pack ID | Language | Extensions | Grammar(s) | Extracted Imports & Symbols |
| --- | --- | --- | --- | --- |
| `python` | Python | `.py` | `python` | `import` / `from ... import`, `class`, `function`, `method`, uppercase `const` (len > 1) |
| `ts_js` | TypeScript / JavaScript (incl. Vue & Svelte SFC) | `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`, `.vue`, `.svelte` | `typescript`, `tsx`, `javascript` | `import`, `export ... from`, `require(...)`, `class`, `function`, `method`, `interface`/`type` (as `const`), `lexical_declaration` (`const`) |
| `c_cpp` | C / C++ | `.c`, `.h`, `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx` | `c`, `cpp` | `#include`, `struct`/`class`, `function`, `#define` (`const`) |
| `java` | Java | `.java` | `java` | `import`, `class`/`interface`/`enum`/`record`, `method` |
| `go` | Go | `.go` | `go` | `import`, `function`, `method`, `type` (`class`) |
| `rust` | Rust | `.rs` | `rust` | `mod` (without body), `use`, `struct`/`enum`/`trait` (`class`), `function`, `const` |
| `csharp` | C# | `.cs` | `c_sharp` | `using`, `class`/`interface`/`struct`/`record`, `method` |
| `kotlin` | Kotlin | `.kt`, `.kts` | `kotlin` | `import` (incl. alias `as` / wildcard `*`), `class`/`interface`/`object`/`enum`, `function`/`method` |
| `php` | PHP | `.php` | `php` | `use` (incl. alias `as` / grouped `{...}`), static `include`/`include_once`/`require`/`require_once`, `class`/`interface`/`trait`/`enum`, `function`/`method` |
| `dart` | Dart | `.dart` | `dart` | `import`/`export`/`part` (relative & `package:`; skips `dart:*`), `class`/`mixin`/`extension`/`enum`, top-level `function` |

- **Vue & Svelte SFC delegation:** `.vue` and `.svelte` belong to the `ts_js` pack with zero extra grammar downloads. `<script>` blocks (including `<script setup>`, `lang="ts"`, `lang="tsx"`, and multiple blocks per file) delegate to the `javascript`/`typescript`/`tsx` parsers with 1-based line offsets mapped back to the full SFC file (full-file `line_count` and `sha256` preserved).
- **Symbol cap:** maximum `15` symbols extracted per file.
- **Secondary fallback extensions:** indexed only when `0` primary files are found, assigned `language="other"`, with no AST symbols or imports: `.rb`, `.swift`, `.scala`, `.lua`, `.html`, `.css`, `.sql`, `.sh`.

## HLD / LLD Rollup (`backend/orbi/graph_builder.py`)

- **Multi-directory repos:** grouped by directory (`src/<sub>`, `app/<sub>`, `packages/<sub>`, `pkg/<sub>`, otherwise top-level directory).
- **Single-directory flat repos:**
  - `<= 16` production files: each file is promoted to its own container (`c_mod_<stem>`).
  - `> 16` production files: grouped into architectural layers (`c_layer_frontend`, `c_layer_api`, `c_layer_service`, `c_layer_data`, `c_layer_external`), or balanced `c_group_N` buckets when only 1 layer applies.
- **Test isolation:** test files are placed in `c_tests` with zero production edges.
- **Re-scan override preservation:** re-scanning a local/remote session keeps dragged `positions` and custom `renamed` overrides for all surviving container and node IDs.

## Cross-Layer API Route Linking & Import Guards

- **AST-based cross-layer API route linking (`backend/orbi/api_linker.py`):** 0-token extraction runs directly on the parsed Tree-sitter AST (replacing raw text regexes) to match frontend `/api/...` (and `/v1/...`, `/v2/...`) calls (`fetch`, `EventSource`, `axios` incl. config-object style, `$.get`/`$.post`, `useSWR`, `api.get`, etc.) to backend route handlers in Python (FastAPI/Starlette/Flask, including `APIRouter`/`Blueprint` prefixes, `@router.get("")`, and cross-file `include_router` mounts), TypeScript/JavaScript (Express/Fastify/Hono/Koa, including passed-in `app` handlers), and Go. Paths normalize `{name}`, `:name`, and `${...}` to `{param}`. Matches emit standard verified LLD edges (`HTTP <normalized_path>` for 1 route or `HTTP (N routes)` for multiple routes; keeping `"imports"` when an AST import already exists) while skipping docstrings, comments, non-HTTP receivers (`cache`, `map`, `headers`), and tests, rolling up automatically to HLD edges such as `c_frontend -> c_backend`.
- **Iterative AST walkers:** all 10 language extractors in `backend/orbi/extractors.py` and all AST walkers in `backend/orbi/api_linker.py` use explicit iterative stacks so deeply nested expressions never hit Python's recursion limit or wipe imports; `scanner.py` isolates `extract_ast`, `extract_namespace`, `extract_api_endpoints_ast`, and `extract_py_router_mounts_ast` in separate error guards.
- **TS/JS bare-import, subpath & `tsconfig` guards:** `resolve_import_target` skips `node:*` builtins, Node builtin subpaths (e.g., `'fs/promises'`, `'path/posix'`, `'stream/promises'`), `@scope/pkg` scoped npm packages, `package.json` dependencies (incl. multi-segment subpaths), and single-segment bare package names without a `baseUrl` match. Relative imports (`./`, `../`), `@/`/`~/` aliases, and `tsconfig.json` / `tsconfig.app.json` / `jsconfig.json` `compilerOptions.baseUrl` (including `"extends"` and `"references"`) are supported.
- **Python 3 stdlib & package-shadowing guard:** single-segment absolute Python imports in `sys.stdlib_module_names` return `None`; multi-segment imports allow local packages sharing stdlib names (e.g., `platform/api.py`, and `from platform import x` when `platform/__init__.py` exists); and package directories containing `__init__.py` (including 0-byte files) are excluded from `search_dirs` so sibling modules cannot shadow stdlib/third-party packages.

### Known Static-Linking Limits

- Aliased FastAPI router imports (e.g., `from api.users import router as users_router` passed to `include_router`).
- Generic custom HTTP client variable names (e.g., `instance.get('/api/...')` without an HTTP/API/client naming token).
- Dynamically constructed runtime URLs (concatenated variables, runtime config builders, or indirect helper chains).

## HTTP API Reference (`backend/orbi/server.py`)

### Analysis, Rules & Diff Endpoints

| Method | Path | Request / Query | Response / Notes |
| --- | --- | --- | --- |
| `GET` | `/api/sessions/{session_id}/analysis` | `?scope=hld\|lld` | Returns `{scope, cycles, nodes, hotspots}` from `compute_analysis`. |
| `GET` | `/api/sessions/{session_id}/path` | `?source=...&target=...&scope=hld\|lld` | Returns `{found, scope, path, hops, edges}` from deterministic BFS. |
| `POST` | `/api/sessions/{session_id}/rules` | Optional JSON body `{"scope": "hld"\|"lld"}` | Evaluates `<repo>/.orbiarch.toml` for local non-demo sessions; returns `400` on invalid TOML/schema. |
| `POST` | `/api/sessions/{session_id}/diff` | JSON body `{"ref_a": "...", "ref_b": "HEAD", "scope": "hld"\|"lld"}` | Diffs git refs via detached worktrees for local non-demo sessions; appends `"markdown"` to the diff payload. |

### Core Existing Endpoints

- **Health & Settings:** `GET /api/health`, `GET /api/settings`, `PUT /api/settings`
- **Language Packs:** `GET /api/languages`, `POST /api/languages/{pack_id}/install`, `DELETE /api/languages/{pack_id}`
- **Provider Keys:** `PUT /api/providers/{provider}/key`, `DELETE /api/providers/{provider}/key`
- **Sessions & Scans:** `GET /api/sessions`, `GET /api/sessions/{session_id}`, `PATCH /api/sessions/{session_id}`, `DELETE /api/sessions/{session_id}`, `POST /api/scans` (`202`), `POST /api/sessions/{session_id}/rescan` (`202`), `GET /api/scans/{job_id}/events` (SSE stream)

## Security Model & Guardrails

### File Scanning & Secret Filtering (`backend/orbi/security.py`)

- **Size & count limits:** `MAX_FILE_BYTES = 512 * 1024` (512 KB per file), `MAX_SCAN_FILES = 500`.
- **Empty & binary skip:** skips 0-byte files and any file containing a NUL byte (`\x00`) in the first `4096` bytes.
- **Symlink escape guard:** walks with `os.walk(..., followlinks=False)` and checks `cand_res.is_relative_to(root_res)` before reading.
- **`BLOCKED_DIRS`:** `.git`, `node_modules`, `.venv`, `venv`, `env`, `__pycache__`, `dist`, `build`, `.next`, `.nuxt`, `.vite`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `coverage`, `.orbi`, `target`, `vendor`, `.idea`, `.vscode`.
- **`BLOCKED_FILE_PATTERNS`:** `.env`, `.env.*`, `*.env`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.kdbx`, `*.crt`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `.npmrc`, `.pypirc`, `.netrc`, `secrets.*`, `*credentials*.json`, `*service-account*.json`.

### Input, Process & Git Guards

- **Local path guard:** rejects empty paths, non-directories, and shell metacharacters (`;`, `|`, `&`, `` ` ``, `$`, `<`, `>`, `\r`, `\n`, `\0`).
- **GitHub URL guard:** HTTPS only (`https://github.com/owner/repo`); rejects `git@`, `ssh://`, `http://`, `@`, `?`, `#`, whitespace, and `.`/`..` owner/repo names.
- **Git ref injection guard (`backend/orbi/diff.py`):** enforces `^[A-Za-z0-9._/~^@-]+$`, rejects empty strings, whitespace, leading `-`, `..`, and trailing `/` or `.lock`.
- **Zero shell invocation:** subprocess calls use argument arrays with `shell=False` and clean up detached worktrees in `finally`.

### Network, Origin CSRF & Secret Vault

- **Loopback-only binding:** `uvicorn` binds strictly to `127.0.0.1` (default port `8000`).
- **Origin CSRF guard:** mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) carrying an `Origin` header are rejected with HTTP `403` unless the origin is `http://127.0.0.1:5173` or the exact same-origin `http://127.0.0.1:<port>`.
- **Write-only API keys (`backend/orbi/vault.py`):** provider API keys are stored in the OS Credential Manager (`keyring`); API responses expose only `configured` and a masked `hint`.
- **Optional cloud AI boundary:** when AI enrichment is explicitly enabled, only structural metadata (never raw source code) is sent to the configured provider.

## Performance Budget, Testing & Release Packaging

- **Initial JS bundle budget:** `frontend/dist/assets/index-*.js` must stay `<= 105 KiB` (`107,520` bytes) gzipped level 9 (currently `93.36 KiB` / `95,596` bytes).
- **Lazy-loaded frontend chunks:** `ArchitectureCanvas`, `AnalysisDrawer`, `refactorContext`, `SettingsView`, `HelpView`, `exportGraph`, and `layout`.
- **Test suite:** `98` passing `pytest` tests under `backend/tests/`.
- **Local release archive (`orbi-arch-local-v0.3.5.zip`):** includes `backend/orbi/`, `backend/requirements.txt`, `backend/pyproject.toml`, `frontend/dist/`, `start-orbi.ps1`, `README.md`, `LICENSE`, and `docs/ci-pr-comment.yml`; excludes `web/`, `.venv/`, `.cache/`, `node_modules/`, `__pycache__/`, `.git/`, and `*.pyc`.
- **Release workflow (`.github/workflows/release.yml`):** uses Node-24-ready actions (`actions/checkout@v6`, `actions/setup-python@v6`, `actions/setup-node@v6`, `softprops/action-gh-release@v3`). `.gitattributes` marks `/web export-ignore`.
