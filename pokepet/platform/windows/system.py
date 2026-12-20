"""Windows 10/11 system integration backend using ctypes Win32 APIs (100% lazy/safe on Linux)."""

from __future__ import annotations

import ctypes
import html
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...physics import MonitorInfo
from ..base import BatteryStatus, SystemBackend, WindowRect
from ..linux.hypr import filter_walkable_windows

# --- Win32 Extended Window Style & Overlay Constants ---

GWL_STYLE = -16
GWL_EXSTYLE = -20

WS_THICKFRAME = 0x00040000
WS_CAPTION = 0x00C00000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

OVERLAY_EX_BASE_FLAGS = (
    WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
)
OVERLAY_EX_CLICKTHROUGH_FLAGS = OVERLAY_EX_BASE_FLAGS | WS_EX_TRANSPARENT

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

# SetWindowDisplayAffinity (Windows 10 2004+ / Windows 11)
WDA_NONE = 0x00000000
WDA_MONITOR = 0x00000001
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# SHQueryUserNotificationState
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

# DwmGetWindowAttribute
DWMWA_CLOAKED = 14

# MonitorFromWindow
MONITOR_DEFAULTTONEAREST = 2

# Power management messages (WM_POWERBROADCAST)
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012

# CreateToolhelp32Snapshot
TH32CS_SNAPPROCESS = 0x00000002

# Shell / desktop classes ignored for walkable window ledges and fullscreen detection
IGNORED_SHELL_CLASSES = frozenset(
    {
        "progman",
        "workerw",
        "shell_traywnd",
        "shell_secondarytraywnd",
        "windows.ui.core.corewindow",
        "applicationframewindow",
        "edgeuiinputtopwndclass",
        "dv2controlhost",
        "msgrimepopup",
    }
)

SCREENCAST_PROCESS_NAMES = frozenset(
    {
        "obs64.exe",
        "obs32.exe",
        "obs.exe",
        "streamlabs obs.exe",
        "sharex.exe",
        "bdcam.exe",
        "gamebar.exe",
        "loom.exe",
        "xsplit.core.exe",
    }
)


@dataclass
class RawWin32Window:
    """Raw Win32 top-level window snapshot prior to filtering."""

    hwnd: int
    title: str
    window_class: str
    x: int
    y: int
    width: int
    height: int
    visible: bool = True
    iconic: bool = False
    zoomed: bool = False
    cloaked: bool = False
    ex_style: int = 0
    pid: int = 0


# --- Pure testable Win32 flag, geometry, battery, CPU, fullscreen & autostart helpers ---


def compute_overlay_ex_style(current_style: int, click_through: bool = True) -> int:
    """Compute the Win32 GWL_EXSTYLE bitmask for a click-through or interactive overlay window."""
    style = int(current_style) | OVERLAY_EX_BASE_FLAGS
    if click_through:
        style |= WS_EX_TRANSPARENT
    else:
        style &= ~WS_EX_TRANSPARENT
    return style


def _get_win32_dll(name: str) -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        return getattr(windll, name)
    except AttributeError:
        return None


def apply_overlay_window_flags(
    hwnd: int,
    click_through: bool = True,
    user32: Any | None = None,
) -> int:
    """Apply WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE (+ WS_EX_TRANSPARENT)."""
    if not hwnd:
        return 0
    u32 = user32 if user32 is not None else _get_win32_dll("user32")
    if u32 is None:
        return compute_overlay_ex_style(0, click_through=click_through)

    get_long = getattr(u32, "GetWindowLongPtrW", None) or getattr(u32, "GetWindowLongW", None)
    set_long = getattr(u32, "SetWindowLongPtrW", None) or getattr(u32, "SetWindowLongW", None)
    if get_long is None or set_long is None:
        return 0

    try:
        current = int(get_long(int(hwnd), GWL_EXSTYLE))
        new_style = compute_overlay_ex_style(current, click_through=click_through)
        if new_style != current:
            set_long(int(hwnd), GWL_EXSTYLE, new_style)
            set_pos = getattr(u32, "SetWindowPos", None)
            if set_pos is not None:
                set_pos(
                    int(hwnd),
                    HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
                )
        return new_style
    except Exception:
        return 0


def set_window_click_through(
    hwnd: int,
    click_through: bool,
    user32: Any | None = None,
) -> int:
    """Safely toggle WS_EX_TRANSPARENT on an existing Win32 overlay window."""
    return apply_overlay_window_flags(hwnd, click_through=click_through, user32=user32)


def set_window_stealth_affinity(
    hwnd: int,
    exclude_from_capture: bool,
    user32: Any | None = None,
) -> bool:
    """Apply SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE) to hide from OBS/Discord/screenshots (#24)."""
    if not hwnd:
        return False
    u32 = user32 if user32 is not None else _get_win32_dll("user32")
    if u32 is None:
        return False
    fn = getattr(u32, "SetWindowDisplayAffinity", None)
    if fn is None:
        return False
    affinity = WDA_EXCLUDEFROMCAPTURE if exclude_from_capture else WDA_NONE
    try:
        return bool(fn(int(hwnd), int(affinity)))
    except Exception:
        return False


def evaluate_fullscreen_state(
    quns_state: int | None,
    fg_rect: tuple[int, int, int, int] | None = None,
    monitor_rect: tuple[int, int, int, int] | None = None,
    fg_class: str = "",
    *,
    fg_is_maximized_framed: bool = False,
) -> bool:
    """Determine if a fullscreen application/game is active from SHQueryUserNotificationState + foreground rect.

    Note: Windows reports QUNS_BUSY (2) whenever Pokepet's own full-monitor WS_EX_TOPMOST overlay window
    is visible. Only QUNS_RUNNING_D3D_FULL_SCREEN / QUNS_PRESENTATION_MODE are authoritative on their own;
    for QUNS_BUSY and all other states, verify that a non-shell, non-maximized-framed foreground window
    actually covers its monitor.
    """
    if quns_state in (QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE):
        return True
    if fg_is_maximized_framed:
        return False
    if fg_rect is not None and monitor_rect is not None:
        if fg_class.strip().lower() in IGNORED_SHELL_CLASSES:
            return False
        fx0, fy0, fx1, fy1 = fg_rect
        mx0, my0, mx1, my1 = monitor_rect
        mw = max(1, mx1 - mx0)
        mh = max(1, my1 - my0)
        fw = fx1 - fx0
        fh = fy1 - fy0
        # Fullscreen window covers the monitor (typically borderless fullscreen)
        if fw >= mw and fh >= mh and fx0 <= mx0 + 2 and fy0 <= my0 + 2 and fx1 >= mx1 - 2 and fy1 >= my1 - 2:
            return True
    return False


def filter_win32_windows(
    candidates: list[RawWin32Window],
    monitors: list[MonitorInfo] | None = None,
    *,
    floating_only: bool = False,
    own_pid: int | None = None,
) -> list[WindowRect]:
    """Filter Win32 EnumWindows snapshots to normal visible non-maximized/non-fullscreen windows."""
    my_pid = os.getpid() if own_pid is None else own_pid
    rects: list[WindowRect] = []
    mon_list = monitors or []

    for w in candidates:
        if not w.visible or w.iconic or w.zoomed or w.cloaked:
            continue
        if w.width <= 0 or w.height <= 0:
            continue
        if my_pid and w.pid == my_pid:
            continue
        if w.ex_style & WS_EX_TOOLWINDOW:
            continue
        cls_low = w.window_class.strip().lower()
        if cls_low in IGNORED_SHELL_CLASSES:
            continue
        title = w.title.strip()
        if not title or title.lower().startswith("pokepet-"):
            continue

        # Detect borderless fullscreen windows covering a monitor
        is_fs = False
        for m in mon_list:
            if (
                w.x <= m.x + 2
                and w.y <= m.y + 2
                and w.x + w.width >= m.x + m.width - 2
                and w.y + w.height >= m.y + m.height - 2
            ):
                is_fs = True
                break
        if is_fs:
            continue

        rects.append(
            WindowRect(
                address=hex(w.hwnd),
                title=title,
                window_class=w.window_class,
                x=int(w.x),
                y=int(w.y),
                width=int(w.width),
                height=int(w.height),
                workspace_id=0,
                monitor_id=0,
                floating=True,
                fullscreen=False,
            )
        )

    if mon_list:
        return filter_walkable_windows(rects, monitors=mon_list, floating_only=floating_only)
    return rects


def parse_system_power_status(
    ac_line_status: int,
    battery_flag: int,
    battery_life_percent: int,
) -> BatteryStatus:
    """Convert Win32 SYSTEM_POWER_STATUS fields into BatteryStatus."""
    no_battery = bool(battery_flag == 128 or (battery_flag != 255 and (battery_flag & 0x80)))
    unknown_bat = battery_flag == 255 and battery_life_percent == 255
    has_battery = not (no_battery or unknown_bat)
    charging = bool(has_battery and battery_flag != 255 and (battery_flag & 0x08))
    if ac_line_status == 1:
        on_ac = True
    elif ac_line_status == 0:
        on_ac = False
    else:
        on_ac = not has_battery or charging
    cap = 100 if (battery_life_percent == 255 or not has_battery) else max(0, min(100, int(battery_life_percent)))
    return BatteryStatus(
        has_battery=has_battery,
        capacity=cap,
        on_ac=on_ac,
        charging=charging,
    )


def compute_cpu_pct_from_times(
    prev_idle: int,
    prev_kernel: int,
    prev_user: int,
    cur_idle: int,
    cur_kernel: int,
    cur_user: int,
) -> float:
    """Compute CPU utilization % from two GetSystemTimes FILETIME snapshots."""
    d_idle = max(0, cur_idle - prev_idle)
    d_kernel = max(0, cur_kernel - prev_kernel)
    d_user = max(0, cur_user - prev_user)
    d_total = d_kernel + d_user
    if d_total <= 0:
        return 0.0
    busy = max(0, d_total - d_idle)
    return max(0.0, min(100.0, (busy / float(d_total)) * 100.0))


def qt_window_geometry_for_monitor(monitor: MonitorInfo) -> tuple[int, int, int, int]:
    """Return the exact Qt logical (x, y, w, h) geometry to cover 100% of a monitor on Windows."""
    scr = getattr(monitor, "gdk_monitor", None)
    if scr is not None and hasattr(scr, "geometry"):
        try:
            g = scr.geometry()
            gw, gh = int(g.width()), int(g.height())
            if gw > 0 and gh > 0:
                return (int(g.x()), int(g.y()), gw, gh)
        except Exception:
            pass
    dpr = float(getattr(monitor, "hypr_scale", 1.0) or 1.0)
    if dpr <= 0.0:
        dpr = 1.0
    lw = max(1, int(round(monitor.width / dpr)))
    lh = max(1, int(round(monitor.height / dpr)))
    return (int(monitor.x), int(monitor.y), lw, lh)


def monitors_from_qt_screens(
    screens: list[Any],
    win32_monitors: list[MonitorInfo] | None = None,
) -> list[MonitorInfo]:
    """Convert QScreen objects into contiguous physical-coordinate MonitorInfo entries.

    On Windows with Per-Monitor V2 DPI scaling, Qt's QScreen.geometry() anchors top-left origins
    in virtual-desktop pixels while dividing (width, height) by devicePixelRatio, which leaves
    virtual gaps between adjacent monitors of differing DPI (e.g. 125% next to 100%). Mapping
    each screen to its physical virtual-desktop rect (matching EnumDisplayMonitors when available,
    otherwise scaling width/height by dpr) guarantees a seamless unified PerimeterTrack and 1:1
    alignment with Win32 GetCursorPos() and GetWindowRect(), while keeping the QScreen reference
    in gdk_monitor so each overlay QWidget still uses QScreen.geometry() for full-monitor coverage.
    """
    result: list[MonitorInfo] = []
    remaining_w32: list[MonitorInfo] = list(win32_monitors or [])

    for idx, scr in enumerate(screens):
        try:
            geo = scr.geometry()
            gx = int(geo.x())
            gy = int(geo.y())
            lw = int(geo.width())
            lh = int(geo.height())
            if lw <= 0 or lh <= 0:
                continue
            dpr = float(scr.devicePixelRatio()) if hasattr(scr, "devicePixelRatio") else 1.0
            if dpr <= 0.0:
                dpr = 1.0
            phys_x = gx
            phys_y = gy
            phys_w = max(1, int(round(lw * dpr)))
            phys_h = max(1, int(round(lh * dpr)))

            if remaining_w32:
                matched_idx: int | None = None
                # 1. Exact origin + physical size match (within 2px rounding tolerance)
                for wi, wm in enumerate(remaining_w32):
                    if (
                        abs(wm.x - gx) <= 2
                        and abs(wm.y - gy) <= 2
                        and abs(wm.width - phys_w) <= 2
                        and abs(wm.height - phys_h) <= 2
                    ):
                        matched_idx = wi
                        break
                # 2. Same physical dimensions, closest origin (handles exotic mixed-DPI primary offsets)
                if matched_idx is None:
                    same_size = [
                        (abs(wm.x - gx) + abs(wm.y - gy), wi)
                        for wi, wm in enumerate(remaining_w32)
                        if abs(wm.width - phys_w) <= 2 and abs(wm.height - phys_h) <= 2
                    ]
                    if same_size:
                        same_size.sort()
                        matched_idx = same_size[0][1]
                if matched_idx is not None:
                    wm = remaining_w32.pop(matched_idx)
                    phys_x, phys_y, phys_w, phys_h = wm.x, wm.y, wm.width, wm.height

            raw_name = str(scr.name() or "").strip() if hasattr(scr, "name") else ""
            name = raw_name or f"DISPLAY-{idx + 1}"
            result.append(
                MonitorInfo(
                    name=name,
                    x=phys_x,
                    y=phys_y,
                    width=phys_w,
                    height=phys_h,
                    gdk_monitor=scr,
                    hypr_scale=dpr,
                    gdk_scale_factor=max(1, int(round(dpr))),
                )
            )
        except Exception:
            continue
    return result


def resolve_pythonw_executable(executable: str | Path | None = None) -> str:
    """Resolve silent pythonw.exe sibling of the active Python interpreter on Windows."""
    exe = Path(sys.executable if executable is None else executable)
    low = exe.name.lower()
    if low == "pythonw.exe":
        return str(exe)
    if low.endswith(".exe"):
        candidate = exe.with_name("pythonw.exe")
        if candidate.is_file():
            return str(candidate)
        return str(candidate)
    return "pythonw.exe"


def _vbs_quote_arg(arg: str) -> str:
    """Quote a command-line token safely inside a VBScript double-quoted string."""
    s = str(arg).replace('"', '""')
    if any(ch in s for ch in (" ", "\t", "&", "|", "<", ">", "^")):
        return f'""{s}""'
    return s


def build_windows_autostart_vbs(
    command: list[str] | None = None,
    pythonw_exe: str | Path | None = None,
    *,
    frozen: bool | None = None,
) -> str:
    """Build a silent VBScript launcher (zero console window) for Windows Startup folder.

    When running from a PyInstaller-frozen Pokepet.exe, targets `Pokepet.exe --autostart ...`
    directly instead of `pythonw.exe -m pokepet.engine`.
    """
    is_pkg = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    exe_candidate = Path(sys.executable if pythonw_exe is None else pythonw_exe)
    is_pokepet_exe = is_pkg or exe_candidate.name.lower() in ("pokepet.exe", "pokepetw.exe")

    if is_pokepet_exe:
        args = list(command or [])
        if args and Path(args[0]).name.lower() in ("pokepet.exe", "pokepetw.exe"):
            args = args[1:]
        if args and args[0].lower() in ("start", "--autostart", "--engine"):
            args = args[1:]
        full_cmd = [str(exe_candidate), "--autostart", *args]
    else:
        pyw = resolve_pythonw_executable(pythonw_exe)
        if command:
            first_low = Path(command[0]).name.lower()
            if first_low in ("pythonw.exe", "python.exe", "pokepetw.exe", "pokepet.exe"):
                full_cmd = list(command)
                if first_low == "python.exe":
                    full_cmd[0] = resolve_pythonw_executable(command[0])
            else:
                # Treat passed items as engine/CLI arguments (e.g. ["--count", "10", "--shuffle", "2", "--sound"])
                args = list(command)
                if args and args[0].lower() == "start":
                    args = args[1:]
                full_cmd = [pyw, "-m", "pokepet.engine", *args]
        else:
            full_cmd = [pyw, "-m", "pokepet.engine"]

    exe_vbs = f'""{str(full_cmd[0]).replace(chr(34), chr(34) * 2)}""'
    rest_vbs = " ".join(_vbs_quote_arg(tok) for tok in full_cmd[1:])
    cmd_line = f"{exe_vbs} {rest_vbs}".strip()
    return (
        "' Pokepet — Lanceur silencieux au démarrage de Windows (sans fenêtre console)\n"
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.Run "{cmd_line}", 0, False\n'
    )


def build_powershell_toast_script(
    title: str,
    body: str,
    icon_path: Path | None = None,
) -> str:
    """Build a self-contained PowerShell WinRT Toast notification script (XML-escaped)."""
    esc_title = html.escape(title, quote=True)
    esc_body = html.escape(body, quote=True)
    img_xml = ""
    if icon_path is not None and str(icon_path):
        uri = str(icon_path).replace("\\", "/")
        if not uri.startswith("file:///"):
            uri = "file:///" + uri.lstrip("/")
        img_xml = f'<image placement="appLogoOverride" src="{html.escape(uri, quote=True)}"/>'
    xml_payload = (
        "<toast><visual><binding template='ToastGeneric'>"
        f"{img_xml}<text>{esc_title}</text><text>{esc_body}</text>"
        "</binding></visual></toast>"
    )
    ps_xml = xml_payload.replace("'", "''")
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
        f"$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; $xml.LoadXml('{ps_xml}'); "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Pokepet').Show($toast)"
    )


# --- Win32 ctypes structures (defined without touching ctypes.windll) ---


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_uint),
        ("szDevice", ctypes.c_wchar * 32),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_uint32),
        ("BatteryFullLifeTime", ctypes.c_uint32),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

    def to_int(self) -> int:
        return (int(self.dwHighDateTime) << 32) | int(self.dwLowDateTime)


def query_win32_monitors(user32: Any | None = None) -> list[MonitorInfo]:
    """Enumerate display monitors using Win32 EnumDisplayMonitors + GetMonitorInfoW."""
    u32 = user32 if user32 is not None else _get_win32_dll("user32")
    if u32 is None or not hasattr(ctypes, "WINFUNCTYPE"):
        return []
    monitors: list[MonitorInfo] = []
    cb_type = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(_RECT),
        ctypes.c_longlong,
    )

    def _callback(hmon: int, _hdc: int, _lprect: Any, _lparam: int) -> int:
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if u32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
            r = mi.rcMonitor
            w = int(r.right - r.left)
            h = int(r.bottom - r.top)
            if w > 0 and h > 0:
                name = mi.szDevice.replace("\\", "").replace(".", "").strip() or f"DISPLAY{len(monitors) + 1}"
                monitors.append(
                    MonitorInfo(
                        name=name,
                        x=int(r.left),
                        y=int(r.top),
                        width=w,
                        height=h,
                        gdk_monitor=None,
                        hypr_scale=1.0,
                        gdk_scale_factor=1,
                    )
                )
        return 1

    try:
        u32.EnumDisplayMonitors(0, 0, cb_type(_callback), 0)
    except Exception:
        return []
    return monitors


def _query_qt_screens() -> list[MonitorInfo]:
    """Query active QGuiApplication.screens() aligned with Win32 EnumDisplayMonitors physical rects."""
    try:
        from PySide6.QtGui import QGuiApplication  # type: ignore[import-not-found]

        app = QGuiApplication.instance()
        if app is None:
            return []
        w32_mons = query_win32_monitors()
        return monitors_from_qt_screens(list(QGuiApplication.screens()), win32_monitors=w32_mons)
    except Exception:
        return []


def _enumerate_win32_windows(user32: Any | None = None, dwmapi: Any | None = None) -> list[RawWin32Window]:
    """Enumerate top-level Win32 windows via EnumWindows + GetWindowRect."""
    u32 = user32 if user32 is not None else _get_win32_dll("user32")
    if u32 is None or not hasattr(ctypes, "WINFUNCTYPE"):
        return []
    dwm = dwmapi if dwmapi is not None else _get_win32_dll("dwmapi")
    results: list[RawWin32Window] = []

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_longlong)
    get_long = getattr(u32, "GetWindowLongPtrW", None) or getattr(u32, "GetWindowLongW", None)

    def _cb(hwnd_raw: int, _lparam: int) -> int:
        hwnd = int(hwnd_raw)
        if not u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return 1
        iconic = bool(u32.IsIconic(ctypes.c_void_p(hwnd)))
        zoomed = bool(u32.IsZoomed(ctypes.c_void_p(hwnd)))
        cloaked = False
        if dwm is not None:
            try:
                cval = ctypes.c_int(0)
                hr = dwm.DwmGetWindowAttribute(
                    ctypes.c_void_p(hwnd),
                    DWMWA_CLOAKED,
                    ctypes.byref(cval),
                    ctypes.sizeof(cval),
                )
                if hr == 0 and cval.value != 0:
                    cloaked = True
            except Exception:
                pass
        rect = _RECT()
        if not u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
            return 1
        title_buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(ctypes.c_void_p(hwnd), title_buf, 256)
        cls_buf = ctypes.create_unicode_buffer(128)
        u32.GetClassNameW(ctypes.c_void_p(hwnd), cls_buf, 128)
        pid = ctypes.c_uint32(0)
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        ex_style = int(get_long(ctypes.c_void_p(hwnd), GWL_EXSTYLE)) if get_long is not None else 0

        results.append(
            RawWin32Window(
                hwnd=hwnd,
                title=title_buf.value,
                window_class=cls_buf.value,
                x=int(rect.left),
                y=int(rect.top),
                width=int(rect.right - rect.left),
                height=int(rect.bottom - rect.top),
                visible=True,
                iconic=iconic,
                zoomed=zoomed,
                cloaked=cloaked,
                ex_style=ex_style,
                pid=int(pid.value),
            )
        )
        return 1

    try:
        u32.EnumWindows(cb_type(_cb), 0)
    except Exception:
        return []
    return results


class WindowsSystemBackend(SystemBackend):
    """Full Windows 10/11 OS integration backend using Win32 ctypes, psutil, winsound & Startup VBS."""

    def __init__(self) -> None:
        self._prev_cpu_times: tuple[int, int, int] | None = None
        self._music_playing_cached: bool = False
        self._music_last_check: float = 0.0
        self._music_checking: bool = False

    def query_monitors(self) -> list[MonitorInfo]:
        qt_mons = _query_qt_screens()
        if qt_mons:
            return qt_mons
        return query_win32_monitors()

    def query_windows(
        self,
        active_workspaces_only: bool = True,
        floating_only: bool = False,
        monitors: list[MonitorInfo] | None = None,
    ) -> list[WindowRect]:
        raw = _enumerate_win32_windows()
        if not raw:
            return []
        mons = monitors if monitors is not None else self.query_monitors()
        return filter_win32_windows(raw, monitors=mons, floating_only=floating_only)

    def query_cursor_pos(self) -> tuple[float, float] | None:
        # Win32 GetCursorPos (100% click-through) returns physical virtual-desktop coordinates,
        # which match MonitorInfo / PerimeterTrack / GetWindowRect 1:1 across all DPI scales.
        u32 = _get_win32_dll("user32")
        if u32 is not None:
            pt = _POINT()
            try:
                if u32.GetCursorPos(ctypes.byref(pt)):
                    return (float(pt.x), float(pt.y))
            except Exception:
                pass
        return None

    def is_fullscreen_active(self) -> bool:
        quns_val: int | None = None
        shell32 = _get_win32_dll("shell32")
        if shell32 is not None:
            try:
                state = ctypes.c_int(0)
                hr = shell32.SHQueryUserNotificationState(ctypes.byref(state))
                if hr == 0:
                    quns_val = int(state.value)
            except Exception:
                quns_val = None

        fg_rect: tuple[int, int, int, int] | None = None
        mon_rect: tuple[int, int, int, int] | None = None
        fg_class = ""
        fg_is_maximized_framed = False
        u32 = _get_win32_dll("user32")
        if u32 is not None:
            try:
                hwnd = int(u32.GetForegroundWindow())
                if hwnd and not u32.IsIconic(ctypes.c_void_p(hwnd)):
                    pid = ctypes.c_uint32(0)
                    u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
                    if int(pid.value) != os.getpid():
                        cls_buf = ctypes.create_unicode_buffer(128)
                        u32.GetClassNameW(ctypes.c_void_p(hwnd), cls_buf, 128)
                        fg_class = cls_buf.value
                        is_zoomed = bool(u32.IsZoomed(ctypes.c_void_p(hwnd)))
                        get_long = getattr(u32, "GetWindowLongPtrW", None) or getattr(u32, "GetWindowLongW", None)
                        win_style = int(get_long(ctypes.c_void_p(hwnd), GWL_STYLE)) if get_long is not None else 0
                        has_frame = ((win_style & WS_CAPTION) == WS_CAPTION) or bool(win_style & WS_THICKFRAME)
                        fg_is_maximized_framed = is_zoomed and has_frame
                        r = _RECT()
                        if u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
                            fg_rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
                        hmon = u32.MonitorFromWindow(ctypes.c_void_p(hwnd), MONITOR_DEFAULTTONEAREST)
                        if hmon:
                            mi = _MONITORINFOEXW()
                            mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
                            if u32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                                mr = mi.rcMonitor
                                mon_rect = (int(mr.left), int(mr.top), int(mr.right), int(mr.bottom))
            except Exception:
                pass

        return evaluate_fullscreen_state(
            quns_val,
            fg_rect,
            mon_rect,
            fg_class,
            fg_is_maximized_framed=fg_is_maximized_framed,
        )

    def detect_screencast_active(self) -> bool:
        try:
            import psutil  # type: ignore[import-not-found]

            for proc in psutil.process_iter(["name"]):
                name = str(proc.info.get("name") or "").lower()
                if name in SCREENCAST_PROCESS_NAMES:
                    return True
            return False
        except Exception:
            pass
        return False

    def read_battery_status(self) -> BatteryStatus:
        k32 = _get_win32_dll("kernel32")
        if k32 is None:
            return BatteryStatus()
        sps = _SYSTEM_POWER_STATUS()
        try:
            if k32.GetSystemPowerStatus(ctypes.byref(sps)):
                return parse_system_power_status(
                    int(sps.ACLineStatus),
                    int(sps.BatteryFlag),
                    int(sps.BatteryLifePercent),
                )
        except Exception:
            pass
        return BatteryStatus()

    def read_cpu_pct(self) -> float:
        try:
            import psutil  # type: ignore[import-not-found]

            return max(0.0, min(100.0, float(psutil.cpu_percent(interval=None))))
        except Exception:
            pass

        k32 = _get_win32_dll("kernel32")
        if k32 is None:
            return 0.0
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        try:
            if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return 0.0
        except Exception:
            return 0.0
        cur = (idle.to_int(), kernel.to_int(), user.to_int())
        if self._prev_cpu_times is None:
            self._prev_cpu_times = cur
            return 0.0
        pct = compute_cpu_pct_from_times(*self._prev_cpu_times, *cur)
        self._prev_cpu_times = cur
        return pct

    def read_gpu_pct(self) -> float | None:
        # Intentionally None on Windows so we never wake a sleeping dGPU.
        return None

    def _poll_music_async(self) -> None:
        try:
            playing = False
            # Optional non-blocking audio session check via pycaw if installed
            try:
                from pycaw.pycaw import AudioUtilities  # type: ignore[import-not-found]

                for sess in AudioUtilities.GetAllSessions():
                    if getattr(sess, "State", 0) == 1 and getattr(sess, "Process", None) is not None:
                        playing = True
                        break
            except Exception:
                playing = False
            self._music_playing_cached = playing
        finally:
            self._music_last_check = time.monotonic()
            self._music_checking = False

    def is_music_playing(self) -> bool:
        """Non-blocking Windows audio playback detection (optional pycaw, never stalls UI)."""
        now = time.monotonic()
        if sys.platform == "win32" and not self._music_checking and (now - self._music_last_check) >= 4.0:
            self._music_checking = True
            threading.Thread(target=self._poll_music_async, daemon=True, name="pokepet-audio").start()
        return self._music_playing_cached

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
        # 1. Native winotify if installed
        try:
            from winotify import Notification  # type: ignore[import-not-found]

            toast = Notification(
                app_id="Pokepet",
                title=title,
                msg=body,
                icon=str(icon_path) if icon_path is not None else "",
            )
            toast.show()
            return True
        except Exception:
            pass

        # 2. Non-blocking PowerShell WinRT toast fallback
        if sys.platform != "win32":
            return False
        script = build_powershell_toast_script(title, body, icon_path=icon_path)
        try:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            return True
        except OSError:
            return False

    def _startup_dir(self) -> Path:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    def _startup_script_path(self) -> Path:
        return self._startup_dir() / "pokepet.vbs"

    def _legacy_startup_cmd_path(self) -> Path:
        return self._startup_dir() / "pokepet.cmd"

    def autostart_status(self) -> dict[str, Any]:
        target = self._startup_script_path()
        legacy = self._legacy_startup_cmd_path()
        enabled = target.is_file() or legacy.is_file()
        active_path = target if target.is_file() else (legacy if legacy.is_file() else target)
        content = ""
        if active_path.is_file():
            try:
                content = active_path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                content = ""
        return {
            "enabled": enabled,
            "path": str(active_path),
            "exists": enabled,
            "method": "startup-vbs",
            "content": content,
        }

    def enable_autostart(self, command: list[str] | None = None) -> bool:
        target = self._startup_script_path()
        legacy = self._legacy_startup_cmd_path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            vbs_text = build_windows_autostart_vbs(command=command)
            target.write_text(vbs_text, encoding="utf-8")
            if legacy.exists():
                try:
                    legacy.unlink()
                except OSError:
                    pass
            return True
        except OSError:
            return False

    def disable_autostart(self) -> bool:
        ok = True
        for p in (self._startup_script_path(), self._legacy_startup_cmd_path()):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                ok = False
        return ok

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
