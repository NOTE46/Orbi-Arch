[README](../README.md) · [Getting Started](getting-started.md) · **CLI & CI** · [Rules & Metrics](rules-and-metrics.md) · [Architecture & Security](architecture-and-security.md)

# CLI & CI

The `orbi-arch` CLI is built strictly on Python's standard library (`argparse`) for fast, zero-bloat local inspection and CI gates.

## Install the CLI

From a local checkout:

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
```

Or install directly from the `v0.3.5` release tag:

```bash
pip install "git+https://github.com/NOTE46/Orbi-Arch.git@v0.3.5#subdirectory=backend"
```

## Subcommands & Shorthand

Passing a path without a subcommand defaults to `scan`:

```bash
orbi-arch .
# equivalent to:
orbi-arch scan .
```

| Subcommand | Purpose | Exit Codes |
| --- | --- | --- |
| `scan <path>` | Compute verified architecture metrics or launch the local UI (`--open`). | `0` success, `2` invalid path/port, missing `frontend/dist/index.html` with `--open`, or scan error |
| `check <path>` | Evaluate `.orbiarch.toml` (or `--config`) architectural rules. | `0` pass or missing default config, `1` rule violation, `2` invalid/missing `--config`, missing required language packs, partial scan (unless `--allow-partial`), or scan error |
| `diff <ref_a> [ref_b]` | Compare verified graphs between two git refs (`ref_b` defaults to `HEAD`). | `0` success, `2` invalid ref, git error, or scan error |

ANSI color output is enabled only when stdout is a TTY, `--no-color` is not set, and the `NO_COLOR` environment variable is unset. Progress messages from `--install-packs` and missing-pack warnings are always written to `stderr` so `--json` and `--format markdown` `stdout` stay pure.

---

## `orbi-arch scan`

```bash
orbi-arch scan <path> [--scope hld|lld] [--json] [--open] [--port 8000] [--install-packs] [--no-color]
```

| Flag | Default | Description |
| --- | --- | --- |
| `--scope` | `hld` | Graph scope to analyze (`hld` or `lld`). |
| `--json` | off | Emit machine-readable JSON combining analysis output and session metadata. |
| `--open` | off | Persist session to `~/.orbi/orbi.db`, bind `uvicorn` to `127.0.0.1:<port>`, and open `http://127.0.0.1:<port>/?session=<session_id>`. Exits `2` with an error on `stderr` (no DB write or browser launch) if `frontend/dist/index.html` is absent (e.g., CLI-only GitHub `pip install`). |
| `--port` | `8000` | Port for `--open` (must be `1`-`65535`). |
| `--install-packs` | off | Download any missing Tree-sitter language packs detected for the repo and re-scan once (progress and warnings print to `stderr`). |
| `--no-color` | off | Disable ANSI color escape codes. |

### Terminal Output Details

Text mode reports commit SHA (with `(dirty)` when applicable), files scanned, verified edge count, detected SCC cycles, and the top 5 hotspots. Cycles are printed honestly as strongly connected components rather than synthetic loops:

```text
  Cycles:         1
    - (3 nodes) c_api <-> c_core <-> c_data
```

### JSON Payload Shape (`--json`)

The JSON output merges `compute_analysis(session, scope)` fields with a `session` object:

- `scope`: `"hld"` or `"lld"`
- `cycles`: list of SCC node ID lists (plus `[node_id]` for self-loops)
- `nodes`: map of `node_id` to `{id, label, ca, ce, instability, blast_radius, blast_nodes}`
- `hotspots`: list of `{id, label, ca, ce, instability, blast_radius}` sorted descending by `(blast_radius, ca + ce, id)`
- `session`: `{id, name, source_ref, commit_sha, dirty, files_scanned, verified_edges, inferred_edges}`
- `missing_packs`: sorted list of required language pack IDs that were not installed (empty when complete)

---

## `orbi-arch check`

```bash
orbi-arch check <path> [--config FILE] [--scope hld|lld] [--json] [--install-packs] [--allow-partial] [--no-color]
```

| Flag | Default | Description |
| --- | --- | --- |
| `--config` | `<path>/.orbiarch.toml` | Explicit path to a rules TOML file. Missing explicit `--config` exits `2`; missing default `.orbiarch.toml` skips checks and exits `0`. |
| `--scope` | `hld` | Evaluation scope for `max_fan_out` and `forbid` rules (`max_cycles` always checks HLD + LLD combined). |
| `--json` | off | Emit `{passed, config_found, exit_code, partial, total_code_files, checks}`, or `{passed: false, config_found: true, exit_code: 2, missing_packs, error, checks: []}` when failing closed due to missing packs. |
| `--install-packs` | off | Download missing language packs and re-scan once before evaluating rules. |
| `--allow-partial` | off | Exit `0` when zero rules fail even if the scan hit the file cap (`MAX_SCAN_FILES`). Prints a warning to `stderr`. |
| `--no-color` | off | Disable ANSI color escape codes. |

When a rules config is present and required language packs are still missing (either without `--install-packs` or after an install failure), `orbi-arch check` **fails closed with exit `2`** instead of returning a false pass (`0`), naming the missing packs and suggesting `--install-packs` on `stderr` (or in `missing_packs`/`error` under `--json`). Similarly, if the repository exceeds `MAX_SCAN_FILES` and no violations are found, `check` fails closed with exit `2` (`passed: false`, `partial: true`) unless `--allow-partial` is passed; violations within the scanned subset still exit `1`.

Each item in `checks` includes `id`, `label`, `passed`, `detail`, `offending_nodes`, and `offending_edges`. Text mode prints up to 5 offending nodes and 5 offending edges per failing check. See [Rules & Metrics](rules-and-metrics.md) for the complete `.orbiarch.toml` schema.

---

## `orbi-arch diff`

```bash
orbi-arch diff <ref_a> [ref_b] [--repo .] [--scope hld|lld] [--format text|markdown|json] [--install-packs] [--no-color]
```

| Flag | Default | Description |
| --- | --- | --- |
| `ref_a` | required | Base git ref. |
| `ref_b` | `HEAD` | Target git ref. |
| `--repo` | `.` | Path to the git repository. |
| `--scope` | `hld` | Graph scope to compare (`hld` or `lld`). |
| `--format` | `text` | Output format: `text`, `markdown`, or `json`. |
| `--install-packs` | off | Download missing language packs before diffing worktrees (and retry once if another pack is discovered across refs); progress and warnings print to `stderr`. |
| `--no-color` | off | Disable ANSI color escape codes. |

### Safe Git Ref & Worktree Isolation

`backend/orbi/diff.py` protects your working tree and blocks option injection:

- `validate_git_ref` enforces `^[A-Za-z0-9._/~^@-]+$` and rejects empty strings, whitespace, leading `-`, `..`, and trailing `/` or `.lock`.
- Both refs are checked out with `git -C <repo_root> worktree add --detach` inside a `tempfile.TemporaryDirectory(ignore_cleanup_errors=True)` using `shell=False`.
- A `finally` block always executes `git worktree remove --force` and `git worktree prune`. Your working tree and index are never modified.

### Markdown Output Limits (`--format markdown`)

GitHub PR comment Markdown stays compact by capping verbose sections:

- **Mermaid `flowchart LR` edges:** capped at `25` (`MAX_MERMAID_EDGES = 25`), showing added edges as solid arrows (`-->`) and removed edges as dashed arrows (`-.->`).
- **Blast-radius delta table:** capped at `10` rows (`MAX_BLAST_ROWS = 10`), ordered by descending `abs(delta)` then `id`.
- **Missing-pack warning:** when `missing_packs` is non-empty, emits a warning blockquote right after `Scope: ...` noting that results are incomplete and referencing `--install-packs`.

### JSON Payload Shape (`--format json`)

Returns:

- `scope`, `ref_a`, `ref_b`
- `added_nodes`, `removed_nodes` (sorted lists of node IDs)
- `added_edges`, `removed_edges` (lists of `{source, target, label}`)
- `new_cycles`, `resolved_cycles` (canonicalized cycle lists)
- `blast_deltas` (list of `{id, label, before, after, delta}`)
- `missing_packs` (sorted list of missing language pack IDs across either ref; empty when complete)

---

## GitHub Actions PR Comment Template

Copy [ci-pr-comment.yml](ci-pr-comment.yml) into your repository as `.github/workflows/orbi-arch-pr.yml`.

Key workflow design choices in [ci-pr-comment.yml](ci-pr-comment.yml):

- **Triggers & permissions:** `pull_request` (`opened`, `synchronize`, `reopened`) with `contents: read` and `pull-requests: write`, plus concurrency cancellation per PR.
- **Full history checkout:** `actions/checkout@v6` with `fetch-depth: 0` so `BASE_SHA` and `HEAD_SHA` resolve cleanly in detached worktrees.
- **Pinned CLI install:** `actions/setup-python@v6` (`python-version: "3.13"`) followed by `pip install "git+https://github.com/NOTE46/Orbi-Arch.git@v0.3.5#subdirectory=backend"`.
- **Non-blocking capture before comment:** Runs `orbi-arch check . --install-packs --no-color` and `orbi-arch diff "$BASE_SHA" "$HEAD_SHA" --install-packs --format markdown --no-color` with `set +e`, saving `check_exit` and `diff_exit` to `GITHUB_OUTPUT`.
- **Sticky PR comment:** Uses `actions/github-script@v8` with marker `<!-- orbi-arch-report -->` to update one comment per PR instead of posting duplicates. Truncates check output to 15,000 chars and diff Markdown to 45,000 chars.
- **Fork safety:** Skips posting comments on fork PRs (`github.event.pull_request.head.repo.full_name == github.repository`).
- **Rule gate enforcement:** Final step runs `exit "$CHECK_EXIT"` when `steps.orbi.outputs.check_exit != '0'`.

> **Note:** Both commands in `ci-pr-comment.yml` pass `--install-packs` so clean Ubuntu CI runners download any required Tree-sitter language packs on demand (progress and any remaining warnings go to `stderr`; without those packs, `orbi-arch check` fails closed with exit `2` and `orbi-arch diff` marks its report incomplete).
