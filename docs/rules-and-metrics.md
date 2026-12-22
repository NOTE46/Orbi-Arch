[README](../README.md) · [Getting Started](getting-started.md) · [CLI & CI](cli-and-ci.md) · **Rules & Metrics** · [Architecture & Security](architecture-and-security.md)

# Rules & Metrics

ORBI-ARCH computes deterministic architecture metrics strictly from **verified** AST dependency edges and evaluates declarative governance rules defined in `.orbiarch.toml`.

## Scope & Edge Filtering

Every metric and rule check operates on the same filtered graph:

- Includes **only** edges where `provenance == "verified"` and `edge.scope == scope`.
- Excludes the test container (`c_tests`) in `hld` scope and all file nodes where `container_id == "c_tests"` in `lld` scope.
- Ignores inferred edges and edges crossing into or out of excluded test nodes.

## Graph Metrics (`backend/orbi/metrics.py`)

| Metric | Definition |
| --- | --- |
| **Afferent Coupling (`Ca`)** | Number of distinct incoming verified neighbor nodes (who depends on this node). |
| **Efferent Coupling (`Ce`)** | Number of distinct outgoing verified neighbor nodes (what this node depends on). |
| **Instability (`I`)** | `0.0` when `Ca + Ce == 0`; otherwise `round(Ce / (Ca + Ce), 3)`. Ranges from `0.0` (maximally depended on / stable) to `1.0` (purely outgoing / unstable). |
| **Blast Radius** | Count of downstream nodes that transitively depend on `node_id`, computed via reverse-BFS over incoming verified edges (excluding `node_id` itself). |
| **Cycles** | Iterative Tarjan strongly connected components (`len(scc) >= 2`, sorted node IDs) plus self-loops (`[node_id]`). |
| **Hotspots** | All scoped production nodes sorted descending by `(blast_radius, ca + ce, id)`. |
| **Shortest Path** | Deterministic BFS over sorted outgoing verified edges. Returns `{found, scope, path, hops, edges}`. |

`find_shortest_path` handles edge cases deterministically:

- If `source` or `target` is missing from the filtered scope, returns `{"found": false, "scope": scope, "path": [], "hops": 0, "edges": []}`.
- If `source == target` (and exists in scope), returns `{"found": true, "scope": scope, "path": [source], "hops": 0, "edges": []}`.

---

## Governance Rules (`.orbiarch.toml`)

Place `.orbiarch.toml` at the repository root (or pass `--config <file>` to `orbi-arch check`). Parsed with Python's stdlib `tomllib`.

### Example Configuration

```toml
[rules]
max_cycles = 0
max_fan_out = 8

[[rules.forbid]]
from = "c_data"
to = "c_api"
reason = "Data layer must not depend on API handlers."

[[rules.forbid]]
from = "ui"
to = "database"
reason = "Frontend modules must call through the service/API layer."
```

### Schema & Validation Rules

- **UTF-8 required:** Non-UTF-8 files or malformed TOML fail with exit code `2` (or HTTP `400` in the API).
- **Strict keys:** Only top-level `[rules]` is allowed. Only `max_cycles`, `max_fan_out`, and `forbid` are allowed under `[rules]`. Only `from`, `to`, and `reason` are allowed in each `[[rules.forbid]]` table. Any unknown key is rejected.
- **`max_cycles`:** Optional integer `>= 0` (booleans are rejected). Evaluated across **HLD + LLD cycles combined**, regardless of the `--scope` flag. Fails when `len(hld_cycles) + len(lld_cycles) > max_cycles`.
- **`max_fan_out`:** Optional integer `>= 1` (booleans are rejected). Evaluated on `scope` node efferent coupling (`Ce`). Fails when any scoped node has `Ce > max_fan_out`.
- **`[[rules.forbid]]`:** List of TOML tables:
  - `from`: required non-empty string (whitespace trimmed).
  - `to`: required non-empty string (whitespace trimmed).
  - `reason`: optional string appended to failure details when matched.

### `forbid` Pattern Matching

Patterns are matched **case-insensitively** using exact equality or substring match (`pattern.lower() == term or pattern.lower() in term`):

- In **`hld`** scope, candidate terms for each container are `(id, label, category)`.
- In **`lld`** scope, candidate terms for each file node are `(file id / path, file label, owner container id, owner container label, owner container category)`.

A rule fails if any verified edge in `scope` connects a matching `source` node to a matching `target` node.

### Rule Check Output & Exit Codes

```text
[PASS] Circular dependencies <= 0: No circular dependencies found
[FAIL] Max fan-out <= 8: 1 node(s) exceed max fan-out 8: c_core (10)
       node: c_core
Result: FAILED
```

| Condition | Exit Code |
| --- | --- |
| All configured rules pass | `0` |
| No default `.orbiarch.toml` found (without `--config`) | `0` |
| One or more rule checks fail | `1` |
| Explicit `--config` missing, invalid TOML/schema, or scan error | `2` |

---

## HTTP API Endpoints for Analysis & Rules

For persisted sessions, the local FastAPI server exposes the same deterministic engine:

- `GET /api/sessions/{session_id}/analysis?scope=hld|lld` — returns `{scope, cycles, nodes, hotspots}`.
- `GET /api/sessions/{session_id}/path?source=<id>&target=<id>&scope=hld|lld` — returns `{found, scope, path, hops, edges}`.
- `POST /api/sessions/{session_id}/rules` (optional body `{"scope": "hld"|"lld"}`) — reads `<repo>/.orbiarch.toml` for local non-demo sessions and returns `{passed, config_found, exit_code, checks}`. Returns `config_found: false` and `passed: true` when the session is remote/demo, the local directory is missing, or `.orbiarch.toml` is absent. Returns HTTP `400` on invalid TOML/schema.

See [CLI & CI](cli-and-ci.md) for running rule checks and diffs in automation, and [Architecture & Security](architecture-and-security.md) for the full endpoint and guardrail reference.
