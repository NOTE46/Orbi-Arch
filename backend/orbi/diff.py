"""Deterministic architectural diffing across sessions and git refs."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal

from orbi.graph_builder import scan_local_repo_detailed
from orbi.metrics import compute_analysis
from orbi.schema import RenderSession

Scope = Literal["hld", "lld"]
TEST_CONTAINER_ID = "c_tests"
MAX_MERMAID_EDGES = 25
MAX_BLAST_ROWS = 10
_GIT_REF_RE = re.compile(r"^[A-Za-z0-9._/~^@-]+$")


def validate_git_ref(ref: str) -> str:
    """Validate a git ref string to prevent option injection and invalid syntax."""
    if not isinstance(ref, str) or not ref:
        raise ValueError("Git ref must be a non-empty string")
    if any(ch.isspace() for ch in ref):
        raise ValueError(f"Git ref must not contain whitespace: {ref!r}")
    if ref.startswith("-"):
        raise ValueError(f"Git ref must not start with '-': {ref!r}")
    if ".." in ref:
        raise ValueError(f"Git ref must not contain '..': {ref!r}")
    if ref.endswith("/") or ref.endswith(".lock"):
        raise ValueError(f"Git ref must not end with '/' or '.lock': {ref!r}")
    if not _GIT_REF_RE.fullmatch(ref):
        raise ValueError(f"Git ref contains disallowed characters: {ref!r}")
    return ref


def _test_ids(session: RenderSession, scope: Scope) -> set[str]:
    return {TEST_CONTAINER_ID} if scope == "hld" else {n.id for n in session.nodes if n.container_id == TEST_CONTAINER_ID}


def _scope_nodes(session: RenderSession, scope: Scope) -> set[str]:
    if scope == "hld":
        return {c.id for c in session.containers if c.id != TEST_CONTAINER_ID}
    return {n.id for n in session.nodes if n.container_id != TEST_CONTAINER_ID}


def _verified_edges(session: RenderSession, scope: Scope) -> dict[tuple[str, str], str]:
    excluded = _test_ids(session, scope)
    return {
        (e.source, e.target): (e.label or "")
        for e in session.edges
        if e.provenance == "verified" and e.scope == scope and e.source not in excluded and e.target not in excluded
    }


def _canonical_cycle(cycle: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    items = list(cycle)
    if len(items) > 1 and items[0] == items[-1]:
        items = items[:-1]
    return min((tuple(items[i:] + items[:i]) for i in range(len(items))), default=())


def diff_sessions(base: RenderSession, head: RenderSession, scope: Scope = "hld") -> dict[str, Any]:
    """Compare two RenderSessions using verified edges in the requested scope."""
    base_an, head_an = compute_analysis(base, scope), compute_analysis(head, scope)
    base_nodes, head_nodes = _scope_nodes(base, scope), _scope_nodes(head, scope)
    base_edges, head_edges = _verified_edges(base, scope), _verified_edges(head, scope)
    base_cycles = {c for raw in base_an.get("cycles", []) if (c := _canonical_cycle(raw))}
    head_cycles = {c for raw in head_an.get("cycles", []) if (c := _canonical_cycle(raw))}
    b_map, h_map = base_an.get("nodes", {}), head_an.get("nodes", {})
    excluded = _test_ids(base, scope) | _test_ids(head, scope)

    blast_deltas: list[dict[str, Any]] = []
    for nid in sorted((base_nodes | head_nodes | set(b_map) | set(h_map)) - excluded):
        b_info, h_info = b_map.get(nid, {}), h_map.get(nid, {})
        before, after = int(b_info.get("blast_radius", 0)), int(h_info.get("blast_radius", 0))
        if (delta := after - before) != 0:
            blast_deltas.append(
                {"id": nid, "label": str(h_info.get("label") or b_info.get("label") or nid), "before": before, "after": after, "delta": delta}
            )
    blast_deltas.sort(key=lambda item: (-abs(item["delta"]), item["id"]))

    return {
        "scope": scope,
        "added_nodes": sorted(head_nodes - base_nodes),
        "removed_nodes": sorted(base_nodes - head_nodes),
        "added_edges": [{"source": s, "target": t, "label": head_edges[(s, t)]} for s, t in sorted(head_edges.keys() - base_edges.keys())],
        "removed_edges": [{"source": s, "target": t, "label": base_edges[(s, t)]} for s, t in sorted(base_edges.keys() - head_edges.keys())],
        "new_cycles": [list(c) for c in sorted(head_cycles - base_cycles)],
        "resolved_cycles": [list(c) for c in sorted(base_cycles - head_cycles)],
        "blast_deltas": blast_deltas,
    }


def _run_git(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], shell=False, capture_output=True, text=True, check=check)


def diff_git_refs(
    repo_path: Path,
    ref_a: str,
    ref_b: str = "HEAD",
    scope: Scope = "hld",
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare two git refs via temporary detached worktrees without modifying the working tree."""
    validate_git_ref(ref_a)
    validate_git_ref(ref_b)
    target = Path(repo_path)
    if not target.exists() or not target.is_dir():
        raise ValueError(f"Repository path does not exist or is not a directory: {target}")
    try:
        top = _run_git(["-C", str(target), "rev-parse", "--show-toplevel"])
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Not a git repository ({target}): {exc.stderr.strip() or exc.stdout.strip() or exc}") from exc
    except OSError as exc:
        raise ValueError(f"Failed to invoke git: {exc}") from exc

    repo_root = Path(top.stdout.strip()).resolve()
    created: list[Path] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        wt_a, wt_b = Path(tmp_dir) / "ref_a", Path(tmp_dir) / "ref_b"
        try:
            for wt, ref in ((wt_a, ref_a), (wt_b, ref_b)):
                try:
                    _run_git(["-C", str(repo_root), "worktree", "add", "--detach", str(wt), ref])
                except subprocess.CalledProcessError as exc:
                    raise ValueError(f"Failed to checkout git ref '{ref}': {exc.stderr.strip() or exc.stdout.strip() or exc}") from exc
                created.append(wt)
            session_a, _, scan_a = scan_local_repo_detailed(str(wt_a), cache_dir=cache_dir)
            session_b, _, scan_b = scan_local_repo_detailed(str(wt_b), cache_dir=cache_dir)
            result = diff_sessions(session_a, session_b, scope=scope)
            result["missing_packs"] = sorted(set(scan_a.missing_packs) | set(scan_b.missing_packs))
            result["partial"] = bool(scan_a.truncated or scan_b.truncated)
        finally:
            for wt in reversed(created):
                _run_git(["-C", str(repo_root), "worktree", "remove", "--force", str(wt)], check=False)
            _run_git(["-C", str(repo_root), "worktree", "prune"], check=False)
    result["ref_a"], result["ref_b"] = ref_a, ref_b
    return result


def _safe_label(text: str) -> str:
    return text.replace('"', "'").replace("|", "/").replace("\n", " ").strip()


def format_diff_markdown(diff_result: dict[str, Any]) -> str:
    """Format a diff result dict as compact GitHub PR comment Markdown."""
    scope = diff_result.get("scope", "hld")
    ref_a, ref_b = diff_result.get("ref_a"), diff_result.get("ref_b")
    header = f"## Architecture Diff (`{ref_a}` -> `{ref_b}`)" if ref_a and ref_b else "## Architecture Diff"
    added_nodes, removed_nodes = diff_result.get("added_nodes", []), diff_result.get("removed_nodes", [])
    added_edges, removed_edges = diff_result.get("added_edges", []), diff_result.get("removed_edges", [])
    new_cycles, resolved_cycles = diff_result.get("new_cycles", []), diff_result.get("resolved_cycles", [])
    blast_deltas = diff_result.get("blast_deltas", [])
    missing_packs = diff_result.get("missing_packs") or []
    partial = bool(diff_result.get("partial"))
    lines = [header, "", f"Scope: `{scope}`"]
    if partial:
        lines += [
            "",
            "> **Warning:** Partial scan — one or both refs exceeded the file cap; diff results may be incomplete.",
        ]
    if missing_packs:
        packs_str = ", ".join(f"`{p}`" for p in missing_packs)
        lines += [
            "",
            f"> **Warning:** Missing language pack(s): {packs_str}. Verified edges are incomplete; re-run with `--install-packs`.",
        ]
    lines += [
        "", "| Metric | Count |", "| --- | ---: |",
        f"| Added nodes | {len(added_nodes)} |", f"| Removed nodes | {len(removed_nodes)} |",
        f"| Added edges | {len(added_edges)} |", f"| Removed edges | {len(removed_edges)} |",
        f"| New cycles | {len(new_cycles)} |", f"| Resolved cycles | {len(resolved_cycles)} |",
    ]
    if new_cycles:
        lines += ["", "### Warning: Newly Introduced Cycles", ""]
        for cyc in new_cycles:
            loop = list(cyc) + ([cyc[0]] if len(cyc) > 1 and cyc[0] != cyc[-1] else [])
            lines.append("- " + " -> ".join(f"`{n}`" for n in loop))
    if blast_deltas:
        lines += ["", "### Top Blast-Radius Deltas", "", "| Node | Before | After | Delta |", "| --- | ---: | ---: | ---: |"]
        for item in blast_deltas[:MAX_BLAST_ROWS]:
            lbl = _safe_label(str(item.get("label") or item["id"]))
            lines.append(f"| {lbl} (`{item['id']}`) | {item['before']} | {item['after']} | {int(item['delta']):+d} |")
    combined = [(e, "added") for e in added_edges] + [(e, "removed") for e in removed_edges]
    if combined:
        id_map: dict[str, str] = {}

        def _mid(raw: str) -> str:
            if raw not in id_map:
                slug = re.sub(r"[^A-Za-z0-9_]", "_", raw) or "node"
                cand, i = f"n_{slug}", 2
                while cand in id_map.values():
                    cand, i = f"n_{slug}_{i}", i + 1
                id_map[raw] = cand
            return id_map[raw]

        lines += ["", "### Edge Changes", "", "```mermaid", "flowchart LR"]
        defined: set[str] = set()
        for edge, kind in combined[:MAX_MERMAID_EDGES]:
            src, tgt = str(edge["source"]), str(edge["target"])
            s_id, t_id = _mid(src), _mid(tgt)
            for raw, mid in ((src, s_id), (tgt, t_id)):
                if mid not in defined:
                    lines.append(f'    {mid}["{_safe_label(raw)}"]')
                    defined.add(mid)
            lbl = _safe_label(str(edge.get("label") or kind))
            arrow = f'-->|"{lbl}"|' if kind == "added" else f'-.->|"{lbl} (removed)"|'
            lines.append(f"    {s_id} {arrow} {t_id}")
        lines.append("```")
        if len(combined) > MAX_MERMAID_EDGES:
            lines.append(f"_Showing {MAX_MERMAID_EDGES} of {len(combined)} changed edges._")
    return "\n".join(lines) + "\n"
