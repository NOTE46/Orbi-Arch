"""Tests for architectural diffing, git worktree ref diffs, and the stdlib CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from orbi import cli
from orbi.diff import diff_git_refs, diff_sessions, format_diff_markdown, validate_git_ref
from orbi.schema import (
    EdgeEvidence,
    HldContainer,
    InferredEdge,
    LldFileNode,
    RenderSession,
    SessionMeta,
    SessionStats,
    VerifiedEdge,
)


def _make_session(
    containers: list[tuple[str, str]],
    nodes: list[tuple[str, str]],
    verified_hld: list[tuple[str, str]] | None = None,
    verified_lld: list[tuple[str, str]] | None = None,
    inferred_hld: list[tuple[str, str]] | None = None,
) -> RenderSession:
    c_objs = [HldContainer(id=cid, label=label, category="service") for cid, label in containers]
    n_objs = [
        LldFileNode(id=nid, container_id=cid, label=nid.split("/")[-1], language="python", line_count=10)
        for nid, cid in nodes
    ]
    container_first_node: dict[str, str] = {}
    for nid, cid in nodes:
        container_first_node.setdefault(cid, nid)

    edges = []
    for src, tgt in verified_hld or []:
        ev_file = container_first_node[src]
        edges.append(
            VerifiedEdge(
                id=f"hld:{src}->{tgt}",
                scope="hld",
                source=src,
                target=tgt,
                label="connects to",
                evidence=[EdgeEvidence(file=ev_file, line=1)],
            )
        )
    for src, tgt in verified_lld or []:
        edges.append(
            VerifiedEdge(
                id=f"lld:{src}->{tgt}",
                scope="lld",
                source=src,
                target=tgt,
                label="imports",
                evidence=[EdgeEvidence(file=src, line=1)],
            )
        )
    for src, tgt in inferred_hld or []:
        edges.append(
            InferredEdge(
                id=f"inf:{src}->{tgt}",
                scope="hld",
                source=src,
                target=tgt,
                label="maybe calls",
                reason="heuristic",
            )
        )

    v_count = sum(1 for e in edges if e.provenance == "verified")
    i_count = sum(1 for e in edges if e.provenance == "inferred")
    meta = SessionMeta(
        id="sess_test",
        name="demo",
        source_type="local",
        source_ref="/tmp/demo",
        commit_sha="abc1234",
        dirty=False,
        created_at="2026-01-01T00:00:00+00:00",
        stats=SessionStats(files_scanned=len(n_objs), verified_edges=v_count, inferred_edges=i_count),
    )
    return RenderSession(session=meta, containers=c_objs, nodes=n_objs, edges=edges)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        shell=False,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _create_sample_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "api").mkdir()
    (repo / "db").mkdir()
    (repo / "api" / "handler.py").write_text("from db.store import fetch\n\ndef handle():\n    return fetch()\n", encoding="utf-8")
    (repo / "db" / "store.py").write_text("def fetch():\n    return 1\n", encoding="utf-8")

    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "ORBI Test")
    _git(repo, "config", "user.email", "orbi-test@example.local")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial commit")

    (repo / "db" / "store.py").write_text(
        "from api.handler import handle\n\ndef fetch():\n    return 1 if handle else 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "introduce cycle")


def test_diff_sessions_nodes_edges_cycles_and_blast() -> None:
    base = _make_session(
        containers=[("c_api", "Api"), ("c_svc", "Svc"), ("c_db", "Db"), ("c_old", "Old"), ("c_tests", "Tests")],
        nodes=[
            ("api/a.py", "c_api"),
            ("svc/s.py", "c_svc"),
            ("db/d.py", "c_db"),
            ("old/o.py", "c_old"),
            ("tests/test_a.py", "c_tests"),
        ],
        verified_hld=[("c_api", "c_svc"), ("c_svc", "c_api"), ("c_svc", "c_db"), ("c_tests", "c_db")],
        inferred_hld=[("c_api", "c_old")],
    )
    head = _make_session(
        containers=[("c_api", "Api"), ("c_svc", "Svc"), ("c_db", "Db"), ("c_rules", "Rules"), ("c_tests", "Tests")],
        nodes=[
            ("api/a.py", "c_api"),
            ("svc/s.py", "c_svc"),
            ("db/d.py", "c_db"),
            ("rules/r.py", "c_rules"),
            ("tests/test_a.py", "c_tests"),
        ],
        verified_hld=[("c_api", "c_svc"), ("c_svc", "c_db"), ("c_db", "c_svc"), ("c_api", "c_db")],
        inferred_hld=[("c_api", "c_rules")],
    )

    res = diff_sessions(base, head, scope="hld")
    assert res["scope"] == "hld"
    assert res["added_nodes"] == ["c_rules"]
    assert res["removed_nodes"] == ["c_old"]
    assert res["added_edges"] == [
        {"source": "c_api", "target": "c_db", "label": "connects to"},
        {"source": "c_db", "target": "c_svc", "label": "connects to"},
    ]
    assert res["removed_edges"] == [{"source": "c_svc", "target": "c_api", "label": "connects to"}]
    assert res["new_cycles"] == [["c_db", "c_svc"]]
    assert res["resolved_cycles"] == [["c_api", "c_svc"]]
    assert res["blast_deltas"] == [
        {"id": "c_api", "label": "Api", "before": 1, "after": 0, "delta": -1},
        {"id": "c_svc", "label": "Svc", "before": 1, "after": 2, "delta": 1},
    ]


def test_diff_sessions_lld_skips_tests_and_hld() -> None:
    base = _make_session(
        containers=[("c_api", "Api"), ("c_tests", "Tests")],
        nodes=[("api/a.py", "c_api"), ("api/b.py", "c_api"), ("tests/test_a.py", "c_tests")],
        verified_lld=[("api/a.py", "api/b.py"), ("tests/test_a.py", "api/a.py")],
    )
    head = _make_session(
        containers=[("c_api", "Api"), ("c_tests", "Tests")],
        nodes=[("api/a.py", "c_api"), ("api/b.py", "c_api"), ("api/c.py", "c_api"), ("tests/test_b.py", "c_tests")],
        verified_lld=[("api/a.py", "api/b.py"), ("api/b.py", "api/c.py")],
    )
    res = diff_sessions(base, head, scope="lld")
    assert res["added_nodes"] == ["api/c.py"]
    assert res["removed_nodes"] == []
    assert res["added_edges"] == [{"source": "api/b.py", "target": "api/c.py", "label": "imports"}]
    assert res["removed_edges"] == []


def test_format_diff_markdown_sections_and_mermaid_cap() -> None:
    added_edges = [{"source": f"c_src_{i}", "target": f"c_dst_{i}", "label": "imports|uses"} for i in range(30)]
    diff_result = {
        "scope": "hld",
        "ref_a": "HEAD~1",
        "ref_b": "HEAD",
        "added_nodes": ["c_new"],
        "removed_nodes": [],
        "added_edges": added_edges,
        "removed_edges": [{"source": "c_old", "target": "c_dst_0", "label": "old"}],
        "new_cycles": [["c_api", "c_db"]],
        "resolved_cycles": [],
        "blast_deltas": [{"id": "c_db", "label": "Db", "before": 1, "after": 4, "delta": 3}],
    }
    md = format_diff_markdown(diff_result)
    assert "## Architecture Diff (`HEAD~1` -> `HEAD`)" in md
    assert "Scope: `hld`" in md
    assert "| Added edges | 30 |" in md
    assert "Newly Introduced Cycles" in md
    assert "`c_api` -> `c_db` -> `c_api`" in md
    assert "Top Blast-Radius Deltas" in md
    assert "+3" in md
    assert "```mermaid" in md
    assert "flowchart LR" in md
    mermaid_edges = [line for line in md.splitlines() if "-->" in line or "-.->" in line]
    assert len(mermaid_edges) == 25
    assert "Showing 25 of 31 changed edges." in md


@pytest.mark.parametrize(
    "bad_ref",
    [
        "",
        "   ",
        "-f",
        "--exec=foo",
        "a..b",
        "HEAD~1;ls",
        "HEAD name",
        "branch/",
        "refs/heads/main.lock",
        "HEAD\nfoo",
        "$(id)",
        None,
    ],
)
def test_validate_git_ref_rejects_unsafe_inputs(bad_ref: object) -> None:
    with pytest.raises(ValueError):
        validate_git_ref(bad_ref)  # type: ignore[arg-type]


@pytest.mark.parametrize("good_ref", ["HEAD", "HEAD~1", "main", "origin/main", "v0.3.5", "HEAD^2", "abc1234"])
def test_validate_git_ref_accepts_safe_refs(good_ref: str) -> None:
    assert validate_git_ref(good_ref) == good_ref


def test_diff_git_refs_preserves_dirty_tree_and_cleans_worktrees(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _create_sample_git_repo(repo)
    dirty_file = repo / "api" / "dirty_wip.py"
    dirty_content = "VALUE = 'uncommitted'\n"
    dirty_file.write_text(dirty_content, encoding="utf-8")

    res = diff_git_refs(repo, "HEAD~1", "HEAD", scope="hld")

    assert dirty_file.read_text(encoding="utf-8") == dirty_content
    assert "api/dirty_wip.py" in _git(repo, "status", "--porcelain")
    assert res["ref_a"] == "HEAD~1"
    assert res["ref_b"] == "HEAD"
    assert any(e["source"] == "c_db" and e["target"] == "c_api" for e in res["added_edges"])
    assert ["c_api", "c_db"] in res["new_cycles"]

    worktree_lines = [line for line in _git(repo, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]
    assert len(worktree_lines) == 1


def test_cli_scan_check_and_diff(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "cli_repo"
    _create_sample_git_repo(repo)

    rc = cli.main(["scan", str(repo), "--json", "--no-color"])
    assert rc == 0
    scan_data = json.loads(capsys.readouterr().out)
    assert scan_data["scope"] == "hld"
    assert ["c_api", "c_db"] in scan_data["cycles"]
    assert scan_data["session"]["files_scanned"] == 2
    assert "nodes" in scan_data and "hotspots" in scan_data

    # No config present -> exit 0
    rc = cli.main(["check", str(repo), "--no-color"])
    assert rc == 0
    assert ".orbiarch.toml" in capsys.readouterr().out

    # Passing config -> exit 0
    pass_cfg = tmp_path / "pass.toml"
    pass_cfg.write_text("[rules]\nmax_cycles = 5\n", encoding="utf-8")
    rc = cli.main(["check", str(repo), "--config", str(pass_cfg), "--json", "--no-color"])
    assert rc == 0
    pass_out = json.loads(capsys.readouterr().out)
    assert pass_out["passed"] is True

    # Failing config -> exit 1
    fail_cfg = tmp_path / "fail.toml"
    fail_cfg.write_text("[rules]\nmax_cycles = 0\n", encoding="utf-8")
    rc = cli.main(["check", str(repo), "--config", str(fail_cfg), "--no-color"])
    assert rc == 1
    assert "FAIL" in capsys.readouterr().out

    # Missing config -> exit 2
    rc = cli.main(["check", str(repo), "--config", str(tmp_path / "missing.toml"), "--no-color"])
    assert rc == 2
    assert "Error:" in capsys.readouterr().err

    # Diff markdown -> exit 0
    rc = cli.main(["diff", "HEAD~1", "HEAD", "--repo", str(repo), "--format", "markdown", "--no-color"])
    assert rc == 0
    md = capsys.readouterr().out
    assert "## Architecture Diff (`HEAD~1` -> `HEAD`)" in md
    assert "flowchart LR" in md

    # Malicious ref -> exit 2
    rc = cli.main(["diff", "--repo", str(repo), "--", "--exec=foo"])
    assert rc == 2
    assert "Error:" in capsys.readouterr().err
