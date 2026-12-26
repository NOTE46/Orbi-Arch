"""Offline tests for source-priority scanning and partial-scan reporting/fail-closed behavior."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import orbi.cli as cli
import orbi.scanner as scanner
import pytest
from orbi.diff import diff_git_refs, format_diff_markdown
from orbi.graph_builder import scan_local_repo_detailed
from orbi.schema import validate_session


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], shell=False, check=True, capture_output=True, text=True)


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")


def test_priority_ordering_prefers_source_over_low_priority_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    for folder, count in (("docs_src", 4), ("tests", 2), ("src", 3)):
        (tmp_path / folder).mkdir()
        for i in range(count):
            (tmp_path / folder / f"mod_{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    scanned_ids = {n.id for n in session.nodes}
    assert {"src/mod_0.py", "src/mod_1.py", "src/mod_2.py"} <= scanned_ids
    assert session.session.stats.files_scanned == 5
    assert session.session.stats.total_code_files == 9
    assert scan.truncated is True
    assert scan.total_code_files == 9


def test_small_repo_not_marked_partial(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    for i in range(3):
        (tmp_path / f"m{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")

    session, _, _ = scan_local_repo_detailed(str(tmp_path))
    assert session.session.stats.total_code_files is None
    rc = cli.main(["scan", str(tmp_path), "--no-color"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Partial scan:" not in out


def test_scan_cli_text_and_json_report_partial_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    for folder, count in (("docs_src", 4), ("tests", 2), ("src", 3)):
        (tmp_path / folder).mkdir()
        for i in range(count):
            (tmp_path / folder / f"mod_{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")

    rc_text = cli.main(["scan", str(tmp_path), "--no-color"])
    text_out = capsys.readouterr().out
    assert rc_text == 0
    assert "Partial scan:   5 of 9 files" in text_out

    rc_json = cli.main(["scan", str(tmp_path), "--json", "--no-color"])
    data = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    assert data["total_code_files"] == 9


def test_check_partial_cycle_beyond_cap_fails_closed_unless_allowed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    (tmp_path / ".orbiarch.toml").write_text("[rules]\nmax_cycles = 0\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    for i in range(5):
        (tmp_path / "src" / f"s{i}.py").write_text(f"X = {i}\n", encoding="utf-8")
    # Cycle sits inside low-priority docs_src (beyond the 5-file cap)
    (tmp_path / "docs_src").mkdir()
    (tmp_path / "docs_src" / "a.py").write_text("from docs_src import b\n", encoding="utf-8")
    (tmp_path / "docs_src" / "b.py").write_text("from docs_src import a\n", encoding="utf-8")

    rc_default = cli.main(["check", str(tmp_path), "--scope", "lld", "--json", "--no-color"])
    data_default = json.loads(capsys.readouterr().out)
    assert rc_default == 2
    assert data_default["partial"] is True
    assert data_default["total_code_files"] == 7
    assert data_default["passed"] is False
    assert data_default["exit_code"] == 2

    rc_allow = cli.main(["check", str(tmp_path), "--scope", "lld", "--allow-partial", "--json", "--no-color"])
    captured = capsys.readouterr()
    data_allow = json.loads(captured.out)
    assert rc_allow == 0
    assert data_allow["partial"] is True
    assert data_allow["passed"] is True
    assert data_allow["exit_code"] == 0
    assert "partial scan" in captured.err.lower()


def test_check_partial_cycle_inside_cap_returns_exit_1(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    (tmp_path / ".orbiarch.toml").write_text("[rules]\nmax_cycles = 0\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("from src import b\n", encoding="utf-8")
    (tmp_path / "src" / "b.py").write_text("from src import a\n", encoding="utf-8")
    (tmp_path / "src" / "c.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    for i in range(4):
        (tmp_path / "docs" / f"d{i}.py").write_text(f"Y = {i}\n", encoding="utf-8")

    for flags in ([], ["--allow-partial"]):
        rc = cli.main(["check", str(tmp_path), "--scope", "lld", "--json", "--no-color", *flags])
        data = json.loads(capsys.readouterr().out)
        assert rc == 1
        assert data["partial"] is True
        assert data["passed"] is False
        assert data["exit_code"] == 1


def test_diff_marks_partial_on_one_sided_truncation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(scanner, "MAX_SCAN_FILES", 5)
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "src").mkdir()
    for i in range(4):
        (repo / "src" / f"m{i}.py").write_text(f"V = {i}\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base within cap")

    # Head exceeds the 5-file cap (one-sided truncation)
    (repo / "src" / "m4.py").write_text("V = 4\n", encoding="utf-8")
    (repo / "src" / "m5.py").write_text("V = 5\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "head exceeds cap")

    res = diff_git_refs(repo, "HEAD~1", "HEAD", scope="lld")
    assert res["partial"] is True
    assert "partial scan" in format_diff_markdown(res).lower()

    rc_text = cli.main(["diff", "HEAD~1", "HEAD", "--repo", str(repo), "--scope", "lld", "--no-color"])
    text_cap = capsys.readouterr()
    assert rc_text == 0
    assert "partial scan" in text_cap.err.lower()

    rc_json = cli.main(["diff", "HEAD~1", "HEAD", "--repo", str(repo), "--scope", "lld", "--format", "json", "--no-color"])
    assert rc_json == 0
    assert json.loads(capsys.readouterr().out)["partial"] is True

    rc_md = cli.main(["diff", "HEAD~1", "HEAD", "--repo", str(repo), "--scope", "lld", "--format", "markdown", "--no-color"])
    assert rc_md == 0
    assert "partial scan" in capsys.readouterr().out.lower()
