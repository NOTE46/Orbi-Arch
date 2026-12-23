"""Regression tests for all 5 audit fixes (Python imports, missing-pack handling, TrustedHost)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import orbi.cli as cli
import orbi.lang_packs as lang_packs
import orbi.scanner as scanner
from fastapi.testclient import TestClient
from orbi.db import OrbiDB
from orbi.diff import format_diff_markdown
from orbi.graph_builder import resolve_import_target, scan_local_repo
from orbi.metrics import compute_analysis
from orbi.repo_adapter import resolve_local_repo
from orbi.schema import RawImport
from orbi.server import create_app
from orbi.vault import MemoryKeyVault


def test_stdlib_imports_do_not_create_false_init_edges(tmp_path: Path) -> None:
    """Claim 1: stdlib imports in orbi/cli.py must never resolve to orbi/__init__.py."""
    pkg = tmp_path / "orbi"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('"""Package marker."""\n', encoding="utf-8")
    (pkg / "cli.py").write_text(
        "\n".join(
            [
                "import argparse",
                "import os",
                "from os import path",
                "import os.path",
                "",
                "def main() -> None:",
                "    _ = (argparse, os, path)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    known_files = {"orbi/__init__.py", "orbi/cli.py"}
    for mod in ("argparse", "os", "os.path"):
        assert resolve_import_target("orbi/cli.py", RawImport(module=mod, line=1, is_relative=False), "python", known_files) is None

    session, _ = scan_local_repo(str(tmp_path))
    lld_edges = [e for e in session.edges if e.scope == "lld"]
    assert [e for e in lld_edges if e.target == "orbi/__init__.py"] == []
    assert lld_edges == []


def test_python_from_import_resolution_and_cycle_detection(tmp_path: Path) -> None:
    """Claim 2: from-imports resolve submodules and package symbols accurately and detect cycles."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("def helper_func() -> int:\n    return 1\n", encoding="utf-8")
    (pkg / "a.py").write_text(
        "from . import b\nfrom pkg import helper_func\n\ndef fa() -> int:\n    return b.fb() + helper_func()\n",
        encoding="utf-8",
    )
    (pkg / "b.py").write_text(
        "from pkg import a\n\ndef fb() -> int:\n    return 2 if a else 0\n",
        encoding="utf-8",
    )
    (tmp_path / "main.py").write_text(
        "from pkg import b\n\ndef run() -> int:\n    return b.fb()\n",
        encoding="utf-8",
    )

    session, _ = scan_local_repo(str(tmp_path))
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("main.py", "pkg/b.py") in lld_pairs
    assert ("main.py", "pkg/__init__.py") not in lld_pairs
    assert ("pkg/a.py", "pkg/b.py") in lld_pairs
    assert ("pkg/a.py", "pkg/__init__.py") in lld_pairs
    assert ("pkg/b.py", "pkg/a.py") in lld_pairs

    analysis = compute_analysis(session, "lld")
    assert ["pkg/a.py", "pkg/b.py"] in analysis["cycles"]

    # Verify aliased multi-import and wildcard extraction without double dots
    ext_repo = tmp_path / "extract_repo"
    ext_pkg = ext_repo / "pkg"
    ext_pkg.mkdir(parents=True)
    (ext_pkg / "__init__.py").write_text("", encoding="utf-8")
    (ext_pkg / "b.py").write_text("x = 1\n", encoding="utf-8")
    (ext_pkg / "c.py").write_text("y = 2\n", encoding="utf-8")
    (ext_pkg / "sample.py").write_text(
        "from pkg import b as alias_b, c\nfrom pkg import *\nfrom . import *\n",
        encoding="utf-8",
    )
    scan = scanner.scan_repository(resolve_local_repo(str(ext_repo)))
    sample = next(f for f in scan.files if f.rel_path == "pkg/sample.py")
    assert [(i.module, i.is_relative) for i in sample.imports] == [
        ("pkg.b", False),
        ("pkg.c", False),
        ("pkg", False),
        (".", True),
    ]


def test_cli_check_fails_closed_on_missing_packs_and_installs_with_flag(tmp_path: Path, monkeypatch, capsys) -> None:
    """Claim 3: `orbi-arch check` fails closed (exit 2) when packs are missing and supports --install-packs."""
    repo = tmp_path / "cycle_repo"
    repo.mkdir()
    (repo / "a.py").write_text("import b\n", encoding="utf-8")
    (repo / "b.py").write_text("import a\n", encoding="utf-8")
    (repo / ".orbiarch.toml").write_text("[rules]\nmax_cycles = 0\n", encoding="utf-8")

    empty_cache = tmp_path / "empty_cache"
    empty_cache.mkdir()
    real_cache = scanner.DEFAULT_CACHE_DIR
    monkeypatch.setattr(scanner, "DEFAULT_CACHE_DIR", empty_cache)

    # 1. Text mode fails closed with exit 2 and names python + --install-packs
    code_text = cli.main(["check", str(repo), "--no-color"])
    captured_text = capsys.readouterr()
    assert code_text == 2
    assert "python" in captured_text.err
    assert "--install-packs" in captured_text.err

    # 2. JSON mode fails closed with exit 2 and structured missing_packs payload
    code_json = cli.main(["check", str(repo), "--json", "--no-color"])
    captured_json = capsys.readouterr()
    assert code_json == 2
    payload = json.loads(captured_json.out)
    assert payload["passed"] is False
    assert payload["config_found"] is True
    assert payload["exit_code"] == 2
    assert payload["missing_packs"] == ["python"]
    assert payload["checks"] == []
    assert "python" in payload["error"]

    # 3. --install-packs calls install_pack("python", ...) and re-scans cleanly (detects cycle -> exit 1)
    installed: list[str] = []

    def fake_install(pack_id: str, cache_dir: Path | None = None):
        installed.append(pack_id)
        monkeypatch.setattr(scanner, "DEFAULT_CACHE_DIR", real_cache)
        return None

    with patch.object(lang_packs, "install_pack", side_effect=fake_install):
        code_inst = cli.main(["check", str(repo), "--install-packs", "--scope", "lld", "--no-color"])
    captured_inst = capsys.readouterr()
    assert installed == ["python"]
    assert code_inst == 1
    assert "FAIL" in captured_inst.out

    # 4. Missing .orbiarch.toml still exits 0 cleanly even with empty cache
    no_rules_repo = tmp_path / "no_rules_repo"
    no_rules_repo.mkdir()
    (no_rules_repo / "only.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(scanner, "DEFAULT_CACHE_DIR", empty_cache)
    assert cli.main(["check", str(no_rules_repo), "--no-color"]) == 0
    capsys.readouterr()


def test_cli_scan_and_diff_markdown_warn_on_missing_packs(tmp_path: Path, monkeypatch, capsys) -> None:
    """Claim 4: scan text/JSON and diff markdown surface missing_packs clearly."""
    repo = tmp_path / "scan_repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    empty_cache = tmp_path / "empty_cache"
    empty_cache.mkdir()
    monkeypatch.setattr(scanner, "DEFAULT_CACHE_DIR", empty_cache)

    code_scan = cli.main(["scan", str(repo), "--no-color"])
    cap_scan = capsys.readouterr()
    assert code_scan == 0
    assert "python" in cap_scan.err
    assert "--install-packs" in cap_scan.err

    code_json = cli.main(["scan", str(repo), "--json", "--no-color"])
    cap_json = capsys.readouterr()
    assert code_json == 0
    assert "python" in cap_json.err
    assert "--install-packs" in cap_json.err
    parsed = json.loads(cap_json.out)
    assert parsed["missing_packs"] == ["python"]

    md = format_diff_markdown(
        {
            "scope": "hld",
            "ref_a": "HEAD~1",
            "ref_b": "HEAD",
            "missing_packs": ["python"],
            "added_nodes": [],
            "removed_nodes": [],
            "added_edges": [],
            "removed_edges": [],
            "new_cycles": [],
            "resolved_cycles": [],
            "blast_deltas": [],
        }
    )
    assert "> **Warning:**" in md
    assert "python" in md
    assert "--install-packs" in md


def test_trusted_host_middleware_blocks_dns_rebinding(tmp_path: Path) -> None:
    """Claim 5: TrustedHostMiddleware rejects non-127.0.0.1 Host headers and allows 127.0.0.1 on any port."""
    db = OrbiDB(tmp_path / "test_host.db")
    app = create_app(db=db, vault=MemoryKeyVault())

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/sessions", headers={"Host": "attacker.evil:8000"}).status_code == 400
        assert (
            client.get(
                "/api/sessions",
                headers={"Host": "attacker.evil:8000", "Origin": "http://attacker.evil:8000"},
            ).status_code
            == 400
        )
        assert client.post("/api/sessions/fake/rules", headers={"Host": "attacker.evil:8000"}).status_code == 400
        assert client.get("/api/sessions", headers={"Host": "localhost:8000"}).status_code == 400
        assert client.get("/api/sessions", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert client.get("/api/sessions", headers={"Host": "127.0.0.1:8011"}).status_code == 200
