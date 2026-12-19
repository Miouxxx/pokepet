"""Windows 10/11 platform backend (PySide6 + Win32 click-through overlay, tray, system hooks)."""

from __future__ import annotations

from ..base import MenuBackend, OverlayEngineBackend, PlatformBackend, SystemBackend
from .engine import WindowsEngineBackend, WindowsPokepetOverlay
from .menu import PokepetTrayController, WindowsMenuBackend
from .render import ScaledPixmapCache, WindowsSpritePack
from .system import WindowsSystemBackend


class WindowsPlatformBackend(PlatformBackend):
    """Aggregate Windows 10/11 platform backend."""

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
    "PokepetTrayController",
    "ScaledPixmapCache",
    "WindowsEngineBackend",
    "WindowsMenuBackend",
    "WindowsPlatformBackend",
    "WindowsPokepetOverlay",
    "WindowsSpritePack",
    "WindowsSystemBackend",
    "get_windows_backend",
]
