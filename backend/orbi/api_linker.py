"""Deterministic AST-based cross-layer API route and HTTP call extraction (0 LLM tokens)."""

from __future__ import annotations

import re

from tree_sitter import Node

from orbi.schema import ApiEndpoint

_PREFIX_ORIGIN_RE = re.compile(r"^(?:https?://[^/\s]+|\$\{[^}]+\}|\{[^}]+\})(/.*)$")
_TEMPLATE_EXPR_RE = re.compile(r"\$\{[^}]+\}")
_BRACE_PARAM_RE = re.compile(r"\{[^}/]+\}")
_COLON_PARAM_RE = re.compile(r"(?<=/):[A-Za-z_][A-Za-z0-9_]*")
_MULTI_SLASH_RE = re.compile(r"/{2,}")

_HTTP_VERBS = ("get", "post", "put", "patch", "delete", "head", "options")
_PY_ROUTE_ATTRS = {"get", "post", "put", "patch", "delete", "api_route", "route"}
_PY_ROUTER_NAMES = {"APIRouter", "Blueprint"}
_PY_CLIENT_RECEIVERS = {"httpx", "requests", "session", "client", "async_client", "aiohttp"}
_PY_CLIENT_ATTRS = {"get", "post", "put", "patch", "delete", "request"}

_JS_SERVER_PKGS = {
    "express",
    "fastify",
    "hono",
    "koa",
    "@koa/router",
    "restify",
    "polka",
    "elysia",
    "next/server",
}
_JS_SERVER_FACTORIES = {"express", "Router", "fastify"}
_JS_SERVER_CTORS = {"Hono", "Koa", "Router"}
_JS_ROUTE_ATTRS = {"get", "post", "put", "patch", "delete", "all"}
_JS_HANDLER_TYPES = {"arrow_function", "function_expression", "identifier", "member_expression", "call_expression"}
_JS_NON_SERVER_OBJS = {
    "axios",
    "http",
    "https",
    "client",
    "api",
    "fetch",
    "got",
    "superagent",
    "ky",
    "url",
    "params",
    "headers",
    "searchparams",
    "formdata",
    "map",
    "set",
    "localstorage",
    "sessionstorage",
}
_JS_IGNORED_CALL_OBJS = {
    "console",
    "logger",
    "log",
    "url",
    "params",
    "searchparams",
    "headers",
    "formdata",
    "map",
    "set",
    "localstorage",
    "sessionstorage",
}
_JS_IGNORED_CALLEES = {"Error", "TypeError", "RangeError", "SyntaxError"}

_GO_ROUTE_ATTRS = {"HandleFunc", "Handle", "GET", "POST", "PUT", "PATCH", "DELETE"}


def normalize_api_path(raw: str) -> str | None:
    """Normalize an API route or client URL path to a canonical pattern for matching."""
    s = raw.strip()
    if not s or re.search(r"\s", s):
        return None
    if m := _PREFIX_ORIGIN_RE.match(s):
        s = m.group(1)
    if not s.startswith("/"):
        return None
    s = re.split(r"[?#]", s, maxsplit=1)[0]
    s = _TEMPLATE_EXPR_RE.sub("{param}", s)
    s = _BRACE_PARAM_RE.sub("{param}", s)
    s = _COLON_PARAM_RE.sub("{param}", s)
    s = _MULTI_SLASH_RE.sub("/", s)
    s = s.rstrip("/") or "/"
    if s == "/" or s in ("/assets", "/static") or s.startswith(("/assets/", "/static/")):
        return None
    segments = [seg for seg in s.split("/") if seg]
    if len(segments) < 2 and not s.startswith("/api/"):
        return None
    return s


def _add_endpoint(
    out: list[ApiEndpoint],
    seen: set[tuple[str, str, int]],
    raw_path: str,
    method: str,
    line: int,
) -> None:
    norm = normalize_api_path(raw_path)
    if not norm:
        return
    key = (norm, method, line)
    if key not in seen:
        seen.add(key)
        out.append(ApiEndpoint(path=norm, method=method, line=line))


def _unquote_py_str(node: Node) -> str | None:
    if node.type != "string":
        return None
    raw = node.text.decode("utf-8", errors="replace").lstrip("fFrRuUbB")
    for q in ('"""', "'''", '"', "'"):
        if len(raw) >= 2 * len(q) and raw.startswith(q) and raw.endswith(q):
            return raw[len(q) : -len(q)]
    return None


def _unquote_js_str(node: Node) -> str | None:
    if node.type == "string":
        raw = node.text.decode("utf-8", errors="replace")
        if len(raw) >= 2 and raw[0] in ('"', "'") and raw[-1] == raw[0]:
            return raw[1:-1]
    elif node.type == "template_string":
        raw = node.text.decode("utf-8", errors="replace")
        if len(raw) >= 2 and raw.startswith("`") and raw.endswith("`"):
            return raw[1:-1]
    return None


def _unquote_go_str(node: Node) -> str | None:
    if node.type in ("interpreted_string_literal", "raw_string_literal"):
        raw = node.text.decode("utf-8", errors="replace")
        if len(raw) >= 2 and raw[0] in ('"', "`") and raw[-1] == raw[0]:
            return raw[1:-1]
    return None


def _is_http_callee(name: str) -> bool:
    if name in _JS_IGNORED_CALLEES:
        return False
    low = name.lower()
    if low in _HTTP_VERBS:
        return True
    return any(tok in low for tok in ("fetch", "request", "api"))


def _extract_python_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    calls: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int]] = set()
    seen_c: set[tuple[str, str, int]] = set()
    prefixes: dict[str, str] = {}
    route_spans: set[tuple[int, int]] = set()

    def collect_prefixes(node: Node) -> None:
        if node.type == "assignment":
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left and left.type == "identifier" and right and right.type == "call":
                fn = right.child_by_field_name("function")
                fn_name = ""
                if fn and fn.type == "identifier":
                    fn_name = fn.text.decode("utf-8")
                elif fn and fn.type == "attribute":
                    attr = fn.child_by_field_name("attribute")
                    fn_name = attr.text.decode("utf-8") if attr else ""
                if fn_name in _PY_ROUTER_NAMES:
                    args = right.child_by_field_name("arguments")
                    if args:
                        for ch in args.named_children:
                            if ch.type == "keyword_argument":
                                kw = ch.child_by_field_name("name")
                                val = ch.child_by_field_name("value")
                                if kw and kw.text.decode("utf-8") in ("prefix", "url_prefix") and val:
                                    p = _unquote_py_str(val)
                                    if p:
                                        prefixes[left.text.decode("utf-8")] = p
        for ch in node.children:
            collect_prefixes(ch)

    def _py_route_path(args: Node) -> str | None:
        for ch in args.named_children:
            if ch.type != "keyword_argument":
                return _unquote_py_str(ch)
        for ch in args.named_children:
            if ch.type == "keyword_argument":
                kw = ch.child_by_field_name("name")
                val = ch.child_by_field_name("value")
                if kw and kw.text.decode("utf-8") in ("path", "rule") and val:
                    return _unquote_py_str(val)
        return None

    def visit(node: Node) -> None:
        if node.type == "decorated_definition":
            for ch in node.children:
                if ch.type != "decorator":
                    continue
                expr = next((dc for dc in ch.named_children if dc.type == "call"), None)
                if expr is None:
                    continue
                fn = expr.child_by_field_name("function")
                if not fn or fn.type != "attribute":
                    continue
                obj_node = fn.child_by_field_name("object")
                attr_node = fn.child_by_field_name("attribute")
                if not obj_node or not attr_node:
                    continue
                attr = attr_node.text.decode("utf-8").lower()
                if attr not in _PY_ROUTE_ATTRS:
                    continue
                args = expr.child_by_field_name("arguments")
                if args is None:
                    continue
                path = _py_route_path(args)
                if not path:
                    continue
                obj = obj_node.text.decode("utf-8")
                if obj in prefixes:
                    path = f"{prefixes[obj].rstrip('/')}/{path.lstrip('/')}"
                method = "" if attr in ("api_route", "route") else attr.upper()
                route_spans.add((expr.start_byte, expr.end_byte))
                _add_endpoint(routes, seen_r, path, method, expr.start_point[0] + 1)
        elif node.type == "call" and (node.start_byte, node.end_byte) not in route_spans:
            fn = node.child_by_field_name("function")
            if fn and fn.type == "attribute":
                obj_node = fn.child_by_field_name("object")
                attr_node = fn.child_by_field_name("attribute")
                if obj_node and attr_node:
                    receiver = ""
                    if obj_node.type == "identifier":
                        receiver = obj_node.text.decode("utf-8").lower()
                    elif obj_node.type == "attribute":
                        sub_attr = obj_node.child_by_field_name("attribute")
                        receiver = sub_attr.text.decode("utf-8").lower() if sub_attr else ""
                    attr = attr_node.text.decode("utf-8").lower()
                    if receiver in _PY_CLIENT_RECEIVERS and attr in _PY_CLIENT_ATTRS:
                        args = node.child_by_field_name("arguments")
                        if args:
                            pos_args = [c for c in args.named_children if c.type != "keyword_argument"]
                            method = "" if attr == "request" else attr.upper()
                            raw_path: str | None = None
                            if attr == "request" and len(pos_args) >= 2:
                                maybe_m = _unquote_py_str(pos_args[0])
                                if maybe_m and maybe_m.lower() in _HTTP_VERBS:
                                    method = maybe_m.upper()
                                    raw_path = _unquote_py_str(pos_args[1])
                                else:
                                    raw_path = maybe_m
                            elif pos_args:
                                raw_path = _unquote_py_str(pos_args[0])
                            if raw_path:
                                _add_endpoint(calls, seen_c, raw_path, method, node.start_point[0] + 1)
        for ch in node.children:
            visit(ch)

    collect_prefixes(root)
    visit(root)
    return routes, calls


def _has_js_server_signal(root: Node) -> bool:
    def walk(node: Node) -> bool:
        if node.type in ("import_statement", "export_statement"):
            src = node.child_by_field_name("source")
            if src and (val := _unquote_js_str(src)) and val in _JS_SERVER_PKGS:
                return True
        elif node.type == "call_expression":
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if fn and fn.type == "identifier":
                name = fn.text.decode("utf-8")
                if name == "require" and args and args.named_children:
                    if (val := _unquote_js_str(args.named_children[0])) and val in _JS_SERVER_PKGS:
                        return True
                if name in _JS_SERVER_FACTORIES:
                    return True
            elif fn and fn.type == "member_expression":
                obj = fn.child_by_field_name("object")
                prop = fn.child_by_field_name("property")
                if obj and prop and obj.text.decode("utf-8") == "express" and prop.text.decode("utf-8") == "Router":
                    return True
        elif node.type == "new_expression":
            ctor = node.child_by_field_name("constructor")
            if ctor and ctor.type == "identifier" and ctor.text.decode("utf-8") in _JS_SERVER_CTORS:
                return True
        return any(walk(ch) for ch in node.children)

    return walk(root)


def _js_method_from_options(arg: Node) -> str:
    if arg.type != "object":
        return ""
    for ch in arg.named_children:
        if ch.type == "pair":
            key = ch.child_by_field_name("key")
            val = ch.child_by_field_name("value")
            if not key or not val:
                continue
            k_text = key.text.decode("utf-8", errors="replace").strip("\"'")
            if k_text == "method":
                m_str = _unquote_js_str(val)
                if m_str and m_str.lower() in _HTTP_VERBS:
                    return m_str.upper()
    return ""


def _extract_js_ts_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    calls: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int]] = set()
    seen_c: set[tuple[str, str, int]] = set()
    route_spans: set[tuple[int, int]] = set()
    server_signal = _has_js_server_signal(root)

    if server_signal:
        def find_routes(node: Node) -> None:
            if node.type == "call_expression":
                fn = node.child_by_field_name("function")
                args_node = node.child_by_field_name("arguments")
                if fn and fn.type == "member_expression" and args_node:
                    obj_node = fn.child_by_field_name("object")
                    prop_node = fn.child_by_field_name("property")
                    if obj_node and prop_node:
                        obj_low = obj_node.text.decode("utf-8").lower()
                        prop_low = prop_node.text.decode("utf-8").lower()
                        is_client_obj = obj_low in _JS_NON_SERVER_OBJS or any(
                            tok in obj_low for tok in ("client", "axios", "fetch")
                        )
                        args = list(args_node.named_children)
                        if not is_client_obj and prop_low in _JS_ROUTE_ATTRS and len(args) >= 2:
                            raw_path = _unquote_js_str(args[0])
                            has_handler = any(a.type in _JS_HANDLER_TYPES for a in args[1:])
                            if raw_path and has_handler and normalize_api_path(raw_path):
                                method = "" if prop_low == "all" else prop_low.upper()
                                route_spans.add((node.start_byte, node.end_byte))
                                _add_endpoint(routes, seen_r, raw_path, method, node.start_point[0] + 1)
            for ch in node.children:
                find_routes(ch)

        find_routes(root)

    def lookup_binding(scopes: list[dict[str, str]], name: str) -> str | None:
        for scope in reversed(scopes):
            if name in scope:
                return scope[name]
        return None

    def find_calls(node: Node, scopes: list[dict[str, str]]) -> None:
        if node.type == "statement_block":
            scopes = [*scopes, {}]
        elif node.type in ("lexical_declaration", "variable_declaration") and scopes:
            if node.parent is None or node.parent.type != "export_statement":
                for ch in node.named_children:
                    if ch.type == "variable_declarator":
                        n_node = ch.child_by_field_name("name")
                        v_node = ch.child_by_field_name("value")
                        if n_node and n_node.type == "identifier" and v_node:
                            val = _unquote_js_str(v_node)
                            if val is not None:
                                scopes[-1][n_node.text.decode("utf-8")] = val

        if node.type == "new_expression" and (node.start_byte, node.end_byte) not in route_spans:
            ctor = node.child_by_field_name("constructor")
            args_node = node.child_by_field_name("arguments")
            if ctor and ctor.type == "identifier" and ctor.text.decode("utf-8") == "EventSource" and args_node:
                args = list(args_node.named_children)
                if args:
                    raw_path = _unquote_js_str(args[0])
                    if raw_path is None and args[0].type == "identifier":
                        raw_path = lookup_binding(scopes, args[0].text.decode("utf-8"))
                    if raw_path:
                        _add_endpoint(calls, seen_c, raw_path, "", node.start_point[0] + 1)
        elif node.type == "call_expression" and (node.start_byte, node.end_byte) not in route_spans:
            fn = node.child_by_field_name("function")
            if fn and fn.type == "await_expression" and fn.named_children:
                fn = fn.named_children[0]
            args_node = node.child_by_field_name("arguments")
            callee_name = ""
            skip_call = False
            if fn and fn.type == "identifier":
                callee_name = fn.text.decode("utf-8")
            elif fn and fn.type == "member_expression":
                obj_node = fn.child_by_field_name("object")
                prop_node = fn.child_by_field_name("property")
                obj_low = obj_node.text.decode("utf-8").lower() if obj_node else ""
                if obj_low in _JS_IGNORED_CALL_OBJS or obj_low.endswith((".console", ".logger")):
                    skip_call = True
                elif prop_node:
                    callee_name = prop_node.text.decode("utf-8")
            if not skip_call and callee_name and _is_http_callee(callee_name) and args_node:
                args = list(args_node.named_children)
                if args:
                    raw_path = _unquote_js_str(args[0])
                    if raw_path is None and args[0].type == "identifier":
                        raw_path = lookup_binding(scopes, args[0].text.decode("utf-8"))
                    if raw_path:
                        c_low = callee_name.lower()
                        if c_low in _HTTP_VERBS:
                            method = c_low.upper()
                        elif len(args) >= 2:
                            method = _js_method_from_options(args[1])
                        else:
                            method = ""
                        _add_endpoint(calls, seen_c, raw_path, method, node.start_point[0] + 1)

        for ch in node.children:
            find_calls(ch, scopes)

    find_calls(root, [])
    return routes, calls


def _extract_go_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int]] = set()

    def visit(node: Node) -> None:
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            args_node = node.child_by_field_name("arguments")
            if fn and fn.type == "selector_expression" and args_node:
                fld = fn.child_by_field_name("field")
                args = list(args_node.named_children)
                if fld and fld.text.decode("utf-8") in _GO_ROUTE_ATTRS and len(args) >= 2:
                    raw_path = _unquote_go_str(args[0])
                    if raw_path:
                        verb = fld.text.decode("utf-8")
                        method = "" if verb in ("HandleFunc", "Handle") else verb.upper()
                        _add_endpoint(routes, seen_r, raw_path, method, node.start_point[0] + 1)
        for ch in node.children:
            visit(ch)

    visit(root)
    return routes, []


def extract_api_endpoints_ast(
    language: str,
    root_node: Node | None,
    src_bytes: bytes,
) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    """Extract (api_routes, api_calls) from a parsed Tree-sitter AST."""
    if root_node is None:
        return [], []
    lang = language.lower()
    if lang == "python":
        return _extract_python_ast(root_node)
    if lang in ("typescript", "tsx", "javascript", "vue", "svelte"):
        return _extract_js_ts_ast(root_node)
    if lang == "go":
        return _extract_go_ast(root_node)
    return [], []
