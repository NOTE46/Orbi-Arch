"""Deterministic cross-layer API route and HTTP call extraction (0 LLM tokens)."""

from __future__ import annotations

import re

from orbi.schema import ApiEndpoint

_PREFIX_ORIGIN_RE = re.compile(r"^(?:https?://[^/\s]+|\$\{[^}]+\})(/.*)$")
_TEMPLATE_EXPR_RE = re.compile(r"\$\{[^}]+\}")
_BRACE_PARAM_RE = re.compile(r"\{[^}/]+\}")
_COLON_PARAM_RE = re.compile(r"(?<=/):[A-Za-z_][A-Za-z0-9_]*")
_MULTI_SLASH_RE = re.compile(r"/{2,}")

_PY_ROUTER_PREFIX_RE = re.compile(
    r"""^\s*(\w+)\s*=\s*(?:APIRouter|Blueprint)\([^)]*\b(?:prefix|url_prefix)\s*=\s*["']([^"']+)["']""",
    re.MULTILINE,
)
_PY_ROUTE_RE = re.compile(
    r"""^\s*@(\w+)\.(get|post|put|patch|delete|api_route|route)\(\s*["'](/[^"']*)["']""",
    re.MULTILINE,
)
_JS_ROUTE_RE = re.compile(
    r"""\b(\w+)\.(get|post|put|patch|delete|all)\(\s*([`"'])(/[^`"']*)\3""",
)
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
}
_GO_ROUTE_RE = re.compile(
    r"""\.(HandleFunc|GET|POST|PUT|PATCH|DELETE)\(\s*"(/[^"]*)" """,
    re.VERBOSE,
)

_JS_API_LITERAL_RE = re.compile(
    r"""(["'`])((?:\$\{[^}]+\}|https?://[^/"'`\s]+)?/(?:api|v[12])/[^"'`\s]*)\1""",
)
_JS_METHOD_INLINE_RE = re.compile(r"""\bmethod\s*:\s*["'](GET|POST|PUT|PATCH|DELETE)["']""", re.IGNORECASE)
_JS_CALL_VERB_RE = re.compile(r"""\.(get|post|put|patch|delete)\s*\(\s*$""", re.IGNORECASE)
_JS_ROUTE_DEF_PREFIX_RE = re.compile(r"""\b\w+\.(?:get|post|put|patch|delete|all)\s*\(\s*$""", re.IGNORECASE)
_PY_CLIENT_CALL_RE = re.compile(
    r"""\b(?:httpx|requests|client|async_client)\.(get|post|put|patch|delete|request)\(\s*f?["']((?:https?://[^"'\s/]+|\{[^}]+\})?/(?:api|v[12])/[^"'\s]*)["']""",
    re.IGNORECASE,
)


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


def extract_api_routes(language: str, text: str) -> list[ApiEndpoint]:
    """Extract backend HTTP route handler definitions with exact 1-based line numbers."""
    lang = language.lower()
    routes: list[ApiEndpoint] = []
    seen: set[tuple[str, str, int]] = set()

    def _add(raw_path: str, method: str, line: int) -> None:
        norm = normalize_api_path(raw_path)
        if not norm:
            return
        key = (norm, method, line)
        if key not in seen:
            seen.add(key)
            routes.append(ApiEndpoint(path=norm, method=method, line=line))

    if lang == "python":
        prefixes = {m.group(1): m.group(2) for m in _PY_ROUTER_PREFIX_RE.finditer(text)}
        for m in _PY_ROUTE_RE.finditer(text):
            obj, verb, path = m.group(1), m.group(2).lower(), m.group(3)
            if obj in prefixes:
                path = f"{prefixes[obj].rstrip('/')}/{path.lstrip('/')}"
            method = "" if verb in ("api_route", "route") else verb.upper()
            _add(path, method, text.count("\n", 0, m.start()) + 1)
    elif lang in ("typescript", "javascript", "vue", "svelte"):
        for m in _JS_ROUTE_RE.finditer(text):
            obj, verb, path = m.group(1).lower(), m.group(2).lower(), m.group(4)
            if obj in _JS_NON_SERVER_OBJS:
                continue
            method = "" if verb == "all" else verb.upper()
            _add(path, method, text.count("\n", 0, m.start()) + 1)
    elif lang == "go":
        for m in _GO_ROUTE_RE.finditer(text):
            verb, path = m.group(1), m.group(2)
            method = "" if verb == "HandleFunc" else verb.upper()
            _add(path, method, text.count("\n", 0, m.start()) + 1)
    return routes


def extract_api_calls(language: str, text: str) -> list[ApiEndpoint]:
    """Extract outbound HTTP API calls with exact 1-based line numbers."""
    lang = language.lower()
    calls: list[ApiEndpoint] = []
    seen: set[tuple[str, str, int]] = set()

    def _add(raw_path: str, method: str, line: int) -> None:
        norm = normalize_api_path(raw_path)
        if not norm:
            return
        key = (norm, method, line)
        if key not in seen:
            seen.add(key)
            calls.append(ApiEndpoint(path=norm, method=method, line=line))

    if lang in ("typescript", "javascript", "vue", "svelte"):
        for line_no, line_text in enumerate(text.splitlines(), 1):
            stripped = line_text.lstrip()
            if stripped.startswith(("//", "*", "/*")):
                continue
            for m in _JS_API_LITERAL_RE.finditer(line_text):
                prefix = line_text[: m.start()]
                verb_m = _JS_CALL_VERB_RE.search(prefix)
                if verb_m:
                    obj_m = re.search(r"(\w+)\.(?:get|post|put|patch|delete)\s*\(\s*$", prefix, re.IGNORECASE)
                    if obj_m and obj_m.group(1).lower() not in _JS_NON_SERVER_OBJS:
                        continue
                    method = verb_m.group(1).upper()
                elif _JS_ROUTE_DEF_PREFIX_RE.search(prefix):
                    continue
                elif mm := _JS_METHOD_INLINE_RE.search(line_text[m.end() :]):
                    method = mm.group(1).upper()
                else:
                    method = ""
                _add(m.group(2), method, line_no)
    elif lang == "python":
        for m in _PY_CLIENT_CALL_RE.finditer(text):
            verb, raw_path = m.group(1).lower(), m.group(2)
            method = "" if verb == "request" else verb.upper()
            _add(raw_path, method, text.count("\n", 0, m.start()) + 1)
    return calls
