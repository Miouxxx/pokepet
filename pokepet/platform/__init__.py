"""Automatic OS router selecting the Linux/Wayland or Windows backend based on sys.platform."""

from __future__ import annotations

import sys

from .base import (
    BatteryStatus,
    MenuBackend,
    OverlayEngineBackend,
    PlatformBackend,
    SystemBackend,
    WindowRect,
)

_BACKEND_CACHE: dict[str, PlatformBackend] = {}


def is_windows(platform: str | None = None) -> bool:
    """Return True when targeting Windows (win32)."""
    return (sys.platform if platform is None else platform) == "win32"


def get_platform_name(platform: str | None = None) -> str:
    """Return normalized platform key ('windows' or 'linux')."""
    return "windows" if is_windows(platform) else "linux"


def get_backend(platform: str | None = None) -> PlatformBackend:
    """Return the PlatformBackend for the active (or specified) OS using lazy imports."""
    key = get_platform_name(platform)
    cached = _BACKEND_CACHE.get(key)
    if cached is not None:
        return cached

    if key == "windows":
        from .windows import get_windows_backend

        backend = get_windows_backend()
    else:
        from .linux import get_linux_backend

        backend = get_linux_backend()

    _BACKEND_CACHE[key] = backend
    return backend


def get_system_backend(platform: str | None = None) -> SystemBackend:
    return get_backend(platform).system


def get_menu_backend(platform: str | None = None) -> MenuBackend:
    return get_backend(platform).menu


def get_engine_backend(platform: str | None = None) -> OverlayEngineBackend:
    return get_backend(platform).engine


def clear_backend_cache() -> None:
    """Clear cached platform backend instances (useful in tests)."""
    _BACKEND_CACHE.clear()


__all__ = [
    "BatteryStatus",
    "MenuBackend",
    "OverlayEngineBackend",
    "PlatformBackend",
    "SystemBackend",
    "WindowRect",
    "clear_backend_cache",
    "get_backend",
    "get_engine_backend",
    "get_menu_backend",
    "get_platform_name",
    "get_system_backend",
    "is_windows",
]
