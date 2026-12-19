"""Backward-compatible graphical menu module routing via pokepet.platform."""

from __future__ import annotations

import sys

from .platform import get_menu_backend
from .platform.linux.menu import (  # noqa: F401
    _pick_pokemon_from_menu,
    _run_dmenu,
    detect_launcher as _linux_detect_launcher,
    run_menu as _linux_run_menu,
)


def detect_launcher() -> tuple[str, list[str]] | None:
    """Detect installed graphical launcher for the active platform."""
    if sys.platform == "win32":
        return get_menu_backend().detect_launcher()
    return _linux_detect_launcher()


def run_menu(cli_bin: str) -> int:
    """Launch the interactive graphical menu for the active platform."""
    return get_menu_backend().run_menu(cli_bin)


__all__ = [
    "_pick_pokemon_from_menu",
    "_run_dmenu",
    "detect_launcher",
    "run_menu",
]
