"""Environment-driven settings and canonical GitHub repository parser for ORBI-ARCH Web."""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_DOWNLOAD_BYTES = 50_000_000
MAX_DECOMPRESSED_BYTES = 200_000_000
MAX_UNPACKED_BYTES = 25_000_000
MAX_UNPACKED_FILES = 2_000
MAX_TAR_ENTRIES = 25_000
MAX_SINGLE_FILE_BYTES = 256 * 1024

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_GITHUB_PREFIX = "https://github.com/"
WEB_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DEMOS_DIR = WEB_DIR / "ui" / "public" / "demos"
DEFAULT_UI_DIST_DIR = WEB_DIR / "ui" / "dist"


def _parse_allowed_hosts(raw: str) -> tuple[str, ...]:
    hosts = [h.strip() for h in raw.split(",") if h.strip()]
    return tuple(hosts) if hosts else ("127.0.0.1", "localhost", "testserver")


@dataclass(frozen=True)
class WebConfig:
    max_download_bytes: int = MAX_DOWNLOAD_BYTES
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES
    max_unpacked_bytes: int = MAX_UNPACKED_BYTES
    max_unpacked_files: int = MAX_UNPACKED_FILES
    max_tar_entries: int = MAX_TAR_ENTRIES
    max_single_file_bytes: int = MAX_SINGLE_FILE_BYTES
    worker_timeout_sec: float = field(default_factory=lambda: float(os.getenv("ORBI_WORKER_TIMEOUT_SEC", "25")))
    worker_max_mem_mb: int = field(default_factory=lambda: int(os.getenv("ORBI_WORKER_MAX_MEM_MB", "0")))
    max_concurrent_scans: int = field(default_factory=lambda: int(os.getenv("ORBI_MAX_CONCURRENT_SCANS", "2")))
    cache_ttl_sec: int = field(default_factory=lambda: int(os.getenv("ORBI_WEB_CACHE_TTL", "900")))
    cache_max_entries: int = field(default_factory=lambda: int(os.getenv("ORBI_WEB_CACHE_MAX_ENTRIES", "40")))
    cache_max_bytes: int = field(
        default_factory=lambda: int(os.getenv("ORBI_WEB_CACHE_MAX_BYTES", str(20 * 1024 * 1024)))
    )
    rl_ip_per_min: int = field(default_factory=lambda: int(os.getenv("ORBI_RL_IP_PER_MIN", "3")))
    rl_ip_per_hour: int = field(default_factory=lambda: int(os.getenv("ORBI_RL_IP_PER_HOUR", "15")))
    rl_cached_per_min: int = field(default_factory=lambda: int(os.getenv("ORBI_RL_CACHED_PER_MIN", "30")))
    rl_global_per_hour: int = field(default_factory=lambda: int(os.getenv("ORBI_RL_GLOBAL_PER_HOUR", "60")))
    rl_max_tracked_ips: int = 2_000
    allowed_hosts: tuple[str, ...] = field(
        default_factory=lambda: _parse_allowed_hosts(
            os.getenv("ORBI_ALLOWED_HOSTS", "127.0.0.1,localhost,testserver")
        )
    )
    trust_proxy_header: str = field(default_factory=lambda: os.getenv("ORBI_TRUST_PROXY_HEADER", "").strip())
    treesitter_cache_dir: str = field(default_factory=lambda: os.getenv("ORBI_TREESITTER_CACHE", "").strip())
    demos_dir: Path = DEFAULT_DEMOS_DIR
    ui_dist_dir: Path = DEFAULT_UI_DIST_DIR

    @classmethod
    def from_env(cls) -> WebConfig:
        return cls()


def _is_ip_literal(value: str) -> bool:
    try:
        ipaddress.ip_address(value.strip("[]"))
        return True
    except ValueError:
        return False


def _validate_segment(segment: str, label: str) -> str:
    if not segment or segment in (".", "..") or not _SEGMENT_RE.match(segment):
        raise ValueError(f"Invalid GitHub {label}.")
    if _is_ip_literal(segment):
        raise ValueError(f"Invalid GitHub {label}.")
    return segment.lower()


def parse_github_repo(raw: str) -> tuple[str, str]:
    """Parse 'owner/repo' or 'https://github.com/owner/repo[.git][/]' into lowercase (owner, repo)."""
    if not isinstance(raw, str) or not raw:
        raise ValueError("Repository identifier is required.")
    if re.search(r"\s", raw) or any(ch in raw for ch in ("@", "?", "#", "\\", "\x00")):
        raise ValueError("Repository identifier contains disallowed characters.")

    if "://" in raw:
        if not raw.startswith(_GITHUB_PREFIX):
            raise ValueError("Only https://github.com/owner/repo URLs are allowed.")
        path = raw[len(_GITHUB_PREFIX) :]
    else:
        if ":" in raw:
            raise ValueError("Invalid repository format.")
        path = raw

    if path.endswith("/"):
        path = path[:-1]
    parts = path.split("/")
    if len(parts) != 2:
        raise ValueError("Expected 'owner/repo' or 'https://github.com/owner/repo'.")

    owner_raw, repo_raw = parts
    if repo_raw.endswith(".git"):
        repo_raw = repo_raw[:-4]

    return _validate_segment(owner_raw, "owner"), _validate_segment(repo_raw, "repository")
