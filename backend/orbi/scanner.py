"""Deterministic Multi-Language Tree-sitter AST scanner."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
from pathlib import Path

import tree_sitter_language_pack as tslp
from tree_sitter import Parser

from orbi.api_linker import extract_api_endpoints_ast, extract_py_router_mounts_ast
from orbi.extractors import extract_ast, extract_namespace, extract_sfc_scripts
from orbi.lang_packs import DEFAULT_CACHE_DIR, EXT_TO_SPEC, SECONDARY_EXTENSIONS, is_grammar_installed
from orbi.schema import RepoContext, ScannedFile, ScanResult
from orbi.security import MAX_SCAN_FILES, is_blocked_dir, is_safe_repo_file, to_repo_rel_posix

EXT_MAP = {k: (v[1], v[2]) for k, v in EXT_TO_SPEC.items()}
_PARSERS: dict[str, Parser] = {}
_JSONC_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
_JSONC_TRAILING_COMMA_RE = re.compile(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])')
_PKG_DEP_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_TSCONFIG_PRIORITY = {"tsconfig.json": 3, "tsconfig.app.json": 2, "jsconfig.json": 1}


def _strip_jsonc(raw: str) -> str:
    no_comments = _JSONC_COMMENT_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", raw)
    return _JSONC_TRAILING_COMMA_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", no_comments)


def _resolve_tsconfig_base_url(
    root_path: Path,
    cfg_path: Path,
    visited: set[Path] | None = None,
    depth: int = 0,
) -> tuple[str, str] | None:
    if depth > 4:
        return None
    try:
        resolved = cfg_path.resolve()
    except Exception:
        return None
    if not is_safe_repo_file(root_path, cfg_path):
        return None
    seen = visited if visited is not None else set()
    if resolved in seen:
        return None
    seen.add(resolved)
    try:
        data = json.loads(_strip_jsonc(cfg_path.read_text(encoding="utf-8", errors="replace")))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    cfg_dir = posixpath.dirname(to_repo_rel_posix(root_path, cfg_path))
    opts = data.get("compilerOptions")
    base_url = opts.get("baseUrl") if isinstance(opts, dict) else None
    if isinstance(base_url, str) and base_url.strip():
        joined = posixpath.join(cfg_dir, base_url.strip().replace("\\", "/"))
        norm = posixpath.normpath(joined)
        if not norm.startswith("..") and not posixpath.isabs(norm):
            return cfg_dir, "" if norm == "." else norm
    ext_val = data.get("extends")
    if isinstance(ext_val, str) and ext_val.strip().startswith("."):
        ext_rel = ext_val.strip()
        ext_path = cfg_path.parent / ext_rel
        if ext_path.suffix.lower() != ".json" and not ext_path.is_file():
            ext_path = cfg_path.parent / f"{ext_rel}.json"
        if is_safe_repo_file(root_path, ext_path):
            hit = _resolve_tsconfig_base_url(root_path, ext_path, seen, depth + 1)
            if hit is not None:
                return cfg_dir, hit[1]
    refs = data.get("references")
    if isinstance(refs, list):
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            ref_raw = ref.get("path")
            if not isinstance(ref_raw, str) or not ref_raw.strip():
                continue
            ref_path = cfg_path.parent / ref_raw.strip()
            if ref_path.is_dir():
                ref_path = ref_path / "tsconfig.json"
            elif not ref_path.is_file() and ref_path.suffix.lower() != ".json":
                cand = cfg_path.parent / f"{ref_raw.strip()}.json"
                if cand.is_file():
                    ref_path = cand
            if is_safe_repo_file(root_path, ref_path):
                hit = _resolve_tsconfig_base_url(root_path, ref_path, seen, depth + 1)
                if hit is not None:
                    return cfg_dir, hit[1]
    return None


def _read_package_json_deps(file_path: Path) -> set[str]:
    try:
        data = json.loads(file_path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(data, dict):
            return set()
        deps: set[str] = set()
        for key in _PKG_DEP_KEYS:
            section = data.get(key)
            if isinstance(section, dict):
                deps.update(str(k) for k in section.keys())
        return deps
    except Exception:
        return set()


def clear_parser_cache(grammars: list[str] | None = None) -> None:
    if grammars is None:
        _PARSERS.clear()
    else:
        for g in grammars:
            _PARSERS.pop(g, None)


def _obtain_parser(grammar: str) -> Parser:
    if grammar not in _PARSERS:
        lang = tslp.get_language(grammar)
        _PARSERS[grammar] = Parser(lang)
    return _PARSERS[grammar]


def scan_repository(repo: RepoContext, cache_dir: Path | None = None) -> ScanResult:
    """Walk repo root deterministically, parse supported files via Tree-sitter, and extract symbols/imports."""
    root_path = repo.root_path.resolve()
    c_dir = (cache_dir or DEFAULT_CACHE_DIR).resolve()
    if c_dir.exists():
        try:
            tslp.configure(tslp.PackConfig(cache_dir=str(c_dir)))
        except Exception:
            pass

    scanned_files: list[ScannedFile] = []
    secondary_candidates: list[tuple[Path, bytes, str]] = []
    missing_packs_set: set[str] = set()
    python_package_dirs_set: set[str] = set()
    ts_base_urls: dict[str, str] = {}
    ts_base_ranks: dict[str, int] = {}
    js_external_pkgs_set: set[str] = set()
    skipped_count = 0
    truncated = False

    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not is_blocked_dir(d))
        filenames.sort()

        if "__init__.py" in filenames:
            init_path = Path(dirpath) / "__init__.py"
            try:
                resolved = init_path.resolve()
                if not init_path.is_symlink() and resolved.is_relative_to(root_path) and resolved.is_file():
                    pkg_dir = posixpath.dirname(to_repo_rel_posix(root_path, init_path))
                    if pkg_dir:
                        python_package_dirs_set.add(pkg_dir)
            except Exception:
                pass

        for filename in filenames:
            file_path = Path(dirpath) / filename
            if filename in _TSCONFIG_PRIORITY and is_safe_repo_file(root_path, file_path):
                parsed_base = _resolve_tsconfig_base_url(root_path, file_path)
                if parsed_base is not None:
                    cfg_dir, base_dir = parsed_base
                    rank = _TSCONFIG_PRIORITY[filename]
                    if rank >= ts_base_ranks.get(cfg_dir, 0):
                        ts_base_urls[cfg_dir] = base_dir
                        ts_base_ranks[cfg_dir] = rank
            elif filename == "package.json" and is_safe_repo_file(root_path, file_path):
                js_external_pkgs_set.update(_read_package_json_deps(file_path))

            ext = file_path.suffix.lower()

            if ext not in EXT_TO_SPEC:
                if ext in SECONDARY_EXTENSIONS and is_safe_repo_file(root_path, file_path):
                    try:
                        raw_bytes = file_path.read_bytes()
                        text = raw_bytes.decode("utf-8", errors="replace")
                        if len(secondary_candidates) < MAX_SCAN_FILES:
                            secondary_candidates.append((file_path, raw_bytes, text))
                    except Exception:
                        pass
                continue

            if not is_safe_repo_file(root_path, file_path):
                skipped_count += 1
                continue

            if len(scanned_files) >= MAX_SCAN_FILES:
                truncated = True
                break

            try:
                raw_bytes = file_path.read_bytes()
                text = raw_bytes.decode("utf-8", errors="replace")
            except Exception:
                skipped_count += 1
                continue

            pack_id, language, grammar = EXT_TO_SPEC[ext]
            symbols, imports, namespace, api_routes, api_calls, router_mounts = [], [], "", [], [], []
            if ext in (".vue", ".svelte"):
                scripts = extract_sfc_scripts(text)
                if not scripts:
                    if not is_grammar_installed(grammar, c_dir):
                        missing_packs_set.add(pack_id)
                else:
                    for blk_grammar, blk_code, line_offset in scripts:
                        if is_grammar_installed(blk_grammar, c_dir):
                            try:
                                parser = _obtain_parser(blk_grammar)
                                blk_bytes = blk_code.encode("utf-8")
                                tree = parser.parse(blk_bytes)
                            except Exception:
                                continue
                            try:
                                blk_syms, blk_imps = extract_ast(blk_grammar, tree.root_node, blk_bytes)
                                for s in blk_syms:
                                    if len(symbols) < 15:
                                        symbols.append(s.model_copy(update={"line": s.line + line_offset}))
                                for imp in blk_imps:
                                    imports.append(imp.model_copy(update={"line": imp.line + line_offset}))
                            except Exception:
                                pass
                            try:
                                blk_routes, blk_calls = extract_api_endpoints_ast(language, tree.root_node, blk_bytes)
                                for ep in blk_routes:
                                    api_routes.append(ep.model_copy(update={"line": ep.line + line_offset}))
                                for ep in blk_calls:
                                    api_calls.append(ep.model_copy(update={"line": ep.line + line_offset}))
                            except Exception:
                                pass
                        else:
                            missing_packs_set.add(pack_id)
            elif is_grammar_installed(grammar, c_dir):
                tree = None
                try:
                    parser = _obtain_parser(grammar)
                    tree = parser.parse(raw_bytes)
                except Exception:
                    tree = None
                if tree is not None:
                    try:
                        symbols, imports = extract_ast(grammar, tree.root_node, raw_bytes)
                    except Exception:
                        symbols, imports = [], []
                    try:
                        namespace = extract_namespace(grammar, tree.root_node)
                    except Exception:
                        namespace = ""
                    try:
                        api_routes, api_calls = extract_api_endpoints_ast(language, tree.root_node, raw_bytes)
                    except Exception:
                        api_routes, api_calls = [], []
                    if language == "python":
                        try:
                            router_mounts = extract_py_router_mounts_ast(tree.root_node)
                        except Exception:
                            router_mounts = []
            else:
                missing_packs_set.add(pack_id)

            rel_posix = to_repo_rel_posix(root_path, file_path)
            line_count = max(1, len(text.splitlines()))
            sha256 = hashlib.sha256(raw_bytes).hexdigest()

            scanned_files.append(
                ScannedFile(
                    rel_path=rel_posix,
                    language=language,
                    sha256=sha256,
                    line_count=line_count,
                    symbols=symbols,
                    imports=imports,
                    namespace=namespace,
                    api_routes=api_routes,
                    api_calls=api_calls,
                    router_mounts=router_mounts,
                )
            )

        if truncated:
            break

    # Secondary extension fallback if 0 primary files found
    if not scanned_files and secondary_candidates:
        for file_path, raw_bytes, text in secondary_candidates:
            if len(scanned_files) >= MAX_SCAN_FILES:
                truncated = True
                break
            rel_posix = to_repo_rel_posix(root_path, file_path)
            scanned_files.append(
                ScannedFile(
                    rel_path=rel_posix,
                    language="other",
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    line_count=max(1, len(text.splitlines())),
                    symbols=[],
                    imports=[],
                )
            )

    scanned_files.sort(key=lambda f: f.rel_path)

    return ScanResult(
        repo=repo,
        files=scanned_files,
        skipped_count=skipped_count,
        truncated=truncated,
        missing_packs=sorted(missing_packs_set),
        python_package_dirs=sorted(python_package_dirs_set),
        ts_base_urls=ts_base_urls,
        js_external_pkgs=sorted(js_external_pkgs_set),
    )
