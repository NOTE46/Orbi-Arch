"""Load and evaluate .orbiarch.toml architectural governance rules."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import tomllib

from orbi.metrics import TEST_CONTAINER_ID, compute_analysis
from orbi.schema import RenderSession

DEFAULT_RULES_FILENAME = ".orbiarch.toml"
_RULE_KEYS = {"max_cycles", "max_fan_out", "forbid"}
_FORBID_KEYS = {"from", "to", "reason"}


def _check_int(value: Any, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"rules.{name} must be an integer >= {minimum} (booleans are not allowed).")
    return value


def _check_forbid(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise ValueError("rules.forbid must be a list of tables ([[rules.forbid]]).")
    out: list[dict[str, str]] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError(f"rules.forbid[{idx}] must be a table.")
        if extra := set(entry) - _FORBID_KEYS:
            raise ValueError(f"Unknown key(s) in rules.forbid[{idx}]: {', '.join(sorted(extra))}.")
        src, tgt, reason = entry.get("from"), entry.get("to"), entry.get("reason", "")
        if not isinstance(src, str) or not src.strip():
            raise ValueError(f"rules.forbid[{idx}].from must be a non-empty string.")
        if not isinstance(tgt, str) or not tgt.strip():
            raise ValueError(f"rules.forbid[{idx}].to must be a non-empty string.")
        if not isinstance(reason, str):
            raise ValueError(f"rules.forbid[{idx}].reason must be a string.")
        out.append({"from": src.strip(), "to": tgt.strip(), "reason": reason.strip()})
    return out


def load_rules(repo_path: Path, config_path: Path | None = None) -> dict[str, Any] | None:
    """Load and validate architectural rules from TOML. Returns None if default file is absent."""
    if config_path is not None:
        if not config_path.exists() or not config_path.is_file():
            raise FileNotFoundError(f"Rules config file not found: {config_path}")
        target = config_path
    else:
        target = repo_path / DEFAULT_RULES_FILENAME
        if not target.exists():
            return None
        if not target.is_file():
            raise ValueError(f"Rules config path is not a file: {target}")

    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"Rules file {target.name} must be valid UTF-8: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Malformed TOML in {target.name}: {exc}") from exc

    if extra := set(data) - {"rules"}:
        raise ValueError(f"Unknown top-level key(s) in {target.name}: {', '.join(sorted(extra))}.")
    section = data.get("rules", {})
    if not isinstance(section, dict):
        raise ValueError("[rules] section must be a TOML table.")
    if extra := set(section) - _RULE_KEYS:
        raise ValueError(f"Unknown key(s) in [rules]: {', '.join(sorted(extra))}.")

    return {
        "max_cycles": _check_int(section["max_cycles"], "max_cycles", 0) if "max_cycles" in section else None,
        "max_fan_out": (
            _check_int(section["max_fan_out"], "max_fan_out", 1) if "max_fan_out" in section else None
        ),
        "forbid": _check_forbid(section["forbid"]) if "forbid" in section else [],
    }


def _match_terms(session: RenderSession, scope: Literal["hld", "lld"]) -> dict[str, tuple[str, ...]]:
    containers = {c.id: c for c in session.containers if c.id != TEST_CONTAINER_ID}
    if scope == "hld":
        return {cid: (c.id.lower(), c.label.lower(), c.category.lower()) for cid, c in containers.items()}
    terms: dict[str, tuple[str, ...]] = {}
    for node in session.nodes:
        if node.container_id != TEST_CONTAINER_ID:
            owner = containers.get(node.container_id)
            own = (owner.id.lower(), owner.label.lower(), owner.category.lower()) if owner else ()
            terms[node.id] = (node.id.lower(), node.label.lower(), *own)
    return terms


def _matches(pattern: str, terms: tuple[str, ...]) -> bool:
    needle = pattern.lower()
    return any(needle == term or needle in term for term in terms)


def _check(
    cid: str, label: str, passed: bool, detail: str, nodes: list[str] | None = None, edges: list[str] | None = None
) -> dict[str, Any]:
    return {"id": cid, "label": label, "passed": passed, "detail": detail,
            "offending_nodes": nodes or [], "offending_edges": edges or []}


def evaluate_rules(
    session: RenderSession, rules: dict[str, Any], scope: Literal["hld", "lld"] = "hld"
) -> dict[str, Any]:
    """Evaluate normalized architecture rules against verified edges of a RenderSession."""
    analysis = compute_analysis(session, scope=scope)
    checks: list[dict[str, Any]] = []

    if (max_cycles := rules.get("max_cycles")) is not None:
        other = compute_analysis(session, "lld" if scope == "hld" else "hld")["cycles"]
        cycles = [*analysis["cycles"], *other] if scope == "hld" else [*other, *analysis["cycles"]]
        passed = len(cycles) <= max_cycles
        rendered = "; ".join(" <-> ".join(c) for c in cycles)
        noun = "cycle" if len(cycles) == 1 else "cycles"
        detail = "No circular dependencies found" if not cycles else f"Found {len(cycles)} {noun}: {rendered}"
        offenders = [] if passed else sorted({nid for c in cycles for nid in c})
        checks.append(_check("max_cycles", f"Circular dependencies <= {max_cycles}", passed, detail, offenders))

    if (max_fan_out := rules.get("max_fan_out")) is not None:
        bad = sorted((n["id"], n["ce"]) for n in analysis["nodes"].values() if n["ce"] > max_fan_out)
        detail = (
            f"All {scope.upper()} nodes have fan-out <= {max_fan_out}"
            if not bad
            else f"{len(bad)} node(s) exceed max fan-out {max_fan_out}: "
            + ", ".join(f"{nid} ({ce})" for nid, ce in bad)
        )
        checks.append(_check("max_fan_out", f"Max fan-out <= {max_fan_out}", not bad, detail, [n for n, _ in bad]))

    if forbid_rules := (rules.get("forbid") or []):
        terms = _match_terms(session, scope)
        edges = sorted(
            (e for e in session.edges if e.provenance == "verified" and e.scope == scope
             and e.source in terms and e.target in terms),
            key=lambda e: (e.source, e.target, e.id),
        )
        for idx, rule in enumerate(forbid_rules):
            src, tgt, reason = rule["from"], rule["to"], rule.get("reason", "")
            hits = [e for e in edges if _matches(src, terms[e.source]) and _matches(tgt, terms[e.target])]
            pairs = ", ".join(f"{e.source} -> {e.target}" for e in hits)
            suffix = f" ({reason})" if reason else ""
            detail = (
                f"No forbidden verified edges from '{src}' to '{tgt}'"
                if not hits
                else f"Found {len(hits)} forbidden edge(s): {pairs}{suffix}"
            )
            offenders = sorted({nid for e in hits for nid in (e.source, e.target)})
            checks.append(
                _check(f"forbid:{idx}:{src}->{tgt}", f"Forbid {src} -> {tgt}", not hits, detail, offenders, [e.id for e in hits])
            )

    overall = all(c["passed"] for c in checks)
    return {"passed": overall, "config_found": True, "exit_code": 0 if overall else 1, "checks": checks}
