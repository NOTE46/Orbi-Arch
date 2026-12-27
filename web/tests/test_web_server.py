"""Offline tests for the standalone ORBI-ARCH public web backend."""

from __future__ import annotations

import ast
import asyncio
import gzip
import io
import json
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
for _p in (str(_REPO_ROOT), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import orbi.scanner as orbi_scanner  # noqa: E402
from orbi.metrics import compute_analysis  # noqa: E402
from orbi.schema import RenderSession, validate_session  # noqa: E402

from web.server.app import _worker_env, create_web_app  # noqa: E402
from web.server.cache import GzipLRUCache  # noqa: E402
from web.server.config import WebConfig, parse_github_repo  # noqa: E402
from web.server.rate_limit import SlidingWindowRateLimiter  # noqa: E402
from web.server.worker import (  # noqa: E402
    Capped,
    LimitExceededError,
    WorkerError,
    _SafeGitHubRedirectHandler,
    extract_tarball_stream,
    scan_extracted_repo,
)


def _make_tar_gz(
    entries: list[tuple[str, bytes | str, str]],
    *,
    pax_comment: str | None = None,
) -> bytes:
    """Build an in-memory .tar.gz archive; entry tuple is (name, payload, kind)."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        with tarfile.open(
            fileobj=gz,
            mode="w",
            format=tarfile.PAX_FORMAT,
            pax_headers={"comment": pax_comment} if pax_comment is not None else None,
        ) as tar:
            for name, payload, kind in entries:
                info = tarfile.TarInfo(name=name)
                if kind == "symlink":
                    info.type = tarfile.SYMTYPE
                    info.linkname = str(payload)
                    tar.addfile(info)
                elif kind == "file":
                    data = payload.encode("utf-8") if isinstance(payload, str) else payload
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
                else:
                    raise ValueError(f"Unsupported test entry kind: {kind}")
    return buf.getvalue()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("fastapi/fastapi", ("fastapi", "fastapi")),
        ("https://github.com/fastapi/fastapi", ("fastapi", "fastapi")),
        ("https://github.com/FastAPI/FastAPI.git/", ("fastapi", "fastapi")),
        ("https://github.com/org_1/repo.name.git", ("org_1", "repo.name")),
    ],
)
def test_parse_github_repo_accepts_valid(raw: str, expected: tuple[str, str]) -> None:
    assert parse_github_repo(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "http://github.com/a/b",
        "https://evil.com/a/b",
        "https://127.0.0.1/a/b",
        "https://github.com:443/a/b",
        "file:///etc/passwd",
        "https://user@github.com/a/b",
        "../etc/passwd",
        "a/..",
        "./repo",
        "a/b?x=1",
        "a/b#frag",
        "a/b ",
        "127.0.0.1/repo",
        "owner/127.0.0.1",
        "a\\b",
    ],
)
def test_parse_github_repo_rejects_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_github_repo(bad)


def test_capped_download_and_decompressed_bomb_guards(tmp_path: Path) -> None:
    raw = b"x" * 200
    capped = Capped(io.BytesIO(raw), 100, "download_limit")
    with pytest.raises(LimitExceededError) as exc_info:
        capped.read(-1)
    assert exc_info.value.code == "download_limit"

    # Tiny compressed payload that expands well beyond decompressed limit (tests read + read1 metering)
    bomb_bytes = gzip.compress(b"0" * 20_000, compresslevel=9)
    assert len(bomb_bytes) < 500
    with pytest.raises(LimitExceededError) as exc_decomp:
        extract_tarball_stream(
            io.BytesIO(bomb_bytes),
            tmp_path / "bomb",
            max_download_bytes=50_000,
            max_decompressed_bytes=4_096,
        )
    assert exc_decomp.value.code == "decompressed_limit"

    # Also verify read1() itself enforces limit on underlying stream
    r1_capped = Capped(io.BytesIO(b"a" * 64), 16, "decompressed_limit")
    with pytest.raises(LimitExceededError) as exc_r1:
        r1_capped.read1(-1)
    assert exc_r1.value.code == "decompressed_limit"


def test_tarball_safety_filtering_pax_sha_and_worker_scan(tmp_path: Path) -> None:
    pax = "a" * 40
    archive = _make_tar_gz(
        [
            ("demo-sha/src/app.py", "from src.util import helper\nprint(helper())\n", "file"),
            ("demo-sha/src/util.py", "def helper():\n    return 1\n", "file"),
            ("demo-sha/src/link.py", "/etc/passwd", "symlink"),
            ("demo-sha/../../evil.py", "print('escape')\n", "file"),
            ("demo-sha/node_modules/x.js", "export const bad = 1;\n", "file"),
            ("demo-sha/big.py", b"x = 1\n" * 60_000, "file"),
        ],
        pax_comment=pax,
    )
    dest = tmp_path / "unpacked"
    stats = extract_tarball_stream(io.BytesIO(archive), dest)

    extracted = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert extracted == ["src/app.py", "src/util.py"]
    assert stats.pax_sha == pax
    assert stats.total_code_files == 2

    payload = scan_extracted_repo("org", "demo", dest, stats)
    session = RenderSession.model_validate(payload["session"])
    assert validate_session(session) == []
    assert session.session.name == "org/demo"
    assert session.session.source_type == "github"
    assert session.session.source_ref == "https://github.com/org/demo"
    assert session.session.dirty is False
    assert session.session.commit_sha == pax[:7]
    assert session.session.commit_sha != "nogit00"
    assert payload["scan_meta"]["full_commit_sha"] == pax
    assert str(dest) not in json.dumps(payload)
    assert "orbi-web-" not in json.dumps(payload)


def test_redirect_handler_blocks_unsafe_targets() -> None:
    handler = _SafeGitHubRedirectHandler()
    req = urllib.request.Request("https://github.com/a/b/archive/HEAD.tar.gz")
    for bad_url in (
        "http://codeload.github.com/a/b/tar.gz/HEAD",
        "https://evil.example.com/a/b/tar.gz/HEAD",
        "https://127.0.0.1/secret",
        "https://codeload.github.com:8443/a/b/tar.gz/HEAD",
    ):
        with pytest.raises(WorkerError) as exc_info:
            handler.redirect_request(req, None, 302, "Found", {}, bad_url)
        assert exc_info.value.code == "upstream_error"


def test_unpacked_file_limit_and_partial_scan_meta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    six_files = [(f"r-s/pkg/mod_{i}.py", f"VAL = {i}\n", "file") for i in range(6)]
    with pytest.raises(LimitExceededError) as exc_info:
        extract_tarball_stream(
            io.BytesIO(_make_tar_gz(six_files)),
            tmp_path / "too_many",
            max_unpacked_files=5,
        )
    assert exc_info.value.code == "file_limit"

    ten_files = [(f"r-s/pkg/mod_{i}.py", f"VAL = {i}\n", "file") for i in range(10)]
    dest = tmp_path / "partial"
    stats = extract_tarball_stream(io.BytesIO(_make_tar_gz(ten_files)), dest, max_unpacked_files=20)
    monkeypatch.setattr(orbi_scanner, "MAX_SCAN_FILES", 5)

    payload = scan_extracted_repo("org", "big", dest, stats)
    assert payload["scan_meta"]["total_code_files"] == 10
    assert payload["scan_meta"]["files_scanned"] == 5
    assert payload["scan_meta"]["truncated"] is True
    assert payload["session"]["session"]["stats"]["files_scanned"] == 5


def test_subprocess_timeout_kills_worker_and_cleans_temp_dir() -> None:
    seen_dirs: list[Path] = []

    def sleeper_cmd(_owner: str, _repo: str, work_dir: Path) -> list[str]:
        seen_dirs.append(work_dir)
        return [sys.executable, "-c", "import time; time.sleep(10)"]

    cfg = WebConfig(worker_timeout_sec=0.3, rl_ip_per_min=10, rl_ip_per_hour=100, rl_global_per_hour=100)
    app = create_web_app(config=cfg, worker_cmd_builder=sleeper_cmd)

    with TestClient(app) as client:
        resp = client.get("/api/scan?repo=org/slow")
    assert resp.status_code == 504
    assert len(seen_dirs) == 1
    assert not seen_dirs[0].exists()


def test_rate_limiter_quotas_and_bounded_memory() -> None:
    now = 1_000.0
    limiter = SlidingWindowRateLimiter(
        ip_per_min=2,
        ip_per_hour=3,
        cached_per_min=2,
        global_per_hour=4,
        max_tracked_ips=20,
        clock=lambda: now,
    )
    assert limiter.check_uncached("1.1.1.1") == (True, 0, "")
    assert limiter.check_uncached("1.1.1.1") == (True, 0, "")
    allowed, retry, reason = limiter.check_uncached("1.1.1.1")
    assert (allowed, reason) == (False, "ip")
    assert retry >= 1

    # Advance past minute window -> 3rd succeeds, 4th hits hourly per-IP cap
    now += 61.0
    assert limiter.check_uncached("1.1.1.1") == (True, 0, "")
    allowed, retry, reason = limiter.check_uncached("1.1.1.1")
    assert (allowed, reason) == (False, "ip")
    assert retry >= 1

    # Global hourly cap triggers 503 reason="global"
    assert limiter.check_uncached("2.2.2.2") == (True, 0, "")
    allowed, retry, reason = limiter.check_uncached("3.3.3.3")
    assert (allowed, reason) == (False, "global")
    assert retry >= 1

    # Bounded IP tracking memory
    for i in range(70):
        limiter.check_cached(f"10.0.0.{i}")
    assert len(limiter._cached_buckets) <= 20


def test_gzip_lru_cache_ttl_and_eviction() -> None:
    now = 100.0
    cache = GzipLRUCache(ttl_sec=60, max_entries=2, max_bytes=1024, clock=lambda: now)
    assert cache.set_json("a/b", b'{"n":1}') is not None
    assert cache.set_json("c/d", b'{"n":2}') is not None
    assert cache.get("a/b") is not None  # mark a/b MRU
    assert cache.set_json("e/f", b'{"n":3}') is not None
    assert cache.get("c/d") is None  # LRU evicted
    assert cache.get("a/b") is not None
    now += 61.0
    assert cache.get("a/b") is None  # TTL expired


def test_single_flight_concurrency_cap_and_cache_hit(tmp_path: Path) -> None:
    counter_file = tmp_path / "calls.txt"

    def mock_worker_cmd(owner: str, repo: str, _work_dir: Path) -> list[str]:
        code = (
            "import json, pathlib, time; "
            f"p = pathlib.Path({str(counter_file)!r}); "
            "p.write_text((p.read_text() if p.exists() else '') + 'x', encoding='utf-8'); "
            "time.sleep(0.25); "
            f"print(json.dumps({{'session': {{'ok': True, 'repo': '{owner}/{repo}'}}, 'scan_meta': {{}}}}))"
        )
        return [sys.executable, "-c", code]

    cfg = WebConfig(
        max_concurrent_scans=1,
        worker_timeout_sec=5.0,
        rl_ip_per_min=10,
        rl_ip_per_hour=100,
        rl_global_per_hour=100,
        rl_cached_per_min=30,
        trust_proxy_header="X-Real-IP",
    )
    app = create_web_app(config=cfg, worker_cmd_builder=mock_worker_cmd)

    async def _run() -> tuple[httpx.Response, httpx.Response, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            t1 = asyncio.create_task(client.get("/api/scan?repo=org/demo", headers={"X-Real-IP": "1.1.1.1"}))
            await asyncio.sleep(0.05)
            t2 = asyncio.create_task(client.get("/api/scan?repo=org/demo", headers={"X-Real-IP": "2.2.2.2"}))
            busy = await client.get("/api/scan?repo=org/other", headers={"X-Real-IP": "3.3.3.3"})
            r1, r2 = await asyncio.gather(t1, t2)
            r3 = await client.get("/api/scan?repo=org/demo", headers={"X-Real-IP": "4.4.4.4"})
            return r1, r2, busy, r3

    r1, r2, busy, r3 = asyncio.run(_run())
    assert r1.status_code == 200 and r1.headers["x-orbi-cache"] == "MISS"
    assert r2.status_code == 200 and r2.headers["x-orbi-cache"] == "HIT"
    assert busy.status_code == 503 and busy.headers.get("retry-after") == "10"
    assert r3.status_code == 200 and r3.headers["x-orbi-cache"] == "HIT"
    assert counter_file.read_text(encoding="utf-8") == "x"


def test_zero_local_or_ai_routes_and_forbidden_imports(tmp_path: Path) -> None:
    demos = tmp_path / "demos"
    demos.mkdir()
    (demos / "sample-repo.json").write_text('{"demo": true}', encoding="utf-8")
    app = create_web_app(config=WebConfig(demos_dir=demos, ui_dist_dir=tmp_path / "nodist"))

    with TestClient(app) as client:
        assert client.get("/api/health").json()["mode"] == "web"
        assert client.get("/api/demos").json() == {"demos": ["sample-repo"]}
        assert client.get("/api/demos/sample-repo").json() == {"demo": True}
        assert client.get("/api/demos/../evil").status_code == 404
        for path in ("/api/vault", "/api/settings", "/api/sessions", "/api/ai"):
            assert client.get(path).status_code == 404

    # Verify zero forbidden imports and zero git CLI calls in web/server
    forbidden = {"orbi.server", "orbi.vault", "orbi.llm", "orbi.synthesizer", "orbi.db"}
    for py_file in (Path(__file__).resolve().parents[1] / "server").glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in forbidden, f"{py_file.name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module not in forbidden, f"{py_file.name} imports from {node.module}"
        assert '["git"' not in py_file.read_text(encoding="utf-8")


def test_temp_dir_sweep_cleans_stale_orbi_web_dirs() -> None:
    stale = Path(tempfile.gettempdir()) / "orbi-web-stale-test-cleanup"
    stale.mkdir(exist_ok=True)
    try:
        app = create_web_app()
        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
        assert not stale.exists()
    finally:
        if stale.exists():
            stale.rmdir()


def test_precomputed_analysis_matches_compute_analysis(tmp_path: Path) -> None:
    archive = _make_tar_gz(
        [
            ("r-s/api/server.py", "import data.store\n\ndef handle():\n    return data.store.get()\n", "file"),
            ("r-s/data/store.py", "def get():\n    return 1\n", "file"),
        ]
    )
    dest = tmp_path / "analysis_repo"
    stats = extract_tarball_stream(io.BytesIO(archive), dest)
    payload = scan_extracted_repo("org", "analysis", dest, stats)
    session = RenderSession.model_validate(payload["session"])

    assert set(payload["analysis"].keys()) == {"hld", "lld"}
    for scope in ("hld", "lld"):
        expected = compute_analysis(session, scope)
        got = payload["analysis"][scope]
        assert got == expected
        assert got["scope"] == scope
        assert "cycles" in got and "nodes" in got and "hotspots" in got
        assert any("blast_radius" in h for h in got["hotspots"])


def test_honest_rules_report_passed_incomplete_and_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Complete clean repo -> passed
    clean_arch = _make_tar_gz(
        [
            ("r-s/api/a.py", "import data.b\n", "file"),
            ("r-s/data/b.py", "X = 1\n", "file"),
            ("r-s/.orbiarch.toml", "[rules]\nmax_cycles = 0\n", "file"),
        ]
    )
    clean_dest = tmp_path / "clean"
    clean_stats = extract_tarball_stream(io.BytesIO(clean_arch), clean_dest)
    clean_payload = scan_extracted_repo("org", "clean", clean_dest, clean_stats)
    clean_report = clean_payload["rules_report"]
    assert clean_report["status"] == "passed"
    assert clean_report["passed"] is True
    assert clean_report["scope"] == "hld"
    assert clean_report["partial"] is False
    assert clean_report["exit_code"] == 0

    # 2. Partial clean repo -> incomplete (never falsely passed!)
    partial_entries = [(f"r-s/p{i}/m{i}.py", f"VAL = {i}\n", "file") for i in range(5)]
    partial_entries.append(("r-s/.orbiarch.toml", "[rules]\nmax_cycles = 0\n", "file"))
    partial_dest = tmp_path / "partial_clean"
    partial_stats = extract_tarball_stream(io.BytesIO(_make_tar_gz(partial_entries)), partial_dest)
    monkeypatch.setattr(orbi_scanner, "MAX_SCAN_FILES", 3)

    partial_payload = scan_extracted_repo("org", "partial", partial_dest, partial_stats)
    partial_report = partial_payload["rules_report"]
    assert partial_report["status"] == "incomplete"
    assert partial_report["passed"] is False
    assert partial_report["scope"] == "hld"
    assert partial_report["partial"] is True
    assert partial_report["exit_code"] == 2
    assert partial_payload["scan_meta"]["truncated"] is True
    assert partial_payload["scan_meta"]["total_code_files"] == 5

    # 3. Partial repo with cycle violation inside cap -> failed (with partial=True)
    cyc_entries = [
        ("r-s/a/m.py", "import b.m\n", "file"),
        ("r-s/b/m.py", "import a.m\n", "file"),
        ("r-s/c/m.py", "X = 1\n", "file"),
        ("r-s/d/m.py", "Y = 2\n", "file"),
        ("r-s/.orbiarch.toml", "[rules]\nmax_cycles = 0\n", "file"),
    ]
    cyc_dest = tmp_path / "partial_cycle"
    cyc_stats = extract_tarball_stream(io.BytesIO(_make_tar_gz(cyc_entries)), cyc_dest)
    cyc_payload = scan_extracted_repo("org", "cycle", cyc_dest, cyc_stats)
    cyc_report = cyc_payload["rules_report"]
    assert cyc_report["status"] == "failed"
    assert cyc_report["passed"] is False
    assert cyc_report["scope"] == "hld"
    assert cyc_report["partial"] is True
    assert cyc_report["exit_code"] == 1


def test_proxy_header_ignored_by_default_and_honored_when_configured() -> None:
    def fast_worker(owner: str, repo: str, _work_dir: Path) -> list[str]:
        code = f"import json; print(json.dumps({{'session': {{'ok': True, 'repo': '{owner}/{repo}'}}, 'scan_meta': {{}}}}))"
        return [sys.executable, "-c", code]

    async def _send_two(cfg: WebConfig) -> tuple[int, int]:
        app = create_web_app(config=cfg, worker_cmd_builder=fast_worker)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            r1 = await client.get("/api/scan?repo=org/one", headers={"X-Real-IP": "1.1.1.1"})
            r2 = await client.get("/api/scan?repo=org/two", headers={"X-Real-IP": "2.2.2.2"})
            return r1.status_code, r2.status_code

    default_cfg = WebConfig(
        worker_timeout_sec=5.0,
        rl_ip_per_min=1,
        rl_ip_per_hour=10,
        rl_global_per_hour=50,
    )
    assert default_cfg.trust_proxy_header == ""
    assert asyncio.run(_send_two(default_cfg)) == (200, 429)

    trusted_cfg = WebConfig(
        worker_timeout_sec=5.0,
        rl_ip_per_min=1,
        rl_ip_per_hour=10,
        rl_global_per_hour=50,
        trust_proxy_header="X-Real-IP",
    )
    assert asyncio.run(_send_two(trusted_cfg)) == (200, 200)


def test_unsupported_code_extensions_reported_cleanly(tmp_path: Path) -> None:
    archive = _make_tar_gz(
        [
            ("r-s/src/main.zig", "pub fn main() void {}\n", "file"),
            ("r-s/src/util.zig", "pub const x = 1;\n", "file"),
            ("r-s/lib/app.ex", "defmodule App do\nend\n", "file"),
            ("r-s/README.md", "# Docs\n", "file"),
        ]
    )
    dest = tmp_path / "unsupported_repo"
    stats = extract_tarball_stream(io.BytesIO(archive), dest)
    assert stats.unsupported_exts == {".zig": 2, ".ex": 1}

    payload = scan_extracted_repo("org", "zigex", dest, stats)
    session = RenderSession.model_validate(payload["session"])
    assert validate_session(session) == []
    assert payload["session"]["session"]["stats"]["files_scanned"] == 0
    assert payload["rules_report"] is None
    assert payload["scan_meta"]["detected_unsupported_exts"] == [".zig", ".ex"]
    assert "Kotlin" in payload["scan_meta"]["supported_languages"]


def test_treesitter_cache_env_forwarded_to_worker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    custom_dir = str(tmp_path / "custom_ts_cache")
    monkeypatch.setenv("ORBI_TREESITTER_CACHE", custom_dir)
    cfg = WebConfig.from_env()
    assert cfg.treesitter_cache_dir == custom_dir
    assert _worker_env(cfg)["ORBI_TREESITTER_CACHE"] == custom_dir

    monkeypatch.delenv("ORBI_TREESITTER_CACHE", raising=False)
    empty_cfg = WebConfig.from_env()
    assert empty_cfg.treesitter_cache_dir == ""
    assert "ORBI_TREESITTER_CACHE" not in _worker_env(empty_cfg)


def test_static_demos_served_as_json_with_traversal_guards(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    demos_dir = dist_dir / "demos"
    demos_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>spa</body></html>", encoding="utf-8")
    (demos_dir / "manifest.json").write_text(
        json.dumps({"demos": [{"slug": "orbi-arch", "name": "Orbi-Arch"}]}),
        encoding="utf-8",
    )
    (demos_dir / "orbi-arch.json").write_text(
        json.dumps({"session": {"ok": True}, "scan_meta": {}}),
        encoding="utf-8",
    )
    (demos_dir / "secret.txt").write_text("nope", encoding="utf-8")

    cfg = WebConfig(ui_dist_dir=dist_dir, demos_dir=tmp_path / "empty_demos")
    app = create_web_app(config=cfg)

    with TestClient(app) as client:
        index_resp = client.get("/")
        assert index_resp.status_code == 200
        assert "text/html" in index_resp.headers["content-type"]

        manifest_resp = client.get("/demos/manifest.json")
        assert manifest_resp.status_code == 200
        assert "application/json" in manifest_resp.headers["content-type"]
        assert manifest_resp.json()["demos"][0]["slug"] == "orbi-arch"

        demo_resp = client.get("/demos/orbi-arch.json")
        assert demo_resp.status_code == 200
        assert "application/json" in demo_resp.headers["content-type"]
        assert demo_resp.json()["session"] == {"ok": True}

        assert client.get("/demos/missing.json").status_code == 404
        assert client.get("/demos/secret.txt").status_code == 404
        assert client.get("/demos/..%2Findex.html").status_code == 404
        assert client.get("/demos/..%5Cindex.html").status_code == 404
        assert client.get("/demos/").status_code == 404
