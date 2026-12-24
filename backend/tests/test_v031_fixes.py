"""Regression tests for post-v0.3.0 AST API linker and import resolver fixes."""

from __future__ import annotations

import re
from pathlib import Path

from orbi.graph_builder import scan_local_repo, scan_local_repo_detailed
from orbi.metrics import compute_analysis
from orbi.repo_adapter import resolve_local_repo
from orbi.scanner import scan_repository
from orbi.schema import validate_session

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_non_call_api_strings_ignored_while_http_calls_link(tmp_path: Path) -> None:
    """Claim 1: exported constants, message strings, and console.log never produce API calls or edges."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)

    help_ts = "\n".join(
        [
            "export const HELP_LINK = '/api/users';",
            'const MSG = "Failed calling /api/users";',
            "export function logHint() {",
            "  console.log('/api/users');",
            "  return MSG;",
            "}",
        ]
    ) + "\n"
    client_ts = "\n".join(
        [
            "const apiClient = { get: (u: string) => u };",
            "export function loadUsers() {",
            "  fetch('/api/users');",
            "  return apiClient.get('/api/users');",
            "}",
        ]
    ) + "\n"
    server_py = "\n".join(
        [
            "from fastapi import FastAPI",
            "app = FastAPI()",
            '@app.get("/api/users")',
            "def get_users():",
            "    return []",
        ]
    ) + "\n"

    (tmp_path / "frontend" / "src" / "help.ts").write_text(help_ts, encoding="utf-8")
    (tmp_path / "frontend" / "src" / "client.ts").write_text(client_ts, encoding="utf-8")
    (tmp_path / "backend" / "server.py").write_text(server_py, encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/src/help.ts"].api_calls == []
    assert by_path["frontend/src/help.ts"].api_routes == []
    assert by_path["frontend/src/client.ts"].api_routes == []

    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert ("frontend/src/help.ts", "backend/server.py") not in lld_edges
    assert lld_edges[("frontend/src/client.ts", "backend/server.py")] == [3, 4]


def test_http_clients_not_routes_and_express_route_extracted_once(tmp_path: Path) -> None:
    """Claim 2: client objects never count as server routes; real Express routes are not double-counted."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)
    (tmp_path / "express").mkdir(parents=True)

    client_ts = "\n".join(
        [
            "const headers = {};",
            "const payload = {};",
            "const apiClient = { get: (u: string) => u };",
            "const httpClient = { get: (u: string, opts: object) => [u, opts] };",
            "const axiosInstance = { post: (u: string, body: object) => [u, body] };",
            "export function run() {",
            "  apiClient.get('/api/users');",
            "  httpClient.get('/api/users', { headers });",
            "  axiosInstance.post('/api/users', payload);",
            "}",
        ]
    ) + "\n"
    server_py = "\n".join(
        [
            "from fastapi import FastAPI",
            "app = FastAPI()",
            '@app.get("/api/users")',
            "def list_users():",
            "    return []",
            '@app.post("/api/users")',
            "def create_user():",
            "    return {}",
        ]
    ) + "\n"
    express_ts = "\n".join(
        [
            "import express from 'express';",
            "const app = express();",
            "app.get('/api/users', (req, res) => {",
            "  res.json([]);",
            "});",
        ]
    ) + "\n"

    (tmp_path / "frontend" / "src" / "client.ts").write_text(client_ts, encoding="utf-8")
    (tmp_path / "backend" / "server.py").write_text(server_py, encoding="utf-8")
    (tmp_path / "express" / "server.ts").write_text(express_ts, encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/src/client.ts"].api_routes == []
    express_file = by_path["express/server.ts"]
    assert [(r.path, r.method, r.line) for r in express_file.api_routes] == [("/api/users", "GET", 3)]
    assert express_file.api_calls == []

    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert lld_edges[("frontend/src/client.ts", "backend/server.py")] == [7, 8, 9]
    assert lld_edges[("frontend/src/client.ts", "express/server.ts")] == [7, 8]


def test_python_docstring_and_comment_routes_ignored(tmp_path: Path) -> None:
    """Claim 3: docstrings and comments mentioning @app.get(...) produce no routes or edges."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)

    (tmp_path / "backend" / "docs_only.py").write_text(
        '"""Example:\n@app.get("/api/ghost")\n"""\n# @app.get("/api/ghost")\ndef noop():\n    return None\n',
        encoding="utf-8",
    )
    (tmp_path / "frontend" / "src" / "caller.ts").write_text(
        "export function hit() {\n  return fetch('/api/ghost');\n}\n",
        encoding="utf-8",
    )

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}
    assert by_path["backend/docs_only.py"].api_routes == []
    lld_edges = [e for e in session.edges if e.scope == "lld"]
    assert lld_edges == []


def test_empty_init_py_prevents_sibling_shadowing_third_party(tmp_path: Path) -> None:
    """Claim 4: 0-byte pkg/__init__.py still marks pkg as a package so `import yaml` misses pkg/yaml.py."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_bytes(b"")
    (pkg / "yaml.py").write_text("VALUE = 1\n", encoding="utf-8")
    (pkg / "a.py").write_text("import yaml\n\ndef load():\n    return yaml\n", encoding="utf-8")

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    lld_edges = [e for e in session.edges if e.scope == "lld"]
    assert lld_edges == []


def test_local_package_sharing_stdlib_name_and_os_guard(tmp_path: Path) -> None:
    """Claim 5: platform/* resolves local submodules and detects cycles while `from os import path` misses root os.py."""
    plat_repo = tmp_path / "plat_repo"
    plat = plat_repo / "platform"
    plat.mkdir(parents=True)
    (plat / "__init__.py").write_bytes(b"")
    (plat / "api.py").write_text("from platform.worker import helper\n\ndef run():\n    return helper()\n", encoding="utf-8")
    (plat / "worker.py").write_text("from platform.api import run\n\ndef helper():\n    return run\n", encoding="utf-8")

    session, _ = scan_local_repo(str(plat_repo))
    assert validate_session(session) == []
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("platform/api.py", "platform/worker.py") in lld_pairs
    assert ("platform/worker.py", "platform/api.py") in lld_pairs
    analysis = compute_analysis(session, "lld")
    assert ["platform/api.py", "platform/worker.py"] in analysis["cycles"]

    os_repo = tmp_path / "os_repo"
    os_repo.mkdir()
    (os_repo / "os.py").write_text("path = 'fake'\n", encoding="utf-8")
    (os_repo / "consumer.py").write_text("from os import path\n\nVALUE = path\n", encoding="utf-8")

    os_session, _ = scan_local_repo(str(os_repo))
    assert validate_session(os_session) == []
    assert [e for e in os_session.edges if e.scope == "lld"] == []


def test_tsconfig_baseurl_resolves_local_and_ignores_deps_and_node_builtins(tmp_path: Path) -> None:
    """Smaller #2: tsconfig baseUrl resolves local bare module while package.json deps and Node builtins stay unlinked."""
    (tmp_path / "src").mkdir()
    (tmp_path / "tsconfig.json").write_text('{"compilerOptions": {"baseUrl": "src"}}\n', encoding="utf-8")
    (tmp_path / "package.json").write_text('{"dependencies": {"react": "^19.0.0"}}\n', encoding="utf-8")
    (tmp_path / "src" / "utils.ts").write_text("export const util = 1;\n", encoding="utf-8")
    (tmp_path / "src" / "react.ts").write_text("export const localReact = 2;\n", encoding="utf-8")
    (tmp_path / "src" / "path.ts").write_text("export const localPath = 3;\n", encoding="utf-8")
    (tmp_path / "src" / "App.tsx").write_text(
        "\n".join(
            [
                "import { util } from 'utils';",
                "import { localReact } from 'react';",
                "import { localPath } from 'path';",
                "export const app = [util, localReact, localPath];",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert lld_edges == {("src/App.tsx", "src/utils.ts"): [1]}


def test_multi_route_edge_labels_and_orbi_self_scan(tmp_path: Path) -> None:
    """Smaller #3: 1-route edge uses `HTTP /api/...`, multi-route uses `HTTP (N routes)`, incl. C:\\Orbi self-scan."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)

    (tmp_path / "frontend" / "src" / "one.ts").write_text("export const ping = () => fetch('/api/ping');\n", encoding="utf-8")
    (tmp_path / "frontend" / "src" / "two.ts").write_text(
        "export const both = () => [fetch('/api/alpha'), fetch('/api/beta')];\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "server.py").write_text(
        "\n".join(
            [
                "from fastapi import FastAPI",
                "app = FastAPI()",
                '@app.get("/api/ping")',
                "def ping(): return {}",
                '@app.get("/api/alpha")',
                "def alpha(): return {}",
                '@app.get("/api/beta")',
                "def beta(): return {}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    syn_session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(syn_session) == []
    syn_edges = {(e.source, e.target): e for e in syn_session.edges if e.scope == "lld"}
    assert syn_edges[("frontend/src/one.ts", "backend/server.py")].label == "HTTP /api/ping"
    assert syn_edges[("frontend/src/two.ts", "backend/server.py")].label == "HTTP (2 routes)"

    # Also confirm scan_repository directly returns parsed ScanResult cleanly
    raw_scan = scan_repository(resolve_local_repo(str(tmp_path)))
    assert len(raw_scan.files) == 3

    # Live C:\Orbi self-scan
    orbi_session, _, _ = scan_local_repo_detailed(str(REPO_ROOT))
    assert validate_session(orbi_session) == []
    fe_be = next(
        e
        for e in orbi_session.edges
        if e.scope == "lld" and e.source == "frontend/src/lib/api.ts" and e.target == "backend/orbi/server.py"
    )
    assert fe_be.label != "HTTP /api/health"
    m = re.fullmatch(r"HTTP \((\d+) routes\)", fe_be.label)
    assert m is not None and int(m.group(1)) > 1
    assert len(fe_be.evidence) == 18
