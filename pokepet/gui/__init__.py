"""PySide6 Desktop Control Center and First-Run Setup Wizard for Pokepet (100% lazy/safe on Linux)."""

from __future__ import annotations

from typing import Any


def is_gui_available() -> bool:
    """Return True if PySide6 widgets can be imported."""
    try:
        from PySide6.QtWidgets import QApplication  # noqa: F401

        return True
    except Exception:
        return False


def create_control_center(engine: Any = None, on_quit_all: Any = None) -> Any:
    """Lazily import and construct the PokepetControlCenterWindow."""
    from .app import PokepetControlCenterWindow

    return PokepetControlCenterWindow(engine=engine, on_quit_all=on_quit_all)


def launch_desktop_app(argv: list[str] | None = None) -> int:
    """Entry point for `pokepet gui`, `pokepetw`, and packaged `Pokepet.exe`."""
    from .launcher import main as _launcher_main

    return _launcher_main(argv)


__all__ = [
    "create_control_center",
    "is_gui_available",
    "launch_desktop_app",
]
