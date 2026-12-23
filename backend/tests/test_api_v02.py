"""Tests for ORBI v0.2.0 API endpoints (analysis, path, rules, diff, CSRF, static UI)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import orbi.server as server_module
from fastapi.testclient import TestClient
from orbi.db import OrbiDB
from orbi.graph_builder import scan_local_repo
from orbi.schema import RenderSession, SessionMeta, SessionStats
from orbi.server import create_app
from orbi.vault import MemoryKeyVault

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_sample_repo(base: Path) -> Path:
    """Create a small deterministic local repo: api/server.py -> core/service.py -> data/store.py."""
    repo = base / "repo"
    (repo / "api").mkdir(parents=True)
    (repo / "core").mkdir(parents=True)
    (repo / "data").mkdir(parents=True)
    (repo / "api" / "server.py").write_text("import core.service\n\ndef handle(): return core.service.run()\n", encoding="utf-8")
    (repo / "core" / "service.py").write_text("import data.store\n\ndef run(): return data.store.get()\n", encoding="utf-8")
    (repo / "data" / "store.py").write_text("def get(): return 1\n", encoding="utf-8")
    return repo


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], shell=False, check=True, capture_output=True, text=True)


def _stub_session(session_id: str, source_type: str, source_ref: str, *, is_demo: bool = False) -> RenderSession:
    return RenderSession(
        session=SessionMeta(
            id=session_id,
            name=session_id,
            source_type=source_type,  # type: ignore[arg-type]
            source_ref=source_ref,
            commit_sha="0" * 40,
            created_at="2026-01-01T00:00:00Z",
            stats=SessionStats(),
            is_demo=is_demo,
        ),
        containers=[],
        nodes=[],
        edges=[],
    )


def _create_app_with_session(tmp_path: Path, repo_dir: Path) -> tuple[TestClient, OrbiDB, str]:
    db = OrbiDB(tmp_path / "test_v02.db")
    vault = MemoryKeyVault()
    session, _ = scan_local_repo(str(repo_dir))
    db.upsert_session(session)
    app = create_app(db=db, vault=vault)
    return TestClient(app, base_url="http://127.0.0.1:8000"), db, session.session.id


def test_analysis_endpoint_scopes_and_errors(tmp_path: Path):
    repo = _make_sample_repo(tmp_path)
    client, _db, sess_id = _create_app_with_session(tmp_path, repo)

    with client:
        r_hld = client.get(f"/api/sessions/{sess_id}/analysis?scope=hld")
        assert r_hld.status_code == 200
        hld = r_hld.json()
        assert hld["scope"] == "hld"
        assert set(hld["nodes"]) == {"c_api", "c_core", "c_data"}
        assert hld["nodes"]["c_data"]["blast_radius"] == 2
        assert hld["cycles"] == []
        assert hld["hotspots"][0]["id"] == "c_data"

        r_lld = client.get(f"/api/sessions/{sess_id}/analysis?scope=lld")
        assert r_lld.status_code == 200
        lld = r_lld.json()
        assert lld["scope"] == "lld"
        assert len(lld["nodes"]) == 3

        assert client.get("/api/sessions/sess_missing/analysis").status_code == 404
        assert client.get(f"/api/sessions/{sess_id}/analysis?scope=invalid").status_code == 422


def test_path_endpoint_found_unreachable_self_and_404(tmp_path: Path):
    repo = _make_sample_repo(tmp_path)
    client, _db, sess_id = _create_app_with_session(tmp_path, repo)

    with client:
        r_found = client.get(f"/api/sessions/{sess_id}/path", params={"source": "c_api", "target": "c_data", "scope": "hld"})
        assert r_found.status_code == 200
        found = r_found.json()
        assert found["found"] is True
        assert found["path"] == ["c_api", "c_core", "c_data"]
        assert found["hops"] == 2
        assert len(found["edges"]) == 2

        r_unreach = client.get(f"/api/sessions/{sess_id}/path", params={"source": "c_data", "target": "c_api", "scope": "hld"})
        assert r_unreach.status_code == 200
        assert r_unreach.json() == {"found": False, "scope": "hld", "path": [], "hops": 0, "edges": []}

        r_self = client.get(f"/api/sessions/{sess_id}/path", params={"source": "c_core", "target": "c_core", "scope": "hld"})
        assert r_self.status_code == 200
        assert r_self.json() == {"found": True, "scope": "hld", "path": ["c_core"], "hops": 0, "edges": []}

        r_missing = client.get("/api/sessions/sess_missing/path", params={"source": "c_api", "target": "c_data"})
        assert r_missing.status_code == 404


def test_rules_endpoint_variants_and_errors(tmp_path: Path):
    repo = _make_sample_repo(tmp_path)
    client, db, sess_id = _create_app_with_session(tmp_path, repo)

    gh_session = _stub_session("sess_github_v02", "github", "https://github.com/org/repo")
    demo_session = _stub_session("sess_demo_v02", "local", str(repo), is_demo=True)
    db.upsert_session(gh_session)
    db.upsert_session(demo_session)

    with client:
        # Missing session -> 404
        assert client.post("/api/sessions/sess_missing/rules").status_code == 404

        # No body + missing .orbiarch.toml -> config_found False
        r_missing_cfg = client.post(f"/api/sessions/{sess_id}/rules")
        assert r_missing_cfg.status_code == 200
        assert r_missing_cfg.json() == {"passed": True, "config_found": False, "exit_code": 0, "checks": []}

        # Passing rules
        rules_file = repo / ".orbiarch.toml"
        rules_file.write_text(
            '[rules]\nmax_cycles = 0\nmax_fan_out = 2\n\n[[rules.forbid]]\nfrom = "data"\nto = "api"\n',
            encoding="utf-8",
        )
        r_pass = client.post(f"/api/sessions/{sess_id}/rules", json={"scope": "hld"})
        assert r_pass.status_code == 200
        assert r_pass.json()["config_found"] is True
        assert r_pass.json()["passed"] is True
        assert r_pass.json()["exit_code"] == 0

        # Failing rules
        rules_file.write_text(
            '[[rules.forbid]]\nfrom = "api"\nto = "core"\nreason = "No direct call"\n',
            encoding="utf-8",
        )
        r_fail = client.post(f"/api/sessions/{sess_id}/rules", json={"scope": "hld"})
        assert r_fail.status_code == 200
        assert r_fail.json()["config_found"] is True
        assert r_fail.json()["passed"] is False
        assert r_fail.json()["exit_code"] == 1
        assert r_fail.json()["checks"][0]["passed"] is False

        # Malformed TOML -> 400
        rules_file.write_text("[rules\nbroken = !!!\n", encoding="utf-8")
        r_bad = client.post(f"/api/sessions/{sess_id}/rules")
        assert r_bad.status_code == 400

        # GitHub and demo sessions -> config_found False even if demo points at repo with bad TOML
        for non_local_id in (gh_session.session.id, demo_session.session.id):
            r_skip = client.post(f"/api/sessions/{non_local_id}/rules")
            assert r_skip.status_code == 200
            assert r_skip.json() == {"passed": True, "config_found": False, "exit_code": 0, "checks": []}


def test_diff_endpoint_git_repo_and_validation(tmp_path: Path):
    repo = _make_sample_repo(tmp_path)
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "ORBI Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    # Second commit introduces a new edge data -> api (creating a cycle!)
    (repo / "data" / "store.py").write_text("import api.server\n\ndef get(): return 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add reverse import")

    non_git_dir = tmp_path / "plain_dir"
    non_git_dir.mkdir()
    (non_git_dir / "main.py").write_text("x = 1\n", encoding="utf-8")

    db = OrbiDB(tmp_path / "test_diff.db")
    vault = MemoryKeyVault()
    git_session, _ = scan_local_repo(str(repo))
    plain_session, _ = scan_local_repo(str(non_git_dir))
    gh_session = _stub_session("sess_gh_diff", "github", "https://github.com/org/repo")
    db.upsert_session(git_session)
    db.upsert_session(plain_session)
    db.upsert_session(gh_session)

    with TestClient(create_app(db=db, vault=vault), base_url="http://127.0.0.1:8000") as client:
        r_diff = client.post(
            f"/api/sessions/{git_session.session.id}/diff",
            json={"ref_a": "HEAD~1", "ref_b": "HEAD", "scope": "hld"},
        )
        assert r_diff.status_code == 200
        payload = r_diff.json()
        assert payload["scope"] == "hld"
        assert any(e["source"] == "c_data" and e["target"] == "c_api" for e in payload["added_edges"])
        assert len(payload["new_cycles"]) == 1
        assert "## Architecture Diff (`HEAD~1` -> `HEAD`)" in payload["markdown"]

        # Invalid refs -> 400
        for bad_ref in ("-f", "a..b"):
            r_bad = client.post(
                f"/api/sessions/{git_session.session.id}/diff",
                json={"ref_a": bad_ref, "ref_b": "HEAD", "scope": "hld"},
            )
            assert r_bad.status_code == 400

        # Non-git directory -> 400
        assert client.post(f"/api/sessions/{plain_session.session.id}/diff", json={"ref_a": "HEAD~1"}).status_code == 400

        # GitHub session -> 400
        assert client.post(f"/api/sessions/{gh_session.session.id}/diff", json={"ref_a": "HEAD~1"}).status_code == 400

        # Missing session -> 404
        assert client.post("/api/sessions/sess_missing/diff", json={"ref_a": "HEAD~1"}).status_code == 404


def test_origin_guard_on_v02_endpoints(tmp_path: Path):
    repo = _make_sample_repo(tmp_path)
    db = OrbiDB(tmp_path / "test_csrf.db")
    vault = MemoryKeyVault()
    session, _ = scan_local_repo(str(repo))
    db.upsert_session(session)
    app = create_app(db=db, vault=vault)

    # Test evil origin and cross-port loopback blocked; same-origin loopback allowed
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        for path, body in (
            (f"/api/sessions/{session.session.id}/rules", {"scope": "hld"}),
            (f"/api/sessions/{session.session.id}/diff", {"ref_a": "HEAD~1"}),
        ):
            r_evil = client.post(path, json=body, headers={"Origin": "https://evil.attacker.com"})
            assert r_evil.status_code == 403
            assert r_evil.json()["detail"] == "Forbidden origin"

            r_cross_port = client.post(path, json=body, headers={"Origin": "http://127.0.0.1:9999"})
            assert r_cross_port.status_code == 403

        # Same-origin loopback passes Origin check
        r_same = client.post(
            f"/api/sessions/{session.session.id}/rules",
            json={"scope": "hld"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert r_same.status_code == 200


def test_static_frontend_index_serving(tmp_path: Path, monkeypatch):
    # Verify real frontend/dist/index.html when present
    real_index = REPO_ROOT / "frontend" / "dist" / "index.html"
    if real_index.is_file():
        db = OrbiDB(tmp_path / "test_static_real.db")
        with TestClient(create_app(db=db, vault=MemoryKeyVault()), base_url="http://127.0.0.1:8000") as client:
            r = client.get("/")
            assert r.status_code == 200
            assert "text/html" in r.headers.get("content-type", "")

    # Always verify static mount behavior against a temporary dist/ tree
    fake_server = tmp_path / "backend" / "orbi" / "server.py"
    dist_assets = tmp_path / "frontend" / "dist" / "assets"
    dist_assets.mkdir(parents=True)
    (tmp_path / "frontend" / "dist" / "index.html").write_text("<!doctype html><html><body>ORBI</body></html>", encoding="utf-8")
    (dist_assets / "app.js").write_text("console.log('ok');", encoding="utf-8")
    monkeypatch.setattr(server_module, "__file__", str(fake_server))

    db = OrbiDB(tmp_path / "test_static_tmp.db")
    with TestClient(create_app(db=db, vault=MemoryKeyVault()), base_url="http://127.0.0.1:8000") as client:
        r_idx = client.get("/")
        assert r_idx.status_code == 200
        assert "ORBI" in r_idx.text
        assert "text/html" in r_idx.headers.get("content-type", "")

        r_asset = client.get("/assets/app.js")
        assert r_asset.status_code == 200
        assert "console.log('ok');" in r_asset.text

        # Unknown /api/* routes remain 404 (not swallowed by static mount)
        assert client.get("/api/does-not-exist").status_code == 404
