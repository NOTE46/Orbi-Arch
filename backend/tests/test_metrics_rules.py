"""Unit tests for deterministic architecture metrics, pathfinding, and rules."""

from __future__ import annotations

from pathlib import Path

import pytest
from orbi.metrics import compute_analysis, find_shortest_path
from orbi.rules import DEFAULT_RULES_FILENAME, evaluate_rules, load_rules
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


def _ev(file_path: str, line: int = 1) -> list[EdgeEvidence]:
    return [EdgeEvidence(file=file_path, line=line)]


def _make_session(
    containers: list[HldContainer],
    nodes: list[LldFileNode],
    edges: list[VerifiedEdge | InferredEdge],
) -> RenderSession:
    v_count = sum(1 for e in edges if e.provenance == "verified")
    i_count = sum(1 for e in edges if e.provenance == "inferred")
    return RenderSession(
        session=SessionMeta(
            id="s_test",
            name="test-repo",
            source_type="local",
            source_ref="C:/tmp/test-repo",
            commit_sha="deadbeef",
            dirty=False,
            created_at="2026-12-22T00:00:00Z",
            stats=SessionStats(files_scanned=len(nodes), verified_edges=v_count, inferred_edges=i_count),
        ),
        containers=containers,
        nodes=nodes,
        edges=edges,
    )


def _node(path: str, container_id: str, label: str | None = None) -> LldFileNode:
    return LldFileNode(
        id=path,
        container_id=container_id,
        label=label or path.rsplit("/", 1)[-1],
        language="python",
        line_count=20,
    )


def _sample_layered_session() -> RenderSession:
    containers = [
        HldContainer(id="c_ui", label="Frontend UI", category="frontend"),
        HldContainer(id="c_api", label="API", category="api"),
        HldContainer(id="c_svc", label="Services", category="service"),
        HldContainer(id="c_db", label="Database", category="data"),
        HldContainer(id="c_tests", label="Tests", category="service"),
    ]
    nodes = [
        _node("ui/app.py", "c_ui"),
        _node("api/routes.py", "c_api"),
        _node("svc/core.py", "c_svc"),
        _node("db/models.py", "c_db"),
        _node("tests/test_db.py", "c_tests"),
    ]
    edges: list[VerifiedEdge | InferredEdge] = [
        VerifiedEdge(id="h1", scope="hld", source="c_ui", target="c_api", evidence=_ev("ui/app.py")),
        VerifiedEdge(id="h2", scope="hld", source="c_api", target="c_svc", evidence=_ev("api/routes.py")),
        VerifiedEdge(id="h3", scope="hld", source="c_svc", target="c_db", evidence=_ev("svc/core.py")),
        VerifiedEdge(id="h4", scope="hld", source="c_api", target="c_db", evidence=_ev("api/routes.py")),
        # c_tests edge and inferred cycle-forming edge must be ignored.
        VerifiedEdge(id="ht", scope="hld", source="c_tests", target="c_db", evidence=_ev("tests/test_db.py")),
        InferredEdge(id="hi", scope="hld", source="c_db", target="c_ui", reason="runtime webhook"),
        # LLD edges
        VerifiedEdge(id="l1", scope="lld", source="ui/app.py", target="api/routes.py", evidence=_ev("ui/app.py")),
        VerifiedEdge(id="l2", scope="lld", source="api/routes.py", target="svc/core.py", evidence=_ev("api/routes.py")),
        VerifiedEdge(id="l3", scope="lld", source="svc/core.py", target="db/models.py", evidence=_ev("svc/core.py")),
        VerifiedEdge(id="lt", scope="lld", source="tests/test_db.py", target="db/models.py", evidence=_ev("tests/test_db.py")),
        InferredEdge(id="li", scope="lld", source="db/models.py", target="ui/app.py", reason="guessed"),
    ]
    return _make_session(containers, nodes, edges)


def test_acyclic_metrics_blast_radius_and_hotspots() -> None:
    session = _sample_layered_session()
    result = compute_analysis(session, scope="hld")

    assert result["scope"] == "hld"
    assert result["cycles"] == []
    assert "c_tests" not in result["nodes"]

    db = result["nodes"]["c_db"]
    assert db["ca"] == 2
    assert db["ce"] == 0
    assert db["instability"] == 0.0
    assert db["blast_nodes"] == ["c_api", "c_svc", "c_ui"]
    assert db["blast_radius"] == 3

    api = result["nodes"]["c_api"]
    assert api["ca"] == 1
    assert api["ce"] == 2
    assert api["instability"] == round(2 / 3, 3)
    assert api["blast_nodes"] == ["c_ui"]
    assert api["blast_radius"] == 1

    ui = result["nodes"]["c_ui"]
    assert ui["ca"] == 0
    assert ui["ce"] == 1
    assert ui["instability"] == 1.0
    assert ui["blast_nodes"] == []
    assert ui["blast_radius"] == 0

    assert [h["id"] for h in result["hotspots"]] == ["c_db", "c_svc", "c_api", "c_ui"]
    assert "blast_nodes" not in result["hotspots"][0]


def test_lld_scope_excludes_test_files_and_inferred_edges() -> None:
    session = _sample_layered_session()
    result = compute_analysis(session, scope="lld")

    assert result["scope"] == "lld"
    assert result["cycles"] == []
    assert "tests/test_db.py" not in result["nodes"]
    assert result["nodes"]["db/models.py"]["ca"] == 1
    assert result["nodes"]["db/models.py"]["blast_nodes"] == ["api/routes.py", "svc/core.py", "ui/app.py"]


def test_cycles_two_node_three_node_and_self_loop() -> None:
    containers = [
        HldContainer(id="c_a", label="A", category="service"),
        HldContainer(id="c_b", label="B", category="service"),
        HldContainer(id="c_x", label="X", category="service"),
        HldContainer(id="c_y", label="Y", category="service"),
        HldContainer(id="c_z", label="Z", category="service"),
        HldContainer(id="c_self", label="Self", category="service"),
    ]
    nodes = [_node(f"{c.id}/m.py", c.id) for c in containers]
    edges: list[VerifiedEdge | InferredEdge] = [
        VerifiedEdge(id="e1", scope="hld", source="c_a", target="c_b", evidence=_ev("c_a/m.py")),
        VerifiedEdge(id="e2", scope="hld", source="c_b", target="c_a", evidence=_ev("c_b/m.py")),
        VerifiedEdge(id="e3", scope="hld", source="c_x", target="c_y", evidence=_ev("c_x/m.py")),
        VerifiedEdge(id="e4", scope="hld", source="c_y", target="c_z", evidence=_ev("c_y/m.py")),
        VerifiedEdge(id="e5", scope="hld", source="c_z", target="c_x", evidence=_ev("c_z/m.py")),
        VerifiedEdge(id="e6", scope="hld", source="c_self", target="c_self", evidence=_ev("c_self/m.py")),
    ]
    result = compute_analysis(_make_session(containers, nodes, edges), scope="hld")
    assert result["cycles"] == [["c_a", "c_b"], ["c_self"], ["c_x", "c_y", "c_z"]]


def test_isolated_node_instability_is_zero() -> None:
    session = _make_session(
        [HldContainer(id="c_solo", label="Solo", category="service")],
        [_node("solo.py", "c_solo")],
        [],
    )
    info = compute_analysis(session, scope="hld")["nodes"]["c_solo"]
    assert (info["ca"], info["ce"], info["instability"], info["blast_radius"]) == (0, 0, 0.0, 0)


def test_invalid_scope_raises_value_error() -> None:
    session = _sample_layered_session()
    with pytest.raises(ValueError):
        compute_analysis(session, scope="bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        find_shortest_path(session, "c_ui", "c_db", scope="bad")  # type: ignore[arg-type]


def test_shortest_path_cases() -> None:
    session = _sample_layered_session()

    found = find_shortest_path(session, "c_ui", "c_db", scope="hld")
    assert found == {
        "found": True,
        "scope": "hld",
        "path": ["c_ui", "c_api", "c_db"],
        "hops": 2,
        "edges": ["h1", "h4"],
    }

    unreachable = find_shortest_path(session, "c_db", "c_ui", scope="hld")
    assert unreachable == {"found": False, "scope": "hld", "path": [], "hops": 0, "edges": []}

    missing = find_shortest_path(session, "c_tests", "c_db", scope="hld")
    assert missing == {"found": False, "scope": "hld", "path": [], "hops": 0, "edges": []}

    unknown = find_shortest_path(session, "c_ui", "c_missing", scope="hld")
    assert unknown == {"found": False, "scope": "hld", "path": [], "hops": 0, "edges": []}

    self_path = find_shortest_path(session, "c_api", "c_api", scope="hld")
    assert self_path == {"found": True, "scope": "hld", "path": ["c_api"], "hops": 0, "edges": []}


def test_load_rules_variants(tmp_path: Path) -> None:
    assert load_rules(tmp_path) is None

    with pytest.raises(FileNotFoundError):
        load_rules(tmp_path, config_path=tmp_path / "missing.toml")

    cfg = tmp_path / DEFAULT_RULES_FILENAME
    cfg.write_text("[rules\nmax_cycles = 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed TOML"):
        load_rules(tmp_path)

    cfg.write_text("[rules]\nmax_cycles = true\n", encoding="utf-8")
    with pytest.raises(ValueError, match="max_cycles"):
        load_rules(tmp_path)

    cfg.write_text("[rules]\nmax_fan_out = false\n", encoding="utf-8")
    with pytest.raises(ValueError, match="max_fan_out"):
        load_rules(tmp_path)

    cfg.write_text("[rules]\nmax_fan_out = 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="max_fan_out"):
        load_rules(tmp_path)

    cfg.write_text('[[rules.forbid]]\nfrom = "  "\nto = "db"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="from"):
        load_rules(tmp_path)

    cfg.write_text(
        """
[rules]
max_cycles = 0
max_fan_out = 3

[[rules.forbid]]
from = "frontend"
to = "db"
reason = "UI layer must not depend directly on DB layer"
""",
        encoding="utf-8",
    )
    loaded = load_rules(tmp_path)
    assert loaded == {
        "max_cycles": 0,
        "max_fan_out": 3,
        "forbid": [
            {
                "from": "frontend",
                "to": "db",
                "reason": "UI layer must not depend directly on DB layer",
            }
        ],
    }


def test_evaluate_rules_pass_and_fail_hld_and_lld() -> None:
    session = _sample_layered_session()
    passing = evaluate_rules(
        session,
        {
            "max_cycles": 0,
            "max_fan_out": 2,
            "forbid": [{"from": "frontend", "to": "db", "reason": "No direct UI->DB"}],
        },
        scope="hld",
    )
    assert passing["passed"] is True
    assert passing["config_found"] is True
    assert passing["exit_code"] == 0
    assert all(c["passed"] for c in passing["checks"])

    # Add HLD cycle and forbidden UI->DB verified edges (both HLD and LLD).
    containers = list(session.containers)
    nodes = list(session.nodes)
    edges = [
        *session.edges,
        VerifiedEdge(id="h_cyc", scope="hld", source="c_svc", target="c_api", evidence=_ev("svc/core.py")),
        VerifiedEdge(id="h_forb", scope="hld", source="c_ui", target="c_db", evidence=_ev("ui/app.py")),
        VerifiedEdge(id="l_forb", scope="lld", source="ui/app.py", target="db/models.py", evidence=_ev("ui/app.py")),
    ]
    violating = _make_session(containers, nodes, edges)

    rules = {
        "max_cycles": 0,
        "max_fan_out": 1,
        "forbid": [{"from": "frontend", "to": "data", "reason": "Keep layers separate"}],
    }
    hld_report = evaluate_rules(violating, rules, scope="hld")
    assert hld_report["passed"] is False
    assert hld_report["exit_code"] == 1
    by_id = {c["id"]: c for c in hld_report["checks"]}
    assert by_id["max_cycles"]["passed"] is False
    assert by_id["max_cycles"]["offending_nodes"] == ["c_api", "c_svc"]
    assert by_id["max_fan_out"]["passed"] is False
    assert by_id["max_fan_out"]["offending_nodes"] == ["c_api", "c_svc", "c_ui"]
    forbid_check = next(c for cid, c in by_id.items() if cid.startswith("forbid:0:"))
    assert forbid_check["passed"] is False
    assert forbid_check["offending_edges"] == ["h_forb"]
    assert "Keep layers separate" in forbid_check["detail"]

    lld_report = evaluate_rules(
        violating,
        {"max_cycles": 0, "max_fan_out": 5, "forbid": [{"from": "ui/app", "to": "models.py", "reason": ""}]},
        scope="lld",
    )
    assert lld_report["passed"] is False
    assert lld_report["exit_code"] == 1
    lld_forbid = next(c for c in lld_report["checks"] if c["id"].startswith("forbid:0:"))
    assert lld_forbid["passed"] is False
    assert lld_forbid["offending_edges"] == ["l_forb"]
    assert lld_forbid["offending_nodes"] == ["db/models.py", "ui/app.py"]


def test_evaluate_rules_detects_lld_only_cycle_when_hld_is_acyclic() -> None:
    containers = [HldContainer(id="c_svc", label="Services", category="service")]
    nodes = [_node("svc/a.py", "c_svc"), _node("svc/b.py", "c_svc")]
    edges = [
        VerifiedEdge(id="l1", scope="lld", source="svc/a.py", target="svc/b.py", evidence=_ev("svc/a.py")),
        VerifiedEdge(id="l2", scope="lld", source="svc/b.py", target="svc/a.py", evidence=_ev("svc/b.py")),
    ]
    report = evaluate_rules(_make_session(containers, nodes, edges), {"max_cycles": 0}, scope="hld")
    assert report["passed"] is False
    assert report["exit_code"] == 1
    assert report["checks"][0]["offending_nodes"] == ["svc/a.py", "svc/b.py"]


def test_deep_chain_iterative_tarjan_no_recursion_error() -> None:
    count = 1200
    containers = [HldContainer(id=f"c_{i:04d}", label=f"C{i}", category="service") for i in range(count)]
    nodes = [_node(f"p/m{i:04d}.py", f"c_{i:04d}") for i in range(count)]
    edges = [
        VerifiedEdge(
            id=f"e_{i:04d}",
            scope="hld",
            source=f"c_{i:04d}",
            target=f"c_{i + 1:04d}",
            evidence=_ev(f"p/m{i:04d}.py"),
        )
        for i in range(count - 1)
    ]
    result = compute_analysis(_make_session(containers, nodes, edges), scope="hld")
    assert result["cycles"] == []
    assert result["nodes"][f"c_{count - 1:04d}"]["blast_radius"] == count - 1


def test_evaluate_rules_forbid_ignores_tests_and_inferred_and_allows_cycle_budget() -> None:
    session = _sample_layered_session()
    report = evaluate_rules(
        session,
        {
            "max_cycles": 0,
            "forbid": [
                {"from": "db", "to": "frontend", "reason": "inferred edge must be ignored"},
                {"from": "tests", "to": "db", "reason": "c_tests must be ignored"},
            ],
        },
        scope="hld",
    )
    assert report["passed"] is True
    assert report["exit_code"] == 0

    containers = [
        HldContainer(id="c_a", label="A", category="service"),
        HldContainer(id="c_b", label="B", category="service"),
    ]
    nodes = [_node("a.py", "c_a"), _node("b.py", "c_b")]
    edges = [
        VerifiedEdge(id="e1", scope="hld", source="c_a", target="c_b", evidence=_ev("a.py")),
        VerifiedEdge(id="e2", scope="hld", source="c_b", target="c_a", evidence=_ev("b.py")),
    ]
    budget_ok = evaluate_rules(_make_session(containers, nodes, edges), {"max_cycles": 1}, scope="hld")
    assert budget_ok["passed"] is True
    assert budget_ok["exit_code"] == 0
    assert budget_ok["checks"][0]["offending_nodes"] == []
