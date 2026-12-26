"""Stdlib CLI for ORBI-ARCH local scanning, rule checks, and git diffing."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

from orbi.diff import diff_git_refs, format_diff_markdown
from orbi.graph_builder import scan_local_repo_detailed
from orbi.metrics import compute_analysis
from orbi.rules import DEFAULT_RULES_FILENAME, evaluate_rules, load_rules

_SUBCOMMANDS = {"scan", "check", "diff"}


def _color_enabled(no_color: bool) -> bool:
    return not no_color and sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _paint(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orbi-arch",
        description="Local deterministic architecture analyzer, rule gate, and git diff tool.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    p_scan = subs.add_parser("scan", help="Scan a local repository and report architecture metrics.")
    p_scan.add_argument("path", help="Local repository directory to scan.")
    p_scan.add_argument("--scope", choices=("hld", "lld"), default="hld", help="Analysis scope (default: hld).")
    p_scan.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_scan.add_argument("--open", action="store_true", help="Save session locally, serve UI on 127.0.0.1, and open browser.")
    p_scan.add_argument("--port", type=int, default=8000, help="Local port for --open server (default: 8000).")
    p_scan.add_argument("--install-packs", action="store_true", help="Download missing language packs before scanning.")
    p_scan.add_argument("--no-color", action="store_true", help="Disable ANSI colors.")

    p_check = subs.add_parser("check", help=f"Evaluate {DEFAULT_RULES_FILENAME} architecture rules.")
    p_check.add_argument("path", help="Local repository directory to check.")
    p_check.add_argument("--config", default=None, help=f"Path to rules TOML file (default: <path>/{DEFAULT_RULES_FILENAME}).")
    p_check.add_argument("--scope", choices=("hld", "lld"), default="hld", help="Analysis scope (default: hld).")
    p_check.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_check.add_argument("--install-packs", action="store_true", help="Download missing language packs before checking.")
    p_check.add_argument("--allow-partial", action="store_true", help="Exit 0 when no rules fail even if the scan hit the file cap.")
    p_check.add_argument("--no-color", action="store_true", help="Disable ANSI colors.")

    p_diff = subs.add_parser("diff", help="Diff verified architecture graphs between two git refs.")
    p_diff.add_argument("ref_a", help="Base git ref.")
    p_diff.add_argument("ref_b", nargs="?", default="HEAD", help="Head git ref (default: HEAD).")
    p_diff.add_argument("--repo", default=".", help="Repository path (default: .).")
    p_diff.add_argument("--scope", choices=("hld", "lld"), default="hld", help="Analysis scope (default: hld).")
    p_diff.add_argument("--format", choices=("text", "markdown", "json"), default="text", help="Output format.")
    p_diff.add_argument("--install-packs", action="store_true", help="Download missing language packs before diffing.")
    p_diff.add_argument("--no-color", action="store_true", help="Disable ANSI colors.")

    return parser


def _ensure_missing_packs(
    missing: list[str],
    install_packs: bool,
    cache_dir: Path | None = None,
) -> list[str]:
    if not missing or not install_packs:
        return list(missing)
    from orbi.lang_packs import install_pack

    failed: list[str] = []
    for pid in missing:
        print(f"Installing missing language pack: {pid}...", file=sys.stderr)
        try:
            install_pack(pid, cache_dir=cache_dir)
        except Exception as exc:
            print(f"Error: failed to install language pack '{pid}': {exc}", file=sys.stderr)
            failed.append(pid)
    return failed


def _cmd_scan(args: argparse.Namespace) -> int:
    if not (1 <= args.port <= 65535):
        print(f"Error: invalid port {args.port} (must be 1-65535).", file=sys.stderr)
        return 2
    try:
        session, _, scan = scan_local_repo_detailed(str(Path(args.path)))
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    missing_packs = list(scan.missing_packs)
    if missing_packs and args.install_packs:
        _ensure_missing_packs(missing_packs, True)
        try:
            session, _, scan = scan_local_repo_detailed(str(Path(args.path)))
        except (ValueError, FileNotFoundError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        missing_packs = list(scan.missing_packs)

    if missing_packs:
        packs_str = ", ".join(missing_packs)
        print(
            f"Warning: missing language pack(s): {packs_str}. Verified edges are incomplete; "
            "re-run with --install-packs or install them in Settings.",
            file=sys.stderr,
        )

    analysis = compute_analysis(session, args.scope)
    meta = session.session
    if not args.json:
        color = _color_enabled(args.no_color)
        dirty_tag = " (dirty)" if meta.dirty else ""
        cycles = analysis.get("cycles", [])
        hotspots = analysis.get("hotspots", [])
        print(_paint(f"ORBI-ARCH Scan: {meta.name}", "1;36", color))
        print(f"  Commit:         {meta.commit_sha}{dirty_tag}")
        print(f"  Scope:          {args.scope}")
        print(f"  Files scanned:  {meta.stats.files_scanned}")
        if meta.stats.total_code_files:
            print(f"  Partial scan:   {meta.stats.files_scanned:,} of {meta.stats.total_code_files:,} files")
        print(f"  Verified edges: {meta.stats.verified_edges}")
        cyc_color = "31" if cycles else "32"
        print(f"  Cycles:         {_paint(str(len(cycles)), cyc_color, color)}")
        for cyc in cycles[:5]:
            print(f"    - ({len(cyc)} nodes) {' <-> '.join(cyc)}")
        if hotspots:
            print("  Top hotspots:")
            for item in hotspots[:5]:
                print(
                    f"    - {item['label']} ({item['id']}): "
                    f"Ca={item['ca']} Ce={item['ce']} I={item['instability']:.2f} blast={item['blast_radius']}"
                )

    if args.open:
        from orbi.server import create_app, get_frontend_index_file

        if get_frontend_index_file() is None:
            print(
                "Error: frontend/dist/index.html is missing and is not included in a CLI-only GitHub "
                "pip install. Download orbi-arch-local-v0.3.5.zip or run: "
                "cd frontend && npm ci && npm run build",
                file=sys.stderr,
            )
            return 2

        import uvicorn

        from orbi.db import OrbiDB

        OrbiDB().upsert_session(session)
        url = f"http://127.0.0.1:{args.port}/?session={session.session.id}"
        print(f"Serving ORBI-ARCH at {url}")
        timer = threading.Timer(0.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
        try:
            uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
        finally:
            timer.cancel()
        return 0

    if args.json:
        payload: dict[str, Any] = {
            **analysis,
            "missing_packs": missing_packs,
            "total_code_files": meta.stats.total_code_files,
            "session": {
                "id": meta.id,
                "name": meta.name,
                "source_ref": meta.source_ref,
                "commit_sha": meta.commit_sha,
                "dirty": meta.dirty,
                "files_scanned": meta.stats.files_scanned,
                "verified_edges": meta.stats.verified_edges,
                "inferred_edges": meta.stats.inferred_edges,
            },
        }
        print(json.dumps(payload, indent=2))
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    target = Path(args.path)
    config_path = Path(args.config) if args.config else None
    try:
        rules = load_rules(target, config_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if rules is None:
        if args.json:
            print(json.dumps({"passed": True, "config_found": False, "exit_code": 0, "checks": []}, indent=2))
        else:
            print(f"No {DEFAULT_RULES_FILENAME} found in {target}; skipping rule checks.")
        return 0

    try:
        session, _, scan = scan_local_repo_detailed(str(target))
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    missing_packs = list(scan.missing_packs)
    if missing_packs and args.install_packs:
        _ensure_missing_packs(missing_packs, True)
        try:
            session, _, scan = scan_local_repo_detailed(str(target))
        except (ValueError, FileNotFoundError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        missing_packs = list(scan.missing_packs)

    if missing_packs:
        packs_str = ", ".join(missing_packs)
        msg = (
            f"Missing language pack(s): {packs_str}. Verified edges are incomplete; "
            f"re-run with `orbi-arch check {target} --install-packs` or install them in Settings."
        )
        if args.json:
            print(
                json.dumps(
                    {
                        "passed": False,
                        "config_found": True,
                        "exit_code": 2,
                        "missing_packs": missing_packs,
                        "error": msg,
                        "checks": [],
                    },
                    indent=2,
                )
            )
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 2

    result = evaluate_rules(session, rules, args.scope)
    partial = bool(session.session.stats.total_code_files)
    total_code_files = session.session.stats.total_code_files
    scanned_count = session.session.stats.files_scanned
    passed = bool(result.get("passed"))

    if not passed:
        exit_code = 1
    elif partial and not args.allow_partial:
        exit_code = 2
        passed = False
    else:
        exit_code = 0

    result["partial"] = partial
    result["total_code_files"] = total_code_files
    result["passed"] = passed
    result["exit_code"] = exit_code

    if args.json:
        print(json.dumps(result, indent=2))
        if exit_code == 0 and partial and args.allow_partial:
            print(
                f"Warning: partial scan ({scanned_count:,} of {total_code_files:,} files); "
                "unchecked files may contain violations.",
                file=sys.stderr,
            )
        return exit_code

    color = _color_enabled(args.no_color)
    for chk in result.get("checks", []):
        status = _paint("PASS", "32", color) if chk.get("passed") else _paint("FAIL", "31", color)
        print(f"[{status}] {chk.get('label', chk.get('id', 'check'))}: {chk.get('detail', '')}")
        if not chk.get("passed"):
            for node in chk.get("offending_nodes", [])[:5]:
                print(f"       node: {node}")
            for edge in chk.get("offending_edges", [])[:5]:
                print(f"       edge: {edge}")
    if exit_code == 1:
        if partial:
            print(
                f"Note: partial scan ({scanned_count:,} of {total_code_files:,} files).",
                file=sys.stderr,
            )
        print(f"Result: {_paint('FAILED', '1;31', color)}")
    elif exit_code == 2:
        print(
            f"Error: partial scan ({scanned_count:,} of {total_code_files:,} files); rules were not fully "
            "checked. Re-run with --allow-partial to accept partial results.",
            file=sys.stderr,
        )
        print(f"Result: {_paint('INCOMPLETE', '1;33', color)}")
    else:
        if partial and args.allow_partial:
            print(
                f"Warning: partial scan ({scanned_count:,} of {total_code_files:,} files); "
                "unchecked files may contain violations.",
                file=sys.stderr,
            )
        print(f"Result: {_paint('PASSED', '1;32', color)}")
    return exit_code


def _cmd_diff(args: argparse.Namespace) -> int:
    repo_path = Path(args.repo)
    attempted: set[str] = set()
    if args.install_packs:
        try:
            _, _, pre_scan = scan_local_repo_detailed(str(repo_path))
            if pre_scan.missing_packs:
                attempted.update(pre_scan.missing_packs)
                _ensure_missing_packs(pre_scan.missing_packs, True)
        except (ValueError, FileNotFoundError, OSError):
            pass

    try:
        result = diff_git_refs(repo_path, args.ref_a, args.ref_b, scope=args.scope)
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    missing_packs = list(result.get("missing_packs") or [])
    if missing_packs and args.install_packs:
        to_install = [p for p in missing_packs if p not in attempted]
        if to_install:
            _ensure_missing_packs(to_install, True)
            try:
                result = diff_git_refs(repo_path, args.ref_a, args.ref_b, scope=args.scope)
            except (ValueError, FileNotFoundError, OSError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            missing_packs = list(result.get("missing_packs") or [])

    if missing_packs:
        packs_str = ", ".join(missing_packs)
        print(
            f"Warning: missing language pack(s): {packs_str}. Verified edges are incomplete; "
            "re-run with --install-packs or install them in Settings.",
            file=sys.stderr,
        )

    if args.format == "json":
        print(json.dumps(result, indent=2))
    elif args.format == "markdown":
        print(format_diff_markdown(result), end="")
    else:
        if result.get("partial"):
            print(
                "Warning: partial scan — one or both refs exceeded the file cap; diff results may be incomplete.",
                file=sys.stderr,
            )
        color = _color_enabled(args.no_color)
        print(_paint(f"ORBI-ARCH Diff: {args.ref_a} -> {args.ref_b} ({args.scope})", "1;36", color))
        print(f"  Nodes:  +{len(result['added_nodes'])} / -{len(result['removed_nodes'])}")
        print(f"  Edges:  +{len(result['added_edges'])} / -{len(result['removed_edges'])}")
        new_cyc = result["new_cycles"]
        cyc_text = _paint(f"+{len(new_cyc)}", "31" if new_cyc else "32", color)
        print(f"  Cycles: {cyc_text} / -{len(result['resolved_cycles'])}")
        for cyc in new_cyc[:5]:
            print(f"    new cycle: ({len(cyc)} nodes) {' <-> '.join(cyc)}")
        for item in result["blast_deltas"][:5]:
            print(f"    blast {item['label']} ({item['id']}): {item['before']} -> {item['after']} ({item['delta']:+d})")
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] not in _SUBCOMMANDS and args_list[0] not in {"-h", "--help"}:
        args_list = ["scan", *args_list]
    args = _build_parser().parse_args(args_list)
    if args.command == "scan":
        return _cmd_scan(args)
    if args.command == "check":
        return _cmd_check(args)
    return _cmd_diff(args)


if __name__ == "__main__":
    raise SystemExit(main())
