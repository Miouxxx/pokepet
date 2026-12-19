"""Windows overlay engine backend stub (Step 2 implements PySide6/Win32 click-through overlay)."""

from __future__ import annotations

import os
import sys
from typing import Any

from ..base import OverlayEngineBackend


class WindowsEngineBackend(OverlayEngineBackend):
    """Windows overlay engine backend placeholder for Step 1/2."""

    @property
    def name(self) -> str:
        return "windows-win32"

    def is_available(self) -> bool:
        return False

    def prepare_spawn_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        return dict(os.environ if base_env is None else base_env)

    def parse_args(self, argv: list[str] | None = None, cfg: Any = None) -> Any:
        from ..linux.engine import parse_args as _parse_args

        return _parse_args(sys.argv[1:] if argv is None else argv, cfg=cfg)

    def main(self, argv: list[str] | None = None) -> int:
        raise NotImplementedError(
            "Le moteur overlay Windows (PySide6/Win32) sera implémenté à l'étape 2."
        )
