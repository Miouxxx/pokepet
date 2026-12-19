"""Pure-Python perimeter union geometry, curvilinear physics, shiny sparkles, and pet state machine."""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from typing import Any

from .index import entry_has_real_attack, entry_has_real_walk

EDGE_BOTTOM = "BOTTOM"
EDGE_RIGHT = "RIGHT"
EDGE_TOP = "TOP"
EDGE_LEFT = "LEFT"

EDGE_ROTATION_DEG: dict[str, int] = {
    EDGE_BOTTOM: 0,
    EDGE_RIGHT: -90,
    EDGE_TOP: 180,
    EDGE_LEFT: 90,
}

EDGE_LABELS_FR: dict[str, str] = {
    EDGE_BOTTOM: "bas",
    EDGE_RIGHT: "droite",
    EDGE_TOP: "haut",
    EDGE_LEFT: "gauche",
}

EDGE_INWARD_NORMAL: dict[str, tuple[float, float]] = {
    EDGE_BOTTOM: (0.0, -1.0),
    EDGE_RIGHT: (-1.0, 0.0),
    EDGE_TOP: (0.0, 1.0),
    EDGE_LEFT: (1.0, 0.0),
}


def rotate_local_to_global(lx: float, ly: float, edge: str) -> tuple[float, float]:
    """Exact 90-degree rotation from pet-local frame (+x along +s, -y inward) to global coords."""
    if edge == EDGE_RIGHT:
        return (ly, -lx)
    if edge == EDGE_TOP:
        return (-lx, -ly)
    if edge == EDGE_LEFT:
        return (-ly, lx)
    return (lx, ly)


@dataclass
class SparkleParticle:
    lx: float
    ly: float
    vx: float
    vy: float
    age: float
    lifetime: float
    size: int
    color: tuple[float, float, float]


@dataclass
class AmbientParticle:
    lx: float
    ly: float
    vx: float
    vy: float
    age: float
    lifetime: float
    size: int
    color: tuple[float, float, float]
    kind: str = "dot"


TYPE_PARTICLE_STYLES: dict[str, tuple[tuple[float, float, float], str, float]] = {
    "fire": ((1.0, 0.42, 0.12), "ember", -16.0),
    "ice": ((0.72, 0.94, 1.0), "snow", 8.0),
    "water": ((0.28, 0.72, 1.0), "drop", 12.0),
    "electric": ((1.0, 0.92, 0.22), "spark", -8.0),
    "grass": ((0.35, 0.85, 0.35), "leaf", 6.0),
    "ghost": ((0.65, 0.38, 0.95), "wisp", -10.0),
    "psychic": ((1.0, 0.45, 0.82), "orb", -8.0),
    "fairy": ((1.0, 0.72, 0.92), "glint", -9.0),
    "poison": ((0.70, 0.30, 0.85), "orb", -10.0),
    "dragon": ((0.42, 0.52, 1.0), "ember", -12.0),
    "dark": ((0.35, 0.30, 0.52), "wisp", -8.0),
}


@dataclass
class MonitorInfo:
    name: str
    x: int
    y: int
    width: int
    height: int
    gdk_monitor: Any = None
    hypr_scale: float = 1.0
    gdk_scale_factor: int = 1

    def intersect_local_rect(
        self,
        gx0: float,
        gy0: float,
        gx1: float,
        gy1: float,
        surface_width: int | None = None,
        surface_height: int | None = None,
    ) -> tuple[int, int, int, int] | None:
        w = self.width if surface_width is None else surface_width
        h = self.height if surface_height is None else surface_height
        lx0 = max(0, int(math.floor(gx0 - self.x)))
        ly0 = max(0, int(math.floor(gy0 - self.y)))
        lx1 = min(w, int(math.ceil(gx1 - self.x)))
        ly1 = min(h, int(math.ceil(gy1 - self.y)))
        if lx1 <= lx0 or ly1 <= ly0:
            return None
        return (lx0, ly0, lx1 - lx0, ly1 - ly0)


@dataclass
class PerimeterSegment:
    x0: float
    y0: float
    x1: float
    y1: float
    edge: str
    start_s: float = 0.0
    end_s: float = 0.0

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)


@dataclass
class PerimeterPose:
    x: float
    y: float
    edge: str
    rotation_deg: int
    rotation_rad: float
    s: float


def _outer_boundary_cycles(
    monitors: list[MonitorInfo],
) -> list[list[tuple[tuple[int, int], tuple[int, int], str]]]:
    """Compute exact outer boundary cycles of the union of axis-aligned monitor rectangles."""
    if not monitors:
        return []
    xs = sorted({m.x for m in monitors} | {m.x + m.width for m in monitors})
    ys = sorted({m.y for m in monitors} | {m.y + m.height for m in monitors})
    nx = len(xs) - 1
    ny = len(ys) - 1
    if nx <= 0 or ny <= 0:
        return []

    occupied: list[list[bool]] = [[False] * nx for _ in range(ny)]
    for iy in range(ny):
        cy0, cy1 = ys[iy], ys[iy + 1]
        for ix in range(nx):
            cx0, cx1 = xs[ix], xs[ix + 1]
            for m in monitors:
                if m.x <= cx0 and cx1 <= m.x + m.width and m.y <= cy0 and cy1 <= m.y + m.height:
                    occupied[iy][ix] = True
                    break

    raw_edges: list[tuple[tuple[int, int], tuple[int, int], str]] = []
    for iy in range(ny):
        y0, y1 = ys[iy], ys[iy + 1]
        for ix in range(nx):
            if not occupied[iy][ix]:
                continue
            x0, x1 = xs[ix], xs[ix + 1]
            if iy + 1 == ny or not occupied[iy + 1][ix]:
                raw_edges.append(((x0, y1), (x1, y1), EDGE_BOTTOM))
            if ix + 1 == nx or not occupied[iy][ix + 1]:
                raw_edges.append(((x1, y1), (x1, y0), EDGE_RIGHT))
            if iy == 0 or not occupied[iy - 1][ix]:
                raw_edges.append(((x1, y0), (x0, y0), EDGE_TOP))
            if ix == 0 or not occupied[iy][ix - 1]:
                raw_edges.append(((x0, y0), (x0, y1), EDGE_LEFT))

    if not raw_edges:
        return []

    outgoing: dict[tuple[int, int], list[int]] = {}
    for idx, (p0, _p1, _edge) in enumerate(raw_edges):
        outgoing.setdefault(p0, []).append(idx)

    turn_order: dict[str, tuple[str, str, str, str]] = {
        EDGE_BOTTOM: (EDGE_LEFT, EDGE_BOTTOM, EDGE_RIGHT, EDGE_TOP),
        EDGE_RIGHT: (EDGE_BOTTOM, EDGE_RIGHT, EDGE_TOP, EDGE_LEFT),
        EDGE_TOP: (EDGE_RIGHT, EDGE_TOP, EDGE_LEFT, EDGE_BOTTOM),
        EDGE_LEFT: (EDGE_TOP, EDGE_LEFT, EDGE_BOTTOM, EDGE_RIGHT),
    }

    used: set[int] = set()
    cycles: list[list[tuple[tuple[int, int], tuple[int, int], str]]] = []

    for start_idx in range(len(raw_edges)):
        if start_idx in used:
            continue
        cycle: list[tuple[tuple[int, int], tuple[int, int], str]] = []
        cur_idx = start_idx
        while cur_idx not in used:
            used.add(cur_idx)
            p0, p1, edge_type = raw_edges[cur_idx]
            cycle.append((p0, p1, edge_type))
            next_candidates = [i for i in outgoing.get(p1, []) if i not in used]
            if not next_candidates:
                break
            if len(next_candidates) == 1:
                cur_idx = next_candidates[0]
            else:
                prefs = turn_order[edge_type]
                cur_idx = min(next_candidates, key=lambda i: prefs.index(raw_edges[i][2]))
        if cycle and cycle[0][0] == cycle[-1][1]:
            cycles.append(cycle)

    return cycles


def build_union_outer_perimeter(monitors: list[MonitorInfo]) -> list[PerimeterSegment]:
    """Build ordered, merged PerimeterSegments strictly along the outer boundary of the monitor union."""
    cycles = _outer_boundary_cycles(monitors)
    if not cycles:
        return []

    best_cycle: list[tuple[tuple[int, int], tuple[int, int], str]] | None = None
    best_key: tuple[int, int] = (-1, -1)
    for cyc in cycles:
        area2 = sum(p0[0] * p1[1] - p1[0] * p0[1] for p0, p1, _e in cyc)
        if area2 >= 0:
            continue
        perim = sum(abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) for p0, p1, _e in cyc)
        key = (-area2, perim)
        if key > best_key:
            best_key = key
            best_cycle = cyc

    if best_cycle is None:
        best_cycle = max(
            cycles,
            key=lambda c: sum(abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) for p0, p1, _e in c),
        )

    merged: list[list[Any]] = []
    for p0, p1, edge_type in best_cycle:
        if merged and merged[-1][2] == edge_type and merged[-1][1] == p0:
            merged[-1][1] = p1
        else:
            merged.append([p0, p1, edge_type])
    if len(merged) > 1 and merged[0][2] == merged[-1][2] and merged[-1][1] == merged[0][0]:
        merged[0][0] = merged[-1][0]
        merged.pop()

    bottom_indices = [i for i, item in enumerate(merged) if item[2] == EDGE_BOTTOM]
    if bottom_indices:
        start_i = min(bottom_indices, key=lambda i: (merged[i][0][0], -merged[i][0][1]))
        merged = merged[start_i:] + merged[:start_i]

    segments: list[PerimeterSegment] = []
    cursor = 0.0
    for p0, p1, edge_type in merged:
        seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if seg_len <= 0.0:
            continue
        segments.append(
            PerimeterSegment(
                x0=float(p0[0]),
                y0=float(p0[1]),
                x1=float(p1[0]),
                y1=float(p1[1]),
                edge=edge_type,
                start_s=cursor,
                end_s=cursor + seg_len,
            )
        )
        cursor += seg_len
    return segments


def build_floor_only_segments(monitors: list[MonitorInfo]) -> list[PerimeterSegment]:
    """Extract the open bottom-only path (leftmost to rightmost outer bottom) for --floor-only."""
    outer = build_union_outer_perimeter(monitors)
    if not outer:
        return []
    max_x = max(m.x + m.width for m in monitors)
    chosen: list[PerimeterSegment] = []
    cursor = 0.0
    for seg in outer:
        seg_len = seg.length
        chosen.append(
            PerimeterSegment(
                x0=seg.x0,
                y0=seg.y0,
                x1=seg.x1,
                y1=seg.y1,
                edge=seg.edge,
                start_s=cursor,
                end_s=cursor + seg_len,
            )
        )
        cursor += seg_len
        if seg.edge == EDGE_BOTTOM and abs(seg.x1 - max_x) < 1e-6:
            break
    return chosen


class PerimeterTrack:
    """Unified outer perimeter (closed) or floor-only (open) path across all active monitors."""

    def __init__(self, monitors: list[MonitorInfo], floor_only: bool = False) -> None:
        self.monitors: list[MonitorInfo] = sorted(monitors, key=lambda m: (m.x, m.y, m.name))
        self.floor_only: bool = bool(floor_only)
        self.closed: bool = not self.floor_only
        self.segments: list[PerimeterSegment] = (
            build_floor_only_segments(self.monitors)
            if self.floor_only
            else build_union_outer_perimeter(self.monitors)
        )
        self.total_length: float = self.segments[-1].end_s if self.segments else 0.0

    def signature(self) -> str:
        return "+".join(m.name for m in self.monitors)

    def pose_at(self, s: float) -> PerimeterPose:
        if not self.segments or self.total_length <= 0.0:
            return PerimeterPose(0.0, 0.0, EDGE_BOTTOM, 0, 0.0, 0.0)
        if self.closed:
            pos = s % self.total_length
        else:
            pos = max(0.0, min(self.total_length, s))

        seg = self.segments[-1]
        for cand in self.segments:
            if pos < cand.end_s:
                seg = cand
                break
        seg_len = max(1e-9, seg.end_s - seg.start_s)
        t = max(0.0, min(1.0, (pos - seg.start_s) / seg_len))
        x = seg.x0 + (seg.x1 - seg.x0) * t
        y = seg.y0 + (seg.y1 - seg.y0) * t
        rot_deg = EDGE_ROTATION_DEG[seg.edge]
        return PerimeterPose(
            x=x,
            y=y,
            edge=seg.edge,
            rotation_deg=rot_deg,
            rotation_rad=math.radians(rot_deg),
            s=pos,
        )

    def monitor_for_pose(self, pose: PerimeterPose) -> MonitorInfo | None:
        if not self.monitors:
            return None
        nx, ny = EDGE_INWARD_NORMAL.get(pose.edge, (0.0, -1.0))
        px = pose.x + nx
        py = pose.y + ny
        for m in self.monitors:
            if m.x <= px <= m.x + m.width and m.y <= py <= m.y + m.height:
                return m

        def _dist2(m: MonitorInfo) -> float:
            cx = max(m.x, min(m.x + m.width, pose.x))
            cy = max(m.y, min(m.y + m.height, pose.y))
            return (pose.x - cx) ** 2 + (pose.y - cy) ** 2

        return min(self.monitors, key=_dist2)

    def project_point(self, x: float, y: float, preferred_edge: str | None = None) -> float:
        """Project a global point (x, y) onto the closest curvilinear position s on this track."""
        if not self.segments:
            return 0.0
        best_s = 0.0
        best_score = float("inf")
        for seg in self.segments:
            dx = seg.x1 - seg.x0
            dy = seg.y1 - seg.y0
            len2 = dx * dx + dy * dy
            if len2 <= 1e-9:
                t = 0.0
            else:
                t = max(0.0, min(1.0, ((x - seg.x0) * dx + (y - seg.y0) * dy) / len2))
            px = seg.x0 + dx * t
            py = seg.y0 + dy * t
            dist = math.hypot(x - px, y - py)
            penalty = 0.0 if (preferred_edge is None or seg.edge == preferred_edge) else 4.0
            score = dist + penalty
            if score < best_score:
                best_score = score
                best_s = seg.start_s + math.sqrt(len2) * t
        return best_s

    def signed_distance(self, s_from: float, s_to: float) -> float:
        if not self.closed or self.total_length <= 0.0:
            return s_to - s_from
        raw = (s_to - s_from) % self.total_length
        return raw if raw <= self.total_length * 0.5 else raw - self.total_length


LABEL_PAD_X = 6.0
LABEL_PAD_Y = 3.0
LABEL_SCREEN_MARGIN = 4.0
LABEL_BBOX_MARGIN = 10.0

EMOTION_SYMBOLS: dict[str, tuple[str, tuple[float, float, float]]] = {
    "exclaim": ("!", (0.92, 0.14, 0.16)),
    "zzz": ("Zzz", (0.32, 0.48, 0.92)),
    "heart": ("♥", (0.95, 0.25, 0.52)),
    "note": ("♪", (0.20, 0.72, 0.56)),
    "question": ("?", (0.25, 0.45, 0.90)),
    "anger": ("#", (0.92, 0.18, 0.18)),
    "sweat": (";", (0.22, 0.65, 0.96)),
}

_TEXT_MEASURE_CTX: Any = None
_TEXT_EXTENTS_CACHE: dict[tuple[str, float], tuple[float, float, float, float]] = {}


def measure_monospace_bold_text(text: str, font_size: float) -> tuple[float, float, float, float]:
    """Measure (width, height, x_bearing, y_bearing) via headless Cairo monospace bold (cached)."""
    global _TEXT_MEASURE_CTX
    fsize = round(max(1.0, float(font_size)), 2)
    key = (text, fsize)
    cached = _TEXT_EXTENTS_CACHE.get(key)
    if cached is not None:
        return cached

    result: tuple[float, float, float, float]
    try:
        if _TEXT_MEASURE_CTX is None:
            import cairo as _cairo

            surf = _cairo.ImageSurface(_cairo.FORMAT_ARGB32, 1, 1)
            _TEXT_MEASURE_CTX = _cairo.Context(surf)
        import cairo as _cairo

        ctx = _TEXT_MEASURE_CTX
        ctx.select_font_face("monospace", _cairo.FONT_SLANT_NORMAL, _cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(fsize)
        ext = ctx.text_extents(text)
        w = max(float(ext.width), float(ext.x_advance))
        h = float(ext.height) if float(ext.height) > 0.0 else fsize * 0.85
        result = (w, h, float(ext.x_bearing), float(ext.y_bearing))
    except Exception:
        result = (max(1.0, len(text) * fsize * 0.68), fsize * 0.85, 0.0, -fsize * 0.80)

    if len(_TEXT_EXTENTS_CACHE) >= 512:
        _TEXT_EXTENTS_CACHE.clear()
    _TEXT_EXTENTS_CACHE[key] = result
    return result


def owner_monitor_bounds(
    pose_x: float,
    pose_y: float,
    monitors: list[MonitorInfo] | None,
) -> tuple[float, float, float, float] | None:
    """Return (x0, y0, x1, y1) of the monitor owning (pose_x, pose_y), or nearest monitor."""
    if not monitors:
        return None
    best_m: MonitorInfo | None = None
    best_dist2 = float("inf")
    for m in monitors:
        mx0, my0 = float(m.x), float(m.y)
        mx1, my1 = float(m.x + m.width), float(m.y + m.height)
        if mx0 <= pose_x <= mx1 and my0 <= pose_y <= my1:
            return (mx0, my0, mx1, my1)
        dx = max(mx0 - pose_x, 0.0, pose_x - mx1)
        dy = max(my0 - pose_y, 0.0, pose_y - my1)
        d2 = dx * dx + dy * dy
        if d2 < best_dist2:
            best_dist2 = d2
            best_m = m
    if best_m is None:
        return None
    return (
        float(best_m.x),
        float(best_m.y),
        float(best_m.x + best_m.width),
        float(best_m.y + best_m.height),
    )


def format_pet_label(pet: Any) -> str:
    """Build exact upright label string for a pet (nickname/name_fr, shiny icon, [SAUVAGE] badge)."""
    if getattr(pet, "nickname", ""):
        name = str(pet.nickname)
    else:
        pack = getattr(pet, "pack", None)
        entry = getattr(pack, "entry", None) or {}
        display_name = getattr(pack, "display_name", "")
        name = str(entry.get("name_fr") or display_name)
        if entry.get("form") and not entry.get("is_shiny"):
            name = f"{name} ({entry['form']})"
    if getattr(pet, "is_shiny", False):
        prefix = "❖ " if getattr(pet, "is_ultra_shiny", False) else "✨ "
        name = f"{prefix}{name}"
    if getattr(pet, "is_wild", False):
        name = f"[SAUVAGE] {name}"
    return name


def _clamp_box_to_bounds(
    bx: float,
    by: float,
    bw: float,
    bh: float,
    bounds_rect: tuple[float, float, float, float] | None,
    margin: float = LABEL_SCREEN_MARGIN,
) -> tuple[float, float]:
    if bounds_rect is None:
        return (bx, by)
    min_x, min_y, max_x, max_y = bounds_rect
    avail_w = max_x - min_x
    avail_h = max_y - min_y
    if avail_w > bw + margin * 2.0:
        bx = max(min_x + margin, min(max_x - bw - margin, bx))
    else:
        bx = min_x + max(0.0, (avail_w - bw) * 0.5)
    if avail_h > bh + margin * 2.0:
        by = max(min_y + margin, min(max_y - bh - margin, by))
    else:
        by = min_y + max(0.0, (avail_h - bh) * 0.5)
    return (bx, by)


def compute_label_geometry(
    pose_x: float,
    pose_y: float,
    edge: str,
    fh: int,
    feet_offset: float,
    scale: float,
    text: str,
    bounds_rect: tuple[float, float, float, float] | None = None,
) -> dict[str, float]:
    """Single source of truth for upright name/wild badge geometry across all 4 edges."""
    font_size = max(11.0, 5.5 * scale)
    tw, th, x_bearing, y_bearing = measure_monospace_bold_text(text, font_size)
    bw = float(math.ceil(tw + LABEL_PAD_X * 2.0))
    bh = float(math.ceil(th + LABEL_PAD_Y * 2.0))
    inward = (fh * 0.58 + feet_offset) * scale + 14.0

    if edge == EDGE_TOP:
        bx = pose_x - bw * 0.5
        by = pose_y + inward
    elif edge == EDGE_LEFT:
        bx = pose_x + inward
        by = pose_y - bh * 0.5
    elif edge == EDGE_RIGHT:
        bx = pose_x - inward - bw
        by = pose_y - bh * 0.5
    else:
        bx = pose_x - bw * 0.5
        by = pose_y - inward - bh

    bx, by = _clamp_box_to_bounds(bx, by, bw, bh, bounds_rect, margin=LABEL_SCREEN_MARGIN)
    bx = float(round(bx))
    by = float(round(by))
    return {
        "x": bx,
        "y": by,
        "w": bw,
        "h": bh,
        "x1": bx + bw,
        "y1": by + bh,
        "font_size": font_size,
        "pad_x": LABEL_PAD_X,
        "pad_y": LABEL_PAD_Y,
        "x_bearing": x_bearing,
        "y_bearing": y_bearing,
    }


def compute_emotion_bubble_geometry(
    pose_x: float,
    pose_y: float,
    edge: str,
    fh: int,
    feet_offset: float,
    scale: float,
    kind: str,
    progress: float = 0.5,
    bounds_rect: tuple[float, float, float, float] | None = None,
    has_label: bool = False,
) -> dict[str, Any]:
    """Single source of truth for upright emotion bubble (!, Zzz, heart, ...) geometry."""
    sym, color = EMOTION_SYMBOLS.get(kind, ("!", (0.92, 0.14, 0.16)))
    font_size = max(11.0, 6.2 * scale)
    tw, th, x_bearing, y_bearing = measure_monospace_bold_text(sym, font_size)
    bw = float(max(round(14 * max(1.2, scale * 0.75)), math.ceil(tw + 8.0)))
    bh = float(max(round(12 * max(1.2, scale * 0.75)), math.ceil(th + 6.0)))
    bob = math.sin(max(0.0, min(1.0, float(progress))) * math.pi) * 6.0 * scale
    label_offset = (24.0 + max(0.0, 2.0 * scale)) if has_label else 0.0
    inward = (fh * 0.58 + feet_offset) * scale + 14.0 + bob + label_offset

    if edge == EDGE_TOP:
        bx = pose_x - bw * 0.5
        by = pose_y + inward
    elif edge == EDGE_LEFT:
        bx = pose_x + inward
        by = pose_y - bh * 0.5
    elif edge == EDGE_RIGHT:
        bx = pose_x - inward - bw
        by = pose_y - bh * 0.5
    else:
        bx = pose_x - bw * 0.5
        by = pose_y - inward - bh

    bx, by = _clamp_box_to_bounds(bx, by, bw, bh, bounds_rect, margin=LABEL_SCREEN_MARGIN)
    bx = float(round(bx))
    by = float(round(by))
    return {
        "x": bx,
        "y": by,
        "w": bw,
        "h": bh,
        "x1": bx + bw,
        "y1": by + bh,
        "cx": bx + bw * 0.5,
        "cy": by + bh * 0.5,
        "font_size": font_size,
        "symbol": sym,
        "color": color,
        "text_w": tw,
        "text_h": th,
        "x_bearing": x_bearing,
        "y_bearing": y_bearing,
    }


def compute_hp_bar_geometry(
    pose_x: float,
    pose_y: float,
    edge: str,
    fh: int,
    feet_offset: float,
    scale: float,
    bounds_rect: tuple[float, float, float, float] | None = None,
) -> dict[str, float]:
    """Single source of truth for upright Duel HP bar geometry (including 1px dark frame)."""
    inner_w = float(round(34.0 * max(1.0, scale * 0.75)))
    inner_h = float(max(5, round(3.5 * scale)))
    bw = inner_w + 2.0
    bh = inner_h + 2.0
    inward = (fh * 0.62 + feet_offset) * scale + 6.0

    if edge == EDGE_TOP:
        bx = pose_x - bw * 0.5
        by = pose_y + inward
    elif edge == EDGE_LEFT:
        bx = pose_x + inward
        by = pose_y - bh * 0.5
    elif edge == EDGE_RIGHT:
        bx = pose_x - inward - bw
        by = pose_y - bh * 0.5
    else:
        bx = pose_x - bw * 0.5
        by = pose_y - inward - bh

    bx, by = _clamp_box_to_bounds(bx, by, bw, bh, bounds_rect, margin=LABEL_SCREEN_MARGIN)
    bx = float(round(bx))
    by = float(round(by))
    return {
        "x": bx,
        "y": by,
        "w": bw,
        "h": bh,
        "x1": bx + bw,
        "y1": by + bh,
        "inner_x": bx + 1.0,
        "inner_y": by + 1.0,
        "inner_w": inner_w,
        "inner_h": inner_h,
    }


def pet_global_bbox(
    pose: PerimeterPose,
    fw: int,
    fh: int,
    feet_offset: float,
    scale: float,
    x_offset_px: float = 0.0,
    y_offset_px: float = 0.0,
    proc_scale_x: float = 1.0,
    proc_scale_y: float = 1.0,
    extra_pad_px: float = 0.0,
    sparkles: list[SparkleParticle] | None = None,
    *,
    particles: list[Any] | None = None,
    label_text: str | None = None,
    emotion_bubble: Any = None,
    has_hp_bar: bool = False,
    has_pokeball_fx: bool = False,
    has_flash: bool = False,
    turning_corner: bool = False,
    bounds_rect: tuple[float, float, float, float] | None = None,
    label_margin_px: float = LABEL_BBOX_MARGIN,
) -> tuple[float, float, float, float]:
    """Compute exact global AABB for a rotated pet sprite plus all particles, effects, labels & badges."""
    pad = max(4.0, extra_pad_px)
    sx = max(1.0, abs(proc_scale_x))
    sy = max(1.0, abs(proc_scale_y))
    lx0 = (-fw * 0.5 * scale) * sx + x_offset_px - pad
    lx1 = (fw * 0.5 * scale) * sx + x_offset_px + pad
    ly0 = (-(fh * 0.5 + feet_offset) * scale) * sy + y_offset_px - pad
    ly1 = max(0.0, (fh * 0.5 - feet_offset) * scale * sy) + max(0.0, y_offset_px) + pad

    if sparkles:
        for sp in sparkles:
            ps = max(1, int(round(sp.size * scale * 0.85)))
            arm = ps * 3 + 4
            spx = sp.lx * scale
            spy = sp.ly * scale
            if spx - arm < lx0:
                lx0 = spx - arm
            if spx + arm > lx1:
                lx1 = spx + arm
            if spy - arm < ly0:
                ly0 = spy - arm
            if spy + arm > ly1:
                ly1 = spy + arm

    if particles:
        for pt in particles:
            ps = max(1, int(round(getattr(pt, "size", 2) * scale)))
            arm = max(8.0, ps * 3.0 + 6.0)
            px = float(getattr(pt, "lx", 0.0)) * scale
            py = float(getattr(pt, "ly", 0.0)) * scale
            if px - arm < lx0:
                lx0 = px - arm
            if px + arm > lx1:
                lx1 = px + arm
            if py - arm < ly0:
                ly0 = py - arm
            if py + arm > ly1:
                ly1 = py + arm

    if has_pokeball_fx:
        lx0 = min(lx0, -38.0 * scale - 6.0)
        lx1 = max(lx1, 38.0 * scale + 6.0)
        ly0 = min(ly0, -78.0 * scale - 6.0)
        ly1 = max(ly1, 8.0 * scale)

    if has_flash:
        lx0 = min(lx0, -52.0 * scale - 6.0)
        lx1 = max(lx1, 52.0 * scale + 6.0)
        ly0 = min(ly0, -72.0 * scale - 6.0)
        ly1 = max(ly1, 36.0 * scale)

    if turning_corner:
        r = math.hypot(max(abs(lx0), abs(lx1)), max(abs(ly0), abs(ly1)))
        gx0, gy0, gx1, gy1 = pose.x - r, pose.y - r, pose.x + r, pose.y + r
    else:
        xs: list[float] = []
        ys: list[float] = []
        for lx, ly in ((lx0, ly0), (lx1, ly0), (lx1, ly1), (lx0, ly1)):
            gx_off, gy_off = rotate_local_to_global(lx, ly, pose.edge)
            xs.append(pose.x + gx_off)
            ys.append(pose.y + gy_off)
        gx0, gy0, gx1, gy1 = min(xs), min(ys), max(xs), max(ys)

    margin = max(10.0, float(label_margin_px))

    if label_text:
        lg = compute_label_geometry(
            pose.x,
            pose.y,
            pose.edge,
            fh,
            feet_offset,
            scale,
            label_text,
            bounds_rect=bounds_rect,
        )
        gx0 = min(gx0, lg["x"] - margin)
        gy0 = min(gy0, lg["y"] - margin)
        gx1 = max(gx1, lg["x1"] + margin)
        gy1 = max(gy1, lg["y1"] + margin)

    if emotion_bubble is not None:
        dur = max(0.01, float(getattr(emotion_bubble, "duration", 1.0)))
        age = float(getattr(emotion_bubble, "age", 0.0))
        prog = max(0.0, min(1.0, age / dur))
        kind = str(getattr(emotion_bubble, "kind", "exclaim"))
        for p_sample in (prog, 0.5):
            eg = compute_emotion_bubble_geometry(
                pose.x,
                pose.y,
                pose.edge,
                fh,
                feet_offset,
                scale,
                kind,
                progress=p_sample,
                bounds_rect=bounds_rect,
                has_label=bool(label_text),
            )
            gx0 = min(gx0, eg["x"] - margin)
            gy0 = min(gy0, eg["y"] - margin)
            gx1 = max(gx1, eg["x1"] + margin)
            gy1 = max(gy1, eg["y1"] + margin)

    if has_hp_bar:
        hg = compute_hp_bar_geometry(
            pose.x,
            pose.y,
            pose.edge,
            fh,
            feet_offset,
            scale,
            bounds_rect=bounds_rect,
        )
        gx0 = min(gx0, hg["x"] - margin)
        gy0 = min(gy0, hg["y"] - margin)
        gx1 = max(gx1, hg["x1"] + margin)
        gy1 = max(gy1, hg["y1"] + margin)

    return (gx0, gy0, gx1, gy1)


def compute_pet_global_bbox(
    pet: Any,
    pose: PerimeterPose,
    fw: int,
    fh: int,
    *,
    show_labels: bool = False,
    monitors: list[MonitorInfo] | None = None,
) -> tuple[float, float, float, float]:
    """Unified global bbox helper shared by engine dirty-rect tracking and Cairo draw culling."""
    pet_scale = pet.effective_scale()
    show_label = bool(show_labels or getattr(pet, "is_wild", False))
    label_text = format_pet_label(pet) if show_label else None
    all_particles: list[Any] = []
    for attr in ("attack_particles", "ambient_particles", "dust_particles", "heart_particles"):
        pts = getattr(pet, attr, None)
        if pts:
            all_particles.extend(pts)

    has_extras = (
        pet.has_active_sparkles()
        or show_label
        or getattr(pet, "is_mega_or_legendary", False)
        or getattr(pet, "emotion_bubble", None) is not None
        or getattr(pet, "hp_ratio", None) is not None
        or getattr(pet, "pokeball_fx", None) is not None
        or bool(all_particles)
    )
    extra_pad = (24.0 if has_extras else 8.0) * pet_scale
    bounds_rect = owner_monitor_bounds(pose.x, pose.y, monitors)
    has_flash = (
        float(getattr(pet, "evolution_flash_s", 0.0)) > 0.0
        or float(getattr(pet, "mega_flash_s", 0.0)) > 0.0
    )
    turning = getattr(pet, "free_body", None) is None and bool(pet.is_turning_corner())

    return pet_global_bbox(
        pose=pose,
        fw=fw,
        fh=fh,
        feet_offset=pet.pack.feet_offset,
        scale=pet_scale,
        x_offset_px=pet.x_offset_px,
        y_offset_px=pet.y_offset_px,
        proc_scale_x=pet.proc_scale_x,
        proc_scale_y=pet.proc_scale_y,
        extra_pad_px=extra_pad,
        sparkles=pet.sparkles,
        particles=all_particles or None,
        label_text=label_text,
        emotion_bubble=getattr(pet, "emotion_bubble", None),
        has_hp_bar=getattr(pet, "hp_ratio", None) is not None,
        has_pokeball_fx=getattr(pet, "pokeball_fx", None) is not None,
        has_flash=has_flash,
        turning_corner=turning,
        bounds_rect=bounds_rect,
    )


def reposition_pets_on_track(
    pets: list[Any],
    old_poses: list[PerimeterPose],
    new_track: PerimeterTrack,
    scale: float,
) -> None:
    """Reposition pets cleanly onto a rebuilt track after monitor hotplug or mode change."""
    if not pets or new_track.total_length <= 1.0:
        return
    margin = max(36.0, 22.0 * scale)
    left_bound = min(new_track.total_length * 0.5, margin)
    right_bound = max(left_bound, new_track.total_length - margin)
    for pet, old_pose in zip(pets, old_poses):
        new_s = new_track.project_point(old_pose.x, old_pose.y, preferred_edge=old_pose.edge)
        if new_track.closed:
            pet.s = new_s % new_track.total_length
        else:
            pet.s = max(left_bound, min(right_bound, new_s))


class PokemonPet:
    """State-machine entity for one active Pokémon walking along the screen perimeter or floor."""

    STATE_WALK = "WALK"
    STATE_IDLE = "IDLE"
    STATE_SLEEP = "SLEEP"
    STATE_SLEEP_ENTER = "SLEEP_ENTER"
    STATE_WAKE = "WAKE"
    STATE_ATTACK = "ATTACK"
    STATE_HURT = "HURT"
    STATE_FAINT = "FAINT"

    _next_z_order: int = 1

    def __init__(
        self,
        pack: Any,
        s: float,
        scale: float,
        speed_multiplier: float = 1.0,
        type_particles: bool = False,
        real_scale: bool = False,
        day_night_cycle: bool = True,
        spawn_fx: bool = False,
    ) -> None:
        from .behaviors import (
            PokeballFX,
            is_flying_or_levitating,
            pokedex_real_scale_factor,
            pokedex_speed_factor,
        )

        self.pack = pack
        self.s = s
        self.scale = scale
        self.speed_multiplier = max(0.1, min(5.0, float(speed_multiplier)))
        self.type_particles_enabled: bool = bool(type_particles)
        self.real_scale_enabled: bool = bool(real_scale)
        self.day_night_enabled: bool = bool(day_night_cycle)
        self.z_order: int = PokemonPet._next_z_order
        PokemonPet._next_z_order += 1

        self.is_shiny: bool = bool(pack.entry.get("is_shiny", False))
        self.is_ultra_shiny: bool = self.is_shiny and (random.randint(1, 16) == 1)
        self.types: list[str] = [str(t).lower() for t in (pack.entry.get("types") or [])]
        self.is_ghost: bool = "ghost" in self.types
        self.is_flying: bool = is_flying_or_levitating(pack.entry)
        self.is_mega_or_legendary: bool = (
            bool(pack.entry.get("is_legendary"))
            or bool(pack.entry.get("is_mythical"))
            or "mega" in str(pack.entry.get("form") or "").lower().split()
        )
        # Pokédex Speed stat modulation (#9) & optional proportional real scale (#10)
        self.pokedex_speed_mult: float = pokedex_speed_factor(pack.entry.get("speed"))
        self.real_scale_mult: float = pokedex_real_scale_factor(pack.entry.get("height_m"))
        self.facing: int = random.choice((-1, 1))
        self.base_speed: float = random.uniform(38.0, 56.0) * max(0.8, scale * 0.75) * self.pokedex_speed_mult

        self.walk_anim_name = pack.pick_first_available(["Walk", "CarefulWalk", "Idle", "Hover", "Float"])
        self.idle_anim_name = pack.pick_first_available(["Idle", "Hover", "Float", "Walk"])
        self.sleep_anim_name = pack.pick_first_available(["Sleep", "EventSleep"])
        self.sleep_enter_anim_name = pack.pick_first_available(["EventSleep"]) if self.sleep_anim_name == "Sleep" else None
        self.wake_anim_name = pack.pick_first_available(["Wake"])
        self.hurt_anim_name = pack.pick_first_available(["Hurt", "Flinch"])
        self.faint_anim_name = pack.pick_first_available(["Faint", "Fainted", "Sleep"])
        self.joy_anim_name = pack.pick_first_available(["Joy", "Hop", "Pose", "Dance", "Wave", "Idle"])
        all_attacks = pack.available_attacks()
        real_attacks = [a for a in all_attacks if a != "Rotate"]
        self.attack_pool = real_attacks if real_attacks else all_attacks

        walk_loaded = pack.get_anim("Walk")
        self.has_real_walk: bool = (
            walk_loaded is not None
            and len(walk_loaded.durations_ms) >= 2
            and entry_has_real_walk(pack.entry)
        )
        idle_loaded = pack.get_anim(self.idle_anim_name) if self.idle_anim_name else None
        self.has_static_idle: bool = idle_loaded is None or len(idle_loaded.durations_ms) <= 1
        self.has_real_attack: bool = bool(real_attacks) and entry_has_real_attack(pack.entry)

        self.state: str = self.STATE_WALK
        self.current_anim_name: str | None = self.walk_anim_name
        self.current_anim: Any = pack.get_anim(self.walk_anim_name) if self.walk_anim_name else None
        self.frame_idx: int = 0
        self.frame_elapsed_ms: float = 0.0
        self.state_timer_s: float = random.uniform(3.0, 8.0)

        self.procedural_attack: bool = False
        self.procedural_attack_elapsed_s: float = 0.0
        self.procedural_attack_duration_s: float = 0.55
        self.x_offset_px: float = 0.0
        self.y_offset_px: float = 0.0
        self.proc_scale_x: float = 1.0
        self.proc_scale_y: float = 1.0
        self.walk_phase: float = random.uniform(0.0, math.tau)
        self.idle_phase: float = random.uniform(0.0, math.tau)

        # Smooth corner turning (~150ms angle interpolation) (#84)
        self.last_edge: str | None = None
        self.turn_from_deg: float = 0.0
        self.turn_to_deg: float = 0.0
        self.turn_elapsed_s: float = 0.15
        self.turn_duration_s: float = 0.15

        # Ghost temporary translucency (#90) & Mega/Legendary aura pulse (#80)
        self.ghost_fade_remaining_s: float = 0.0
        self.aura_phase: float = random.uniform(0.0, math.tau)

        # Ambient elemental particles (#81)
        self.ambient_particles: list[AmbientParticle] = []
        self.ambient_emit_accum_s: float = 0.0

        # Vague 3 behaviors: bubbles (#6/#7/#8), dust (#15), attack FX (#12), free body (#1-#4), pokeball (#11), duel HP (#14)
        self.emotion_bubble: Any = None
        self.dust_particles: list[Any] = []
        self.attack_particles: list[Any] = []
        self.free_body: Any = None
        self.pokeball_fx: Any = PokeballFX(kind="spawn", age=0.0, duration=0.72) if spawn_fx else None
        self.hp_ratio: float | None = None
        self.landing_bounce_s: float = 0.0
        self.dash_boost_s: float = 0.0
        self._zzz_accum_s: float = 0.0
        self.nickname: str = ""

        # Vague 5 RPG state (#32/#36/#37/#41/#44/#45)
        self.is_wild: bool = False
        self.everstone: bool = False
        self.friendship_points: int = 0
        self.screen_time_s: float = 0.0
        self.evolution_flash_s: float = 0.0
        self.mega_flash_s: float = 0.0
        self.mega_revert_entry: dict[str, Any] | None = None
        self.mega_timer_s: float = 0.0

        # Vague 4: cursor fade (#28), peek-a-boo (#21), corner guardian (#27), grab/throw (#19), heart rain (#18)
        self.cursor_fade_mult: float = 1.0
        self.peek_remaining_s: float = 0.0
        self.peek_duration_s: float = 1.2
        self.corner_guardian: bool = False
        self.throw_body: Any = None
        self.grabbed: bool = False
        self.heart_particles: list[AmbientParticle] = []
        self._hop_timer_s: float = 0.0

        self.interact_cooldown_until: float = time.monotonic() + random.uniform(4.0, 8.0)
        self.post_attack_walk_dir: int | None = None
        self._post_wake_action: str = "walk"

        self.sparkles: list[SparkleParticle] = []
        self.sparkle_burst_s: float = 1.5 if self.is_shiny else 0.0
        self.sparkle_emit_accum_s: float = 0.0
        if self.is_shiny:
            for i in range(6):
                self._emit_sparkle(initial_age_frac=(i / 6.0) * 0.65)

    def sync_edge(self, edge: str) -> bool:
        """Detect edge transitions for smooth 150ms corner turn (#84) and Ghost translucency (#90)."""
        target_deg = float(EDGE_ROTATION_DEG.get(edge, 0))
        if self.last_edge is None:
            self.last_edge = edge
            self.turn_from_deg = target_deg
            self.turn_to_deg = target_deg
            self.turn_elapsed_s = self.turn_duration_s
            return False
        if edge != self.last_edge:
            cur_deg = self.current_render_angle_deg(self.last_edge)
            diff = (target_deg - cur_deg + 180.0) % 360.0 - 180.0
            self.turn_from_deg = cur_deg
            self.turn_to_deg = cur_deg + diff
            self.turn_elapsed_s = 0.0
            self.last_edge = edge
            if self.is_ghost:
                self.ghost_fade_remaining_s = 0.85
            return True
        return False

    def current_render_angle_deg(self, edge: str) -> float:
        if self.turn_elapsed_s >= self.turn_duration_s:
            return float(EDGE_ROTATION_DEG.get(edge, 0))
        t = max(0.0, min(1.0, self.turn_elapsed_s / self.turn_duration_s))
        # Smoothstep easing for crisp corner pivot
        smooth = t * t * (3.0 - 2.0 * t)
        return self.turn_from_deg + (self.turn_to_deg - self.turn_from_deg) * smooth

    def is_turning_corner(self) -> bool:
        return self.turn_elapsed_s < self.turn_duration_s

    def effective_alpha(self, global_opacity: float = 1.0) -> float:
        alpha = max(0.1, min(1.0, float(global_opacity))) * self.cursor_fade_mult
        if self.is_ghost and (self.ghost_fade_remaining_s > 0.0 or self.state == self.STATE_ATTACK):
            alpha *= 0.55
        return max(0.08, min(1.0, alpha))

    def _update_ambient_particles(self, dt_s: float) -> bool:
        changed = False
        if self.ambient_particles:
            alive: list[AmbientParticle] = []
            for p in self.ambient_particles:
                p.age += dt_s
                if p.age < p.lifetime:
                    p.lx += p.vx * dt_s
                    p.ly += p.vy * dt_s
                    alive.append(p)
            self.ambient_particles = alive
            changed = True

        if not self.type_particles_enabled:
            return changed

        style = None
        for t in self.types:
            if t in TYPE_PARTICLE_STYLES:
                style = TYPE_PARTICLE_STYLES[t]
                break
        if style is None:
            return changed

        self.ambient_emit_accum_s += dt_s
        if self.ambient_emit_accum_s >= 0.42 and len(self.ambient_particles) < 4:
            self.ambient_emit_accum_s = 0.0
            color, kind, base_vy = style
            self.ambient_particles.append(
                AmbientParticle(
                    lx=random.uniform(-18.0, 18.0),
                    ly=random.uniform(-34.0, -6.0),
                    vx=random.uniform(-6.0, 6.0),
                    vy=base_vy + random.uniform(-3.0, 3.0),
                    age=0.0,
                    lifetime=random.uniform(0.6, 1.1),
                    size=1,
                    color=color,
                    kind=kind,
                )
            )
            changed = True
        return changed

    @property
    def speed(self) -> float:
        boost = 1.65 if self.dash_boost_s > 0.0 else 1.0
        return self.base_speed * self.speed_multiplier * boost

    def effective_scale(self) -> float:
        """Return effective render scale (modulated by height_m when --real-scale is active #10)."""
        if self.real_scale_enabled:
            return max(0.6, min(8.0, self.scale * self.real_scale_mult))
        return self.scale

    def world_pose(self, track: PerimeterTrack) -> PerimeterPose:
        """Return global (x, y, edge) pose, supporting detached window/air/flight/throw physics (#1-#4/#19)."""
        if self.throw_body is not None:
            return PerimeterPose(
                x=self.throw_body.gx,
                y=self.throw_body.gy,
                edge=EDGE_BOTTOM,
                rotation_deg=0,
                rotation_rad=0.0,
                s=self.s,
            )
        if self.free_body is not None:
            return PerimeterPose(
                x=self.free_body.gx,
                y=self.free_body.gy,
                edge=EDGE_BOTTOM,
                rotation_deg=0,
                rotation_rad=0.0,
                s=self.s,
            )
        return track.pose_at(self.s)

    def trigger_joy(self) -> None:
        """Trigger Joy animation + heart shower (#18 caress)."""
        self.state = self.STATE_IDLE
        self.procedural_attack = False
        self._reset_procedural_pose()
        self._switch_anim(self.joy_anim_name or self.idle_anim_name)
        self.state_timer_s = 1.8
        self.show_emotion("heart", duration=1.8)
        for _ in range(7):
            self.heart_particles.append(
                AmbientParticle(
                    lx=random.uniform(-20.0, 20.0),
                    ly=-random.uniform(14.0, 30.0),
                    vx=random.uniform(-14.0, 14.0),
                    vy=-random.uniform(18.0, 36.0),
                    age=0.0,
                    lifetime=random.uniform(0.9, 1.4),
                    size=2,
                    color=(0.98, 0.28, 0.55),
                    kind="heart",
                )
            )
        if len(self.heart_particles) > 20:
            self.heart_particles = self.heart_particles[-20:]

    def trigger_peek(self, duration_s: float = 1.2) -> None:
        """Brief edge peek-a-boo sliding out from the screen edge (#21)."""
        self.peek_duration_s = max(0.5, float(duration_s))
        self.peek_remaining_s = self.peek_duration_s
        self.show_emotion("question", duration=1.0)

    def trigger_hop_reaction(self) -> None:
        """Discreet edge-anchored micro-hop + dust puff (cursor dodge #22, workspace switch #26, typing #20)."""
        self._hop_timer_s = 0.28
        self.emit_dust(landing=False)

    def show_emotion(self, kind: str, duration: float = 1.6) -> None:
        from .behaviors import EmotionBubble
        self.emotion_bubble = EmotionBubble(kind=kind, age=0.0, duration=max(0.4, duration))

    def emit_dust(self, landing: bool = False) -> None:
        from .behaviors import emit_dust_burst
        self.dust_particles.extend(emit_dust_burst(self.facing, count=4 if landing else 3, landing=landing))
        if len(self.dust_particles) > 12:
            self.dust_particles = self.dust_particles[-12:]

    def trigger_hurt(self, facing: int | None = None) -> None:
        if facing is not None:
            self.facing = facing
        self.state = self.STATE_HURT
        self.procedural_attack = False
        self._reset_procedural_pose()
        self._switch_anim(self.hurt_anim_name or self.idle_anim_name)
        self.state_timer_s = 0.45

    def trigger_faint(self) -> None:
        self.state = self.STATE_FAINT
        self.procedural_attack = False
        self._reset_procedural_pose()
        self._switch_anim(self.faint_anim_name or self.idle_anim_name)
        self.state_timer_s = 1.4
        self.show_emotion("sweat", duration=1.4)

    def _emit_sparkle(self, initial_age_frac: float = 0.0) -> None:
        palette = (
            (1.0, 0.88, 0.25),
            (1.0, 0.97, 0.68),
            (1.0, 1.0, 1.0),
        )
        angle = random.uniform(0.0, math.tau)
        rx = random.uniform(14.0, 26.0)
        ry = random.uniform(12.0, 22.0)
        lx = math.cos(angle) * rx
        ly = min(-4.0, -20.0 + math.sin(angle) * ry)
        vx = math.cos(angle) * random.uniform(2.0, 6.0) + random.uniform(-2.0, 2.0)
        vy = random.uniform(-11.0, -3.0)
        lifetime = random.uniform(0.70, 1.15)
        self.sparkles.append(
            SparkleParticle(
                lx=lx,
                ly=ly,
                vx=vx,
                vy=vy,
                age=lifetime * max(0.0, min(0.85, initial_age_frac)),
                lifetime=lifetime,
                size=random.choice((1, 2, 2)),
                color=random.choice(palette),
            )
        )

    def has_active_sparkles(self) -> bool:
        return self.is_shiny or bool(self.sparkles)

    def _update_sparkles(self, dt_s: float) -> bool:
        if not self.is_shiny:
            return False
        changed = False
        if self.sparkles:
            alive: list[SparkleParticle] = []
            for sp in self.sparkles:
                sp.age += dt_s
                if sp.age < sp.lifetime:
                    sp.lx += sp.vx * dt_s
                    sp.ly += sp.vy * dt_s
                    alive.append(sp)
            self.sparkles = alive
            changed = True

        if self.sparkle_burst_s > 0.0:
            self.sparkle_burst_s = max(0.0, self.sparkle_burst_s - dt_s)
            min_stars, max_stars, emit_period = 5, 7, 0.11
        else:
            min_stars, max_stars, emit_period = 3, 5, 0.24

        while len(self.sparkles) < min_stars:
            self._emit_sparkle()
            changed = True

        self.sparkle_emit_accum_s += dt_s
        while self.sparkle_emit_accum_s >= emit_period:
            self.sparkle_emit_accum_s -= emit_period
            if len(self.sparkles) < max_stars:
                self._emit_sparkle()
                changed = True
        return changed

    def _switch_anim(self, anim_name: str | None) -> None:
        self.current_anim_name = anim_name
        self.current_anim = self.pack.get_anim(anim_name) if anim_name else None
        self.frame_idx = 0
        self.frame_elapsed_ms = 0.0

    def _reset_procedural_pose(self) -> None:
        self.x_offset_px = 0.0
        self.y_offset_px = 0.0
        self.proc_scale_x = 1.0
        self.proc_scale_y = 1.0

    def enter_walk(self, facing: int | None = None, dash: bool = False) -> None:
        self.state = self.STATE_WALK
        self.procedural_attack = False
        self._reset_procedural_pose()
        if facing is not None:
            self.facing = facing
        self._switch_anim(self.walk_anim_name)
        self.state_timer_s = random.uniform(3.5, 9.0)
        if dash or self.pokedex_speed_mult >= 1.15:
            if dash:
                self.dash_boost_s = 1.1
            self.emit_dust(landing=False)

    def enter_idle(self) -> None:
        self.state = self.STATE_IDLE
        self.procedural_attack = False
        self._reset_procedural_pose()
        self._switch_anim(self.idle_anim_name)
        self.state_timer_s = random.uniform(1.8, 4.5)

    def enter_sleep(self) -> None:
        if not self.sleep_anim_name:
            self.enter_idle()
            return
        self.procedural_attack = False
        self._reset_procedural_pose()
        # Use EventSleep transition into Sleep when available (#85)
        if self.sleep_enter_anim_name and self.sleep_enter_anim_name != self.sleep_anim_name:
            self.state = self.STATE_SLEEP_ENTER
            self._switch_anim(self.sleep_enter_anim_name)
            self.state_timer_s = 1.5
        else:
            self.state = self.STATE_SLEEP
            self._switch_anim(self.sleep_anim_name)
            self.state_timer_s = random.uniform(6.0, 14.0)

    def _begin_wake_or_next(self, next_action: str) -> None:
        if self.wake_anim_name:
            self.state = self.STATE_WAKE
            self._post_wake_action = next_action
            self._switch_anim(self.wake_anim_name)
            self.state_timer_s = 1.2
        elif next_action == "walk":
            self.enter_walk(facing=random.choice((-1, 1)))
        else:
            self.enter_idle()

    def trigger_attack(self, facing: int | None = None, post_walk_dir: int | None = None) -> None:
        from .behaviors import emit_attack_particles

        if facing is not None:
            self.facing = facing
        self.post_attack_walk_dir = post_walk_dir
        self.state = self.STATE_ATTACK
        self._reset_procedural_pose()
        if self.is_ghost:
            self.ghost_fade_remaining_s = 0.85
        # Type-adapted pixel-art attack particles (#12)
        self.attack_particles.extend(emit_attack_particles(self.types, self.facing, count=7))
        if len(self.attack_particles) > 20:
            self.attack_particles = self.attack_particles[-20:]

        chosen_anim: Any = None
        if self.attack_pool:
            candidates = list(self.attack_pool)
            random.shuffle(candidates)
            for name in candidates:
                loaded = self.pack.get_anim(name)
                if loaded is not None:
                    chosen_anim = loaded
                    self.current_anim_name = name
                    break

        if chosen_anim is not None and self.has_real_attack:
            self.procedural_attack = False
            self.current_anim = chosen_anim
            self.frame_idx = 0
            self.frame_elapsed_ms = 0.0
        else:
            self.procedural_attack = True
            self.procedural_attack_elapsed_s = 0.0
            if chosen_anim is not None:
                self.current_anim = chosen_anim
                self.frame_idx = 0
                self.frame_elapsed_ms = 0.0
            else:
                self._switch_anim(self.walk_anim_name or self.idle_anim_name)

    def _choose_next_state(self) -> None:
        if self.post_attack_walk_dir is not None:
            d = self.post_attack_walk_dir
            self.post_attack_walk_dir = None
            self.enter_walk(facing=d)
            return

        from .behaviors import day_night_sleep_weight

        r = random.random()
        sleep_w = day_night_sleep_weight() if self.day_night_enabled else 1.0
        sleep_thresh_walk = min(0.70, 0.40 + 0.14 * sleep_w)
        sleep_thresh_idle = min(0.78, 0.56 + 0.12 * sleep_w)
        if self.state == self.STATE_WALK:
            if r < 0.40:
                if self.friendship_points >= 20 and random.random() < 0.35:
                    self.trigger_joy()
                else:
                    self.enter_idle()
                    if random.random() < 0.18:
                        self.show_emotion(random.choice(("question", "note", "heart")), duration=1.5)
            elif r < sleep_thresh_walk and self.sleep_anim_name:
                self.enter_sleep()
            elif r < 0.88:
                self.trigger_attack()
            else:
                self.facing = -self.facing
                self.state_timer_s = random.uniform(4.0, 9.5)
        elif self.state == self.STATE_IDLE:
            if r < 0.56:
                self.enter_walk(facing=random.choice((-1, 1)))
            elif r < sleep_thresh_idle and self.sleep_anim_name:
                self.enter_sleep()
            else:
                self.trigger_attack()
        elif self.state == self.STATE_SLEEP_ENTER:
            self.state = self.STATE_SLEEP
            self._switch_anim(self.sleep_anim_name)
            self.state_timer_s = random.uniform(6.0, 12.0) * (1.15 if sleep_w > 1.2 else 1.0)
            self.show_emotion("zzz", duration=2.2)
        elif self.state == self.STATE_SLEEP:
            self._begin_wake_or_next("walk" if r < 0.65 else "idle")
        elif self.state == self.STATE_WAKE:
            if self._post_wake_action == "walk":
                self.enter_walk(facing=random.choice((-1, 1)))
            else:
                self.enter_idle()
        elif self.state == self.STATE_HURT:
            self.enter_idle()
        elif self.state == self.STATE_FAINT:
            self.enter_idle()
        else:
            if r < 0.72:
                self.enter_walk(facing=self.facing)
            else:
                self.enter_idle()

    def update(self, dt_s: float, track_length: float, closed: bool = True) -> bool:
        """Advance animation, sparkles, corner turn, ghost fade, and state machine."""
        changed = self._update_sparkles(dt_s)
        if self._update_ambient_particles(dt_s):
            changed = True
        if self.turn_elapsed_s < self.turn_duration_s:
            self.turn_elapsed_s = min(self.turn_duration_s, self.turn_elapsed_s + dt_s)
            changed = True
        if self.ghost_fade_remaining_s > 0.0:
            self.ghost_fade_remaining_s = max(0.0, self.ghost_fade_remaining_s - dt_s)
            changed = True
        if self.is_mega_or_legendary:
            old_p = round(math.sin(self.aura_phase) * 8)
            self.aura_phase = (self.aura_phase + dt_s * 3.0) % math.tau
            if round(math.sin(self.aura_phase) * 8) != old_p:
                changed = True
        if self.dash_boost_s > 0.0:
            self.dash_boost_s = max(0.0, self.dash_boost_s - dt_s)
        self.screen_time_s += dt_s
        if self.evolution_flash_s > 0.0:
            self.evolution_flash_s = max(0.0, self.evolution_flash_s - dt_s)
            changed = True
        if self.mega_flash_s > 0.0:
            self.mega_flash_s = max(0.0, self.mega_flash_s - dt_s)
            changed = True
        if self.mega_timer_s > 0.0:
            self.mega_timer_s = max(0.0, self.mega_timer_s - dt_s)
        if self.emotion_bubble is not None:
            self.emotion_bubble.age += dt_s
            changed = True
            if self.emotion_bubble.age >= self.emotion_bubble.duration:
                self.emotion_bubble = None
        if self.dust_particles:
            alive_d = []
            for dp in self.dust_particles:
                dp.age += dt_s
                if dp.age < dp.lifetime:
                    dp.lx += dp.vx * dt_s
                    dp.ly += dp.vy * dt_s
                    alive_d.append(dp)
            self.dust_particles = alive_d
            changed = True
        if self.attack_particles:
            alive_a = []
            for ap in self.attack_particles:
                ap.age += dt_s
                if ap.age < ap.lifetime:
                    ap.lx += ap.vx * dt_s
                    ap.ly += ap.vy * dt_s
                    alive_a.append(ap)
            self.attack_particles = alive_a
            changed = True
        if self.pokeball_fx is not None:
            self.pokeball_fx.age += dt_s
            changed = True
            if self.pokeball_fx.age >= self.pokeball_fx.duration:
                self.pokeball_fx = None
        if self.landing_bounce_s > 0.0:
            self.landing_bounce_s = max(0.0, self.landing_bounce_s - dt_s)
            u = 1.0 - (self.landing_bounce_s / 0.24)
            squash = math.sin(u * math.pi) * 0.16
            self.proc_scale_x = 1.0 + squash
            self.proc_scale_y = 1.0 - squash
            if self.landing_bounce_s <= 0.0:
                self.proc_scale_x = 1.0
                self.proc_scale_y = 1.0
            changed = True
        if self._hop_timer_s > 0.0:
            self._hop_timer_s = max(0.0, self._hop_timer_s - dt_s)
            u = 1.0 - (self._hop_timer_s / 0.28)
            self.y_offset_px = -math.sin(u * math.pi) * (8.0 * self.scale)
            if self._hop_timer_s <= 0.0:
                self.y_offset_px = 0.0
            changed = True
        if self.peek_remaining_s > 0.0:
            self.peek_remaining_s = max(0.0, self.peek_remaining_s - dt_s)
            u = 1.0 - (self.peek_remaining_s / max(0.01, self.peek_duration_s))
            # Slide from half-hidden outside edge (+18*scale) into full view (0)
            self.y_offset_px = max(0.0, (1.0 - min(1.0, u * 1.4)) * (18.0 * self.scale))
            if self.peek_remaining_s <= 0.0:
                self.y_offset_px = 0.0
            changed = True
        if self.heart_particles:
            alive_h: list[AmbientParticle] = []
            for hp in self.heart_particles:
                hp.age += dt_s
                if hp.age < hp.lifetime:
                    hp.lx += hp.vx * dt_s
                    hp.ly += hp.vy * dt_s
                    alive_h.append(hp)
            self.heart_particles = alive_h
            changed = True
        dt_ms = dt_s * 1000.0
        margin = max(36.0, 22.0 * self.scale)
        left_bound = min(track_length * 0.5, margin)
        right_bound = max(left_bound, track_length - margin)

        if self.corner_guardian and self.state == self.STATE_WALK:
            self.enter_sleep() if self.sleep_anim_name else self.enter_idle()
            changed = True

        if self.state == self.STATE_WALK and self.free_body is None and self.throw_body is None and not self.grabbed:
            old_s = self.s
            self.s += self.facing * self.speed * dt_s
            if closed:
                self.s %= track_length
            else:
                if self.s <= left_bound:
                    self.s = left_bound
                    self.facing = 1
                elif self.s >= right_bound:
                    self.s = right_bound
                    self.facing = -1
            if round(self.s) != round(old_s):
                changed = True

            if not self.has_real_walk:
                step_freq = self.speed / max(18.0, 14.0 * self.scale)
                self.walk_phase = (self.walk_phase + step_freq * dt_s * math.pi) % math.tau
                step = abs(math.sin(self.walk_phase))
                self.x_offset_px = 0.0
                self.y_offset_px = -step * (7.5 * self.scale)
                stretch = (step - 0.35) * 0.14
                self.proc_scale_x = 1.0 - stretch * 0.85
                self.proc_scale_y = 1.0 + stretch
                changed = True

            self.state_timer_s -= dt_s
            if self.state_timer_s <= 0:
                self._choose_next_state()
                changed = True

        elif self.state == self.STATE_IDLE:
            if self.has_static_idle:
                self.idle_phase = (self.idle_phase + dt_s * 2.4) % math.tau
                breath = math.sin(self.idle_phase)
                self.x_offset_px = 0.0
                self.y_offset_px = 0.0
                self.proc_scale_x = 1.0 - breath * 0.025
                self.proc_scale_y = 1.0 + breath * 0.032
                changed = True
            self.state_timer_s -= dt_s
            if self.state_timer_s <= 0:
                self._choose_next_state()
                changed = True

        elif self.state in (self.STATE_SLEEP, self.STATE_SLEEP_ENTER, self.STATE_WAKE, self.STATE_HURT, self.STATE_FAINT):
            if self.state == self.STATE_SLEEP:
                self._zzz_accum_s += dt_s
                if self._zzz_accum_s >= 3.2 and self.emotion_bubble is None:
                    self._zzz_accum_s = 0.0
                    self.show_emotion("zzz", duration=2.0)
                    changed = True
            self.state_timer_s -= dt_s
            if self.state_timer_s <= 0:
                self._choose_next_state()
                changed = True

        elif self.state == self.STATE_ATTACK:
            if self.procedural_attack:
                self.procedural_attack_elapsed_s += dt_s
                progress = min(1.0, self.procedural_attack_elapsed_s / self.procedural_attack_duration_s)
                if progress < 0.22:
                    u = progress / 0.22
                    self.x_offset_px = -math.sin(u * math.pi * 0.5) * (4.5 * self.scale) * self.facing
                    self.y_offset_px = 0.0
                    self.proc_scale_x = 1.0 + 0.08 * u
                    self.proc_scale_y = 1.0 - 0.08 * u
                elif progress < 0.78:
                    u = (progress - 0.22) / 0.56
                    arc = math.sin(u * math.pi)
                    lunge = arc * (16.0 * self.scale) * self.facing
                    shake = math.sin(progress * 55.0) * (2.6 * self.scale) * (1.0 - u * 0.6)
                    self.x_offset_px = lunge + shake
                    self.y_offset_px = -arc * (14.0 * self.scale)
                    self.proc_scale_x = 1.0 + 0.06 * arc
                    self.proc_scale_y = 1.0 - 0.04 * arc
                    self.s += self.facing * (35.0 * self.scale) * dt_s
                    if closed:
                        self.s %= track_length
                    else:
                        self.s = max(left_bound, min(right_bound, self.s))
                else:
                    u = (progress - 0.78) / 0.22
                    damp = 1.0 - u
                    self.x_offset_px = math.sin(progress * 55.0) * (1.5 * self.scale) * damp
                    self.y_offset_px = 0.0
                    self.proc_scale_x = 1.0 + 0.03 * damp
                    self.proc_scale_y = 1.0 - 0.03 * damp
                changed = True
                if self.procedural_attack_elapsed_s >= self.procedural_attack_duration_s:
                    self.procedural_attack = False
                    self._reset_procedural_pose()
                    self._choose_next_state()
                    return changed

        anim = self.current_anim
        if anim is not None and anim.durations_ms:
            self.frame_elapsed_ms += dt_ms
            cur_dur = anim.durations_ms[self.frame_idx % len(anim.durations_ms)]
            while self.frame_elapsed_ms >= cur_dur:
                self.frame_elapsed_ms -= cur_dur
                next_idx = self.frame_idx + 1
                if next_idx >= len(anim.durations_ms):
                    if self.state in (self.STATE_SLEEP_ENTER, self.STATE_WAKE):
                        self._choose_next_state()
                        changed = True
                        break
                    if self.state == self.STATE_ATTACK and not self.procedural_attack:
                        self._choose_next_state()
                        changed = True
                        break
                    next_idx = 0
                if next_idx != self.frame_idx:
                    self.frame_idx = next_idx
                    changed = True
                cur_dur = anim.durations_ms[self.frame_idx % len(anim.durations_ms)]

        return changed

    def current_surface(self) -> tuple[Any, int, int] | None:
        anim = self.current_anim
        if anim is None:
            return None
        frames = anim.frames_right if self.facing >= 0 else anim.frames_left
        if not frames:
            return None
        idx = self.frame_idx % len(frames)
        return frames[idx], anim.fw, anim.fh
