"""Regression tests for ORBI-ARCH v0.3.0 (bare imports, stdlib shadowing, --open guard, API linker)."""

from __future__ import annotations

import webbrowser
from pathlib import Path

import orbi.cli as cli
import orbi.server as server_module
import pytest
from orbi.api_linker import normalize_api_path
from orbi.graph_builder import resolve_import_target, scan_local_repo, scan_local_repo_detailed
from orbi.schema import RawImport, validate_session

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ts_js_bare_imports_ignored_while_local_and_baseurl_resolve(tmp_path: Path) -> None:
    """Bare npm/node/scoped imports produce 0 edges; relative, @/, and baseUrl paths resolve."""
    (tmp_path / "src" / "utils").mkdir(parents=True)
    (tmp_path / "src" / "lib").mkdir(parents=True)

    (tmp_path / "react.ts").write_text("export const rootReact = true;\n", encoding="utf-8")
    (tmp_path / "path.ts").write_text("export const rootPath = true;\n", encoding="utf-8")
    (tmp_path / "src" / "react.ts").write_text("export const localReact = true;\n", encoding="utf-8")
    (tmp_path / "src" / "utils" / "path.ts").write_text("export const joinPath = () => '';\n", encoding="utf-8")
    (tmp_path / "src" / "lib" / "api.ts").write_text("export const fetchApi = () => null;\n", encoding="utf-8")
    (tmp_path / "src" / "App.tsx").write_text(
        "\n".join(
            [
                "import React from 'react';",
                "import path from 'path';",
                "import fs from 'node:fs';",
                "import { ReactFlow } from '@xyflow/react';",
                "import { localReact } from './react';",
                "import { fetchApi } from '@/lib/api';",
                "import { joinPath } from 'utils/path';",
                "",
                "export function App() {",
                "  return [React, path, fs, ReactFlow, localReact, fetchApi, joinPath];",
                "}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    known_files = {
        "react.ts",
        "path.ts",
        "src/react.ts",
        "src/utils/path.ts",
        "src/lib/api.ts",
        "src/App.tsx",
    }
    for bare in ("react", "path", "node:fs", "@xyflow/react"):
        assert resolve_import_target("src/App.tsx", RawImport(module=bare, line=1, is_relative=False), "typescript", known_files) is None

    assert resolve_import_target("src/App.tsx", RawImport(module="./react", line=5, is_relative=True), "typescript", known_files) == "src/react.ts"
    assert resolve_import_target("src/App.tsx", RawImport(module="@/lib/api", line=6, is_relative=False), "typescript", known_files) == "src/lib/api.ts"
    assert resolve_import_target("src/App.tsx", RawImport(module="utils/path", line=7, is_relative=False), "typescript", known_files) == "src/utils/path.ts"

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    app_edges = {(e.source, e.target): [ev.line for ev in e.evidence] for e in session.edges if e.scope == "lld" and e.source == "src/App.tsx"}
    assert app_edges == {
        ("src/App.tsx", "src/react.ts"): [5],
        ("src/App.tsx", "src/lib/api.ts"): [6],
        ("src/App.tsx", "src/utils/path.ts"): [7],
    }


def test_python_stdlib_not_shadowed_by_package_modules(tmp_path: Path) -> None:
    """Absolute stdlib imports resolve to None even when sibling package files share their names."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "logging.py").write_text("def log() -> None:\n    pass\n", encoding="utf-8")
    (pkg / "types.py").write_text("Alias = int\n", encoding="utf-8")
    (pkg / "worker.py").write_text(
        "\n".join(
            [
                "import logging",
                "import types",
                "from . import logging as pkg_log",
                "import pkg.logging",
                "",
                "def run() -> None:",
                "    _ = (logging, types, pkg_log, pkg.logging)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    known_files = {"pkg/__init__.py", "pkg/logging.py", "pkg/types.py", "pkg/worker.py"}
    assert resolve_import_target("pkg/worker.py", RawImport(module="logging", line=1, is_relative=False), "python", known_files) is None
    assert resolve_import_target("pkg/worker.py", RawImport(module="types", line=2, is_relative=False), "python", known_files) is None
    assert resolve_import_target("pkg/worker.py", RawImport(module=".logging", line=3, is_relative=True), "python", known_files) == "pkg/logging.py"
    assert resolve_import_target("pkg/worker.py", RawImport(module="pkg.logging", line=4, is_relative=False), "python", known_files) == "pkg/logging.py"

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    worker_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld" and e.source == "pkg/worker.py"}
    assert worker_edges == {("pkg/worker.py", "pkg/logging.py"): [3, 4]}


def test_cli_scan_open_missing_frontend_dist_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`orbi-arch scan --open` prints summary, errors cleanly, and never opens a browser without dist."""
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    (repo / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")

    monkeypatch.setattr(server_module, "get_frontend_index_file", lambda: None)

    def _fail_open(url: str) -> bool:
        raise AssertionError(f"webbrowser.open must not be called (got {url})")

    monkeypatch.setattr(webbrowser, "open", _fail_open)

    rc = cli.main(["scan", str(repo), "--open", "--no-color"])
    captured = capsys.readouterr()
    assert rc == 2
    assert "ORBI-ARCH Scan:" in captured.out
    assert "frontend/dist" in captured.err
    assert "orbi-arch-local-v0.3.0.zip" in captured.err


def test_cross_layer_api_route_linking_synthetic(tmp_path: Path) -> None:
    """Frontend /api/... calls link deterministically to matching FastAPI route handlers."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir(parents=True)

    api_ts = "\n".join(
        [
            "const BASE = 'http://127.0.0.1:8000';",
            "export const HOME = '/';",
            "export const LOGO = '/assets/logo.png';",
            "export async function listItems() {",
            "  return fetch('/api/items');",
            "}",
            "export async function deleteItem(id: string) {",
            "  return fetch(`${BASE}/api/items/${id}`);",
            "}",
        ]
    ) + "\n"
    server_py = "\n".join(
        [
            "from fastapi import FastAPI",
            "app = FastAPI()",
            '@app.get("/api/items")',
            "def list_items():",
            "    return []",
            '@app.delete("/api/items/{item_id}")',
            "def delete_item(item_id: str):",
            "    return {'id': item_id}",
        ]
    ) + "\n"

    (tmp_path / "frontend" / "src" / "api.ts").write_text(api_ts, encoding="utf-8")
    (tmp_path / "backend" / "server.py").write_text(server_py, encoding="utf-8")

    assert normalize_api_path("/") is None
    assert normalize_api_path("/assets/logo.png") is None

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []

    lld_edges = [e for e in session.edges if e.scope == "lld" and e.provenance == "verified"]
    fe_be = [e for e in lld_edges if e.source == "frontend/src/api.ts" and e.target == "backend/server.py"]
    assert len(fe_be) == 1
    assert sorted(ev.line for ev in fe_be[0].evidence) == [5, 8]
    assert len(lld_edges) == 1

    hld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "hld" and e.provenance == "verified"}
    assert ("c_frontend", "c_backend") in hld_pairs


def test_orbi_repo_self_scan_links_frontend_to_backend() -> None:
    """In-memory scan of C:\\Orbi verifies c_frontend -> c_backend and keeps c_tests isolated."""
    session, _, _ = scan_local_repo_detailed(str(REPO_ROOT))
    assert validate_session(session) == []

    hld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "hld" and e.provenance == "verified"}
    assert ("c_frontend", "c_backend") in hld_pairs

    test_nodes = {n.id for n in session.nodes if n.container_id == "c_tests"}
    for edge in session.edges:
        assert edge.source != "c_tests" and edge.target != "c_tests"
        assert edge.source not in test_nodes and edge.target not in test_nodes
