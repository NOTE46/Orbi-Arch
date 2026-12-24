"""Regression tests for ubranch AST API linker, router mounts, resolver guards, and iterative walkers."""

from __future__ import annotations

from pathlib import Path

import tree_sitter_language_pack as tslp
from orbi.api_linker import extract_api_endpoints_ast
from orbi.graph_builder import scan_local_repo, scan_local_repo_detailed
from orbi.lang_packs import DEFAULT_CACHE_DIR
from orbi.repo_adapter import resolve_local_repo
from orbi.scanner import scan_repository
from orbi.schema import validate_session
from tree_sitter import Parser


def test_express_passed_in_app_routes_and_linking(tmp_path: Path) -> None:
    """Item 1: passed-in Express app routes extract as GET/POST server routes and link from fetch()."""
    (tmp_path / "routes").mkdir()
    (tmp_path / "frontend").mkdir()

    users_js = "\n".join(
        [
            "const handler = (req, res) => res.json([]);",
            "module.exports = app => app.get('/api/users', handler);",
        ]
    ) + "\n"
    register_ts = "\n".join(
        [
            "export function registerRoutes(app: any) {",
            "  app.post('/api/users', (req: any, res: any) => res.json({}));",
            "}",
        ]
    ) + "\n"
    client_ts = "export const load = () => fetch('/api/users');\n"

    (tmp_path / "routes" / "users.js").write_text(users_js, encoding="utf-8")
    (tmp_path / "routes" / "register.ts").write_text(register_ts, encoding="utf-8")
    (tmp_path / "frontend" / "client.ts").write_text(client_ts, encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert [(r.path, r.method) for r in by_path["routes/users.js"].api_routes] == [("/api/users", "GET")]
    assert by_path["routes/users.js"].api_calls == []
    assert [(r.path, r.method) for r in by_path["routes/register.ts"].api_routes] == [("/api/users", "POST")]
    assert by_path["routes/register.ts"].api_calls == []

    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("frontend/client.ts", "routes/users.js") in lld_pairs
    assert ("frontend/client.ts", "routes/register.ts") in lld_pairs


def test_module_level_url_constants_linked_only_when_used(tmp_path: Path) -> None:
    """Item 2: top-level URL constants resolve inside calls while unused exported constants emit 0 calls."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir()

    (tmp_path / "frontend" / "src" / "users.ts").write_text(
        "const USERS = '/api/users';\nexport async function load() { return fetch(USERS); }\n",
        encoding="utf-8",
    )
    (tmp_path / "frontend" / "src" / "items.ts").write_text(
        "const BASE = '/api/items';\nfetch(BASE);\n",
        encoding="utf-8",
    )
    (tmp_path / "frontend" / "src" / "unused.ts").write_text(
        "export const HELP_LINK = '/api/users';\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "server.py").write_text(
        "\n".join(
            [
                "from fastapi import FastAPI",
                "app = FastAPI()",
                '@app.get("/api/users")',
                "def users(): return []",
                '@app.get("/api/items")',
                "def items(): return []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/src/unused.ts"].api_calls == []
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("frontend/src/users.ts", "backend/server.py") in lld_pairs
    assert ("frontend/src/items.ts", "backend/server.py") in lld_pairs
    assert ("frontend/src/unused.ts", "backend/server.py") not in lld_pairs


def test_axios_config_object_calls_extracted_and_linked(tmp_path: Path) -> None:
    """Item 3: axios/apiClient config-object style calls extract paths/methods and link to backend."""
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend").mkdir()

    client_ts = "\n".join(
        [
            "const axios = Object.assign((cfg: any) => cfg, { request: (cfg: any) => cfg });",
            "const apiClient = (cfg: any) => cfg;",
            "export function run() {",
            "  axios({ url: '/api/users', method: 'post' });",
            "  axios.request({ url: '/api/users' });",
            "  apiClient({ method: 'GET', url: '/api/items' });",
            "}",
        ]
    ) + "\n"
    server_py = "\n".join(
        [
            "from fastapi import FastAPI",
            "app = FastAPI()",
            '@app.post("/api/users")',
            "def create_user(): return {}",
            '@app.get("/api/users")',
            "def list_users(): return []",
            '@app.get("/api/items")',
            "def list_items(): return []",
        ]
    ) + "\n"

    (tmp_path / "frontend" / "src" / "client.ts").write_text(client_ts, encoding="utf-8")
    (tmp_path / "backend" / "server.py").write_text(server_py, encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert [(c.path, c.method) for c in by_path["frontend/src/client.ts"].api_calls] == [
        ("/api/users", "POST"),
        ("/api/users", ""),
        ("/api/items", "GET"),
    ]
    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert lld_edges[("frontend/src/client.ts", "backend/server.py")] == [4, 5, 6]


def test_non_http_receivers_ignored(tmp_path: Path) -> None:
    """Item 4: cache, map, headers, and localStorage calls never extract as API routes or calls."""
    src_text = "\n".join(
        [
            "cache.get('/api/users');",
            "myMap.get('/api/users');",
            "headers.get('/api/users');",
            "localStorage.getItem('/api/users');",
            "cache.delete('/api/users');",
        ]
    ) + "\n"
    (tmp_path / "cache.ts").write_text(src_text, encoding="utf-8")

    scan = scan_repository(resolve_local_repo(str(tmp_path)))
    f = scan.files[0]
    assert f.api_routes == []
    assert f.api_calls == []

    # Also verify extract_api_endpoints_ast directly on parsed TypeScript AST
    tslp.configure(tslp.PackConfig(cache_dir=str(DEFAULT_CACHE_DIR.resolve())))
    raw_bytes = src_text.encode("utf-8")
    tree = Parser(tslp.get_language("typescript")).parse(raw_bytes)
    routes, calls = extract_api_endpoints_ast("typescript", tree.root_node, raw_bytes)
    assert routes == []
    assert calls == []


def test_direct_callee_token_matching(tmp_path: Path) -> None:
    """Item 5: unrelated substring callees like capitalize/rapidFormat are ignored; apiFetch matches."""
    (tmp_path / "ignored.ts").write_text(
        "capitalize('/api/users');\nrapidFormat('/api/users');\n",
        encoding="utf-8",
    )
    (tmp_path / "real.ts").write_text(
        "apiFetch('/api/users');\n",
        encoding="utf-8",
    )

    scan = scan_repository(resolve_local_repo(str(tmp_path)))
    by_path = {f.rel_path: f for f in scan.files}
    assert by_path["ignored.ts"].api_calls == []
    assert [(c.path, c.method) for c in by_path["real.ts"].api_calls] == [("/api/users", "")]


def test_fastapi_empty_route_and_include_router_mounts(tmp_path: Path) -> None:
    """Item 6: single-file APIRouter prefix + cross-file include_router mount resolve and label HTTP (2 routes)."""
    single_repo = tmp_path / "single"
    single_repo.mkdir()
    (single_repo / "api.py").write_text(
        "\n".join(
            [
                "from fastapi import APIRouter",
                'router = APIRouter(prefix="/api/users")',
                '@router.get("")',
                "def list_users(): return []",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    single_scan = scan_repository(resolve_local_repo(str(single_repo)))
    assert [(r.path, r.method) for r in single_scan.files[0].api_routes] == [("/api/users", "GET")]

    repo = tmp_path / "mounted"
    (repo / "backend").mkdir(parents=True)
    (repo / "frontend").mkdir()
    (repo / "backend" / "users.py").write_text(
        "\n".join(
            [
                "from fastapi import APIRouter",
                "router = APIRouter()",
                '@router.get("")',
                "def list_users(): return []",
                '@router.get("/{user_id}")',
                "def get_user(user_id: str): return {'id': user_id}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (repo / "backend" / "main.py").write_text(
        "\n".join(
            [
                "from fastapi import FastAPI",
                "from users import router",
                "app = FastAPI()",
                'app.include_router(router, prefix="/api/users")',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (repo / "frontend" / "api.ts").write_text(
        "\n".join(
            [
                "export const listUsers = () => fetch('/api/users');",
                "export const getUser = (id: string) => fetch(`/api/users/${id}`);",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    session, _ = scan_local_repo(str(repo))
    assert validate_session(session) == []
    lld_edges = {(e.source, e.target): e for e in session.edges if e.scope == "lld"}
    edge = lld_edges[("frontend/api.ts", "backend/users.py")]
    assert edge.label == "HTTP (2 routes)"
    assert sorted(ev.line for ev in edge.evidence) == [1, 2]
    hld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "hld"}
    assert ("c_frontend", "c_backend") in hld_pairs


def test_local_stdlib_package_init_import_and_os_guard(tmp_path: Path) -> None:
    """Item 7: `from platform import x` links to local platform/__init__.py; `from os import path` misses stray os.py."""
    plat_repo = tmp_path / "plat_repo"
    (plat_repo / "platform").mkdir(parents=True)
    (plat_repo / "platform" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    (plat_repo / "platform" / "api.py").write_text("y = 2\n", encoding="utf-8")
    (plat_repo / "app.py").write_text("from platform import x\n\nVAL = x\n", encoding="utf-8")

    session, _ = scan_local_repo(str(plat_repo))
    assert validate_session(session) == []
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("app.py", "platform/__init__.py") in lld_pairs

    os_repo = tmp_path / "os_repo"
    os_repo.mkdir()
    (os_repo / "os.py").write_text("path = 'fake'\n", encoding="utf-8")
    (os_repo / "consumer.py").write_text("from os import path\n\nVAL = path\n", encoding="utf-8")

    os_session, _ = scan_local_repo(str(os_repo))
    assert validate_session(os_session) == []
    assert [e for e in os_session.edges if e.scope == "lld"] == []


def test_node_builtin_subpaths_ignored_while_local_resolves(tmp_path: Path) -> None:
    """Item 8: Node builtin subpaths produce 0 edges while non-builtin multi-segment imports resolve."""
    for sub in ("fs", "path", "stream", "utils"):
        (tmp_path / "src" / sub).mkdir(parents=True)
    (tmp_path / "src" / "fs" / "promises.ts").write_text("export const a = 1;\n", encoding="utf-8")
    (tmp_path / "src" / "path" / "posix.ts").write_text("export const b = 2;\n", encoding="utf-8")
    (tmp_path / "src" / "stream" / "promises.ts").write_text("export const c = 3;\n", encoding="utf-8")
    (tmp_path / "src" / "utils" / "promises.ts").write_text("export const d = 4;\n", encoding="utf-8")
    (tmp_path / "src" / "App.ts").write_text(
        "\n".join(
            [
                "import { a } from 'fs/promises';",
                "import { b } from 'path/posix';",
                "import { c } from 'stream/promises';",
                "import { d } from 'utils/promises';",
                "export const out = [a, b, c, d];",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert lld_edges == {("src/App.ts", "src/utils/promises.ts"): [4]}


def test_tsconfig_references_resolves_app_baseurl(tmp_path: Path) -> None:
    """Item 9: tsconfig.json references ./tsconfig.app.json propagates baseUrl='src' to root dir."""
    (tmp_path / "src").mkdir()
    (tmp_path / "tsconfig.json").write_text(
        '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}\n',
        encoding="utf-8",
    )
    (tmp_path / "tsconfig.app.json").write_text(
        '{"compilerOptions": {"baseUrl": "src"}}\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "utils.ts").write_text("export default 1;\n", encoding="utf-8")
    (tmp_path / "src" / "App.tsx").write_text("import u from 'utils';\nexport const x = u;\n", encoding="utf-8")

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    assert scan.ts_base_urls[""] == "src"
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("src/App.tsx", "src/utils.ts") in lld_pairs


def test_deep_expressions_do_not_trigger_recursion_error(tmp_path: Path) -> None:
    """Item 10: 1500-term binary expressions in Python and TS parse iteratively with imports preserved."""
    (tmp_path / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "deep.py").write_text("import helper\nx = " + " + ".join(["1"] * 1500) + "\n", encoding="utf-8")
    (tmp_path / "helper.ts").write_text("export const h = 1;\n", encoding="utf-8")
    (tmp_path / "deep.ts").write_text(
        "import { h } from './helper';\nconst x = " + " + ".join(["1"] * 1500) + ";\nexport { h, x };\n",
        encoding="utf-8",
    )

    session, _ = scan_local_repo(str(tmp_path))
    assert validate_session(session) == []
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("deep.py", "helper.py") in lld_pairs
    assert ("deep.ts", "helper.ts") in lld_pairs


def test_api_get_callback_is_client_while_api_router_is_route(tmp_path: Path) -> None:
    """Item 11: api.get(..., cb) extracts as a client call; apiRouter.get(..., handler) stays a server route."""
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()
    (tmp_path / "routes").mkdir()

    (tmp_path / "frontend" / "client.ts").write_text(
        "export const load = () => api.get('/api/users', (res: any) => res);\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "server.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/users')\ndef list_users(): return []\n",
        encoding="utf-8",
    )
    (tmp_path / "routes" / "api.ts").write_text(
        "const handler = (req: any, res: any) => res.json([]);\napiRouter.get('/api/users', handler);\n",
        encoding="utf-8",
    )

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/client.ts"].api_routes == []
    assert [(c.path, c.method) for c in by_path["frontend/client.ts"].api_calls] == [("/api/users", "GET")]
    assert [(r.path, r.method) for r in by_path["routes/api.ts"].api_routes] == [("/api/users", "GET")]
    assert by_path["routes/api.ts"].api_calls == []

    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("frontend/client.ts", "backend/server.py") in lld_pairs


def test_jquery_get_is_client_call(tmp_path: Path) -> None:
    """Item 12: jQuery $.get calls extract as GET client calls, never server routes."""
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()

    (tmp_path / "frontend" / "jq.js").write_text(
        "$.get('/api/users');\n$.get('/api/users', (d) => d);\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "server.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/users')\ndef list_users(): return []\n",
        encoding="utf-8",
    )

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/jq.js"].api_routes == []
    assert [(c.path, c.method, c.line) for c in by_path["frontend/jq.js"].api_calls] == [
        ("/api/users", "GET", 1),
        ("/api/users", "GET", 2),
    ]
    lld_edges = {(e.source, e.target): sorted(ev.line for ev in e.evidence) for e in session.edges if e.scope == "lld"}
    assert lld_edges[("frontend/jq.js", "backend/server.py")] == [1, 2]


def test_use_swr_is_client_call(tmp_path: Path) -> None:
    """Item 13: useSWR('/api/users', fetcher) extracts as a client call and links to backend."""
    (tmp_path / "frontend").mkdir()
    (tmp_path / "backend").mkdir()

    (tmp_path / "frontend" / "users.tsx").write_text(
        "const fetcher = (url: string) => url;\nexport const Users = () => useSWR('/api/users', fetcher);\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "server.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/users')\ndef list_users(): return []\n",
        encoding="utf-8",
    )

    session, _, scan = scan_local_repo_detailed(str(tmp_path))
    assert validate_session(session) == []
    by_path = {f.rel_path: f for f in scan.files}

    assert by_path["frontend/users.tsx"].api_routes == []
    assert [(c.path, c.method) for c in by_path["frontend/users.tsx"].api_calls] == [("/api/users", "")]
    lld_pairs = {(e.source, e.target) for e in session.edges if e.scope == "lld"}
    assert ("frontend/users.tsx", "backend/server.py") in lld_pairs
