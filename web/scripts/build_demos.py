"""Generate static demo snapshots and manifest.json for ORBI-ARCH Web."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
for _p in (str(_REPO_ROOT), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from web.server.config import DEFAULT_DEMOS_DIR, WebConfig  # noqa: E402
from web.server.worker import (  # noqa: E402
    _open_github_tarball,
    build_scan_payload_from_dir,
    extract_tarball_stream,
    scan_extracted_repo,
)

REMOTE_DEMOS: tuple[tuple[str, str, str, str, str], ...] = (
    ("fastapi", "FastAPI", "fastapi", "fastapi", "Python web framework"),
    ("zustand", "Zustand", "pmndrs", "zustand", "React state management library"),
)


def _local_head_sha(repo_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = proc.stdout.strip()
        if proc.returncode == 0 and len(sha) == 40:
            return sha.lower()
    except (subprocess.SubprocessError, OSError):
        pass
    return ""


def _manifest_entry(slug: str, label: str, description: str, payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload["session"]["session"]
    scan_meta = payload["scan_meta"]
    return {
        "slug": slug,
        "name": label,
        "repo": meta["name"],
        "description": description,
        "commit_sha": meta["commit_sha"],
        "full_commit_sha": scan_meta.get("full_commit_sha", ""),
        "files_scanned": scan_meta["files_scanned"],
        "total_code_files": scan_meta["total_code_files"],
        "truncated": bool(scan_meta["truncated"]),
    }


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build static demo snapshots for ORBI-ARCH Web.")
    parser.add_argument("--local-only", action="store_true", help="Build only the local orbi-arch.json demo offline.")
    parser.add_argument("--out-dir", default=str(DEFAULT_DEMOS_DIR), help="Output directory for demo JSON files.")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = WebConfig.from_env()
    cache_dir = Path(cfg.treesitter_cache_dir) if cfg.treesitter_cache_dir else None

    entries: list[dict[str, Any]] = []

    print("Building demo: orbi-arch (local)...")
    orbi_payload = build_scan_payload_from_dir(
        "NOTE46",
        "Orbi-Arch",
        _REPO_ROOT,
        pax_sha=_local_head_sha(_REPO_ROOT),
        cache_dir=cache_dir,
    )
    _write_json(out_dir / "orbi-arch.json", orbi_payload)
    entries.append(_manifest_entry("orbi-arch", "Orbi-Arch", "ORBI-ARCH itself (HLD/LLD + API linking)", orbi_payload))

    if not args.local_only:
        for slug, label, owner, repo, desc in REMOTE_DEMOS:
            print(f"Building demo: {slug} ({owner}/{repo})...")
            response = _open_github_tarball(owner, repo, timeout=60.0)
            try:
                with tempfile.TemporaryDirectory(prefix=f"orbi-demo-{slug}-", ignore_cleanup_errors=True) as tmp_str:
                    tmp_dir = Path(tmp_str)
                    stats = extract_tarball_stream(
                        response,
                        tmp_dir,
                        max_download_bytes=cfg.max_download_bytes,
                        max_decompressed_bytes=cfg.max_decompressed_bytes,
                        max_unpacked_bytes=cfg.max_unpacked_bytes,
                        max_unpacked_files=cfg.max_unpacked_files,
                        max_tar_entries=cfg.max_tar_entries,
                        max_single_file_bytes=cfg.max_single_file_bytes,
                    )
                    payload = scan_extracted_repo(owner, repo, tmp_dir, stats, cache_dir=cache_dir)
            finally:
                closer = getattr(response, "close", None)
                if closer:
                    closer()
            _write_json(out_dir / f"{slug}.json", payload)
            entries.append(_manifest_entry(slug, label, desc, payload))

    _write_json(out_dir / "manifest.json", {"demos": entries})
    print(f"Wrote {len(entries)} demo(s) + manifest.json to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
