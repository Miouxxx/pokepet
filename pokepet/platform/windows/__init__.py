"""Windows platform backend (Step 1/2 foundation — Win32/PySide6 overlay arrives in Step 2)."""

from __future__ import annotations

from ..base import MenuBackend, OverlayEngineBackend, PlatformBackend, SystemBackend
from .engine import WindowsEngineBackend
from .menu import WindowsMenuBackend
from .system import WindowsSystemBackend


class WindowsPlatformBackend(PlatformBackend):
    """Aggregate Windows platform backend."""

    def __init__(self) -> None:
        self._system = WindowsSystemBackend()
        self._menu = WindowsMenuBackend()
        self._engine = WindowsEngineBackend()

    @property
    def name(self) -> str:
        return "windows"

    @property
    def system(self) -> SystemBackend:
        return self._system

    @property
    def menu(self) -> MenuBackend:
        return self._menu

    @property
    def engine(self) -> OverlayEngineBackend:
        return self._engine


def get_windows_backend() -> WindowsPlatformBackend:
    return WindowsPlatformBackend()


__all__ = [
    "WindowsEngineBackend",
    "WindowsMenuBackend",
    "WindowsPlatformBackend",
    "WindowsSystemBackend",
    "get_windows_backend",
]
