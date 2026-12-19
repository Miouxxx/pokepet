"""Windows system backend (pure Python stdlib foundation for Step 1/2)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ...physics import MonitorInfo
from ..base import BatteryStatus, SystemBackend, WindowRect


class WindowsSystemBackend(SystemBackend):
    """Windows OS integration backend (full Win32/WMI/SMTC hooks added in Step 2)."""

    def query_monitors(self) -> list[MonitorInfo]:
        return []

    def query_windows(
        self,
        active_workspaces_only: bool = True,
        floating_only: bool = False,
        monitors: list[MonitorInfo] | None = None,
    ) -> list[WindowRect]:
        return []

    def query_cursor_pos(self) -> tuple[float, float] | None:
        return None

    def is_fullscreen_active(self) -> bool:
        return False

    def detect_screencast_active(self) -> bool:
        return False

    def read_battery_status(self) -> BatteryStatus:
        return BatteryStatus()

    def read_cpu_pct(self) -> float:
        return 0.0

    def read_gpu_pct(self) -> float | None:
        return None

    def is_music_playing(self) -> bool:
        return False

    def play_sound(self, wav_path: Path, volume: float = 0.35) -> bool:
        try:
            import winsound  # type: ignore[import-not-found]

            winsound.PlaySound(
                str(wav_path),
                winsound.SND_FILENAME | winsound.SND_ASYNC,
            )
            return True
        except Exception:
            return False

    def send_notification(
        self,
        title: str,
        body: str,
        icon_path: Path | None = None,
        timeout_ms: int = 4500,
    ) -> bool:
        return False

    def _startup_script_path(self) -> Path:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "pokepet.cmd"

    def autostart_status(self) -> dict[str, Any]:
        target = self._startup_script_path()
        return {
            "enabled": target.is_file(),
            "path": str(target),
            "method": "startup-folder",
        }

    def enable_autostart(self, command: list[str] | None = None) -> bool:
        target = self._startup_script_path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            cmd_str = " ".join(command) if command else "pokepet toggle"
            target.write_text(f'@echo off\nstart "" /b {cmd_str}\n', encoding="utf-8")
            return True
        except OSError:
            return False

    def disable_autostart(self) -> bool:
        target = self._startup_script_path()
        try:
            if target.exists():
                target.unlink()
            return True
        except OSError:
            return False

    def open_obsidian_uri(self, uri: str | None, fallback_file: Path) -> tuple[bool, str]:
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            return False, "none"
        if uri:
            try:
                startfile(uri)
                return True, "startfile-obsidian"
            except OSError:
                pass
        try:
            startfile(str(fallback_file))
            return True, "startfile-file"
        except OSError:
            return False, "none"
