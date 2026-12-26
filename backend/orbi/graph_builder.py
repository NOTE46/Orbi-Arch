"""Deterministic HLD and LLD graph builder (0 LLM tokens)."""

from __future__ import annotations

import datetime
import posixpath
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from orbi.api_linker import normalize_api_path
from orbi.repo_adapter import resolve_local_repo
from orbi.scanner import scan_repository
from orbi.schema import (
    EdgeEvidence,
    HldContainer,
    LldFileNode,
    RawImport,
    RenderSession,
    ScannedFile,
    ScanResult,
    SessionMeta,
    SessionOverrides,
    SessionStats,
    StructuralIR,
    VerifiedEdge,
    validate_session,
)

CATEGORY_KEYWORDS = {
    "frontend": {"components", "ui", "pages", "views", "web", "client", "frontend"},
    "api": {"api", "routes", "routers", "controllers", "endpoints", "server"},
    "data": {"db", "data", "models", "store", "mocks", "schema", "types", "migrations"},
    "external": {"integrations", "clients", "adapters", "external", "providers"},
}


_PUBSPEC_NAME_RE = re.compile(r"""^name:\s*['"]?([A-Za-z0-9_]+)['"]?\s*(?:#.*)?$""", re.MULTILINE)
_KOTLIN_WILDCARD_CAP = 5
_NODE_BUILTINS = frozenset({
    "fs", "path", "http", "https", "url", "os", "crypto", "util", "stream",
    "events", "buffer", "child_process", "net", "tls", "dns", "zlib", "assert",
    "querystring", "readline", "process", "timers", "vm", "worker_threads",
    "perf_hooks", "module", "test", "tty", "dgram", "cluster", "v8", "inspector",
    "string_decoder", "punycode", "async_hooks", "diagnostics_channel",
    "trace_events", "wasi",
})
_NODE_BUILTIN_SUBPATHS = frozenset({
    "assert/strict", "dns/promises", "fs/promises", "inspector/promises",
    "path/posix", "path/win32", "readline/promises", "stream/consumers",
    "stream/promises", "stream/web", "timers/promises", "util/types",
})


def _read_dart_package_name(root_path: Path) -> str:
    pubspec = root_path / "pubspec.yaml"
    try:
        resolved_root = root_path.resolve()
        if not pubspec.is_file() or pubspec.is_symlink():
            return ""
        if resolved_root not in pubspec.resolve().parents:
            return ""
        m = _PUBSPEC_NAME_RE.search(pubspec.read_text(encoding="utf-8", errors="replace"))
        return m.group(1) if m else ""
    except Exception:
        return ""


def _resolve_kotlin_wildcard(
    source_file: str,
    mod: str,
    known_files: set[str],
    file_namespaces: dict[str, str] | None = None,
) -> list[str]:
    pkg = mod[:-2] if mod.endswith(".*") else mod
    if not pkg:
        return []
    pkg_dir = pkg.replace(".", "/")
    matches: list[str] = []
    for f in sorted(known_files):
        if f == source_file or is_test_file(f) or not f.endswith((".kt", ".kts")):
            continue
        f_dir = posixpath.dirname(f)
        if (file_namespaces and file_namespaces.get(f) == pkg) or f_dir == pkg_dir or f_dir.endswith("/" + pkg_dir):
            matches.append(f)
            if len(matches) >= _KOTLIN_WILDCARD_CAP:
                break
    return matches


def resolve_import_target(
    source_file: str,
    imp: RawImport,
    language: str,
    known_files: set[str],
    *,
    dart_package_name: str = "",
    file_namespaces: dict[str, str] | None = None,
    python_package_dirs: set[str] | None = None,
    ts_base_urls: dict[str, str] | None = None,
    js_external_pkgs: set[str] | None = None,
) -> str | None:
    src_dir, mod = posixpath.dirname(source_file), imp.module
    if not mod:
        return None

    if language in ("typescript", "javascript", "vue", "svelte"):
        suffixes = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")

        def _ts(bases: list[str]) -> str | None:
            for b in bases:
                norm = posixpath.normpath(b)
                for c in ([norm, re.sub(r"\.(?:jsx?|mjs)$", "", norm)] if re.search(r"\.(?:jsx?|mjs)$", norm) else [norm]):
                    for s in suffixes:
                        if c + s in known_files:
                            return c + s
            return None

        if mod.startswith("node:") or mod in _NODE_BUILTIN_SUBPATHS:
            return None
        if imp.is_relative or mod.startswith(("./", "../")):
            return _ts([posixpath.join(src_dir, mod)])
        if mod.startswith(("@/", "~/")):
            rel_mod = mod[2:]
            parts = [p for p in src_dir.split("/") if p]
            ancestors = ["/".join(parts[:i]) for i in range(len(parts), 0, -1) if parts[i - 1] == "src"]
            return _ts([posixpath.join(b, rel_mod) if b else rel_mod for b in ancestors + ["src", "frontend/src", "web/src", "client/src", "app", ""]])
        if mod.startswith("@"):
            return None
        parts = [p for p in src_dir.split("/") if p]
        base_url_dir: str | None = None
        if ts_base_urls:
            for cfg_dir in ["/".join(parts[:i]) for i in range(len(parts), 0, -1)] + [""]:
                if cfg_dir in ts_base_urls:
                    base_url_dir = ts_base_urls[cfg_dir]
                    break
        if "/" not in mod:
            if mod in _NODE_BUILTINS or (js_external_pkgs and mod in js_external_pkgs):
                return None
            if base_url_dir is not None:
                return _ts([posixpath.join(base_url_dir, mod) if base_url_dir else mod])
            return None
        if js_external_pkgs and mod.split("/", 1)[0] in js_external_pkgs:
            return None
        cands = [mod] + [posixpath.join("/".join(parts[:i]), mod) for i in range(len(parts), 0, -1)]
        if base_url_dir is not None:
            cands.insert(0, posixpath.join(base_url_dir, mod) if base_url_dir else mod)
        return _ts(cands)

    if language == "python":
        suffixes = ("", ".py", "/__init__.py")

        def _py_exact(cand: str) -> str | None:
            if not cand:
                return None
            for s in suffixes:
                if cand + s in known_files:
                    return cand + s
            return None

        if imp.is_relative:
            dots = len(mod) - len(mod.lstrip("."))
            rem = mod[dots:].replace(".", "/")
            parts = [p for p in src_dir.split("/") if p]
            levels = dots - 1
            if levels > len(parts):
                return None
            target_parts = parts[: len(parts) - levels] if levels > 0 else parts
            if rem:
                target_parts.append(rem)
            cand = "/".join(target_parts)
            if not cand:
                return None
            if hit := _py_exact(cand):
                return hit
            if rem and "/" in cand:
                return _py_exact(posixpath.dirname(cand))
            return None
        top_pkg = mod.split(".", 1)[0]
        if "." not in mod and top_pkg in sys.stdlib_module_names:
            return None
        parts = [p for p in src_dir.split("/") if p]
        pkg_dirs = {posixpath.dirname(p) for p in known_files if p.endswith("/__init__.py")}
        if python_package_dirs:
            pkg_dirs.update(python_package_dirs)
        ancestor_dirs = [d for i in range(len(parts), 0, -1) if (d := "/".join(parts[:i])) not in pkg_dirs]
        search_dirs = ancestor_dirs + ["", "src", "app", "lib", "backend", "backend/src"]
        rel = mod.replace(".", "/")
        for d in search_dirs:
            if hit := _py_exact(posixpath.join(d, rel) if d else rel):
                return hit
        if "/" in rel:
            parent_rel = posixpath.dirname(rel)
            if "/" in parent_rel or parent_rel not in sys.stdlib_module_names:
                for d in search_dirs:
                    if hit := _py_exact(posixpath.join(d, parent_rel) if d else parent_rel):
                        return hit
            else:
                for d in search_dirs:
                    cand = posixpath.join(d, parent_rel) if d else parent_rel
                    init_cand = f"{cand}/__init__.py"
                    if init_cand in known_files:
                        return init_cand
        return None

    if language in ("c", "cpp"):
        if imp.is_relative and (t := posixpath.normpath(posixpath.join(src_dir, mod))) in known_files:
            return t
        if mod in known_files:
            return mod
        for d in ("include", "src", "inc", "common"):
            if (cand := posixpath.normpath(posixpath.join(d, mod))) in known_files:
                return cand
        return next((f for f in known_files if f.endswith("/" + mod) or f == mod), None)

    if language == "java":
        rel = mod.replace(".", "/") + ".java"
        if rel in known_files:
            return rel
        for d in ("src/main/java", "src/test/java", "src", "app/src/main/java"):
            if (cand := posixpath.normpath(posixpath.join(d, rel))) in known_files:
                return cand
        return next((f for f in known_files if f.endswith("/" + rel)), None)

    if language == "go":
        if imp.is_relative:
            cand = sorted(f for f in known_files if posixpath.dirname(f) == posixpath.normpath(posixpath.join(src_dir, mod)))
            return cand[0] if cand else None
        clean_mod = mod.strip("/")
        return next((f for f in sorted(known_files) if posixpath.dirname(f) in (clean_mod, clean_mod.lstrip("/")) or posixpath.dirname(f).endswith("/" + clean_mod)), None)

    if language == "rust":
        if imp.is_relative:
            for c in (posixpath.normpath(posixpath.join(src_dir, f"{mod}.rs")), posixpath.normpath(posixpath.join(src_dir, mod, "mod.rs"))):
                if c in known_files:
                    return c
        if mod.startswith("crate::"):
            sub = mod[7:].replace("::", "/")
            for base in (posixpath.dirname(src_dir), "src", ""):
                for s in (f"{sub}.rs", f"{sub}/mod.rs", f"{posixpath.dirname(sub)}.rs"):
                    if (cand := (posixpath.normpath(posixpath.join(base, s)) if base else s)) in known_files:
                        return cand
        return None

    if language in ("csharp", "c_sharp"):
        cls_name = mod.split(".")[-1] + ".cs"
        if f_match := next((f for f in sorted(known_files) if posixpath.basename(f) == cls_name), None):
            return f_match
        rel = mod.replace(".", "/")
        return next((f for f in sorted(known_files) if posixpath.dirname(f).endswith(rel)), None)

    if language == "kotlin":
        if mod.endswith(".*"):
            matches = _resolve_kotlin_wildcard(source_file, mod, known_files, file_namespaces)
            return matches[0] if matches else None
        rel_base = mod.replace(".", "/")
        for ext in (".kt", ".kts"):
            rel = rel_base + ext
            if rel in known_files:
                return rel
            for d in ("src/main/kotlin", "src/test/kotlin", "src", "app/src/main/kotlin"):
                if (cand := posixpath.normpath(posixpath.join(d, rel))) in known_files:
                    return cand
        suffixes = (f"/{rel_base}.kt", f"/{rel_base}.kts")
        return next((f for f in sorted(known_files) if f.endswith(suffixes)), None)

    if language == "php":
        if imp.is_relative:
            rel_mod = mod.replace("\\", "/")
            for cand in (posixpath.normpath(posixpath.join(src_dir, rel_mod)), posixpath.normpath(rel_mod.lstrip("/"))):
                if cand in known_files:
                    return cand
            return None
        clean = mod.strip("\\").replace("\\", "/")
        if not clean:
            return None
        cands = [f"{clean}.php", *(posixpath.join(d, f"{clean}.php") for d in ("src", "app", "lib"))]
        tail = clean.split("/", 1)[1] if "/" in clean else ""
        if tail:
            cands.extend([f"{tail}.php", *(posixpath.join(d, f"{tail}.php") for d in ("app", "src", "lib"))])
        for cand in cands:
            if cand in known_files:
                return cand
        lower_map = {f.lower(): f for f in sorted(known_files)}
        for cand in cands:
            if hit := lower_map.get(cand.lower()):
                return hit
        sfxs = (f"/{clean}.php",) + ((f"/{tail}.php",) if tail else ())
        return next((f for f in sorted(known_files) if f.endswith(sfxs)), None)

    if language == "dart":
        if mod.startswith("dart:"):
            return None
        if mod.startswith("package:"):
            rest = mod[8:]
            if "/" not in rest:
                return None
            pkg, sub = rest.split("/", 1)
            if dart_package_name and pkg != dart_package_name:
                return None
            cand = posixpath.normpath(posixpath.join("lib", sub))
            return cand if cand in known_files else None
        cand = posixpath.normpath(posixpath.join(src_dir, mod))
        return cand if cand in known_files else None

    return None


def is_test_file(rel_path: str) -> bool:
    parts = rel_path.lower().split("/")
    if any(p in {"test", "tests", "__tests__", "spec", "specs", "e2e", "integration_test"} for p in parts[:-1]):
        return True
    name = parts[-1]
    if name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py"):
        return True
    if ".test." in name or ".spec." in name or name.endswith(("_test.go", "_test.dart")):
        return True
    return name.endswith(("test.java", "tests.java", "test.cs", "tests.cs", "test.kt", "tests.kt", "spec.kt", "test.php"))


LAYER_INFO = {
    "frontend": ("c_layer_frontend", "Frontend & UI"),
    "api": ("c_layer_api", "API & Routing"),
    "service": ("c_layer_service", "Core Services"),
    "data": ("c_layer_data", "Data & Models"),
    "external": ("c_layer_external", "External & Adapters"),
}


def _infer_file_category(stem: str) -> str:
    s = stem.lower()
    words = set(re.split(r"[^a-z0-9]+", s)) | set(re.findall(r"[a-z]+", re.sub(r"([A-Z])", r" \1", stem).lower()))

    def m(kws: tuple[str, ...]) -> bool:
        return any(k in words or (len(k) >= 3 and any(k in w for w in words)) for k in kws)

    if m(("ui", "gui", "view", "page", "component", "frontend", "web", "client", "widget")):
        return "frontend"
    if m(("api", "server", "route", "router", "controller", "endpoint", "gateway", "handler")):
        return "api"
    if m(("db", "database", "data", "model", "schema", "store", "cache", "migration", "state", "type", "mock")):
        return "data"
    if m(("llm", "adapter", "vault", "external", "provider", "integration", "webhook", "auth", "repo_adapter")):
        return "external"
    return "service"


def _dir_container_id(rel_path: str) -> str:
    p = rel_path.split("/")
    slug = f"{p[0]}_{p[1]}" if p[0] in ("src", "app", "packages", "pkg") and len(p) >= 3 else (f"{p[0]}_root" if p[0] in ("src", "app", "packages", "pkg") else (p[0] if len(p) >= 2 else "root"))
    return f"c_{re.sub(r'[^a-zA-Z0-9_]', '_', slug).lower()}"


def assign_containers(files: list[ScannedFile]) -> tuple[list[HldContainer], dict[str, str]]:
    file_map: dict[str, str] = {}
    test_files, prod_files = [f for f in files if is_test_file(f.rel_path)], [f for f in files if not is_test_file(f.rel_path)]
    dir_grouped: dict[str, list[ScannedFile]] = {}
    for f in prod_files:
        dir_grouped.setdefault(_dir_container_id(f.rel_path), []).append(f)

    containers: list[HldContainer] = []
    if len(dir_grouped) == 1 and len(prod_files) >= 2:
        known_node_ids = {f.rel_path for f in files}
        if len(prod_files) <= 16:
            used_ids: set[str] = set()
            for f in sorted(prod_files, key=lambda x: x.rel_path):
                stem = posixpath.splitext(posixpath.basename(f.rel_path))[0]
                clean = re.sub(r"[^a-zA-Z0-9_]", "_", stem).lower() or "file"
                c_id, cnt = f"c_mod_{clean}", 2
                while c_id in used_ids or c_id in known_node_ids:
                    c_id, cnt = f"c_mod_{clean}_{cnt}", cnt + 1
                used_ids.add(c_id)
                file_map[f.rel_path] = c_id
                summ = f"Defines {', '.join(s.name for s in f.symbols[:3])}" if f.symbols else f"{f.line_count} line{'s' if f.line_count != 1 else ''} · 0 symbols"
                containers.append(HldContainer(id=c_id, label=posixpath.basename(f.rel_path), category=_infer_file_category(stem), summary=summ))
        else:
            layers: dict[str, list[ScannedFile]] = {}
            for f in prod_files:
                layers.setdefault(_infer_file_category(posixpath.splitext(posixpath.basename(f.rel_path))[0]), []).append(f)
            if len(layers) >= 2:
                for cat in ("frontend", "api", "service", "data", "external"):
                    if cat in layers:
                        c_id, label = LAYER_INFO[cat]
                        file_map.update({f.rel_path: c_id for f in layers[cat]})
                        containers.append(HldContainer(id=c_id, label=label, category=cat, summary=f"Subsystem with {len(layers[cat])} file{'s' if len(layers[cat]) != 1 else ''}"))
            else:
                only_cat = next(iter(layers))
                s_files = sorted(prod_files, key=lambda x: x.rel_path)
                k = min(4, max(2, (len(s_files) + 5) // 6))
                sz = (len(s_files) + k - 1) // k
                for i, chunk in enumerate([s_files[j : j + sz] for j in range(0, len(s_files), sz)], 1):
                    c1, c2, c_id = posixpath.basename(chunk[0].rel_path)[0].upper(), posixpath.basename(chunk[-1].rel_path)[0].upper(), f"c_group_{i}"
                    file_map.update({f.rel_path: c_id for f in chunk})
                    lbl = f"Modules {c1}-{c2}" if c1 != c2 else f"Modules {c1}"
                    containers.append(HldContainer(id=c_id, label=lbl, category=only_cat, summary=f"Subsystem with {len(chunk)} file{'s' if len(chunk) != 1 else ''}"))
    else:
        for c_id, c_files in sorted(dir_grouped.items()):
            tokens = set(c_id[2:].split("_"))
            cat = next((c for c, kws in CATEGORY_KEYWORDS.items() if tokens & kws), "service")
            title = " ".join(w.capitalize() for w in c_id[2:].split("_"))
            file_map.update({f.rel_path: c_id for f in c_files})
            containers.append(HldContainer(id=c_id, label=title, category=cat, summary=f"Subsystem with {len(c_files)} file{'s' if len(c_files) != 1 else ''}"))

    if test_files:
        file_map.update({f.rel_path: "c_tests" for f in test_files})
        containers.append(HldContainer(id="c_tests", label="Tests", category="service", summary=f"Test suite with {len(test_files)} file{'s' if len(test_files) != 1 else ''}"))

    return sorted(containers, key=lambda c: c.id), file_map


def rollup_verified_hld_edges(nodes: list[LldFileNode], lld_edges: list[VerifiedEdge]) -> list[VerifiedEdge]:
    node_to_c = {n.id: n.container_id for n in nodes}
    pairs: dict[str, dict[str, Any]] = {}
    for e in lld_edges:
        src_c, tgt_c = node_to_c.get(e.source), node_to_c.get(e.target)
        if not src_c or not tgt_c or src_c == tgt_c:
            continue
        p = pairs.setdefault(f"{src_c}->{tgt_c}", {"source": src_c, "target": tgt_c, "evidence": [], "seen": set()})
        for ev in e.evidence:
            if (ev.file, ev.line) not in p["seen"]:
                p["seen"].add((ev.file, ev.line))
                p["evidence"].append(ev)

    return sorted([
        VerifiedEdge(id=f"hld:{p['source']}->{p['target']}", scope="hld", source=p["source"], target=p["target"], label="connects to", provenance="verified", evidence=p["evidence"])
        for p in pairs.values() if p["evidence"]
    ], key=lambda x: x.id)


def build_render_session(scan: ScanResult) -> tuple[RenderSession, StructuralIR]:
    if len(scan.files) == 0:
        raise ValueError("No supported source code files found in this repository. (No Python, TypeScript, or JavaScript files found.)")

    known_files = {f.rel_path for f in scan.files}
    containers, file_map = assign_containers(scan.files)
    nodes = [
        LldFileNode(
            id=f.rel_path, container_id=file_map[f.rel_path], label=posixpath.basename(f.rel_path),
            language=f.language, summary=f"Exports {', '.join(s.name for s in f.symbols[:3])}" if f.symbols else f"Module with {len(f.symbols)} symbols",
            line_count=f.line_count, symbols=f.symbols,
        )
        for f in scan.files
    ]

    dart_package_name = _read_dart_package_name(scan.repo.root_path) if any(f.language == "dart" for f in scan.files) else ""
    file_namespaces = {f.rel_path: f.namespace for f in scan.files if f.namespace}
    python_package_dirs = set(scan.python_package_dirs)
    ts_base_urls = scan.ts_base_urls
    js_external_pkgs = set(scan.js_external_pkgs)

    lld_map: dict[str, dict[str, Any]] = {}
    for f in scan.files:
        if is_test_file(f.rel_path):
            continue
        for imp in f.imports:
            if f.language == "kotlin" and imp.module.endswith(".*"):
                targets = _resolve_kotlin_wildcard(f.rel_path, imp.module, known_files, file_namespaces)
            else:
                target = resolve_import_target(
                    f.rel_path,
                    imp,
                    f.language,
                    known_files,
                    dart_package_name=dart_package_name,
                    file_namespaces=file_namespaces,
                    python_package_dirs=python_package_dirs,
                    ts_base_urls=ts_base_urls,
                    js_external_pkgs=js_external_pkgs,
                )
                targets = [target] if target else []
            for target in targets:
                if not target or target == f.rel_path or is_test_file(target):
                    continue
                pair_k = f"{f.rel_path}->{target}"
                p = lld_map.setdefault(
                    pair_k,
                    {"source": f.rel_path, "target": target, "label": "imports", "routes": [], "route_set": set(), "evidence": [], "lines": set()},
                )
                if imp.line not in p["lines"]:
                    p["lines"].add(imp.line)
                    p["evidence"].append(EdgeEvidence(file=f.rel_path, line=imp.line))

    route_index: dict[str, list[tuple[str, str]]] = {}
    route_seen: set[tuple[str, str, str]] = set()
    routes_by_file: dict[str, list[Any]] = {}

    def _index_route(path: str, target_file: str, method: str) -> None:
        norm = normalize_api_path(path)
        if not norm:
            return
        key = (norm, target_file, method)
        if key not in route_seen:
            route_seen.add(key)
            route_index.setdefault(norm, []).append((target_file, method))

    for f in scan.files:
        if is_test_file(f.rel_path):
            continue
        routes_by_file[f.rel_path] = f.api_routes
        for ep in f.api_routes:
            if not ep.router_var:
                _index_route(ep.path, f.rel_path, ep.method)

    for f in scan.files:
        if is_test_file(f.rel_path) or not f.router_mounts:
            continue
        for mount in f.router_mounts:
            target_file = ""
            target_var = ""
            expr = mount.target_expr
            if any(r.router_var == expr for r in f.api_routes):
                target_file, target_var = f.rel_path, expr
            elif "." in expr:
                mod_part, var_part = expr.rsplit(".", 1)
                for imp in f.imports:
                    if imp.module == mod_part or imp.module.endswith("." + mod_part):
                        resolved = resolve_import_target(
                            f.rel_path, imp, f.language, known_files,
                            dart_package_name=dart_package_name,
                            file_namespaces=file_namespaces,
                            python_package_dirs=python_package_dirs,
                            ts_base_urls=ts_base_urls,
                            js_external_pkgs=js_external_pkgs,
                        )
                        if resolved and resolved in routes_by_file:
                            target_file, target_var = resolved, var_part
                            break
            else:
                for imp in f.imports:
                    if imp.module.rsplit(".", 1)[-1] == expr:
                        resolved = resolve_import_target(
                            f.rel_path, imp, f.language, known_files,
                            dart_package_name=dart_package_name,
                            file_namespaces=file_namespaces,
                            python_package_dirs=python_package_dirs,
                            ts_base_urls=ts_base_urls,
                            js_external_pkgs=js_external_pkgs,
                        )
                        if resolved and resolved in routes_by_file:
                            target_file, target_var = resolved, expr
                            break
            if not target_file or is_test_file(target_file):
                continue
            tgt_routes = routes_by_file.get(target_file, [])
            matched = [r for r in tgt_routes if r.router_var == target_var]
            if not matched:
                uniq_vars = {r.router_var for r in tgt_routes if r.router_var}
                if len(uniq_vars) == 1:
                    only_var = next(iter(uniq_vars))
                    matched = [r for r in tgt_routes if r.router_var == only_var]
            for r in matched:
                combined = mount.prefix.rstrip("/") if not r.path else f"{mount.prefix.rstrip('/')}/{r.path.lstrip('/')}"
                _index_route(combined, target_file, r.method)

    for f in scan.files:
        if is_test_file(f.rel_path):
            continue
        for call in f.api_calls:
            for target, route_method in route_index.get(call.path, []):
                if target == f.rel_path or is_test_file(target):
                    continue
                if call.method and route_method and call.method != route_method:
                    continue
                pair_k = f"{f.rel_path}->{target}"
                p = lld_map.setdefault(
                    pair_k,
                    {"source": f.rel_path, "target": target, "label": "", "routes": [], "route_set": set(), "evidence": [], "lines": set()},
                )
                if call.path not in p["route_set"]:
                    p["route_set"].add(call.path)
                    p["routes"].append(call.path)
                if call.line not in p["lines"]:
                    p["lines"].add(call.line)
                    p["evidence"].append(EdgeEvidence(file=f.rel_path, line=call.line))

    lld_edges: list[VerifiedEdge] = []
    for _, e in sorted(lld_map.items()):
        if e["label"]:
            label = e["label"]
        else:
            routes = e["routes"]
            label = f"HTTP {routes[0]}" if len(routes) == 1 else f"HTTP ({len(routes)} routes)"
        lld_edges.append(
            VerifiedEdge(
                id=f"lld:{e['source']}->{e['target']}",
                scope="lld",
                source=e["source"],
                target=e["target"],
                label=label,
                provenance="verified",
                evidence=sorted(e["evidence"], key=lambda ev: (ev.file, ev.line)),
            )
        )
    hld_edges = rollup_verified_hld_edges(nodes, lld_edges)
    all_edges: list[Any] = lld_edges + hld_edges
    meta = SessionMeta(
        id=f"sess_{uuid.uuid4().hex[:8]}", name=scan.repo.repo_name, source_type=scan.repo.source_type, source_ref=scan.repo.source_ref,
        commit_sha=scan.repo.commit_sha, dirty=scan.repo.dirty, is_demo=False, created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        stats=SessionStats(
            files_scanned=len(nodes),
            verified_edges=len(all_edges),
            inferred_edges=0,
            total_code_files=scan.total_code_files if scan.truncated else None,
        ),
    )
    session = RenderSession(schema_version="0.1", session=meta, containers=containers, nodes=nodes, edges=all_edges, overrides=SessionOverrides())
    errs = validate_session(session)
    if errs:
        raise ValueError(f"Constructed session failed validation: {'; '.join(errs)}")

    structural_ir = StructuralIR(repo_name=scan.repo.repo_name, commit_sha=scan.repo.commit_sha, containers=[c.model_dump() for c in containers], verified_hld_edges=[e.model_dump() for e in hld_edges])
    return session, structural_ir


def scan_local_repo_detailed(raw_path: str, cache_dir: Path | None = None) -> tuple[RenderSession, StructuralIR, ScanResult]:
    scan = scan_repository(resolve_local_repo(raw_path), cache_dir=cache_dir)
    session, structural_ir = build_render_session(scan)
    return session, structural_ir, scan


def scan_local_repo(raw_path: str) -> tuple[RenderSession, StructuralIR]:
    session, structural_ir, _ = scan_local_repo_detailed(raw_path)
    return session, structural_ir
