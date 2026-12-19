"""Abstract cross-platform interfaces and shared OS-agnostic models for Pokepet."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..physics import MonitorInfo


@dataclass
class WindowRect:
    """Platform-agnostic desktop window geometry."""

    address: str
    title: str
    window_class: str
    x: int
    y: int
    width: int
    height: int
    workspace_id: int = 0
    monitor_id: int = 0
    floating: bool = False
    fullscreen: bool = False


@dataclass
class BatteryStatus:
    """Platform-agnostic battery and power adapter state."""

    has_battery: bool = False
    capacity: int = 100
    on_ac: bool = True
    charging: bool = False


class SystemBackend(ABC):
    """OS-specific desktop/system integration interface (monitors, windows, cursor, audio, notifs, docs, autostart)."""

    @abstractmethod
    def query_monitors(self) -> list[MonitorInfo]:
        """Return logical monitor rectangles for the desktop."""

    @abstractmethod
    def query_windows(
        self,
        active_workspaces_only: bool = True,
        floating_only: bool = False,
        monitors: list[MonitorInfo] | None = None,
    ) -> list[WindowRect]:
        """Return visible desktop windows (optionally filtered for walkable ledges)."""

    @abstractmethod
    def query_cursor_pos(self) -> tuple[float, float] | None:
        """Return global cursor coordinates (x, y), or None if unavailable."""

    @abstractmethod
    def is_fullscreen_active(self) -> bool:
        """Return True if a foreground/active window is currently fullscreen."""

    @abstractmethod
    def detect_screencast_active(self) -> bool:
        """Return True if screen recording / screencast (OBS, etc.) is active."""

    @abstractmethod
    def read_battery_status(self) -> BatteryStatus:
        """Return current battery percentage and AC/charging status."""

    @abstractmethod
    def read_cpu_pct(self) -> float:
        """Return instantaneous or delta CPU utilization percentage (0..100)."""

    @abstractmethod
    def read_gpu_pct(self) -> float | None:
        """Return GPU utilization percentage (0..100) without waking suspended dGPUs, or None."""

    @abstractmethod
    def is_music_playing(self) -> bool:
        """Return True if a local media player is actively playing audio."""

    @abstractmethod
    def play_sound(self, wav_path: Path, volume: float = 0.35) -> bool:
        """Play a WAV audio file non-blocking."""

    @abstractmethod
    def send_notification(
        self,
        title: str,
        body: str,
        icon_path: Path | None = None,
        timeout_ms: int = 4500,
    ) -> bool:
        """Send a non-blocking desktop notification."""

    @abstractmethod
    def autostart_status(self) -> dict[str, Any]:
        """Return autostart registration info (enabled, path, method)."""

    @abstractmethod
    def enable_autostart(self, command: list[str] | None = None) -> bool:
        """Enable user-level autostart without elevated privileges."""

    @abstractmethod
    def disable_autostart(self) -> bool:
        """Disable user-level autostart."""

    @abstractmethod
    def open_obsidian_uri(self, uri: str | None, fallback_file: Path) -> tuple[bool, str]:
        """Open an obsidian:// URI (or fallback local markdown file); returns (launched, method)."""


class MenuBackend(ABC):
    """OS-specific graphical menu/launcher interface."""

    @abstractmethod
    def detect_launcher(self) -> tuple[str, list[str]] | None:
        """Return (launcher_name, command_prefix) if a graphical menu is available, else None."""

    @abstractmethod
    def choose_item(self, items: list[str], prompt: str = "Pokepet") -> str | None:
        """Prompt the user to pick one string from items, or return None if cancelled."""

    @abstractmethod
    def run_menu(self, cli_bin: str) -> int:
        """Run the interactive graphical Pokepet launcher menu."""


class OverlayEngineBackend(ABC):
    """OS-specific transparent overlay engine launcher interface."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Short backend identifier (e.g. 'linux-wayland-gtk3', 'windows-win32')."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the required GUI/overlay runtime dependencies are importable."""

    @abstractmethod
    def prepare_spawn_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        """Prepare environment variables required to launch the background overlay daemon."""

    @abstractmethod
    def parse_args(self, argv: list[str] | None = None, cfg: Any = None) -> Any:
        """Parse overlay engine CLI arguments."""

    @abstractmethod
    def main(self, argv: list[str] | None = None) -> int:
        """Run the overlay engine main loop."""


class PlatformBackend(ABC):
    """Aggregate platform backend combining system, menu, and overlay engine implementations."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Normalized platform name ('linux' or 'windows')."""

    @property
    @abstractmethod
    def system(self) -> SystemBackend:
        """Return the OS system integration backend."""

    @property
    @abstractmethod
    def menu(self) -> MenuBackend:
        """Return the OS graphical menu backend."""

    @property
    @abstractmethod
    def engine(self) -> OverlayEngineBackend:
        """Return the OS overlay engine backend."""
