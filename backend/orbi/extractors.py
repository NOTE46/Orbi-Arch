"""Multi-language AST symbol and import extraction using Tree-sitter."""

from __future__ import annotations

import re

from tree_sitter import Node

from orbi.schema import CodeSymbol, RawImport

_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_SFC_SCRIPT_RE = re.compile(
    r"""<script\b((?:"[^"]*"|'[^']*'|[^>"'])*?)(?<!/)>([\s\S]*?)</script\s*>""",
    re.IGNORECASE,
)
_SCRIPT_LANG_RE = re.compile(
    r"""\blang\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""",
    re.IGNORECASE,
)


def extract_sfc_scripts(text: str) -> list[tuple[str, str, int]]:
    """Extract <script> blocks from Vue/Svelte SFC text as (grammar, code, 0-based line_offset)."""
    masked = _HTML_COMMENT_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    blocks: list[tuple[str, str, int]] = []
    for m in _SFC_SCRIPT_RE.finditer(masked):
        attrs, code = m.group(1), m.group(2)
        if not code.strip():
            continue
        lang_m = _SCRIPT_LANG_RE.search(attrs)
        lang_val = (lang_m.group(1) or lang_m.group(2) or lang_m.group(3) or "").strip().lower() if lang_m else ""
        if lang_val == "tsx":
            grammar = "tsx"
        elif lang_val in ("ts", "typescript"):
            grammar = "typescript"
        else:
            grammar = "javascript"
        line_offset = text.count("\n", 0, m.start(2))
        blocks.append((grammar, code, line_offset))
    return blocks


def _clean_str(raw: str) -> str:
    s = raw.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    return s[1:-1] if (s.startswith("<") and s.endswith(">")) else s


def _add_sym(symbols: list[CodeSymbol], kind: str, name: str, line: int) -> None:
    if len(symbols) < 15 and name:
        symbols.append(CodeSymbol(kind=kind, name=name, line=line, summary=f"{kind} {name}"))


def _fld(node: Node, field: str) -> str:
    ch = node.child_by_field_name(field)
    return ch.text.decode("utf-8") if ch else ""


def _extract_py(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[tuple[Node, bool]] = [(root, False)]
    while stack:
        node, in_class = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "import_statement":
            for ch in node.children:
                if ch.type == "dotted_name":
                    imports.append(RawImport(module=ch.text.decode("utf-8"), line=line, is_relative=False))
                elif ch.type == "aliased_import":
                    n = _fld(ch, "name")
                    if n:
                        imports.append(RawImport(module=n, line=line, is_relative=False))
            continue
        if ntype == "import_from_statement":
            s = _fld(node, "module_name")
            if not s:
                continue
            is_rel = s.startswith(".")
            imported_names: list[str] = []
            for ch in node.children_by_field_name("name"):
                if ch.type == "dotted_name":
                    n = ch.text.decode("utf-8")
                    if n:
                        imported_names.append(n)
                elif ch.type == "aliased_import":
                    n = _fld(ch, "name")
                    if n:
                        imported_names.append(n)
            if imported_names:
                for imp_name in imported_names:
                    combined = f"{s}{imp_name}" if s.endswith(".") else f"{s}.{imp_name}"
                    imports.append(RawImport(module=combined, line=line, is_relative=is_rel))
            else:
                imports.append(RawImport(module=s, line=line, is_relative=is_rel))
            continue
        if ntype == "class_definition":
            _add_sym(symbols, "class", _fld(node, "name"), line)
            body = node.child_by_field_name("body")
            if body:
                for ch in reversed(body.children):
                    stack.append((ch, True))
            continue
        if ntype == "function_definition":
            _add_sym(symbols, "method" if in_class else "function", _fld(node, "name"), line)
            continue
        if not in_class and ntype == "assignment":
            left_node = node.child_by_field_name("left")
            if left_node and left_node.type == "identifier" and left_node.text.decode("utf-8").isupper() and len(left_node.text.decode("utf-8")) > 1:
                _add_sym(symbols, "const", left_node.text.decode("utf-8"), line)
            continue
        for ch in reversed(node.children):
            stack.append((ch, in_class))
    return symbols, imports


def _extract_js_ts(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype in ("import_statement", "export_statement"):
            src = _fld(node, "source")
            if src:
                s = _clean_str(src)
                imports.append(RawImport(module=s, line=line, is_relative=s.startswith(".")))
            if ntype == "import_statement":
                continue
        if ntype == "call_expression":
            fn, args = node.child_by_field_name("function"), node.child_by_field_name("arguments")
            if fn and fn.text.decode("utf-8") == "require" and args:
                for c in args.children:
                    if c.type == "string":
                        s = _clean_str(c.text.decode("utf-8"))
                        imports.append(RawImport(module=s, line=line, is_relative=s.startswith(".")))
        if ntype == "class_declaration":
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "function_declaration":
            _add_sym(symbols, "function", _fld(node, "name"), line)
        elif ntype == "method_definition":
            _add_sym(symbols, "method", _fld(node, "name"), line)
        elif ntype in ("interface_declaration", "type_alias_declaration"):
            _add_sym(symbols, "const", _fld(node, "name"), line)
        elif ntype == "lexical_declaration":
            for ch in node.children:
                if ch.type == "variable_declarator":
                    _add_sym(symbols, "const", _fld(ch, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _extract_c_cpp(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "preproc_include":
            raw = _fld(node, "path").strip()
            if raw:
                imports.append(RawImport(module=_clean_str(raw), line=line, is_relative=raw.startswith('"')))
            continue
        if ntype in ("struct_specifier", "class_specifier"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "function_definition":
            d = node.child_by_field_name("declarator")
            while d and d.type in ("pointer_declarator", "reference_declarator"):
                d = d.child_by_field_name("declarator") or (d.children[-1] if d.children else None)
            if d and d.type == "function_declarator":
                _add_sym(symbols, "function", _fld(d, "declarator"), line)
        elif ntype == "preproc_def":
            _add_sym(symbols, "const", _fld(node, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _extract_java(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "import_declaration":
            for ch in node.children:
                if ch.type in ("scoped_identifier", "identifier"):
                    imports.append(RawImport(module=ch.text.decode("utf-8"), line=line, is_relative=False))
            continue
        if ntype in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "method_declaration":
            _add_sym(symbols, "method", _fld(node, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _extract_go(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "import_spec":
            p = _fld(node, "path")
            if p:
                s = _clean_str(p)
                imports.append(RawImport(module=s, line=line, is_relative=s.startswith(".")))
        elif ntype in ("function_declaration", "method_declaration"):
            _add_sym(symbols, "method" if ntype == "method_declaration" else "function", _fld(node, "name"), line)
        elif ntype == "type_spec":
            _add_sym(symbols, "class", _fld(node, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _extract_rust(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "mod_item":
            n = _fld(node, "name")
            if n and not node.child_by_field_name("body"):
                imports.append(RawImport(module=n, line=line, is_relative=True))
        elif ntype == "use_declaration":
            s = _fld(node, "argument")
            if s:
                imports.append(RawImport(module=s, line=line, is_relative=s.startswith(("crate", "super", "self"))))
        elif ntype in ("struct_item", "enum_item", "trait_item"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "function_item":
            _add_sym(symbols, "function", _fld(node, "name"), line)
        elif ntype == "const_item":
            _add_sym(symbols, "const", _fld(node, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _extract_csharp(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "using_directive":
            n = _fld(node, "name")
            if n:
                imports.append(RawImport(module=n, line=line, is_relative=False))
            continue
        if ntype in ("class_declaration", "interface_declaration", "struct_declaration", "record_declaration"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "method_declaration":
            _add_sym(symbols, "method", _fld(node, "name"), line)
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _first_child_text(node: Node, child_type: str) -> str:
    for ch in node.children:
        if ch.type == child_type:
            return ch.text.decode("utf-8")
    return ""


def _extract_kotlin(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[tuple[Node, bool]] = [(root, False)]
    while stack:
        node, in_class = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "import_header":
            mod = _first_child_text(node, "identifier")
            if mod:
                if any(ch.type == "wildcard_import" for ch in node.children):
                    mod = f"{mod}.*"
                imports.append(RawImport(module=mod, line=line, is_relative=False))
            continue
        if ntype in ("class_declaration", "object_declaration"):
            _add_sym(symbols, "class", _first_child_text(node, "type_identifier"), line)
            for ch in reversed(node.children):
                stack.append((ch, ch.type in ("class_body", "enum_class_body") or in_class))
            continue
        if ntype == "function_declaration":
            _add_sym(symbols, "method" if in_class else "function", _first_child_text(node, "simple_identifier"), line)
            continue
        for ch in reversed(node.children):
            stack.append((ch, in_class))
    return symbols, imports


def _static_php_str(node: Node) -> str | None:
    if node.type == "string":
        return _clean_str(node.text.decode("utf-8"))
    if node.type == "encapsed_string":
        if all(ch.type in ("string_content", "escape_sequence") for ch in node.named_children):
            return _clean_str(node.text.decode("utf-8"))
        return None
    if node.type == "parenthesized_expression" and len(node.named_children) == 1:
        return _static_php_str(node.named_children[0])
    if node.type == "binary_expression":
        left = node.child_by_field_name("left")
        op = node.child_by_field_name("operator")
        right = node.child_by_field_name("right")
        if left and left.type == "name" and left.text == b"__DIR__" and op and op.text == b"." and right:
            val = _static_php_str(right)
            if val is not None:
                return val.lstrip("/\\")
    return None


def _php_clause_name(clause: Node) -> str:
    for i, ch in enumerate(clause.children):
        if clause.field_name_for_child(i) == "alias":
            continue
        if ch.type in ("qualified_name", "name"):
            return ch.text.decode("utf-8").strip("\\")
    return ""


def _extract_php(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype == "namespace_use_declaration":
            group = node.child_by_field_name("body")
            if group and group.type == "namespace_use_group":
                prefix = _first_child_text(node, "namespace_name").strip("\\")
                for ch in group.children:
                    if ch.type == "namespace_use_clause":
                        item = _php_clause_name(ch)
                        if item:
                            full = f"{prefix}\\{item}" if prefix else item
                            imports.append(RawImport(module=full, line=line, is_relative=False))
            else:
                for ch in node.children:
                    if ch.type == "namespace_use_clause":
                        item = _php_clause_name(ch)
                        if item:
                            imports.append(RawImport(module=item, line=line, is_relative=False))
            continue
        if ntype in ("include_expression", "include_once_expression", "require_expression", "require_once_expression"):
            if node.named_children:
                val = _static_php_str(node.named_children[0])
                if val:
                    imports.append(RawImport(module=val.replace("\\", "/"), line=line, is_relative=True))
            continue
        if ntype in ("class_declaration", "interface_declaration", "trait_declaration", "enum_declaration"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
        elif ntype == "method_declaration":
            _add_sym(symbols, "method", _fld(node, "name"), line)
            continue
        elif ntype == "function_definition":
            _add_sym(symbols, "function", _fld(node, "name"), line)
            continue
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def _find_first_descendant(node: Node, target_type: str, max_depth: int = 5) -> Node | None:
    if max_depth < 0:
        return None
    for ch in node.children:
        if ch.type == target_type:
            return ch
        found = _find_first_descendant(ch, target_type, max_depth - 1)
        if found is not None:
            return found
    return None


def _extract_dart(root: Node, text: str) -> tuple[list[CodeSymbol], list[RawImport]]:
    symbols, imports = [], []
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        ntype, line = node.type, node.start_point[0] + 1
        if ntype in ("import_or_export", "part_directive"):
            uri_node = _find_first_descendant(node, "uri")
            if uri_node is not None:
                uri = _clean_str(uri_node.text.decode("utf-8"))
                if uri and not uri.startswith("dart:"):
                    imports.append(RawImport(module=uri, line=line, is_relative=not uri.startswith("package:")))
            continue
        if ntype in ("class_definition", "extension_declaration", "enum_declaration"):
            _add_sym(symbols, "class", _fld(node, "name"), line)
            continue
        if ntype == "mixin_declaration":
            _add_sym(symbols, "class", _first_child_text(node, "identifier"), line)
            continue
        if ntype == "function_signature":
            _add_sym(symbols, "function", _fld(node, "name"), line)
            continue
        if ntype == "function_body":
            continue
        for ch in reversed(node.children):
            stack.append(ch)
    return symbols, imports


def extract_namespace(grammar_name: str, root: Node) -> str:
    """Extract top-level Kotlin package or PHP namespace declaration."""
    g = grammar_name.lower()
    if g == "kotlin":
        for ch in root.children:
            if ch.type == "package_header":
                return _first_child_text(ch, "identifier").strip()
    elif g == "php":
        for ch in root.children:
            if ch.type == "namespace_definition":
                return _fld(ch, "name").strip("\\")
    return ""


_EXTRACTORS = {
    "python": _extract_py,
    "typescript": _extract_js_ts,
    "tsx": _extract_js_ts,
    "javascript": _extract_js_ts,
    "c": _extract_c_cpp,
    "cpp": _extract_c_cpp,
    "java": _extract_java,
    "go": _extract_go,
    "rust": _extract_rust,
    "c_sharp": _extract_csharp,
    "csharp": _extract_csharp,
    "kotlin": _extract_kotlin,
    "php": _extract_php,
    "dart": _extract_dart,
}


def extract_ast(grammar_name: str, root: Node, src_bytes: bytes) -> tuple[list[CodeSymbol], list[RawImport]]:
    fn = _EXTRACTORS.get(grammar_name.lower())
    return fn(root, src_bytes.decode("utf-8", errors="replace")) if fn else ([], [])
