"""Deterministic architecture graph metrics and pathfinding for ORBI-ARCH."""

from __future__ import annotations

from collections import deque
from typing import Any, Literal

from orbi.schema import RenderSession

TEST_CONTAINER_ID = "c_tests"
_VALID_SCOPES = ("hld", "lld")


def _validate_scope(scope: str) -> None:
    if scope not in _VALID_SCOPES:
        raise ValueError(f"Invalid scope {scope!r}; expected one of {_VALID_SCOPES}.")


def _build_graph(
    session: RenderSession, scope: Literal["hld", "lld"]
) -> tuple[dict[str, str], dict[str, list[str]], dict[str, list[str]], dict[tuple[str, str], str], set[str]]:
    if scope == "hld":
        labels = {c.id: c.label for c in session.containers if c.id != TEST_CONTAINER_ID}
    else:
        labels = {n.id: n.label for n in session.nodes if n.container_id != TEST_CONTAINER_ID}

    out_sets: dict[str, set[str]] = {nid: set() for nid in labels}
    in_sets: dict[str, set[str]] = {nid: set() for nid in labels}
    edge_ids: dict[tuple[str, str], str] = {}
    self_loops: set[str] = set()

    edges = sorted(
        (
            e
            for e in session.edges
            if e.provenance == "verified" and e.scope == scope and e.source in labels and e.target in labels
        ),
        key=lambda e: (e.source, e.target, e.id),
    )
    for edge in edges:
        out_sets[edge.source].add(edge.target)
        in_sets[edge.target].add(edge.source)
        edge_ids.setdefault((edge.source, edge.target), edge.id)
        if edge.source == edge.target:
            self_loops.add(edge.source)

    return (
        labels,
        {nid: sorted(ns) for nid, ns in out_sets.items()},
        {nid: sorted(ns) for nid, ns in in_sets.items()},
        edge_ids,
        self_loops,
    )


def _tarjan_sccs(nodes: list[str], outgoing: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan SCC returning sorted components of size >= 2."""
    next_idx = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    sccs: list[list[str]] = []

    for start in nodes:
        if start in indices:
            continue
        indices[start] = lowlink[start] = next_idx
        next_idx += 1
        stack.append(start)
        on_stack.add(start)
        frames: list[tuple[str, int]] = [(start, 0)]

        while frames:
            v, ni = frames[-1]
            neighbors = outgoing[v]
            if ni < len(neighbors):
                frames[-1] = (v, ni + 1)
                w = neighbors[ni]
                if w not in indices:
                    indices[w] = lowlink[w] = next_idx
                    next_idx += 1
                    stack.append(w)
                    on_stack.add(w)
                    frames.append((w, 0))
                elif w in on_stack:
                    lowlink[v] = min(lowlink[v], indices[w])
            else:
                frames.pop()
                if frames:
                    parent = frames[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[v])
                if lowlink[v] == indices[v]:
                    scc: list[str] = []
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        scc.append(w)
                        if w == v:
                            break
                    if len(scc) >= 2:
                        sccs.append(sorted(scc))
    return sccs


def _blast_nodes(node_id: str, incoming: dict[str, list[str]]) -> list[str]:
    visited: set[str] = {node_id}
    queue: deque[str] = deque([node_id])
    while queue:
        curr = queue.popleft()
        for dep in incoming[curr]:
            if dep not in visited:
                visited.add(dep)
                queue.append(dep)
    visited.discard(node_id)
    return sorted(visited)


def compute_analysis(session: RenderSession, scope: Literal["hld", "lld"] = "hld") -> dict[str, Any]:
    """Compute cycles, coupling, instability, blast radius, and hotspots for verified edges."""
    _validate_scope(scope)
    labels, outgoing, incoming, _, self_loops = _build_graph(session, scope)
    ordered_ids = sorted(labels)
    cycles = sorted(_tarjan_sccs(ordered_ids, outgoing) + [[nid] for nid in self_loops])

    nodes: dict[str, dict[str, Any]] = {}
    hotspots: list[dict[str, Any]] = []
    for nid in ordered_ids:
        ca, ce = len(incoming[nid]), len(outgoing[nid])
        instability = 0.0 if (ca + ce) == 0 else round(ce / (ca + ce), 3)
        blast = _blast_nodes(nid, incoming)
        base = {
            "id": nid,
            "label": labels[nid],
            "ca": ca,
            "ce": ce,
            "instability": instability,
            "blast_radius": len(blast),
        }
        nodes[nid] = {**base, "blast_nodes": blast}
        hotspots.append(base)

    hotspots.sort(key=lambda h: (h["blast_radius"], h["ca"] + h["ce"], h["id"]), reverse=True)
    return {"scope": scope, "cycles": cycles, "nodes": nodes, "hotspots": hotspots}


def find_shortest_path(
    session: RenderSession,
    source_id: str,
    target_id: str,
    scope: Literal["hld", "lld"] = "hld",
) -> dict[str, Any]:
    """Find the shortest verified directed path between source_id and target_id via BFS."""
    _validate_scope(scope)
    labels, outgoing, _, edge_ids, _ = _build_graph(session, scope)
    empty = {"found": False, "scope": scope, "path": [], "hops": 0, "edges": []}
    if source_id not in labels or target_id not in labels:
        return empty
    if source_id == target_id:
        return {"found": True, "scope": scope, "path": [source_id], "hops": 0, "edges": []}

    parent: dict[str, str | None] = {source_id: None}
    queue: deque[str] = deque([source_id])
    while queue:
        curr = queue.popleft()
        for nxt in outgoing[curr]:
            if nxt in parent:
                continue
            parent[nxt] = curr
            if nxt == target_id:
                path: list[str] = []
                node: str | None = target_id
                while node is not None:
                    path.append(node)
                    node = parent[node]
                path.reverse()
                edges = [edge_ids[(path[i], path[i + 1])] for i in range(len(path) - 1)]
                return {"found": True, "scope": scope, "path": path, "hops": len(path) - 1, "edges": edges}
            queue.append(nxt)
    return empty
