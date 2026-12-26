"""Session bootstrap fixture ensuring core Tree-sitter language packs are available."""

from __future__ import annotations

import os

import pytest
from orbi.lang_packs import install_pack, is_pack_installed

_CORE_PACKS = ("python", "ts_js")


@pytest.fixture(scope="session", autouse=True)
def _ensure_core_language_packs() -> None:
    if os.getenv("ORBI_TEST_SKIP_PACK_BOOTSTRAP") == "1":
        return
    missing = [pack_id for pack_id in _CORE_PACKS if not is_pack_installed(pack_id)]
    if not missing:
        return
    for pack_id in missing:
        try:
            install_pack(pack_id)
        except Exception as exc:
            pytest.exit(
                f"Failed to install required test language pack(s) {missing} (failed on '{pack_id}'): {exc}",
                returncode=1,
            )
