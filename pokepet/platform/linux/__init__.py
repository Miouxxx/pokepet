"""Linux / Wayland / GTK3 / Hyprland platform backend."""

from __future__ import annotations

from typing import Any

from ..base import MenuBackend, OverlayEngineBackend, PlatformBackend, SystemBackend
from .menu import LinuxMenuBackend
from .system import LinuxSystemBackend


class _LazyLinuxEngineBackend(OverlayEngineBackend):
    """Lazily loads pokepet.platform.linux.engine so GTK3/Cairo are never imported eagerly."""

    def _delegate(self) -> OverlayEngineBackend:
        from .engine import LinuxEngineBackend

        return LinuxEngineBackend()

    @property
    def name(self) -> str:
        return "linux-wayland-gtk3"

    def is_available(self) -> bool:
        return self._delegate().is_available()

    def prepare_spawn_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        return self._delegate().prepare_spawn_env(base_env)

    def parse_args(self, argv: list[str] | None = None, cfg: Any = None) -> Any:
        return self._delegate().parse_args(argv, cfg=cfg)

    def main(self, argv: list[str] | None = None) -> int:
        return self._delegate().main(argv)


class LinuxPlatformBackend(PlatformBackend):
    """Aggregate Linux/Wayland/Hyprland platform backend."""

    def __init__(self) -> None:
        self._system = LinuxSystemBackend()
        self._menu = LinuxMenuBackend()
        self._engine = _LazyLinuxEngineBackend()

    @property
    def name(self) -> str:
        return "linux"

    @property
    def system(self) -> SystemBackend:
        return self._system

    @property
    def menu(self) -> MenuBackend:
        return self._menu

    @property
    def engine(self) -> OverlayEngineBackend:
        return self._engine


def get_linux_backend() -> LinuxPlatformBackend:
    return LinuxPlatformBackend()


__all__ = [
    "LinuxMenuBackend",
    "LinuxPlatformBackend",
    "LinuxSystemBackend",
    "get_linux_backend",
]
