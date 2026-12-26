"""Subprocess worker: stream GitHub tarball, enforce caps, and run deterministic ORBI scan."""

from __future__ import annotations

import datetime
import gzip
import json
import os
import re
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from orbi.graph_builder import build_render_session
from orbi.lang_packs import EXT_TO_SPEC, PACK_CATALOG, install_pack, is_pack_installed
from orbi.metrics import compute_analysis
from orbi.rules import DEFAULT_RULES_FILENAME, evaluate_rules, load_rules
from orbi.scanner import scan_repository
from orbi.schema import (
    RenderSession,
    RepoContext,
    SessionMeta,
    SessionOverrides,
    SessionStats,
    validate_session,
)
from orbi.security import is_blocked_dir, is_blocked_file

from web.server.config import (
    MAX_DECOMPRESSED_BYTES,
    MAX_DOWNLOAD_BYTES,
    MAX_SINGLE_FILE_BYTES,
    MAX_TAR_ENTRIES,
    MAX_UNPACKED_BYTES,
    MAX_UNPACKED_FILES,
    WebConfig,
    parse_github_repo,
)

USER_AGENT = "ORBI-ARCH-Web/0.3.5"
ALLOWED_REDIRECT_HOSTS = frozenset({"github.com", "codeload.github.com"})
MAX_REDIRECTS = 3
CONFIG_FILENAMES = frozenset({
    "__init__.py",
    "package.json",
    "tsconfig.json",
    "tsconfig.app.json",
    "jsconfig.json",
    DEFAULT_RULES_FILENAME,
    "pyproject.toml",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "composer.json",
    "Gemfile",
    "pubspec.yaml",
})
PRIMARY_CODE_EXTS = frozenset(EXT_TO_SPEC.keys())
UNSUPPORTED_CODE_EXTS = frozenset({
    ".rb", ".swift", ".scala", ".lua", ".ex", ".exs", ".erl", ".hrl", ".zig",
    ".nim", ".hs", ".clj", ".cljs", ".r", ".jl", ".sol", ".pl", ".pm", ".m",
    ".mm", ".groovy", ".gradle", ".vb", ".fs", ".fsx", ".sh", ".bash", ".zsh",
    ".ps1", ".sql", ".proto", ".graphql", ".gql", ".tf", ".hcl", ".html",
    ".htm", ".css", ".scss", ".sass", ".less", ".xml", ".coffee", ".elm",
    ".ml", ".mli", ".v", ".sv", ".vhdl", ".d", ".ada", ".f90", ".lisp",
    ".rkt", ".scm", ".cr", ".hx", ".nix", ".odin", ".gleam", ".mojo", ".wasm",
})
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_COPY_CHUNK = 64 * 1024

EXIT_REPO_NOT_FOUND = 10
EXIT_LIMIT_EXCEEDED = 11
EXIT_INVALID_ARCHIVE = 12
EXIT_UPSTREAM_ERROR = 13

ERROR_EXIT_CODES = {
    "repo_not_found": EXIT_REPO_NOT_FOUND,
    "limit_exceeded": EXIT_LIMIT_EXCEEDED,
    "download_limit": EXIT_LIMIT_EXCEEDED,
    "decompressed_limit": EXIT_LIMIT_EXCEEDED,
    "entry_limit": EXIT_LIMIT_EXCEEDED,
    "file_limit": EXIT_LIMIT_EXCEEDED,
    "unpacked_limit": EXIT_LIMIT_EXCEEDED,
    "invalid_archive": EXIT_INVALID_ARCHIVE,
    "upstream_error": EXIT_UPSTREAM_ERROR,
}


class WorkerError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class LimitExceededError(WorkerError):
    """Raised when a streaming tarball byte, entry, or file cap is exceeded."""


class Capped:
    """Non-seekable readable stream wrapper enforcing a strict byte ceiling (read & read1)."""

    def __init__(self, stream: Any, limit: int, code: str = "limit_exceeded") -> None:
        self._stream = stream
        self._limit = limit
        self._code = code
        self._count = 0

    @property
    def count(self) -> int:
        return self._count

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def _to_read(self, n: int | None) -> int:
        remaining = max(0, self._limit - self._count)
        if n is None or n < 0:
            return remaining + 1
        if n == 0:
            return 0
        return min(n, remaining + 1)

    def _account(self, data: bytes) -> bytes:
        self._count += len(data)
        if self._count > self._limit:
            raise LimitExceededError(self._code, f"Stream exceeded limit of {self._limit} bytes.")
        return data

    def read(self, n: int | None = -1) -> bytes:
        to_read = self._to_read(n)
        if to_read == 0:
            return b""
        data = self._stream.read(to_read)
        return self._account(data if data else b"")

    def read1(self, n: int = -1) -> bytes:
        to_read = self._to_read(n)
        if to_read == 0:
            return b""
        reader = getattr(self._stream, "read1", self._stream.read)
        data = reader(to_read)
        return self._account(data if data else b"")

    def close(self) -> None:
        closer = getattr(self._stream, "close", None)
        if closer:
            closer()


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int = MAX_REDIRECTS) -> None:
        self.max_redirects = max_redirects
        self._hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._hops += 1
        if self._hops > self.max_redirects:
            raise WorkerError("upstream_error", "Too many redirects from GitHub.")
        parsed = urllib.parse.urlparse(newurl)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or host not in ALLOWED_REDIRECT_HOSTS or parsed.port not in (None, 443):
            raise WorkerError("upstream_error", "Blocked unsafe redirect target.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_github_tarball(owner: str, repo: str, timeout: float) -> Any:
    url = f"https://github.com/{owner}/{repo}/archive/HEAD.tar.gz"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/gzip"})
    opener = urllib.request.build_opener(_SafeGitHubRedirectHandler())
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise WorkerError("repo_not_found", f"Repository '{owner}/{repo}' not found or is private.") from exc
        raise WorkerError("upstream_error", f"GitHub returned HTTP {exc.code}.") from exc
    except WorkerError:
        raise
    except Exception as exc:
        raise WorkerError("upstream_error", f"Failed to fetch tarball from GitHub: {exc}") from exc


def _extract_pax_sha(tar: tarfile.TarFile) -> str:
    comment = (tar.pax_headers or {}).get("comment", "")
    if isinstance(comment, str):
        cand = comment.strip()
        if _HEX40_RE.match(cand):
            return cand.lower()
    return ""


def _safe_rel_parts(member_name: str) -> tuple[str, ...] | None:
    if not member_name or member_name.startswith("/") or "\\" in member_name or "\x00" in member_name:
        return None
    parts = [p for p in member_name.split("/") if p]
    if parts and parts[0] == ".":
        parts = parts[1:]
    if len(parts) < 2:
        return None
    rel_parts = parts[1:]
    if ":" in rel_parts[0]:
        return None
    for seg in rel_parts:
        if seg in ("", ".", ".."):
            return None
    if any(is_blocked_dir(seg) for seg in rel_parts[:-1]):
        return None
    if is_blocked_file(rel_parts[-1]):
        return None
    return tuple(rel_parts)


def _is_wanted_file(filename: str) -> bool:
    if filename in CONFIG_FILENAMES or filename.lower().endswith(".csproj"):
        return True
    suffix = Path(filename).suffix.lower()
    return suffix in PRIMARY_CODE_EXTS


def install_all_language_packs(cache_dir: str = "") -> list[str]:
    """Install any missing language packs from PACK_CATALOG into cache_dir."""
    c_dir = Path(cache_dir) if cache_dir else None
    installed_now: list[str] = []
    for pack in PACK_CATALOG:
        pack_id = pack["id"]
        if not is_pack_installed(pack_id, cache_dir=c_dir):
            install_pack(pack_id, cache_dir=c_dir)
            installed_now.append(pack_id)
    return installed_now


@dataclass(frozen=True)
class ExtractionStats:
    entries: int
    unpacked_files: int
    unpacked_bytes: int
    total_code_files: int
    pax_sha: str
    unsupported_exts: dict[str, int] = field(default_factory=dict)


def extract_tarball_stream(
    response: BinaryIO | Any,
    dest_dir: Path,
    *,
    max_download_bytes: int = MAX_DOWNLOAD_BYTES,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
    max_unpacked_bytes: int = MAX_UNPACKED_BYTES,
    max_unpacked_files: int = MAX_UNPACKED_FILES,
    max_tar_entries: int = MAX_TAR_ENTRIES,
    max_single_file_bytes: int = MAX_SINGLE_FILE_BYTES,
) -> ExtractionStats:
    """Stream-extract allowed code/config regular files from a gzipped GitHub tarball."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    down = Capped(response, max_download_bytes, "download_limit")
    gz_file = gzip.GzipFile(fileobj=down)
    plain = Capped(gz_file, max_decompressed_bytes, "decompressed_limit")

    entries = 0
    unpacked_files = 0
    unpacked_bytes = 0
    total_code_files = 0
    pax_sha = ""
    unsupported_exts: dict[str, int] = {}

    try:
        with tarfile.open(fileobj=plain, mode="r|") as tar:
            for member in tar:
                entries += 1
                if entries > max_tar_entries:
                    raise LimitExceededError("entry_limit", f"Archive exceeded {max_tar_entries} entries.")
                if not pax_sha:
                    pax_sha = _extract_pax_sha(tar)
                if not member.isreg():
                    continue
                rel_parts = _safe_rel_parts(member.name)
                if rel_parts is None:
                    continue
                filename = rel_parts[-1]
                if not _is_wanted_file(filename):
                    suffix = Path(filename).suffix.lower()
                    if suffix in UNSUPPORTED_CODE_EXTS and suffix not in PRIMARY_CODE_EXTS:
                        unsupported_exts[suffix] = unsupported_exts.get(suffix, 0) + 1
                    continue
                if member.size < 0 or member.size > max_single_file_bytes:
                    continue

                if unpacked_files + 1 > max_unpacked_files:
                    raise LimitExceededError("file_limit", f"Repository exceeded {max_unpacked_files} unpacked files.")
                if unpacked_bytes + member.size > max_unpacked_bytes:
                    raise LimitExceededError(
                        "unpacked_limit", f"Repository exceeded {max_unpacked_bytes} unpacked bytes."
                    )

                target = (dest_root.joinpath(*rel_parts)).resolve()
                if not target.is_relative_to(dest_root):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)

                src = tar.extractfile(member)
                if src is None:
                    continue
                written = 0
                try:
                    with target.open("wb") as out:
                        while True:
                            chunk = src.read(_COPY_CHUNK)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > max_single_file_bytes:
                                raise LimitExceededError("unpacked_limit", "Single file exceeded size cap.")
                            if unpacked_bytes + written > max_unpacked_bytes:
                                raise LimitExceededError(
                                    "unpacked_limit", f"Repository exceeded {max_unpacked_bytes} unpacked bytes."
                                )
                            out.write(chunk)
                except LimitExceededError:
                    target.unlink(missing_ok=True)
                    raise

                unpacked_files += 1
                unpacked_bytes += written
                if Path(filename).suffix.lower() in PRIMARY_CODE_EXTS:
                    total_code_files += 1

            if not pax_sha:
                pax_sha = _extract_pax_sha(tar)
    except WorkerError:
        raise
    except (tarfile.TarError, gzip.BadGzipFile, OSError, EOFError) as exc:
        raise WorkerError("invalid_archive", f"Invalid or corrupted repository archive: {exc}") from exc
    finally:
        gz_file.close()

    return ExtractionStats(
        entries=entries,
        unpacked_files=unpacked_files,
        unpacked_bytes=unpacked_bytes,
        total_code_files=total_code_files,
        pax_sha=pax_sha,
        unsupported_exts=unsupported_exts,
    )


def scan_extracted_repo(
    owner: str,
    repo: str,
    dest_dir: Path,
    stats: ExtractionStats,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic ORBI scan on an extracted repo without git CLI calls or temp-path leaks."""
    short_sha = stats.pax_sha[:7] if stats.pax_sha else "head000"
    canonical_url = f"https://github.com/{owner}/{repo}"
    repo_ctx = RepoContext(
        root_path=dest_dir.resolve(),
        source_type="github",
        source_ref=canonical_url,
        repo_name=f"{owner}/{repo}",
        commit_sha=short_sha,
        dirty=False,
    )
    try:
        scan = scan_repository(repo_ctx, cache_dir=cache_dir)
        if not scan.files:
            session = RenderSession(
                schema_version="0.1",
                session=SessionMeta(
                    id=f"web_{short_sha}",
                    name=f"{owner}/{repo}",
                    source_type="github",
                    source_ref=canonical_url,
                    commit_sha=short_sha,
                    dirty=False,
                    is_demo=False,
                    created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    stats=SessionStats(files_scanned=0, verified_edges=0, inferred_edges=0),
                ),
                containers=[],
                nodes=[],
                edges=[],
                overrides=SessionOverrides(),
            )
        else:
            session, _ = build_render_session(scan)
    except ValueError as exc:
        raise WorkerError("invalid_archive", str(exc)) from exc

    errs = validate_session(session)
    if errs:
        raise WorkerError("invalid_archive", f"Session validation failed: {'; '.join(errs)}")

    analysis = {
        "hld": compute_analysis(session, "hld"),
        "lld": compute_analysis(session, "lld"),
    }

    rules_report: dict[str, Any] | None = None
    if scan.files:
        partial = bool(scan.truncated)
        try:
            rules = load_rules(dest_dir)
            if rules is not None:
                raw_report = evaluate_rules(session, rules, scope="hld")
                if not bool(raw_report.get("passed")):
                    status, passed, exit_code = "failed", False, 1
                elif partial:
                    status, passed, exit_code = "incomplete", False, 2
                else:
                    status, passed, exit_code = "passed", True, 0
                rules_report = {
                    **raw_report,
                    "scope": "hld",
                    "partial": partial,
                    "status": status,
                    "passed": passed,
                    "exit_code": exit_code,
                }
        except (FileNotFoundError, ValueError) as exc:
            rules_report = {
                "scope": "hld",
                "partial": partial,
                "status": "incomplete",
                "passed": False,
                "config_found": True,
                "exit_code": 2,
                "error": str(exc),
                "checks": [],
            }

    detected_unsupported_exts = (
        [ext for ext, _ in sorted(stats.unsupported_exts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        if session.session.stats.files_scanned == 0
        else []
    )

    return {
        "session": session.model_dump(mode="json"),
        "analysis": analysis,
        "rules_report": rules_report,
        "scan_meta": {
            "total_code_files": scan.total_code_files,
            "files_scanned": session.session.stats.files_scanned,
            "truncated": scan.truncated,
            "skipped_count": scan.skipped_count,
            "missing_packs": scan.missing_packs,
            "supported_languages": sorted(p["label"] for p in PACK_CATALOG),
            "detected_unsupported_exts": detected_unsupported_exts,
            "unpacked_files": stats.unpacked_files,
            "unpacked_bytes": stats.unpacked_bytes,
            "full_commit_sha": stats.pax_sha,
        },
    }


def build_scan_payload_from_dir(
    owner: str,
    repo: str,
    dest_dir: Path,
    *,
    pax_sha: str = "",
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a full web scan payload from an already-extracted directory."""
    root = dest_dir.resolve()
    unpacked_files = 0
    unpacked_bytes = 0
    total_code_files = 0
    unsupported_exts: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not is_blocked_dir(d))
        for filename in sorted(filenames):
            if is_blocked_file(filename):
                continue
            fp = Path(dirpath) / filename
            try:
                resolved = fp.resolve()
                if fp.is_symlink() or not resolved.is_relative_to(root) or not resolved.is_file():
                    continue
                size = resolved.stat().st_size
            except OSError:
                continue
            unpacked_files += 1
            unpacked_bytes += size
            suffix = fp.suffix.lower()
            if suffix in PRIMARY_CODE_EXTS:
                total_code_files += 1
            elif suffix in UNSUPPORTED_CODE_EXTS:
                unsupported_exts[suffix] = unsupported_exts.get(suffix, 0) + 1
    stats = ExtractionStats(
        entries=unpacked_files,
        unpacked_files=unpacked_files,
        unpacked_bytes=unpacked_bytes,
        total_code_files=total_code_files,
        pax_sha=pax_sha,
        unsupported_exts=unsupported_exts,
    )
    return scan_extracted_repo(owner, repo, root, stats, cache_dir=cache_dir)


def _apply_linux_limits(cfg: WebConfig) -> None:
    if sys.platform == "win32":
        return
    import resource

    if cfg.worker_max_mem_mb > 0:
        mem_bytes = cfg.worker_max_mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
    resource.setrlimit(resource.RLIMIT_FSIZE, (cfg.max_unpacked_bytes, cfg.max_unpacked_bytes))


def _emit_error(code: str, message: str) -> int:
    sys.stdout.write(json.dumps({"error": code, "message": message}))
    sys.stdout.flush()
    return ERROR_EXIT_CODES.get(code, EXIT_UPSTREAM_ERROR)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        return _emit_error("invalid_archive", "Usage: python -m web.server.worker <owner> <repo> <work_dir>")

    raw_owner, raw_repo, raw_dir = args
    cfg = WebConfig.from_env()
    try:
        owner, repo = parse_github_repo(f"{raw_owner}/{raw_repo}")
        _apply_linux_limits(cfg)
        dest_dir = Path(raw_dir).resolve()
        response = _open_github_tarball(owner, repo, timeout=max(5.0, cfg.worker_timeout_sec))
        try:
            stats = extract_tarball_stream(
                response,
                dest_dir,
                max_download_bytes=cfg.max_download_bytes,
                max_decompressed_bytes=cfg.max_decompressed_bytes,
                max_unpacked_bytes=cfg.max_unpacked_bytes,
                max_unpacked_files=cfg.max_unpacked_files,
                max_tar_entries=cfg.max_tar_entries,
                max_single_file_bytes=cfg.max_single_file_bytes,
            )
        finally:
            closer = getattr(response, "close", None)
            if closer:
                closer()
        cache_dir = Path(cfg.treesitter_cache_dir) if cfg.treesitter_cache_dir else None
        payload = scan_extracted_repo(owner, repo, dest_dir, stats, cache_dir=cache_dir)
    except WorkerError as exc:
        return _emit_error(exc.code, exc.message)
    except ValueError as exc:
        return _emit_error("invalid_archive", str(exc))
    except MemoryError:
        return _emit_error("limit_exceeded", "Worker exceeded memory limit.")
    except Exception as exc:
        return _emit_error("upstream_error", f"Worker failed: {exc}")

    sys.stdout.write(json.dumps(payload, separators=(",", ":")))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
