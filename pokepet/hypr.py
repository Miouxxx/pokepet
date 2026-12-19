"""Hyprland monitor & client queries and GDK monitor matching."""

from __future__ import annotations

import json
import logging
import math
import os
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .physics import MonitorInfo, PerimeterTrack

LOG = logging.getLogger("pokepet")


def query_hyprland_cursorpos() -> tuple[float, float] | None:
    """Query global cursor coordinates via `hyprctl cursorpos -j` (non-blocking click-through helper)."""
    try:
        proc = subprocess.run(
            ["hyprctl", "cursorpos", "-j"],
            capture_output=True,
            text=True,
            timeout=0.35,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout)
        return float(data["x"]), float(data["y"])
    except Exception:
        return None


def hyprland_socket2_path() -> Path | None:
    """Locate Hyprland's event stream socket ($XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket2.sock)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "").strip()
    if not sig:
        return None
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    p = runtime / "hypr" / sig / ".socket2.sock"
    return p if p.exists() else None


class HyprEventListener:
    """Non-blocking listener for Hyprland .socket2.sock events (windows, fullscreen, workspace)."""

    def __init__(self, on_event: Callable[[str, str], None]) -> None:
        self.on_event = on_event
        self._sock: socket.socket | None = None
        self._watch_id: int | None = None
        self._buf: str = ""

    def start(self) -> bool:
        from gi.repository import GLib

        p = hyprland_socket2_path()
        if p is None:
            return False
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(str(p))
            s.setblocking(False)
            self._sock = s
            self._watch_id = GLib.io_add_watch(
                s.fileno(),
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_readable,
            )
            return True
        except OSError as exc:
            LOG.debug("Impossible de connecter .socket2.sock Hyprland: %s", exc)
            self.stop()
            return False

    def _on_readable(self, _fd: int, cond: Any) -> bool:
        from gi.repository import GLib

        if self._sock is None or (cond & (GLib.IOCondition.HUP | GLib.IOCondition.ERR)):
            self.stop()
            return False
        try:
            chunk = self._sock.recv(8192).decode("utf-8", errors="replace")
        except BlockingIOError:
            return True
        except OSError:
            self.stop()
            return False
        if not chunk:
            self.stop()
            return False
        self._buf += chunk
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip()
            if ">>" in line:
                ev, payload = line.split(">>", 1)
                try:
                    self.on_event(ev.strip(), payload.strip())
                except Exception as exc:
                    LOG.debug("Erreur handler event Hyprland %s: %s", ev, exc)
        return True

    def stop(self) -> None:
        if self._watch_id is not None:
            try:
                from gi.repository import GLib
                GLib.source_remove(self._watch_id)
            except Exception:
                pass
            self._watch_id = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


@dataclass
class HyprMonitorInfo:
    name: str
    x: int
    y: int
    logical_width: int
    logical_height: int
    scale: float = 1.0
    transform: int = 0
    make: str = ""
    model: str = ""
    description: str = ""
    physical_width_mm: int = 0
    physical_height_mm: int = 0
    reserved_left: int = 0
    reserved_right: int = 0


@dataclass
class GdkMonitorSnapshot:
    index: int
    x: int
    y: int
    width: int
    height: int
    scale_factor: int = 1
    model: str = ""
    manufacturer: str = ""
    width_mm: int = 0
    height_mm: int = 0
    gdk_monitor: Any = None


@dataclass
class WindowRect:
    address: str
    title: str
    window_class: str
    x: int
    y: int
    width: int
    height: int
    workspace_id: int
    monitor_id: int
    floating: bool = False
    fullscreen: bool = False


def parse_hyprland_monitors(raw_data: Any) -> list[HyprMonitorInfo]:
    """Parse the JSON list produced by `hyprctl monitors -j` into logical monitor specs."""
    if not isinstance(raw_data, list):
        return []
    result: list[HyprMonitorInfo] = []
    for item in raw_data:
        if not isinstance(item, dict):
            continue
        if item.get("disabled"):
            continue
        try:
            raw_w = int(item.get("width") or 0)
            raw_h = int(item.get("height") or 0)
            x = int(item.get("x") or 0)
            y = int(item.get("y") or 0)
            scale = float(item.get("scale") or 1.0)
            transform = int(item.get("transform") or 0)
        except (TypeError, ValueError):
            continue
        if raw_w <= 0 or raw_h <= 0:
            continue
        if not math.isfinite(scale) or scale <= 0.0:
            scale = 1.0
        if transform % 2 == 1:
            raw_w, raw_h = raw_h, raw_w
        logical_w = max(1, int(round(raw_w / scale)))
        logical_h = max(1, int(round(raw_h / scale)))

        reserved = item.get("reserved")
        res_left = 0
        res_right = 0
        if isinstance(reserved, list) and len(reserved) >= 3:
            try:
                res_left = max(0, int(reserved[0]))
                res_right = max(0, int(reserved[2]))
            except (TypeError, ValueError):
                res_left, res_right = 0, 0

        result.append(
            HyprMonitorInfo(
                name=str(item.get("name") or f"monitor-{len(result)}"),
                x=x,
                y=y,
                logical_width=logical_w,
                logical_height=logical_h,
                scale=scale,
                transform=transform,
                make=str(item.get("make") or "").strip(),
                model=str(item.get("model") or "").strip(),
                description=str(item.get("description") or "").strip(),
                physical_width_mm=int(item.get("physicalWidth") or 0),
                physical_height_mm=int(item.get("physicalHeight") or 0),
                reserved_left=res_left,
                reserved_right=res_right,
            )
        )
    return result


def query_hyprland_monitors() -> list[HyprMonitorInfo]:
    """Query Hyprland monitor layout via `hyprctl monitors -j` (returns [] on failure)."""
    try:
        proc = subprocess.run(
            ["hyprctl", "monitors", "-j"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        LOG.debug("hyprctl indisponible (%s), fallback sur GDK.", exc)
        return []
    if proc.returncode != 0 or not proc.stdout.strip():
        LOG.debug("hyprctl monitors -j a échoué (code=%s), fallback sur GDK.", proc.returncode)
        return []
    try:
        raw = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        LOG.debug("Sortie JSON hyprctl invalide (%s), fallback sur GDK.", exc)
        return []
    return parse_hyprland_monitors(raw)


def query_hyprland_clients(active_workspaces_only: bool = True) -> list[WindowRect]:
    """Query visible Hyprland windows (`hyprctl clients -j`) for debug overlay / window walking."""
    active_ws: set[int] = set()
    if active_workspaces_only:
        try:
            m_proc = subprocess.run(
                ["hyprctl", "monitors", "-j"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if m_proc.returncode == 0 and m_proc.stdout.strip():
                for m in json.loads(m_proc.stdout):
                    ws = m.get("activeWorkspace") if isinstance(m, dict) else None
                    if isinstance(ws, dict) and ws.get("id") is not None:
                        active_ws.add(int(ws["id"]))
        except Exception:
            pass

    try:
        proc = subprocess.run(
            ["hyprctl", "clients", "-j"],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    try:
        items = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(items, list):
        return []

    rects: list[WindowRect] = []
    for c in items:
        if not isinstance(c, dict) or not c.get("mapped") or c.get("hidden"):
            continue
        ws = c.get("workspace") if isinstance(c.get("workspace"), dict) else {}
        ws_id = int(ws.get("id") or 0)
        if active_workspaces_only and active_ws and ws_id not in active_ws:
            continue
        at = c.get("at") or [0, 0]
        size = c.get("size") or [0, 0]
        if len(at) < 2 or len(size) < 2 or int(size[0]) <= 0 or int(size[1]) <= 0:
            continue
        rects.append(
            WindowRect(
                address=str(c.get("address") or ""),
                title=str(c.get("title") or ""),
                window_class=str(c.get("class") or ""),
                x=int(at[0]),
                y=int(at[1]),
                width=int(size[0]),
                height=int(size[1]),
                workspace_id=ws_id,
                monitor_id=int(c.get("monitor") or 0),
                floating=bool(c.get("floating")),
                fullscreen=bool(c.get("fullscreen")),
            )
        )
    return rects


def _monitor_match_score(gdk_mon: GdkMonitorSnapshot, hypr_mon: HyprMonitorInfo) -> int:
    score = 0
    same_pos = gdk_mon.x == hypr_mon.x and gdk_mon.y == hypr_mon.y
    same_size = (
        abs(gdk_mon.width - hypr_mon.logical_width) <= 2
        and abs(gdk_mon.height - hypr_mon.logical_height) <= 2
    )
    if same_pos and same_size:
        score += 100
    else:
        if same_size:
            score += 40
        if same_pos:
            score += 30

    g_model = gdk_mon.model.strip().lower()
    h_model = hypr_mon.model.strip().lower()
    h_desc = hypr_mon.description.strip().lower()
    if g_model and h_model and g_model == h_model:
        score += 50
    elif g_model and h_desc and g_model in h_desc:
        score += 35

    g_manuf = gdk_mon.manufacturer.strip().lower()
    h_make = hypr_mon.make.strip().lower()
    if g_manuf and h_make and g_manuf == h_make:
        score += 20

    if (
        gdk_mon.width_mm > 0
        and gdk_mon.height_mm > 0
        and hypr_mon.physical_width_mm > 0
        and hypr_mon.physical_height_mm > 0
        and abs(gdk_mon.width_mm - hypr_mon.physical_width_mm) <= 5
        and abs(gdk_mon.height_mm - hypr_mon.physical_height_mm) <= 5
    ):
        score += 25

    return score


def match_gdk_and_hypr_monitors(
    gdk_monitors: list[GdkMonitorSnapshot],
    hypr_monitors: list[HyprMonitorInfo],
    floor_only: bool = False,
) -> PerimeterTrack:
    """Associate GDK monitors with Hyprland logical specs (fallback to GDK geometry)."""
    matched_hypr: dict[int, HyprMonitorInfo] = {}
    if gdk_monitors and hypr_monitors:
        candidates: list[tuple[int, int, int]] = []
        for gi_idx, g_mon in enumerate(gdk_monitors):
            for hi_idx, h_mon in enumerate(hypr_monitors):
                sc = _monitor_match_score(g_mon, h_mon)
                if sc >= 25:
                    candidates.append((sc, gi_idx, hi_idx))
        candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
        used_g: set[int] = set()
        used_h: set[int] = set()
        for _sc, gi_idx, hi_idx in candidates:
            if gi_idx in used_g or hi_idx in used_h:
                continue
            used_g.add(gi_idx)
            used_h.add(hi_idx)
            matched_hypr[gi_idx] = hypr_monitors[hi_idx]

    monitors: list[MonitorInfo] = []
    for gi_idx, g_mon in enumerate(gdk_monitors):
        h_mon = matched_hypr.get(gi_idx)
        if h_mon is not None:
            monitors.append(
                MonitorInfo(
                    name=h_mon.name,
                    x=h_mon.x,
                    y=h_mon.y,
                    width=h_mon.logical_width,
                    height=h_mon.logical_height,
                    gdk_monitor=g_mon.gdk_monitor,
                    hypr_scale=h_mon.scale,
                    gdk_scale_factor=g_mon.scale_factor,
                )
            )
        else:
            fallback_name = g_mon.model.strip() or f"monitor-{g_mon.index}"
            monitors.append(
                MonitorInfo(
                    name=fallback_name,
                    x=g_mon.x,
                    y=g_mon.y,
                    width=max(1, g_mon.width),
                    height=max(1, g_mon.height),
                    gdk_monitor=g_mon.gdk_monitor,
                    hypr_scale=float(g_mon.scale_factor),
                    gdk_scale_factor=g_mon.scale_factor,
                )
            )

    if not monitors and hypr_monitors:
        for h_mon in hypr_monitors:
            monitors.append(
                MonitorInfo(
                    name=h_mon.name,
                    x=h_mon.x,
                    y=h_mon.y,
                    width=h_mon.logical_width,
                    height=h_mon.logical_height,
                    gdk_monitor=None,
                    hypr_scale=h_mon.scale,
                    gdk_scale_factor=1,
                )
            )

    return PerimeterTrack(monitors, floor_only=floor_only)


def snapshot_gdk_monitors(display: Any) -> list[GdkMonitorSnapshot]:
    if display is None:
        return []
    snapshots: list[GdkMonitorSnapshot] = []
    n = display.get_n_monitors()
    for i in range(n):
        mon = display.get_monitor(i)
        if mon is None:
            continue
        geom = mon.get_geometry()
        snapshots.append(
            GdkMonitorSnapshot(
                index=i,
                x=int(geom.x),
                y=int(geom.y),
                width=max(1, int(geom.width)),
                height=max(1, int(geom.height)),
                scale_factor=max(1, int(mon.get_scale_factor() or 1)),
                model=str(mon.get_model() or ""),
                manufacturer=str(mon.get_manufacturer() or ""),
                width_mm=max(0, int(mon.get_width_mm() or 0)),
                height_mm=max(0, int(mon.get_height_mm() or 0)),
                gdk_monitor=mon,
            )
        )
    return snapshots
