"""Deterministic AST-based cross-layer API route and HTTP call extraction (0 LLM tokens)."""

from __future__ import annotations

import re

from tree_sitter import Node

from orbi.schema import ApiEndpoint, RouterMount

_PREFIX_ORIGIN_RE = re.compile(r"^(?:https?://[^/\s]+|\$\{[^}]+\}|\{[^}]+\})(/.*)$")
_TEMPLATE_EXPR_RE = re.compile(r"\$\{[^}]+\}")
_BRACE_PARAM_RE = re.compile(r"\{[^}/]+\}")
_COLON_PARAM_RE = re.compile(r"(?<=/):[A-Za-z_][A-Za-z0-9_]*")
_MULTI_SLASH_RE = re.compile(r"/{2,}")
_IDENT_TOKEN_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)|[0-9]+")

_HTTP_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
_HTTP_CALLEE_TOKENS = frozenset({
    "fetch", "ofetch", "request", "api", "axios", "http", "https",
    "xhr", "ajax", "eventsource", "ky", "got", "superagent", "swr",
})
_HTTP_CLIENT_RECEIVER_TOKENS = _HTTP_CALLEE_TOKENS | frozenset({
    "client", "service", "sdk", "transport", "backend", "remote",
    "endpoint", "rpc", "agent", "rest", "net", "req",
})
_NON_HTTP_RECEIVER_TOKENS = frozenset({
    "cache", "map", "set", "dict", "store", "storage", "headers", "params",
    "searchparams", "query", "cookie", "cookies", "registry", "index", "table",
    "bucket", "pool", "queue", "stack", "buffer", "list", "tree", "graph",
    "state", "props", "attrs", "meta", "config", "env", "flags", "console",
    "logger", "log", "formdata", "url", "lru", "memo", "kv", "redis", "db",
})
_JS_SERVER_RECEIVER_TOKENS = frozenset({
    "app", "router", "server", "fastify", "hono", "koa",
    "express", "elysia", "polka", "restify",
})
_JS_ROUTE_EXCLUDED_TOKENS = _NON_HTTP_RECEIVER_TOKENS | frozenset({
    "axios", "fetch", "ofetch", "client", "http", "https",
    "xhr", "ajax", "ky", "got", "superagent",
})

_PY_ROUTE_ATTRS = frozenset({"get", "post", "put", "patch", "delete", "api_route", "route"})
_PY_ROUTER_NAMES = frozenset({"APIRouter", "Blueprint"})
_PY_CLIENT_RECEIVERS = frozenset({"httpx", "requests", "session", "client", "async_client", "aiohttp"})
_PY_CLIENT_ATTRS = frozenset({"get", "post", "put", "patch", "delete", "request"})

_JS_SERVER_PKGS = frozenset({
    "express", "fastify", "hono", "koa", "@koa/router",
    "restify", "polka", "elysia", "next/server",
})
_JS_SERVER_FACTORIES = frozenset({"express", "Router", "fastify"})
_JS_SERVER_CTORS = frozenset({"Hono", "Koa", "Router"})
_JS_ROUTE_ATTRS = frozenset({"get", "post", "put", "patch", "delete", "all"})
_JS_HANDLER_TYPES = frozenset({"arrow_function", "function_expression", "identifier", "member_expression", "call_expression"})
_JS_INLINE_HANDLER_TYPES = frozenset({"arrow_function", "function_expression"})
_JS_IGNORED_CALLEES = frozenset({"Error", "TypeError", "RangeError", "SyntaxError"})
_JS_URL_KEYS = frozenset({"url", "path", "endpoint"})

_GO_ROUTE_ATTRS = frozenset({"HandleFunc", "Handle", "GET", "POST", "PUT", "PATCH", "DELETE"})


def _ident_tokens(name: str) -> list[str]:
    return [m.lower() for m in _IDENT_TOKEN_RE.findall(name)]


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
    seen: set[tuple[str, str, int, str]],
    raw_path: str,
    method: str,
    line: int,
    *,
    router_var: str = "",
) -> None:
    norm = normalize_api_path(raw_path)
    if not norm:
        return
    key = (norm, method, line, router_var)
    if key not in seen:
        seen.add(key)
        out.append(ApiEndpoint(path=norm, method=method, line=line, router_var=router_var))


def _add_raw_router_endpoint(
    out: list[ApiEndpoint],
    seen: set[tuple[str, str, int, str]],
    raw_path: str,
    method: str,
    line: int,
    router_var: str,
) -> None:
    key = (raw_path, method, line, router_var)
    if key not in seen:
        seen.add(key)
        out.append(ApiEndpoint(path=raw_path, method=method, line=line, router_var=router_var))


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


def _is_http_direct_callee(name: str) -> bool:
    if name in _JS_IGNORED_CALLEES:
        return False
    if name.lower() == "eventsource":
        return True
    return bool(set(_ident_tokens(name)) & _HTTP_CALLEE_TOKENS)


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


def _extract_python_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    calls: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int, str]] = set()
    seen_c: set[tuple[str, str, int, str]] = set()
    prefixes: dict[str, str] = {}
    router_vars: set[str] = set()
    route_spans: set[tuple[int, int]] = set()

    # Pass 1: collect APIRouter / Blueprint variable names and optional prefixes (iterative)
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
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
                    var_name = left.text.decode("utf-8")
                    router_vars.add(var_name)
                    args = right.child_by_field_name("arguments")
                    if args:
                        for ch in args.named_children:
                            if ch.type == "keyword_argument":
                                kw = ch.child_by_field_name("name")
                                val = ch.child_by_field_name("value")
                                if kw and kw.text.decode("utf-8") in ("prefix", "url_prefix") and val:
                                    p = _unquote_py_str(val)
                                    if p:
                                        prefixes[var_name] = p
        for ch in reversed(node.children):
            stack.append(ch)

    # Pass 2: collect decorated route definitions and outbound HTTP client calls (iterative)
    stack = [root]
    while stack:
        node = stack.pop()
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
                raw_path = _py_route_path(args)
                if raw_path is None:
                    continue
                obj = obj_node.text.decode("utf-8")
                method = "" if attr in ("api_route", "route") else attr.upper()
                line = expr.start_point[0] + 1
                route_spans.add((expr.start_byte, expr.end_byte))
                if obj in prefixes:
                    full_path = prefixes[obj].rstrip("/") if not raw_path else f"{prefixes[obj].rstrip('/')}/{raw_path.lstrip('/')}"
                    _add_endpoint(routes, seen_r, full_path, method, line)
                else:
                    if raw_path and normalize_api_path(raw_path):
                        _add_endpoint(routes, seen_r, raw_path, method, line)
                    if obj in router_vars:
                        _add_raw_router_endpoint(routes, seen_r, raw_path, method, line, obj)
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
                            raw_path = None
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
        for ch in reversed(node.children):
            stack.append(ch)

    return routes, calls


def extract_py_router_mounts_ast(root_node: Node | None) -> list[RouterMount]:
    """Extract FastAPI include_router(target, prefix=...) mounts iteratively."""
    if root_node is None:
        return []
    mounts: list[RouterMount] = []
    stack: list[Node] = [root_node]
    while stack:
        node = stack.pop()
        if node.type == "call":
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if fn and fn.type == "attribute" and args:
                attr = fn.child_by_field_name("attribute")
                if attr and attr.text == b"include_router":
                    pos_args = [c for c in args.named_children if c.type != "keyword_argument"]
                    if pos_args and pos_args[0].type in ("identifier", "attribute"):
                        target_expr = pos_args[0].text.decode("utf-8")
                        prefix = ""
                        for ch in args.named_children:
                            if ch.type == "keyword_argument":
                                kw = ch.child_by_field_name("name")
                                val = ch.child_by_field_name("value")
                                if kw and kw.text == b"prefix" and val:
                                    p = _unquote_py_str(val)
                                    if p is not None:
                                        prefix = p
                        mounts.append(RouterMount(target_expr=target_expr, prefix=prefix, line=node.start_point[0] + 1))
        for ch in reversed(node.children):
            stack.append(ch)
    return mounts


def _has_js_server_signal(root: Node) -> bool:
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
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
                if obj and prop and obj.text == b"express" and prop.text == b"Router":
                    return True
        elif node.type == "new_expression":
            ctor = node.child_by_field_name("constructor")
            if ctor and ctor.type == "identifier" and ctor.text.decode("utf-8") in _JS_SERVER_CTORS:
                return True
        for ch in reversed(node.children):
            stack.append(ch)
    return False


def _js_method_from_options(arg: Node) -> str:
    if arg.type != "object":
        return ""
    for ch in arg.named_children:
        if ch.type == "pair":
            key = ch.child_by_field_name("key")
            val = ch.child_by_field_name("value")
            if not key or not val:
                continue
            if key.text.decode("utf-8", errors="replace").strip("\"'") == "method":
                m_str = _unquote_js_str(val)
                if m_str and m_str.lower() in _HTTP_VERBS:
                    return m_str.upper()
    return ""


def _lookup_binding(scopes: list[dict[str, str]], name: str) -> str | None:
    for scope in reversed(scopes):
        if name in scope:
            return scope[name]
    return None


def _js_url_and_method_from_config(arg: Node, scopes: list[dict[str, str]]) -> tuple[str | None, str]:
    raw_path: str | None = None
    method = ""
    for ch in arg.named_children:
        if ch.type != "pair":
            continue
        key = ch.child_by_field_name("key")
        val = ch.child_by_field_name("value")
        if not key or not val:
            continue
        k_low = key.text.decode("utf-8", errors="replace").strip("\"'").lower()
        if k_low in _JS_URL_KEYS and raw_path is None:
            raw_path = _unquote_js_str(val)
            if raw_path is None and val.type == "identifier":
                raw_path = _lookup_binding(scopes, val.text.decode("utf-8"))
        elif k_low == "method" and not method:
            m_str = _unquote_js_str(val)
            if m_str and m_str.lower() in _HTTP_VERBS:
                method = m_str.upper()
    return raw_path, method


def _collect_decl_bindings(decl: Node, target: dict[str, str]) -> None:
    for ch in decl.named_children:
        if ch.type == "variable_declarator":
            n_node = ch.child_by_field_name("name")
            v_node = ch.child_by_field_name("value")
            if n_node and n_node.type == "identifier" and v_node:
                val = _unquote_js_str(v_node)
                if val is not None:
                    target[n_node.text.decode("utf-8")] = val


def _extract_js_ts_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    calls: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int, str]] = set()
    seen_c: set[tuple[str, str, int, str]] = set()
    route_spans: set[tuple[int, int]] = set()
    server_signal = _has_js_server_signal(root)

    # Pass 1: server route definitions (iterative)
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            args_node = node.child_by_field_name("arguments")
            if fn and fn.type == "member_expression" and args_node:
                obj_node = fn.child_by_field_name("object")
                prop_node = fn.child_by_field_name("property")
                if obj_node and prop_node:
                    obj_tokens = set(_ident_tokens(obj_node.text.decode("utf-8", errors="replace")))
                    prop_low = prop_node.text.decode("utf-8", errors="replace").lower()
                    args = list(args_node.named_children)
                    if (
                        prop_low in _JS_ROUTE_ATTRS
                        and len(args) >= 2
                        and not (obj_tokens & _JS_ROUTE_EXCLUDED_TOKENS)
                        and obj_node.text != b"$"
                        and not ("api" in obj_tokens and not (obj_tokens & _JS_SERVER_RECEIVER_TOKENS))
                    ):
                        raw_path = _unquote_js_str(args[0])
                        if raw_path and normalize_api_path(raw_path):
                            rest = args[1:]
                            has_handler = any(a.type in _JS_HANDLER_TYPES for a in rest)
                            has_inline_handler = any(a.type in _JS_INLINE_HANDLER_TYPES for a in rest)
                            if (
                                (server_signal and has_handler)
                                or (bool(obj_tokens & _JS_SERVER_RECEIVER_TOKENS) and has_handler)
                                or has_inline_handler
                            ):
                                method = "" if prop_low == "all" else prop_low.upper()
                                route_spans.add((node.start_byte, node.end_byte))
                                _add_endpoint(routes, seen_r, raw_path, method, node.start_point[0] + 1)
        for ch in reversed(node.children):
            stack.append(ch)

    # Pre-collect top-level module string/template bindings (Fix 2)
    module_scope: dict[str, str] = {}
    for ch in root.children:
        if ch.type in ("lexical_declaration", "variable_declaration"):
            _collect_decl_bindings(ch, module_scope)
        elif ch.type == "export_statement":
            decl = ch.child_by_field_name("declaration")
            if decl and decl.type in ("lexical_declaration", "variable_declaration"):
                _collect_decl_bindings(decl, module_scope)

    # Pass 2: outbound HTTP calls with iterative explicit scope stack (Fix 10)
    scopes: list[dict[str, str]] = [module_scope]
    walk_stack: list[tuple[str, Node]] = [("visit", root)]
    while walk_stack:
        kind, node = walk_stack.pop()
        if kind == "pop_scope":
            scopes.pop()
            continue

        if node.type == "statement_block":
            scopes.append({})
            walk_stack.append(("pop_scope", node))
        elif node.type in ("lexical_declaration", "variable_declaration") and len(scopes) > 1:
            _collect_decl_bindings(node, scopes[-1])

        if node.type == "new_expression" and (node.start_byte, node.end_byte) not in route_spans:
            ctor = node.child_by_field_name("constructor")
            args_node = node.child_by_field_name("arguments")
            if ctor and ctor.type == "identifier" and ctor.text == b"EventSource" and args_node:
                args = list(args_node.named_children)
                if args:
                    raw_path = _unquote_js_str(args[0])
                    if raw_path is None and args[0].type == "identifier":
                        raw_path = _lookup_binding(scopes, args[0].text.decode("utf-8"))
                    if raw_path:
                        _add_endpoint(calls, seen_c, raw_path, "", node.start_point[0] + 1)
        elif node.type == "call_expression" and (node.start_byte, node.end_byte) not in route_spans:
            fn = node.child_by_field_name("function")
            if fn and fn.type == "await_expression" and fn.named_children:
                fn = fn.named_children[0]
            args_node = node.child_by_field_name("arguments")
            callee_name = ""
            is_http = False
            if fn and fn.type == "identifier":
                callee_name = fn.text.decode("utf-8", errors="replace")
                is_http = _is_http_direct_callee(callee_name)
            elif fn and fn.type == "member_expression":
                obj_node = fn.child_by_field_name("object")
                prop_node = fn.child_by_field_name("property")
                obj_tokens = set(_ident_tokens(obj_node.text.decode("utf-8", errors="replace"))) if obj_node else set()
                callee_name = prop_node.text.decode("utf-8", errors="replace") if prop_node else ""
                if callee_name and not (obj_tokens & _NON_HTTP_RECEIVER_TOKENS):
                    if callee_name.lower() in _HTTP_VERBS:
                        is_http = bool(obj_tokens & _HTTP_CLIENT_RECEIVER_TOKENS) or (obj_node is not None and obj_node.text == b"$")
                    else:
                        is_http = _is_http_direct_callee(callee_name)
            if is_http and args_node:
                args = list(args_node.named_children)
                if args:
                    c_low = callee_name.lower()
                    raw_path: str | None = None
                    method = ""
                    if args[0].type == "object":
                        raw_path, cfg_method = _js_url_and_method_from_config(args[0], scopes)
                        method = c_low.upper() if c_low in _HTTP_VERBS else cfg_method
                    else:
                        raw_path = _unquote_js_str(args[0])
                        if raw_path is None and args[0].type == "identifier":
                            raw_path = _lookup_binding(scopes, args[0].text.decode("utf-8"))
                        if c_low in _HTTP_VERBS:
                            method = c_low.upper()
                        elif len(args) >= 2:
                            method = _js_method_from_options(args[1])
                    if raw_path:
                        _add_endpoint(calls, seen_c, raw_path, method, node.start_point[0] + 1)

        for ch in reversed(node.children):
            walk_stack.append(("visit", ch))

    return routes, calls


def _extract_go_ast(root: Node) -> tuple[list[ApiEndpoint], list[ApiEndpoint]]:
    routes: list[ApiEndpoint] = []
    seen_r: set[tuple[str, str, int, str]] = set()
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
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
        for ch in reversed(node.children):
            stack.append(ch)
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
