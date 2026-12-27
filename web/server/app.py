"""Standalone hardened FastAPI service for ORBI-ARCH Web (zero AI, zero local DB)."""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from web.server.cache import CacheEntry, GzipLRUCache
from web.server.config import WebConfig, parse_github_repo
from web.server.rate_limit import SlidingWindowRateLimiter, get_client_ip
from web.server.worker import (
    EXIT_INVALID_ARCHIVE,
    EXIT_LIMIT_EXCEEDED,
    EXIT_REPO_NOT_FOUND,
    WorkerError,
)

WEB_VERSION = "0.3.5"
_DEMO_SLUG_RE = re.compile(r"^[a-z0-9-]+$")
_DEMO_FILE_RE = re.compile(r"^[a-z0-9-]+\.json$")
_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
_ERROR_STATUS = {
    "repo_not_found": 404,
    "limit_exceeded": 422,
    "download_limit": 422,
    "decompressed_limit": 422,
    "entry_limit": 422,
    "file_limit": 422,
    "unpacked_limit": 422,
    "invalid_archive": 422,
    "upstream_error": 502,
    "timeout": 504,
}


class ScanRequest(BaseModel):
    repo: str


def build_worker_cmd(owner: str, repo: str, work_dir: Path) -> list[str]:
    """Build subprocess argv for the isolated tarball scan worker."""
    return [sys.executable, "-m", "web.server.worker", owner, repo, str(work_dir)]


def _sweep_stale_temp_dirs() -> None:
    tmp_root = Path(tempfile.gettempdir())
    try:
        for item in tmp_root.iterdir():
            if item.name.startswith("orbi-web-") and item.is_dir() and not item.is_symlink():
                shutil.rmtree(item, ignore_errors=True)
    except OSError:
        pass


def _worker_env(cfg: WebConfig | None = None) -> dict[str, str]:
    env = dict(os.environ)
    paths = [str(_REPO_ROOT), str(_BACKEND_DIR)]
    if existing := env.get("PYTHONPATH"):
        paths.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    if cfg is not None and cfg.treesitter_cache_dir:
        env["ORBI_TREESITTER_CACHE"] = cfg.treesitter_cache_dir
    return env


def _map_worker_failure(returncode: int, stdout: bytes) -> WorkerError:
    raw = stdout.decode("utf-8", errors="replace").strip()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and isinstance(data.get("error"), str):
                return WorkerError(data["error"], str(data.get("message") or data["error"]))
        except json.JSONDecodeError:
            pass
    if returncode == EXIT_REPO_NOT_FOUND:
        return WorkerError("repo_not_found", "Repository not found or is private.")
    if returncode == EXIT_LIMIT_EXCEEDED:
        return WorkerError("limit_exceeded", "Repository exceeded safety limits.")
    if returncode == EXIT_INVALID_ARCHIVE:
        return WorkerError("invalid_archive", "Invalid or unsupported repository archive.")
    return WorkerError("upstream_error", "Scan worker failed.")


def _build_cached_response(
    entry: CacheEntry,
    *,
    request: Request,
    cache_status: str,
    ttl_sec: int,
) -> Response:
    accept_enc = (request.headers.get("accept-encoding") or "").lower()
    headers = {
        "Cache-Control": f"public, max-age={ttl_sec}",
        "ETag": entry.etag,
        "Vary": "Accept-Encoding",
        "X-Orbi-Cache": cache_status,
    }
    if "gzip" in accept_enc:
        headers["Content-Encoding"] = "gzip"
        return Response(content=entry.gz_bytes, media_type="application/json", headers=headers)
    plain = gzip.decompress(entry.gz_bytes)
    return Response(content=plain, media_type="application/json", headers=headers)


def create_web_app(
    config: WebConfig | None = None,
    *,
    worker_cmd_builder: Callable[[str, str, Path], list[str]] | None = None,
) -> FastAPI:
    """Create the hardened standalone ORBI-ARCH public web FastAPI application."""
    cfg = config or WebConfig.from_env()
    cmd_builder = worker_cmd_builder or build_worker_cmd
    cache = GzipLRUCache(
        ttl_sec=cfg.cache_ttl_sec,
        max_entries=cfg.cache_max_entries,
        max_bytes=cfg.cache_max_bytes,
    )
    limiter = SlidingWindowRateLimiter(
        ip_per_min=cfg.rl_ip_per_min,
        ip_per_hour=cfg.rl_ip_per_hour,
        cached_per_min=cfg.rl_cached_per_min,
        global_per_hour=cfg.rl_global_per_hour,
        max_tracked_ips=cfg.rl_max_tracked_ips,
    )
    in_flight: dict[str, asyncio.Task[CacheEntry]] = {}
    active_scans = 0

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        _sweep_stale_temp_dirs()
        yield

    app = FastAPI(title="ORBI-ARCH Web", version=WEB_VERSION, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))

    async def _run_worker(owner: str, repo: str, key: str) -> CacheEntry:
        nonlocal active_scans
        try:
            with tempfile.TemporaryDirectory(prefix="orbi-web-", ignore_cleanup_errors=True) as tmp_str:
                tmp_dir = Path(tmp_str)
                argv = cmd_builder(owner, repo, tmp_dir)
                proc = await asyncio.create_subprocess_exec(
                    *argv,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=_worker_env(cfg),
                )
                try:
                    stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=cfg.worker_timeout_sec)
                except TimeoutError as exc:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
                    raise WorkerError("timeout", f"Repository scan timed out after {cfg.worker_timeout_sec}s.") from exc

                if proc.returncode != 0:
                    raise _map_worker_failure(proc.returncode or 1, stdout)
                if not stdout:
                    raise WorkerError("upstream_error", "Scan worker returned empty output.")

                entry = cache.set_json(key, stdout)
                if entry is None:
                    raise WorkerError("limit_exceeded", "Scan result exceeded cache size limit.")
                return entry
        finally:
            in_flight.pop(key, None)
            active_scans = max(0, active_scans - 1)

    async def _handle_scan(request: Request, raw_repo: str) -> Response:
        nonlocal active_scans
        try:
            owner, repo = parse_github_repo(raw_repo)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        key = f"{owner}/{repo}"
        ip = get_client_ip(request, cfg.trust_proxy_header)

        cached = cache.get(key)
        if cached is not None:
            allowed, retry = limiter.check_cached(ip)
            if not allowed:
                return JSONResponse(
                    {"detail": "Rate limit exceeded for cached scans."},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
            return _build_cached_response(cached, request=request, cache_status="HIT", ttl_sec=cfg.cache_ttl_sec)

        existing = in_flight.get(key)
        if existing is not None:
            allowed, retry = limiter.check_cached(ip)
            if not allowed:
                return JSONResponse(
                    {"detail": "Rate limit exceeded."},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
            try:
                entry = await asyncio.shield(existing)
            except WorkerError as exc:
                raise HTTPException(status_code=_ERROR_STATUS.get(exc.code, 502), detail=exc.message) from exc
            return _build_cached_response(entry, request=request, cache_status="HIT", ttl_sec=cfg.cache_ttl_sec)

        allowed, retry, reason = limiter.check_uncached(ip)
        if not allowed:
            status = 503 if reason == "global" else 429
            detail = "Global scan budget temporarily exhausted." if reason == "global" else "Rate limit exceeded."
            return JSONResponse({"detail": detail}, status_code=status, headers={"Retry-After": str(retry)})

        if active_scans >= cfg.max_concurrent_scans:
            return JSONResponse(
                {"detail": "All scan workers are currently busy. Retry shortly."},
                status_code=503,
                headers={"Retry-After": "10"},
            )

        active_scans += 1
        task = asyncio.create_task(_run_worker(owner, repo, key))
        in_flight[key] = task

        try:
            entry = await asyncio.shield(task)
        except WorkerError as exc:
            raise HTTPException(status_code=_ERROR_STATUS.get(exc.code, 502), detail=exc.message) from exc
        return _build_cached_response(entry, request=request, cache_status="MISS", ttl_sec=cfg.cache_ttl_sec)

    @app.get("/api/health")
    def get_health() -> dict[str, object]:
        return {
            "status": "ok",
            "mode": "web",
            "version": WEB_VERSION,
            "cache_entries": len(cache),
            "active_scans": active_scans,
        }

    @app.get("/api/scan")
    async def scan_get(request: Request, repo: str = Query(...)) -> Response:
        return await _handle_scan(request, repo)

    @app.post("/api/scan")
    async def scan_post(request: Request, body: ScanRequest) -> Response:
        return await _handle_scan(request, body.repo)

    @app.get("/api/demos")
    def list_demos() -> dict[str, list[str]]:
        if not cfg.demos_dir.is_dir():
            return {"demos": []}
        slugs = sorted(
            p.stem
            for p in cfg.demos_dir.glob("*.json")
            if p.is_file() and p.stem != "manifest" and _DEMO_SLUG_RE.match(p.stem)
        )
        return {"demos": slugs}

    @app.get("/api/demos/{slug}")
    def get_demo(slug: str) -> Response:
        if slug == "manifest" or not _DEMO_SLUG_RE.match(slug):
            raise HTTPException(status_code=404, detail="Demo not found.")
        if not cfg.demos_dir.is_dir():
            raise HTTPException(status_code=404, detail="Demo not found.")
        root = cfg.demos_dir.resolve()
        target = (root / f"{slug}.json").resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(status_code=404, detail="Demo not found.")
        return Response(content=target.read_bytes(), media_type="application/json")

    @app.get("/demos/{filename}")
    def get_demo_file(filename: str) -> Response:
        if not _DEMO_FILE_RE.match(filename):
            raise HTTPException(status_code=404, detail="Demo not found.")
        for candidate_dir in (cfg.ui_dist_dir / "demos", cfg.demos_dir):
            if not candidate_dir.is_dir():
                continue
            root = candidate_dir.resolve()
            target = (root / filename).resolve()
            if target.is_relative_to(root) and target.is_file():
                return Response(content=target.read_bytes(), media_type="application/json")
        raise HTTPException(status_code=404, detail="Demo not found.")

    ui_index = cfg.ui_dist_dir / "index.html"
    if ui_index.is_file():
        assets_dir = cfg.ui_dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

        @app.get("/{full_path:path}")
        def serve_ui(full_path: str):
            if full_path.startswith(("api/", "demos/")) or full_path == "demos" or ".." in full_path.split("/"):
                raise HTTPException(status_code=404, detail="Not found.")
            return FileResponse(ui_index)

    return app


app = create_web_app()
