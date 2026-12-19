"""Linux/Wayland/Hyprland system integration backend (zero eager GTK/Cairo imports)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ...integrations import CpuGpuMonitor, is_music_playing as _linux_is_music_playing, read_battery_status as _linux_read_battery
from ...physics import MonitorInfo
from ..base import BatteryStatus, SystemBackend, WindowRect
from .hypr import query_hyprland_clients, query_hyprland_cursorpos, query_hyprland_monitors


def _systemd_user_unit_path() -> Path:
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_cfg).expanduser() if xdg_cfg else (Path.home() / ".config")
    return base / "systemd" / "user" / "pokepet.service"


class LinuxSystemBackend(SystemBackend):
    """Native Linux / Wayland / Hyprland system integration backend."""

    def __init__(self) -> None:
        self._cpu_gpu = CpuGpuMonitor()

    def query_monitors(self) -> list[MonitorInfo]:
        hypr_mons = query_hyprland_monitors()
        return [
            MonitorInfo(
                name=h.name,
                x=h.x,
                y=h.y,
                width=h.logical_width,
                height=h.logical_height,
                gdk_monitor=None,
                hypr_scale=h.scale,
                gdk_scale_factor=max(1, int(round(h.scale))),
            )
            for h in hypr_mons
        ]

    def query_windows(
        self,
        active_workspaces_only: bool = True,
        floating_only: bool = False,
        monitors: list[MonitorInfo] | None = None,
    ) -> list[WindowRect]:
        return query_hyprland_clients(
            active_workspaces_only=active_workspaces_only,
            floating_only=floating_only,
            monitors=monitors,
        )

    def query_cursor_pos(self) -> tuple[float, float] | None:
        return query_hyprland_cursorpos()

    def is_fullscreen_active(self) -> bool:
        try:
            wins = query_hyprland_clients(active_workspaces_only=True, floating_only=False)
            return any(w.fullscreen for w in wins)
        except Exception:
            return False

    def detect_screencast_active(self) -> bool:
        """Detect active OBS / screen-recording / PipeWire screencast streams without sudo (#24)."""
        for proc_name in ("obs", "wf-recorder", "wl-screenrec", "gpu-screen-recorder", "kooha"):
            try:
                r = subprocess.run(
                    ["pgrep", "-x", proc_name],
                    capture_output=True,
                    timeout=0.35,
                    check=False,
                )
                if r.returncode == 0 and r.stdout.strip():
                    return True
            except (OSError, subprocess.SubprocessError):
                break

        try:
            r = subprocess.run(
                ["pw-cli", "ls", "Node"],
                capture_output=True,
                text=True,
                timeout=0.5,
                check=False,
            )
            if r.returncode == 0 and r.stdout:
                low = r.stdout.lower()
                if "xdpw" in low or "screencast" in low or "screen-capture" in low:
                    return True
        except (OSError, subprocess.SubprocessError):
            pass

        return False

    def read_battery_status(self) -> BatteryStatus:
        return _linux_read_battery()

    def read_cpu_pct(self) -> float:
        return self._cpu_gpu.read_cpu_pct()

    def read_gpu_pct(self) -> float | None:
        return self._cpu_gpu.read_gpu_pct()

    def is_music_playing(self) -> bool:
        return _linux_is_music_playing()

    def play_sound(self, wav_path: Path, volume: float = 0.35) -> bool:
        for player in ("pw-play", "paplay", "aplay"):
            try:
                subprocess.Popen(
                    [player, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                return True
            except OSError:
                continue
        return False

    def send_notification(
        self,
        title: str,
        body: str,
        icon_path: Path | None = None,
        timeout_ms: int = 4500,
    ) -> bool:
        icon_arg = ["-i", str(icon_path)] if icon_path is not None else []
        try:
            subprocess.Popen(
                ["notify-send", "-a", "Pokepet", "-t", str(int(timeout_ms)), *icon_arg, title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            return True
        except OSError:
            return False

    def autostart_status(self) -> dict[str, Any]:
        unit = _systemd_user_unit_path()
        enabled = False
        if shutil.which("systemctl"):
            try:
                r = subprocess.run(
                    ["systemctl", "--user", "is-enabled", "pokepet.service"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                enabled = r.returncode == 0 and r.stdout.strip() == "enabled"
            except (OSError, subprocess.SubprocessError):
                enabled = False
        return {
            "enabled": enabled,
            "path": str(unit),
            "exists": unit.is_file(),
            "method": "systemd-user",
        }

    def enable_autostart(self, command: list[str] | None = None) -> bool:
        unit = _systemd_user_unit_path()
        try:
            unit.parent.mkdir(parents=True, exist_ok=True)
            cli_bin = str(Path.home() / ".local" / "bin" / "pokepet")
            if not Path(cli_bin).is_file():
                cli_bin = shutil.which("pokepet") or cli_bin
            if command:
                if Path(command[0]).name == "pokepet" or command[0].startswith("/"):
                    exec_cmd = " ".join(command)
                else:
                    args = list(command)
                    if args and args[0] == "start":
                        args = args[1:]
                    exec_cmd = " ".join([cli_bin, "start", "--foreground", *args])
            else:
                exec_cmd = f"{cli_bin} start --foreground"
            if command or not unit.is_file():
                unit.write_text(
                    "[Unit]\n"
                    "Description=Pokepet Wayland Desktop Pets\n"
                    "After=graphical-session.target\n\n"
                    "[Service]\n"
                    f"ExecStart={exec_cmd}\n"
                    "Restart=on-failure\n\n"
                    "[Install]\n"
                    "WantedBy=graphical-session.target\n",
                    encoding="utf-8",
                )
            if shutil.which("systemctl"):
                subprocess.run(
                    ["systemctl", "--user", "daemon-reload"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                r = subprocess.run(
                    ["systemctl", "--user", "enable", "pokepet.service"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                return r.returncode == 0
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    def disable_autostart(self) -> bool:
        if shutil.which("systemctl"):
            try:
                r = subprocess.run(
                    ["systemctl", "--user", "disable", "pokepet.service"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                return r.returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        return False

    def open_obsidian_uri(self, uri: str | None, fallback_file: Path) -> tuple[bool, str]:
        if uri and shutil.which("obsidian"):
            opener = shutil.which("xdg-open") or shutil.which("obsidian")
            if opener:
                try:
                    subprocess.Popen(
                        [opener, uri],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        close_fds=True,
                    )
                    return True, Path(opener).name
                except OSError:
                    return False, "none"
        elif shutil.which("xdg-open"):
            try:
                subprocess.Popen(
                    ["xdg-open", str(fallback_file)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                return True, "xdg-open-file"
            except OSError:
                return False, "none"
        return False, "none"
