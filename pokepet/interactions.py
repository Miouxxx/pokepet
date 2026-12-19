"""Vague 4 interactions: cursor tracking (#16/#17/#22/#28), grab/throw (#19),
stealth/screencast detection (#24), corner guardians (#27), and Zen mode (#59)."""

from __future__ import annotations

import math
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from .hypr import query_hyprland_cursorpos
from .physics import EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP, PerimeterTrack


def detect_screencast_active() -> bool:
    """Detect active OBS / screen-recording / PipeWire screencast streams without sudo (#24)."""
    # 1. Check common Wayland/Linux screen recorders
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

    # 2. Check PipeWire active screencast portal streams if pw-cli is available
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


@dataclass
class CursorState:
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    speed: float = 0.0
    valid: bool = False
    updated_at: float = 0.0


class CursorTracker:
    """Lightweight throttled cursor tracker using `hyprctl cursorpos -j` (100% click-through #16/#22/#28)."""

    def __init__(self, poll_interval_s: float = 0.10) -> None:
        self.poll_interval_s = max(0.05, float(poll_interval_s))
        self.state = CursorState()

    def poll(self, now: float | None = None) -> CursorState:
        t = time.monotonic() if now is None else now
        if self.state.valid and (t - self.state.updated_at) < self.poll_interval_s:
            return self.state
        pos = query_hyprland_cursorpos()
        if pos is None:
            return self.state
        nx, ny = pos
        if self.state.valid:
            dt = max(0.02, t - self.state.updated_at)
            vx = (nx - self.state.x) / dt
            vy = (ny - self.state.y) / dt
            spd = math.hypot(vx, vy)
        else:
            vx, vy, spd = 0.0, 0.0, 0.0
        self.state = CursorState(x=nx, y=ny, vx=vx, vy=vy, speed=spd, valid=True, updated_at=t)
        return self.state

    def is_approaching_fast(self, px: float, py: float, radius_px: float = 130.0, min_speed: float = 420.0) -> bool:
        """True if cursor is moving rapidly toward (px, py) within radius_px (#22)."""
        if not self.state.valid or self.state.speed < min_speed:
            return False
        dx = px - self.state.x
        dy = py - self.state.y
        dist = math.hypot(dx, dy)
        if dist <= 1.0 or dist > radius_px:
            return False
        dot = (dx * self.state.vx + dy * self.state.vy) / (dist * self.state.speed)
        return dot > 0.55


def away_facing_on_edge(
    edge: str,
    pose_x: float,
    pose_y: float,
    cursor_x: float,
    cursor_y: float,
) -> int:
    """Return perimeter facing (+1/-1 along +s/-s) that moves away from the cursor while staying glued to the edge."""
    if edge == EDGE_TOP:
        return -1 if pose_x >= cursor_x else 1
    if edge == EDGE_RIGHT:
        return 1 if pose_y <= cursor_y else -1
    if edge == EDGE_LEFT:
        return 1 if pose_y >= cursor_y else -1
    return 1 if pose_x >= cursor_x else -1


def compute_corner_positions(track: PerimeterTrack, inset_px: float = 46.0) -> list[float]:
    """Return perimeter curvilinear positions s tucked neatly into outer screen corners (#27)."""
    if not track.segments:
        return [0.0]
    corners: list[float] = []
    for seg in track.segments:
        if seg.length < inset_px * 1.5:
            continue
        corners.append((seg.start_s + inset_px) % max(1.0, track.total_length))
        corners.append((seg.end_s - inset_px) % max(1.0, track.total_length))
    return corners or [0.0]


@dataclass
class ThrowBody:
    """Bouncy physics body after grab & throw (#19) — bounces off outer screen bounds then lands."""
    gx: float
    gy: float
    vx: float
    vy: float
    bounces_left: int = 3
    age: float = 0.0


def step_throw_body(
    tb: ThrowBody,
    dt_s: float,
    min_x: float,
    max_x: float,
    min_y: float,
    max_y: float,
    gravity: float = 920.0,
) -> bool:
    """Advance thrown pet with bouncy screen-edge collisions; returns True when settled (#19)."""
    tb.age += dt_s
    tb.vy += gravity * dt_s
    tb.gx += tb.vx * dt_s
    tb.gy += tb.vy * dt_s

    if tb.gx < min_x:
        tb.gx = min_x
        tb.vx = abs(tb.vx) * 0.72
        tb.bounces_left -= 1
    elif tb.gx > max_x:
        tb.gx = max_x
        tb.vx = -abs(tb.vx) * 0.72
        tb.bounces_left -= 1

    if tb.gy < min_y:
        tb.gy = min_y
        tb.vy = abs(tb.vy) * 0.65
        tb.bounces_left -= 1
    elif tb.gy > max_y:
        tb.gy = max_y
        if abs(tb.vy) > 150.0 and tb.bounces_left > 0:
            tb.vy = -abs(tb.vy) * 0.55
            tb.vx *= 0.80
            tb.bounces_left -= 1
        else:
            return True

    return tb.age >= 4.0
