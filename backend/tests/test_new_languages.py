"""Tests for Kotlin, PHP, Dart, Vue, and Svelte language support."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from orbi.db import OrbiDB
from orbi.extractors import extract_ast, extract_namespace, extract_sfc_scripts
from orbi.graph_builder import build_render_session, is_test_file, resolve_import_target
from orbi.lang_packs import (
    DEFAULT_CACHE_DIR,
    EXT_TO_SPEC,
    PACK_CATALOG,
    SECONDARY_EXTENSIONS,
    delete_pack,
    get_pack_def,
    install_pack,
    is_pack_installed,
    list_packs,
)
from orbi.scanner import clear_parser_cache, scan_repository
from orbi.schema import RawImport, RepoContext, validate_session
from orbi.server import create_app
from orbi.vault import MemoryKeyVault


def _make_repo_ctx(root: Path, name: str = "fixture_repo") -> RepoContext:
    return RepoContext(
        root_path=root,
        source_type="local",
        source_ref=str(root),
        repo_name=name,
        commit_sha="HEAD",
        dirty=False,
    )


def _line_of(text: str, needle: str) -> int:
    for idx, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return idx
    raise AssertionError(f"Needle not found in fixture: {needle!r}")


@dataclass
class _FakeNode:
    type: str
    raw_text: str = ""
    line: int = 1
    children: list[_FakeNode] = field(default_factory=list)
    fields: dict[str, _FakeNode] = field(default_factory=dict)
    child_field_names: dict[int, str] = field(default_factory=dict)

    @property
    def text(self) -> bytes:
        return self.raw_text.encode("utf-8")

    @property
    def start_point(self) -> tuple[int, int]:
        return (self.line - 1, 0)

    @property
    def named_children(self) -> list[_FakeNode]:
        return [c for c in self.children if c.type not in ("(", ")", "{", "}", ",", ";")]

    def child_by_field_name(self, name: str) -> _FakeNode | None:
        return self.fields.get(name)

    def field_name_for_child(self, index: int) -> str | None:
        return self.child_field_names.get(index)


class _FakeTree:
    def __init__(self, root: _FakeNode) -> None:
        self.root_node = root


class _FakeParser:
    def __init__(self, builder) -> None:
        self._builder = builder

    def parse(self, raw_bytes: bytes) -> _FakeTree:
        return _FakeTree(self._builder(raw_bytes.decode("utf-8")))


# --- Fake AST builders matching tree_sitter_language_pack v1.25.2 probed node types ---


def _build_kotlin_ast(src: str) -> _FakeNode:
    """Minimal Kotlin AST matching probed kotlin grammar node shapes."""
    children: list[_FakeNode] = []
    in_class_depth = 0
    brace_depth = 0
    class_body_node: _FakeNode | None = None

    for lineno, raw_line in enumerate(src.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue
        opens = line.count("{")
        closes = line.count("}")

        if line.startswith("package "):
            pkg = line[len("package ") :].strip().rstrip(";")
            children.append(_FakeNode("package_header", line, lineno, [_FakeNode("identifier", pkg, lineno)]))
        elif line.startswith("import "):
            rest = line[len("import ") :].strip().rstrip(";")
            imp_children: list[_FakeNode] = []
            if " as " in rest:
                mod, alias = rest.split(" as ", 1)
                imp_children.append(_FakeNode("identifier", mod.strip(), lineno))
                imp_children.append(_FakeNode("import_alias", f"as {alias.strip()}", lineno))
            elif rest.endswith(".*"):
                imp_children.append(_FakeNode("identifier", rest[:-2], lineno))
                imp_children.append(_FakeNode("wildcard_import", ".*", lineno))
            else:
                imp_children.append(_FakeNode("identifier", rest, lineno))
            children.append(_FakeNode("import_header", line, lineno, imp_children))
        elif line.startswith(("class ", "data class ", "interface ", "enum class ")):
            after = line.split("class ", 1)[1] if "class " in line else line.split("interface ", 1)[1]
            name = after.split("(")[0].split("{")[0].split(":")[0].strip()
            body = _FakeNode("enum_class_body" if line.startswith("enum class ") else "class_body", "", lineno)
            decl = _FakeNode(
                "class_declaration",
                line,
                lineno,
                [_FakeNode("type_identifier", name, lineno), body],
            )
            children.append(decl)
            if opens > closes:
                in_class_depth = brace_depth + opens - closes
                class_body_node = body
        elif line.startswith("object "):
            name = line[len("object ") :].split("{")[0].split(":")[0].strip()
            body = _FakeNode("class_body", "", lineno)
            decl = _FakeNode(
                "object_declaration",
                line,
                lineno,
                [_FakeNode("type_identifier", name, lineno), body],
            )
            children.append(decl)
            if opens > closes:
                in_class_depth = brace_depth + opens - closes
                class_body_node = body
        elif line.startswith("fun "):
            name = line[len("fun ") :].split("(")[0].strip()
            fn_node = _FakeNode("function_declaration", line, lineno, [_FakeNode("simple_identifier", name, lineno)])
            if class_body_node is not None and brace_depth >= in_class_depth:
                class_body_node.children.append(fn_node)
            else:
                children.append(fn_node)

        brace_depth += opens - closes
        if class_body_node is not None and brace_depth < in_class_depth:
            class_body_node = None
            in_class_depth = 0

    return _FakeNode("source_file", src, 1, children)


def _make_php_use_clause(raw: str, line: int) -> _FakeNode:
    if " as " in raw:
        target, alias = (p.strip() for p in raw.split(" as ", 1))
        name_type = "qualified_name" if "\\" in target else "name"
        return _FakeNode(
            "namespace_use_clause",
            raw,
            line,
            [_FakeNode(name_type, target, line), _FakeNode("name", alias, line)],
            child_field_names={1: "alias"},
        )
    target = raw.strip()
    name_type = "qualified_name" if "\\" in target else "name"
    return _FakeNode("namespace_use_clause", raw, line, [_FakeNode(name_type, target, line)])


def _make_php_arg_node(expr: str, line: int) -> _FakeNode:
    s = expr.strip()
    if s.startswith("(") and s.endswith(")"):
        inner = _make_php_arg_node(s[1:-1], line)
        return _FakeNode("parenthesized_expression", s, line, [_FakeNode("(", "(", line), inner, _FakeNode(")", ")", line)])
    if s.startswith("__DIR__") and "." in s:
        _, right_raw = s.split(".", 1)
        return _FakeNode(
            "binary_expression",
            s,
            line,
            fields={
                "left": _FakeNode("name", "__DIR__", line),
                "operator": _FakeNode(".", ".", line),
                "right": _make_php_arg_node(right_raw, line),
            },
        )
    if s.startswith("'") and s.endswith("'"):
        return _FakeNode("string", s, line)
    if s.startswith('"') and s.endswith('"'):
        inner = s[1:-1]
        if "$" in inner:
            return _FakeNode("encapsed_string", s, line, [_FakeNode("variable_name", "$var", line)])
        return _FakeNode("encapsed_string", s, line, [_FakeNode("string_content", inner, line)])
    return _FakeNode("variable_name", s, line)


def _build_php_ast(src: str) -> _FakeNode:
    """Minimal PHP AST matching probed php grammar node shapes."""
    children: list[_FakeNode] = []
    class_node: _FakeNode | None = None
    in_class_depth = 0
    brace_depth = 0

    for lineno, raw_line in enumerate(src.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line in ("<?php", "?>") or line.startswith("//"):
            continue
        opens = line.count("{")
        closes = line.count("}")

        if line.startswith("namespace "):
            ns = line[len("namespace ") :].rstrip(";").strip()
            children.append(_FakeNode("namespace_definition", line, lineno, fields={"name": _FakeNode("namespace_name", ns, lineno)}))
            continue

        if line.startswith("use ") and line.endswith(";"):
            body_str = line[4:-1].strip()
            if "{" in body_str and "}" in body_str:
                prefix, rest = body_str.split("{", 1)
                group_items = [item.strip() for item in rest.rstrip("}").split(",") if item.strip()]
                group_node = _FakeNode(
                    "namespace_use_group",
                    "{" + rest,
                    lineno,
                    [_make_php_use_clause(item, lineno) for item in group_items],
                )
                children.append(
                    _FakeNode(
                        "namespace_use_declaration",
                        line,
                        lineno,
                        [_FakeNode("namespace_name", prefix.strip(), lineno), group_node],
                        fields={"body": group_node},
                    )
                )
            else:
                children.append(_FakeNode("namespace_use_declaration", line, lineno, [_make_php_use_clause(body_str, lineno)]))
            continue

        matched_inc = False
        for kw in ("require_once", "include_once", "require", "include"):
            if line.startswith((f"{kw} ", f"{kw}(")) and line.endswith(";"):
                arg = line[len(kw) : -1].strip()
                children.append(_FakeNode(f"{kw}_expression", line, lineno, [_make_php_arg_node(arg, lineno)]))
                matched_inc = True
                break
        if matched_inc:
            continue

        for kw, ntype in (
            ("class ", "class_declaration"),
            ("interface ", "interface_declaration"),
            ("trait ", "trait_declaration"),
            ("enum ", "enum_declaration"),
        ):
            if line.startswith((kw, f"final {kw}", f"abstract {kw}")):
                after = line.split(kw, 1)[1]
                name = after.split("{")[0].split(":")[0].split(" ")[0].strip()
                c_node = _FakeNode(ntype, line, lineno, fields={"name": _FakeNode("name", name, lineno)})
                children.append(c_node)
                if opens > closes:
                    class_node = c_node
                    in_class_depth = brace_depth + opens - closes
                break
        else:
            if "function " in line:
                name = line.split("function ", 1)[1].split("(")[0].strip()
                if class_node is not None and brace_depth >= in_class_depth:
                    class_node.children.append(_FakeNode("method_declaration", line, lineno, fields={"name": _FakeNode("name", name, lineno)}))
                else:
                    children.append(_FakeNode("function_definition", line, lineno, fields={"name": _FakeNode("name", name, lineno)}))

        brace_depth += opens - closes
        if class_node is not None and brace_depth < in_class_depth:
            class_node = None
            in_class_depth = 0

    return _FakeNode("program", src, 1, children)


def _build_dart_ast(src: str) -> _FakeNode:
    """Minimal Dart AST matching probed dart grammar node shapes."""
    children: list[_FakeNode] = []
    brace_depth = 0

    for lineno, raw_line in enumerate(src.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue
        opens = line.count("{")
        closes = line.count("}")

        if line.startswith(("import ", "export ")):
            quote_part = line.split(None, 1)[1].rstrip(";").strip()
            uri_node = _FakeNode("uri", quote_part, lineno)
            inner_type = "library_import" if line.startswith("import ") else "library_export"
            cfg = _FakeNode("configurable_uri", quote_part, lineno, [uri_node])
            children.append(_FakeNode("import_or_export", line, lineno, [_FakeNode(inner_type, line, lineno, [cfg])]))
        elif line.startswith("part of "):
            children.append(_FakeNode("part_of_directive", line, lineno))
        elif line.startswith("part "):
            quote_part = line[len("part ") :].rstrip(";").strip()
            children.append(_FakeNode("part_directive", line, lineno, [_FakeNode("uri", quote_part, lineno)]))
        elif brace_depth == 0:
            if line.startswith("class "):
                name = line[len("class ") :].split("{")[0].split(" ")[0].strip()
                children.append(_FakeNode("class_definition", line, lineno, fields={"name": _FakeNode("identifier", name, lineno)}))
            elif line.startswith("mixin "):
                name = line[len("mixin ") :].split("{")[0].split(" ")[0].strip()
                children.append(_FakeNode("mixin_declaration", line, lineno, [_FakeNode("identifier", name, lineno)]))
            elif line.startswith("extension "):
                name = line[len("extension ") :].split(" on ")[0].split("{")[0].strip()
                children.append(_FakeNode("extension_declaration", line, lineno, fields={"name": _FakeNode("identifier", name, lineno)}))
            elif line.startswith("enum "):
                name = line[len("enum ") :].split("{")[0].split(" ")[0].strip()
                children.append(_FakeNode("enum_declaration", line, lineno, fields={"name": _FakeNode("identifier", name, lineno)}))
            elif "(" in line and not line.startswith(("return ", "if ", "for ")):
                sig = line.split("(", 1)[0].strip().split()
                if len(sig) >= 2:
                    children.append(
                        _FakeNode(
                            "function_signature",
                            line,
                            lineno,
                            [_FakeNode("function_body", "{}", lineno)],
                            fields={"name": _FakeNode("identifier", sig[-1], lineno)},
                        )
                    )

        brace_depth += opens - closes

    return _FakeNode("program", src, 1, children)


def _fake_obtain_parser(grammar: str) -> _FakeParser:
    builders = {
        "kotlin": _build_kotlin_ast,
        "php": _build_php_ast,
        "dart": _build_dart_ast,
    }
    if grammar not in builders:
        raise AssertionError(f"Unexpected grammar requested: {grammar}")
    return _FakeParser(builders[grammar])


# --- 1. Language Pack Lifecycle Tests ---


def test_new_language_catalog_and_extension_mappings() -> None:
    pack_ids = [p["id"] for p in PACK_CATALOG]
    assert pack_ids == ["python", "ts_js", "c_cpp", "java", "go", "rust", "csharp", "kotlin", "php", "dart"]

    kotlin_def = get_pack_def("kotlin")
    php_def = get_pack_def("php")
    dart_def = get_pack_def("dart")
    ts_js_def = get_pack_def("ts_js")
    assert kotlin_def is not None and kotlin_def["extensions"] == [".kt", ".kts"] and kotlin_def["grammars"] == ["kotlin"]
    assert php_def is not None and php_def["extensions"] == [".php"] and php_def["grammars"] == ["php"]
    assert dart_def is not None and dart_def["extensions"] == [".dart"] and dart_def["grammars"] == ["dart"]
    assert ts_js_def is not None
    assert ".vue" in ts_js_def["extensions"]
    assert ".svelte" in ts_js_def["extensions"]
    assert ts_js_def["grammars"] == ["typescript", "tsx", "javascript"]

    assert EXT_TO_SPEC[".kt"] == ("kotlin", "kotlin", "kotlin")
    assert EXT_TO_SPEC[".kts"] == ("kotlin", "kotlin", "kotlin")
    assert EXT_TO_SPEC[".php"] == ("php", "php", "php")
    assert EXT_TO_SPEC[".dart"] == ("dart", "dart", "dart")
    assert EXT_TO_SPEC[".vue"] == ("ts_js", "vue", "typescript")
    assert EXT_TO_SPEC[".svelte"] == ("ts_js", "svelte", "typescript")

    for ext in (".kt", ".kts", ".php", ".dart", ".vue", ".svelte"):
        assert ext not in SECONDARY_EXTENSIONS


def test_new_pack_size_bytes_selective_delete_and_api_updates(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    libs_dir = cache_dir / "libs"
    libs_dir.mkdir(parents=True)

    kt_bytes = b"K" * 1234
    php_bytes = b"P" * 2345
    dart_bytes = b"D" * 3456
    (libs_dir / "tree_sitter_kotlin.dll").write_bytes(kt_bytes)
    (libs_dir / "libtree_sitter_php.so").write_bytes(php_bytes)
    (libs_dir / "tree_sitter_dart.dll").write_bytes(dart_bytes)

    statuses = {s.id: s for s in list_packs(cache_dir)}
    assert statuses["kotlin"].installed is True and statuses["kotlin"].size_bytes == len(kt_bytes)
    assert statuses["php"].installed is True and statuses["php"].size_bytes == len(php_bytes)
    assert statuses["dart"].installed is True and statuses["dart"].size_bytes == len(dart_bytes)
    assert statuses["ts_js"].installed is False and statuses["ts_js"].size_bytes == 0

    # Delete ONLY php — kotlin and dart files stay intact
    evicted: list[tuple[str, list[str]]] = []
    del_php = delete_pack("php", cache_dir, on_evict=lambda pid, gs: evicted.append((pid, gs)))
    assert del_php.installed is False
    assert del_php.size_bytes == 0
    assert evicted == [("php", ["php"])]
    assert not (libs_dir / "libtree_sitter_php.so").exists()
    assert (libs_dir / "tree_sitter_kotlin.dll").exists()
    assert (libs_dir / "tree_sitter_dart.dll").exists()
    assert is_pack_installed("kotlin", cache_dir) is True
    assert is_pack_installed("dart", cache_dir) is True

    # Verify /api/languages reflects install/delete state and exact sizes
    db = OrbiDB(tmp_path / "api_lang.db")
    app = create_app(db=db, vault=MemoryKeyVault(), cache_dir=cache_dir)
    origin = {"Origin": "http://127.0.0.1:5173"}

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        api_packs = {p["id"]: p for p in client.get("/api/languages").json()}
        assert len(api_packs) == 10
        assert api_packs["kotlin"]["installed"] is True and api_packs["kotlin"]["size_bytes"] == len(kt_bytes)
        assert api_packs["php"]["installed"] is False and api_packs["php"]["size_bytes"] == 0
        assert api_packs["dart"]["installed"] is True and api_packs["dart"]["size_bytes"] == len(dart_bytes)

        r_del = client.delete("/api/languages/kotlin", headers=origin)
        assert r_del.status_code == 200
        del_json = r_del.json()
        assert del_json["installed"] is False and del_json["size_bytes"] == 0

        api_after = {p["id"]: p for p in client.get("/api/languages").json()}
        assert api_after["kotlin"]["installed"] is False and api_after["kotlin"]["size_bytes"] == 0
        assert api_after["dart"]["installed"] is True and api_after["dart"]["size_bytes"] == len(dart_bytes)

        # Verify install endpoint updates status and exact size_bytes (mocking tslp.download)
        new_kt_bytes = b"N" * 4096

        def fake_dl(names: list[str]) -> None:
            assert names == ["kotlin"]
            (libs_dir / "tree_sitter_kotlin.dll").write_bytes(new_kt_bytes)

        with (
            patch("tree_sitter_language_pack.configure"),
            patch("tree_sitter_language_pack.download", side_effect=fake_dl),
        ):
            r_inst = client.post("/api/languages/kotlin/install", headers=origin)
        assert r_inst.status_code == 200
        inst_json = r_inst.json()
        assert inst_json["installed"] is True and inst_json["size_bytes"] == len(new_kt_bytes)

        # Confirm install_pack passes list[str] for php and dart as well
        for pid in ("php", "dart"):
            with (
                patch("tree_sitter_language_pack.configure"),
                patch("tree_sitter_language_pack.download") as mock_dl,
            ):
                install_pack(pid, cache_dir)
                mock_dl.assert_called_once_with([pid])


def test_uninstalled_new_packs_degrade_gracefully_with_zero_network(tmp_path: Path) -> None:
    cache_dir = tmp_path / "empty_cache"
    cache_dir.mkdir()

    repo = tmp_path / "uninstalled_repo"
    repo.mkdir()
    (repo / "App.kt").write_text("package com.example\nclass App {}\n", encoding="utf-8")
    (repo / "build.kts").write_text("println(1)\n", encoding="utf-8")
    (repo / "index.php").write_text("<?php\nclass Index {}\n", encoding="utf-8")
    (repo / "main.dart").write_text("void main() {}\n", encoding="utf-8")
    (repo / "Widget.vue").write_text('<template><div/></template>\n<script setup lang="ts">\nconst x = 1\n</script>\n', encoding="utf-8")
    (repo / "Panel.svelte").write_text('<script lang="ts">\nconst y = 2\n</script>\n<div/>\n', encoding="utf-8")

    with (
        patch("tree_sitter_language_pack.get_language", side_effect=RuntimeError("no network")),
        patch("tree_sitter_language_pack.download", side_effect=RuntimeError("no download")),
    ):
        scan = scan_repository(_make_repo_ctx(repo), cache_dir=cache_dir)

    assert scan.missing_packs == ["dart", "kotlin", "php", "ts_js"]
    assert len(scan.files) == 6
    for f in scan.files:
        assert f.symbols == []
        assert f.imports == []

    # Partial ts_js cache: only javascript installed -> <script lang="ts"> marks ts_js missing without error
    partial_cache = tmp_path / "partial_cache"
    (partial_cache / "libs").mkdir(parents=True)
    (partial_cache / "libs" / "tree_sitter_javascript_orchard.dll").write_bytes(b"js")
    vue_only = tmp_path / "vue_only"
    vue_only.mkdir()
    (vue_only / "Empty.vue").write_text("<template><div>only markup</div></template>\n", encoding="utf-8")
    (vue_only / "Typed.vue").write_text('<script lang="ts">\nconst a = 1\n</script>\n', encoding="utf-8")
    with patch("tree_sitter_language_pack.get_language", side_effect=RuntimeError("no network")):
        partial_scan = scan_repository(_make_repo_ctx(vue_only), cache_dir=partial_cache)
    assert partial_scan.missing_packs == ["ts_js"]

    # SSE warning mentions Kotlin, PHP, Dart
    db = OrbiDB(tmp_path / "sse_new.db")
    app = create_app(db=db, vault=MemoryKeyVault(), cache_dir=cache_dir)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        r_scan = client.post(
            "/api/scans",
            json={"source_type": "local", "target": str(repo), "use_ai": False},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert r_scan.status_code == 202
        job_id = r_scan.json()["job_id"]
        complete_ev = None
        with client.stream("GET", f"/api/scans/{job_id}/events") as resp:
            for line in resp.iter_lines():
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    if ev.get("event") in ("complete", "error"):
                        complete_ev = ev
                        break
    assert complete_ev is not None and complete_ev["event"] == "complete"
    warnings_text = " ".join(complete_ev.get("warnings", []))
    for label in ("Dart", "Kotlin", "PHP", "TypeScript / JavaScript"):
        assert label in warnings_text


# --- 2. Kotlin Extraction, Wildcard/Alias Resolution, and c_tests Isolation ---


def test_kotlin_extraction_edges_and_test_isolation(tmp_path: Path) -> None:
    cache_dir = tmp_path / "kt_cache"
    (cache_dir / "libs").mkdir(parents=True)
    (cache_dir / "libs" / "tree_sitter_kotlin.dll").write_bytes(b"kt")

    repo = tmp_path / "kt_repo"
    api_dir = repo / "src" / "main" / "kotlin" / "com" / "example" / "api"
    auth_dir = repo / "src" / "main" / "kotlin" / "com" / "example" / "auth"
    models_dir = repo / "src" / "main" / "kotlin" / "com" / "example" / "models"
    custom_dir = repo / "src" / "main" / "kotlin" / "other"
    test_dir = repo / "src" / "test" / "kotlin" / "com" / "example" / "auth"
    for d in (api_dir, auth_dir, models_dir, custom_dir, test_dir):
        d.mkdir(parents=True)

    controller_src = "\n".join(
        [
            "package com.example.api",
            "",
            "import com.example.auth.TokenService",
            "import com.example.auth.SessionHelper as SH",
            "import com.example.models.*",
            "",
            "class AuthController {",
            "    fun login() {}",
            "}",
            "fun bootstrap() {}",
        ]
    ) + "\n"
    token_src = "\n".join(
        [
            "package com.example.auth",
            "",
            "class TokenService {",
            "    fun issue() {}",
            "}",
            "object TokenDefaults {",
            "}",
            "interface Verifier {",
            "}",
            "enum class Role {",
            "    ADMIN",
            "}",
        ]
    ) + "\n"
    helper_src = "package com.example.auth\nclass SessionHelper {}\n"
    model_src = "package com.example.models\ndata class User {}\n"
    ns_match_src = "package com.example.models\nclass Session {}\n"
    test_src = "package com.example.auth\nimport com.example.auth.TokenService\nclass TokenServiceTest {}\n"
    spec_src = "package com.example.auth\nclass AuthSpec {}\n"
    tests_src = "package com.example.auth\nclass UserTests {}\n"
    script_src = "import com.example.auth.TokenService\nfun configure() {}\n"

    (api_dir / "AuthController.kt").write_text(controller_src, encoding="utf-8")
    (auth_dir / "TokenService.kt").write_text(token_src, encoding="utf-8")
    (auth_dir / "SessionHelper.kt").write_text(helper_src, encoding="utf-8")
    (models_dir / "User.kt").write_text(model_src, encoding="utf-8")
    (custom_dir / "CustomSession.kt").write_text(ns_match_src, encoding="utf-8")
    (auth_dir / "TokenServiceTest.kt").write_text(test_src, encoding="utf-8")
    (auth_dir / "AuthSpec.kt").write_text(spec_src, encoding="utf-8")
    (test_dir / "UserTests.kt").write_text(tests_src, encoding="utf-8")
    (repo / "build.gradle.kts").write_text(script_src, encoding="utf-8")

    # Add 16 top-level functions in one file to verify 15-symbol cap
    many_funcs = "package com.example.models\n" + "\n".join(f"fun fn{i}() {{}}" for i in range(18)) + "\n"
    (models_dir / "Many.kt").write_text(many_funcs, encoding="utf-8")

    clear_parser_cache()
    with patch("orbi.scanner._obtain_parser", side_effect=_fake_obtain_parser):
        scan = scan_repository(_make_repo_ctx(repo, "kt_repo"), cache_dir=cache_dir)

    assert scan.missing_packs == []
    by_path = {f.rel_path: f for f in scan.files}
    ctrl = by_path["src/main/kotlin/com/example/api/AuthController.kt"]
    assert ctrl.language == "kotlin"
    assert ctrl.namespace == "com.example.api"
    assert [(s.kind, s.name, s.line) for s in ctrl.symbols] == [
        ("class", "AuthController", 7),
        ("method", "login", 8),
        ("function", "bootstrap", 10),
    ]
    assert [(i.module, i.line) for i in ctrl.imports] == [
        ("com.example.auth.TokenService", 3),
        ("com.example.auth.SessionHelper", 4),
        ("com.example.models.*", 5),
    ]
    token_file = by_path["src/main/kotlin/com/example/auth/TokenService.kt"]
    assert [(s.kind, s.name, s.line) for s in token_file.symbols] == [
        ("class", "TokenService", 3),
        ("method", "issue", 4),
        ("class", "TokenDefaults", 6),
        ("class", "Verifier", 8),
        ("class", "Role", 10),
    ]
    assert len(by_path["src/main/kotlin/com/example/models/Many.kt"].symbols) == 15

    session, _ = build_render_session(scan)
    assert validate_session(session) == []
    node_map = {n.id: n for n in session.nodes}
    for t_path in (
        "src/main/kotlin/com/example/auth/TokenServiceTest.kt",
        "src/main/kotlin/com/example/auth/AuthSpec.kt",
        "src/test/kotlin/com/example/auth/UserTests.kt",
    ):
        assert is_test_file(t_path) is True
        assert node_map[t_path].container_id == "c_tests"

    lld_edges = {(e.source, e.target): [ev.line for ev in e.evidence] for e in session.edges if e.scope == "lld"}
    assert lld_edges[("src/main/kotlin/com/example/api/AuthController.kt", "src/main/kotlin/com/example/auth/TokenService.kt")] == [3]
    assert lld_edges[("src/main/kotlin/com/example/api/AuthController.kt", "src/main/kotlin/com/example/auth/SessionHelper.kt")] == [4]
    # Wildcard matches directory suffix AND namespace match in another directory
    assert lld_edges[("src/main/kotlin/com/example/api/AuthController.kt", "src/main/kotlin/com/example/models/User.kt")] == [5]
    assert lld_edges[("src/main/kotlin/com/example/api/AuthController.kt", "src/main/kotlin/other/CustomSession.kt")] == [5]
    assert lld_edges[("build.gradle.kts", "src/main/kotlin/com/example/auth/TokenService.kt")] == [1]
    assert all(node_map[src].container_id != "c_tests" and node_map[tgt].container_id != "c_tests" for src, tgt in lld_edges)

    # Direct resolver check for .kts target
    assert (
        resolve_import_target(
            "app/Main.kt",
            RawImport(module="scripts.Setup", line=1, is_relative=False),
            "kotlin",
            {"src/scripts/Setup.kts"},
        )
        == "src/scripts/Setup.kts"
    )
    assert extract_namespace("kotlin", _build_kotlin_ast(token_src)) == "com.example.auth"


# --- 3. PHP Extraction, PSR-4 / Grouped Use / Static Require, and c_tests Isolation ---


def test_php_extraction_edges_and_test_isolation(tmp_path: Path) -> None:
    cache_dir = tmp_path / "php_cache"
    (cache_dir / "libs").mkdir(parents=True)
    (cache_dir / "libs" / "tree_sitter_php.dll").write_bytes(b"php")

    repo = tmp_path / "php_repo"
    ctrl_dir = repo / "app" / "Controllers"
    svc_dir = repo / "app" / "Services"
    mod_dir = repo / "app" / "Models"
    tests_dir = repo / "tests"
    for d in (ctrl_dir, svc_dir, mod_dir, tests_dir):
        d.mkdir(parents=True)

    controller_src = "\n".join(
        [
            "<?php",
            "namespace App\\Controllers;",
            "",
            "use App\\Services\\UserService;",
            "use App\\Services\\AuthService as Auth;",
            "use App\\Models\\{User, Post as PostModel};",
            "require_once __DIR__ . '/helper.php';",
            "require_once('bootstrap.php');",
            'include "config.php";',
            "require $dynamicPath;",
            'include "dir/$var.php";',
            "",
            "class UserController {",
            "    public function index() {}",
            "}",
            "function helper_fn() {}",
        ]
    ) + "\n"
    user_svc_src = "\n".join(
        [
            "<?php",
            "namespace App\\Services;",
            "class UserService {}",
            "interface ServiceContract {}",
            "trait HasAudit {}",
            "enum Status {}",
        ]
    ) + "\n"
    auth_svc_src = "<?php\nnamespace App\\Services;\nclass AuthService {}\n"
    user_mod_src = "<?php\nnamespace App\\Models;\nclass User {}\n"
    post_mod_src = "<?php\nnamespace App\\Models;\nclass Post {}\n"
    helper_src = "<?php\nfunction load_helper() {}\n"
    bootstrap_src = "<?php\nfunction boot() {}\n"
    config_src = "<?php\nfunction cfg() {}\n"
    test_src = "<?php\nuse App\\Services\\UserService;\nclass UserServiceTest {}\n"

    (ctrl_dir / "UserController.php").write_text(controller_src, encoding="utf-8")
    (ctrl_dir / "helper.php").write_text(helper_src, encoding="utf-8")
    (ctrl_dir / "bootstrap.php").write_text(bootstrap_src, encoding="utf-8")
    (ctrl_dir / "config.php").write_text(config_src, encoding="utf-8")
    (svc_dir / "UserService.php").write_text(user_svc_src, encoding="utf-8")
    (svc_dir / "AuthService.php").write_text(auth_svc_src, encoding="utf-8")
    (mod_dir / "User.php").write_text(user_mod_src, encoding="utf-8")
    (mod_dir / "Post.php").write_text(post_mod_src, encoding="utf-8")
    (svc_dir / "UserServiceTest.php").write_text(test_src, encoding="utf-8")
    (tests_dir / "Smoke.php").write_text("<?php\nclass Smoke {}\n", encoding="utf-8")

    clear_parser_cache()
    with patch("orbi.scanner._obtain_parser", side_effect=_fake_obtain_parser):
        scan = scan_repository(_make_repo_ctx(repo, "php_repo"), cache_dir=cache_dir)

    assert scan.missing_packs == []
    by_path = {f.rel_path: f for f in scan.files}
    ctrl = by_path["app/Controllers/UserController.php"]
    assert ctrl.language == "php"
    assert ctrl.namespace == "App\\Controllers"
    assert [(s.kind, s.name, s.line) for s in ctrl.symbols] == [
        ("class", "UserController", 13),
        ("method", "index", 14),
        ("function", "helper_fn", 16),
    ]
    assert [(i.module, i.line, i.is_relative) for i in ctrl.imports] == [
        ("App\\Services\\UserService", 4, False),
        ("App\\Services\\AuthService", 5, False),
        ("App\\Models\\User", 6, False),
        ("App\\Models\\Post", 6, False),
        ("helper.php", 7, True),
        ("bootstrap.php", 8, True),
        ("config.php", 9, True),
    ]
    svc = by_path["app/Services/UserService.php"]
    assert [(s.kind, s.name, s.line) for s in svc.symbols] == [
        ("class", "UserService", 3),
        ("class", "ServiceContract", 4),
        ("class", "HasAudit", 5),
        ("class", "Status", 6),
    ]

    session, _ = build_render_session(scan)
    assert validate_session(session) == []
    node_map = {n.id: n for n in session.nodes}
    assert node_map["app/Services/UserServiceTest.php"].container_id == "c_tests"
    assert node_map["tests/Smoke.php"].container_id == "c_tests"

    lld_edges = {(e.source, e.target): [ev.line for ev in e.evidence] for e in session.edges if e.scope == "lld"}
    src_id = "app/Controllers/UserController.php"
    assert lld_edges[(src_id, "app/Services/UserService.php")] == [4]
    assert lld_edges[(src_id, "app/Services/AuthService.php")] == [5]
    assert lld_edges[(src_id, "app/Models/User.php")] == [6]
    assert lld_edges[(src_id, "app/Models/Post.php")] == [6]
    assert lld_edges[(src_id, "app/Controllers/helper.php")] == [7]
    assert lld_edges[(src_id, "app/Controllers/bootstrap.php")] == [8]
    assert lld_edges[(src_id, "app/Controllers/config.php")] == [9]
    assert all(node_map[s].container_id != "c_tests" and node_map[t].container_id != "c_tests" for s, t in lld_edges)

    # Direct PHP AST check for empty/dynamic require ignored
    syms, imps = extract_ast("php", _build_php_ast("<?php\nrequire $x;\n"), b"")
    assert syms == [] and imps == []
    assert extract_namespace("php", _build_php_ast(user_svc_src)) == "App\\Services"


# --- 4. Dart Extraction, pubspec.yaml Package Resolution, and c_tests Isolation ---


def test_dart_extraction_pubspec_edges_and_test_isolation(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dart_cache"
    (cache_dir / "libs").mkdir(parents=True)
    (cache_dir / "libs" / "tree_sitter_dart.dll").write_bytes(b"dart")

    repo = tmp_path / "dart_repo"
    (repo / "lib" / "parts").mkdir(parents=True)
    (repo / "test").mkdir(parents=True)
    (repo / "integration_test").mkdir(parents=True)

    (repo / "pubspec.yaml").write_text("name: 'myapp' # sample app\nversion: 1.0.0\n", encoding="utf-8")
    main_src = "\n".join(
        [
            "import 'dart:core';",
            "import 'package:http/http.dart';",
            "import 'package:myapp/service.dart';",
            "import './helper.dart';",
            "export 'package:myapp/helper.dart';",
            "part 'parts/part_a.dart';",
            "",
            "class MyApp {",
            "}",
            "mixin Loggable {",
            "}",
            "extension StrExt on String {",
            "}",
            "enum Mode {",
            "  fast",
            "}",
            "void main() {",
            "}",
        ]
    ) + "\n"
    service_src = "class ApiService {}\n"
    helper_src = "String formatName() {\n  return '';\n}\n"
    part_src = "part of '../main.dart';\nclass PartWidget {}\n"
    test_src = "import 'package:myapp/service.dart';\nvoid main() {}\n"

    (repo / "lib" / "main.dart").write_text(main_src, encoding="utf-8")
    (repo / "lib" / "service.dart").write_text(service_src, encoding="utf-8")
    (repo / "lib" / "helper.dart").write_text(helper_src, encoding="utf-8")
    (repo / "lib" / "parts" / "part_a.dart").write_text(part_src, encoding="utf-8")
    (repo / "test" / "service_test.dart").write_text(test_src, encoding="utf-8")
    (repo / "integration_test" / "app_test.dart").write_text(test_src, encoding="utf-8")

    clear_parser_cache()
    with patch("orbi.scanner._obtain_parser", side_effect=_fake_obtain_parser):
        scan = scan_repository(_make_repo_ctx(repo, "dart_repo"), cache_dir=cache_dir)

    assert scan.missing_packs == []
    by_path = {f.rel_path: f for f in scan.files}
    main_f = by_path["lib/main.dart"]
    assert main_f.language == "dart"
    assert [(s.kind, s.name, s.line) for s in main_f.symbols] == [
        ("class", "MyApp", 8),
        ("class", "Loggable", 10),
        ("class", "StrExt", 12),
        ("class", "Mode", 14),
        ("function", "main", 17),
    ]
    assert [(i.module, i.line, i.is_relative) for i in main_f.imports] == [
        ("package:http/http.dart", 2, False),
        ("package:myapp/service.dart", 3, False),
        ("./helper.dart", 4, True),
        ("package:myapp/helper.dart", 5, False),
        ("parts/part_a.dart", 6, True),
    ]
    # part of directive must be skipped
    assert by_path["lib/parts/part_a.dart"].imports == []

    session, _ = build_render_session(scan)
    assert validate_session(session) == []
    node_map = {n.id: n for n in session.nodes}
    assert node_map["test/service_test.dart"].container_id == "c_tests"
    assert node_map["integration_test/app_test.dart"].container_id == "c_tests"

    lld_edges = {(e.source, e.target): [ev.line for ev in e.evidence] for e in session.edges if e.scope == "lld"}
    assert lld_edges[("lib/main.dart", "lib/service.dart")] == [3]
    assert lld_edges[("lib/main.dart", "lib/helper.dart")] == [4, 5]
    assert lld_edges[("lib/main.dart", "lib/parts/part_a.dart")] == [6]
    assert len(lld_edges) == 3

    # Direct resolver checks for dart:core and external package rejection
    assert (
        resolve_import_target(
            "lib/main.dart",
            RawImport(module="dart:async", line=1, is_relative=False),
            "dart",
            {"lib/async.dart"},
            dart_package_name="myapp",
        )
        is None
    )
    assert (
        resolve_import_target(
            "lib/main.dart",
            RawImport(module="package:other_pkg/service.dart", line=1, is_relative=False),
            "dart",
            {"lib/service.dart"},
            dart_package_name="myapp",
        )
        is None
    )


# --- 5. Vue & Svelte SFC Extraction (Real Tree-sitter via pre-cached ts_js grammars) ---


def test_extract_sfc_scripts_edge_cases() -> None:
    sfc = "\n".join(
        [
            "<!--",
            '<script lang="ts">import ghost from "./ghost";</script>',
            "-->",
            "<template>",
            "  <div>hello</div>",
            "</template>",
            '<script src="./external.js" />',
            "<script></script>",
            '<script lang="ts" data-expr="a>b">',
            "export const FIRST = 1;",
            "</script>",
            "<script setup lang='tsx'>",
            "export const SECOND = 2;",
            "</script>",
            "<script>",
            "export const THIRD = 3;",
            "</script>",
        ]
    )
    blocks = extract_sfc_scripts(sfc)
    assert len(blocks) == 3
    assert (blocks[0][0], blocks[0][2]) == ("typescript", 8)
    assert "FIRST" in blocks[0][1]
    assert (blocks[1][0], blocks[1][2]) == ("tsx", 11)
    assert "SECOND" in blocks[1][1]
    assert (blocks[2][0], blocks[2][2]) == ("javascript", 14)
    assert "THIRD" in blocks[2][1]


def test_vue_and_svelte_real_treesitter_offsets_and_edges(tmp_path: Path) -> None:
    assert is_pack_installed("ts_js", DEFAULT_CACHE_DIR), "ts_js grammar cache must be installed"

    repo = tmp_path / "sfc_repo"
    (repo / "src" / "views").mkdir(parents=True)
    (repo / "src" / "components" / "__tests__").mkdir(parents=True)
    (repo / "src" / "utils").mkdir(parents=True)

    dashboard_vue = "\n".join(
        [
            "<!-- Dashboard header comment",
            "     multiline comment -->",
            "<template>",
            '  <section class="dash">',
            "    <Card />",
            "  </section>",
            "</template>",
            "",
            '<script setup lang="ts">',
            "import { computeTotal } from './helpers';",
            "import Card from '../components/Card.vue';",
            "import { formatMetric } from '@/utils/format';",
            "",
            "const total = computeTotal(1, 2);",
            "function renderDashboard() {",
            "  return formatMetric(total);",
            "}",
            "</script>",
        ]
    ) + "\n"

    card_vue = "\n".join(
        [
            "<template>",
            "  <article>",
            "    <h2>{{ title }}</h2>",
            "  </article>",
            "</template>",
            "",
            '<script lang="ts">',
            "import type { CardType } from './cardTypes';",
            "export interface CardProps {",
            "  title: string;",
            "  kind: CardType;",
            "}",
            "export const CARD_VERSION = 1;",
            "</script>",
            "",
            "<!-- gap between script blocks -->",
            '<script setup lang="ts">',
            "import { cardLabel } from './cardMeta';",
            "function formatCard(name: string) {",
            "  return cardLabel(name);",
            "}",
            "</script>",
        ]
    ) + "\n"

    legacy_vue = "\n".join(
        [
            "<template><div>legacy</div></template>",
            "<script>",
            "import { bannerText } from './bannerHelper';",
            "export function makeBanner() { return bannerText(); }",
            "</script>",
        ]
    ) + "\n"

    chart_svelte = "\n".join(
        [
            "<!-- chart markup above script -->",
            "<div class='chart'>",
            "  <Legend />",
            "  <canvas></canvas>",
            "  <p>status</p>",
            "  <span>ok</span>",
            "</div>",
            "",
            '<script lang="ts">',
            "import { loadSeries } from './chartData';",
            "import Legend from './Legend.svelte';",
            "",
            "interface ChartState {",
            "  ready: boolean;",
            "}",
            "function renderChart(state: ChartState) {",
            "  return state.ready ? loadSeries() : [];",
            "}",
            "</script>",
        ]
    ) + "\n"

    legend_svelte = "\n".join(
        [
            "<ul><li>series</li></ul>",
            "<script lang='ts'>",
            "export function legendTitle() { return 'Legend'; }",
            "</script>",
        ]
    ) + "\n"

    (repo / "src" / "views" / "DashboardView.vue").write_text(dashboard_vue, encoding="utf-8", newline="\n")
    (repo / "src" / "views" / "helpers.ts").write_text("export function computeTotal(a: number, b: number) { return a + b; }\n", encoding="utf-8", newline="\n")
    (repo / "src" / "utils" / "format.ts").write_text("export function formatMetric(n: number) { return String(n); }\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "Card.vue").write_text(card_vue, encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "cardTypes.ts").write_text("export type CardType = 'a' | 'b';\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "cardMeta.ts").write_text("export function cardLabel(s: string) { return s; }\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "LegacyBanner.vue").write_text(legacy_vue, encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "bannerHelper.ts").write_text("export function bannerText() { return 'hi'; }\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "ChartPanel.svelte").write_text(chart_svelte, encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "chartData.ts").write_text("export function loadSeries() { return [1, 2]; }\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "Legend.svelte").write_text(legend_svelte, encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "Card.test.ts").write_text("import Card from './Card.vue';\nvoid Card;\n", encoding="utf-8", newline="\n")
    (repo / "src" / "components" / "__tests__" / "Legend.spec.ts").write_text("import Legend from '../Legend.svelte';\nvoid Legend;\n", encoding="utf-8", newline="\n")

    clear_parser_cache()
    scan = scan_repository(_make_repo_ctx(repo, "sfc_repo"), cache_dir=DEFAULT_CACHE_DIR)
    assert scan.missing_packs == []

    by_path = {f.rel_path: f for f in scan.files}
    dash = by_path["src/views/DashboardView.vue"]
    card = by_path["src/components/Card.vue"]
    legacy = by_path["src/components/LegacyBanner.vue"]
    chart = by_path["src/components/ChartPanel.svelte"]

    assert dash.language == "vue"
    assert dash.line_count == len(dashboard_vue.splitlines())
    assert dash.sha256 == hashlib.sha256(dashboard_vue.encode("utf-8")).hexdigest()
    assert card.language == "vue"
    assert card.line_count == len(card_vue.splitlines())
    assert legacy.language == "vue"
    assert chart.language == "svelte"
    assert chart.line_count == len(chart_svelte.splitlines())
    assert chart.sha256 == hashlib.sha256(chart_svelte.encode("utf-8")).hexdigest()

    # Exact 1-based symbol lines reflecting lines ABOVE <script>
    dash_syms = {s.name: s.line for s in dash.symbols}
    assert dash_syms["total"] == _line_of(dashboard_vue, "const total")
    assert dash_syms["renderDashboard"] == _line_of(dashboard_vue, "function renderDashboard")

    # Multi-block Vue SFC extracts symbols from BOTH <script> and <script setup lang="ts">
    card_syms = {s.name: s.line for s in card.symbols}
    assert card_syms["CardProps"] == _line_of(card_vue, "export interface CardProps")
    assert card_syms["CARD_VERSION"] == _line_of(card_vue, "export const CARD_VERSION")
    assert card_syms["formatCard"] == _line_of(card_vue, "function formatCard")

    legacy_syms = {s.name: s.line for s in legacy.symbols}
    assert legacy_syms["makeBanner"] == _line_of(legacy_vue, "export function makeBanner")

    chart_syms = {s.name: s.line for s in chart.symbols}
    assert chart_syms["ChartState"] == _line_of(chart_svelte, "interface ChartState")
    assert chart_syms["renderChart"] == _line_of(chart_svelte, "function renderChart")

    # Build session & verify Verified edges + exact 1-based evidence line numbers + test isolation
    session, _ = build_render_session(scan)
    assert validate_session(session) == []
    node_map = {n.id: n for n in session.nodes}
    assert node_map["src/components/Card.test.ts"].container_id == "c_tests"
    assert node_map["src/components/__tests__/Legend.spec.ts"].container_id == "c_tests"

    lld_edges = {(e.source, e.target): [ev.line for ev in e.evidence] for e in session.edges if e.scope == "lld"}
    assert lld_edges[("src/views/DashboardView.vue", "src/views/helpers.ts")] == [_line_of(dashboard_vue, "./helpers")]
    assert lld_edges[("src/views/DashboardView.vue", "src/components/Card.vue")] == [_line_of(dashboard_vue, "../components/Card.vue")]
    assert lld_edges[("src/views/DashboardView.vue", "src/utils/format.ts")] == [_line_of(dashboard_vue, "@/utils/format")]
    assert lld_edges[("src/components/Card.vue", "src/components/cardTypes.ts")] == [_line_of(card_vue, "./cardTypes")]
    assert lld_edges[("src/components/Card.vue", "src/components/cardMeta.ts")] == [_line_of(card_vue, "./cardMeta")]
    assert lld_edges[("src/components/LegacyBanner.vue", "src/components/bannerHelper.ts")] == [_line_of(legacy_vue, "./bannerHelper")]
    assert lld_edges[("src/components/ChartPanel.svelte", "src/components/chartData.ts")] == [_line_of(chart_svelte, "./chartData")]
    assert lld_edges[("src/components/ChartPanel.svelte", "src/components/Legend.svelte")] == [_line_of(chart_svelte, "./Legend.svelte")]
