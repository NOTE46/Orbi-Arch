"""Benchmark wall time, file counts, and peak memory of the ORBI-ARCH web worker."""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
for _p in (str(_REPO_ROOT), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from orbi.lang_packs import EXT_TO_SPEC  # noqa: E402

from web.server.worker import (  # noqa: E402
    ExtractionStats,
    extract_tarball_stream,
    scan_extracted_repo,
)


def _read_linux_proc_mem() -> dict[str, str]:
    status_path = Path("/proc/self/status")
    if not status_path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in status_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(("VmPeak:", "VmHWM:")):
            k, _, v = line.partition(":")
            out[k] = v.strip()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark ORBI-ARCH web worker scan memory and latency.")
    parser.add_argument("target", help="Local directory or .tar.gz archive path")
    parser.add_argument("--owner", default="bench")
    parser.add_argument("--repo", default="sample")
    args = parser.parse_args(argv)

    target = Path(args.target).resolve()
    if not target.exists():
        print(f"Error: target does not exist: {target}", file=sys.stderr)
        return 2

    tracemalloc.start()
    t0 = time.perf_counter()

    if target.is_file():
        with tempfile.TemporaryDirectory(prefix="orbi-bench-", ignore_cleanup_errors=True) as tmp_str:
            tmp_dir = Path(tmp_str)
            with target.open("rb") as fh:
                stats = extract_tarball_stream(fh, tmp_dir)
            payload = scan_extracted_repo(args.owner, args.repo, tmp_dir, stats)
    else:
        code_count = sum(1 for p in target.rglob("*") if p.is_file() and p.suffix.lower() in EXT_TO_SPEC)
        stats = ExtractionStats(entries=0, unpacked_files=code_count, unpacked_bytes=0, total_code_files=code_count, pax_sha="")
        payload = scan_extracted_repo(args.owner, args.repo, target, stats)

    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    meta = payload["scan_meta"]
    print(f"target:           {target}")
    print(f"elapsed_sec:      {elapsed:.3f}")
    print(f"total_code_files: {meta['total_code_files']}")
    print(f"files_scanned:    {meta['files_scanned']}")
    print(f"truncated:        {meta['truncated']}")
    print(f"unpacked_bytes:   {meta['unpacked_bytes']}")
    print(f"verified_edges:   {payload['session']['session']['stats']['verified_edges']}")
    proc_mem = _read_linux_proc_mem()
    if proc_mem:
        for key in ("VmPeak", "VmHWM"):
            print(f"{key}:           {proc_mem.get(key, 'n/a')}")
    else:
        print(f"tracemalloc_peak: {peak_bytes / (1024 * 1024):.2f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
