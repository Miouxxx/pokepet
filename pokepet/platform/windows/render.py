"""PySide6/QPainter pixel-art sprite renderer, native shadows, LRU QPixmap cache, and dirty-rect overlay window."""

from __future__ import annotations

import logging
import math
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from ...physics import (
    EDGE_BOTTOM,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_ROTATION_DEG,
    EDGE_TOP,
    MonitorInfo,
    PerimeterPose,
    PokemonPet,
    compute_emotion_bubble_geometry,
    compute_hp_bar_geometry,
    compute_label_geometry,
    compute_pet_global_bbox,
    format_pet_label,
    owner_monitor_bounds,
    rotate_local_to_global,
)
from .system import (
    PBT_APMRESUMEAUTOMATIC,
    PBT_APMRESUMESUSPEND,
    PBT_APMSUSPEND,
    WM_POWERBROADCAST,
    apply_overlay_window_flags,
    qt_window_geometry_for_monitor,
    set_window_stealth_affinity,
)

LOG = logging.getLogger("pokepet")

DIR_RIGHT_8 = 2
DIR_LEFT_8 = 6
TICKS_PER_SECOND = 60.0

_PYSIDE6_AVAILABLE = False
Qt = QPointF = QRect = QRectF = None  # type: ignore[assignment]
QBrush = QColor = QFont = QImage = QPainter = QPen = QPixmap = QRegion = None  # type: ignore[assignment]
QWidget = None  # type: ignore[assignment]


def ensure_pyside6_loaded() -> bool:
    """Lazily import PySide6 classes only when actually needed (safe on Linux without PySide6)."""
    global _PYSIDE6_AVAILABLE, Qt, QPointF, QRect, QRectF
    global QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap, QRegion, QWidget

    if _PYSIDE6_AVAILABLE:
        return True
    try:
        from PySide6.QtCore import QPointF as _QPointF  # type: ignore[import-not-found]
        from PySide6.QtCore import QRect as _QRect
        from PySide6.QtCore import QRectF as _QRectF
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtGui import QBrush as _QBrush  # type: ignore[import-not-found]
        from PySide6.QtGui import QColor as _QColor
        from PySide6.QtGui import QFont as _QFont
        from PySide6.QtGui import QImage as _QImage
        from PySide6.QtGui import QPainter as _QPainter
        from PySide6.QtGui import QPen as _QPen
        from PySide6.QtGui import QPixmap as _QPixmap
        from PySide6.QtGui import QRegion as _QRegion
        from PySide6.QtWidgets import QWidget as _QWidget  # type: ignore[import-not-found]
    except Exception:
        return False

    Qt = _Qt
    QPointF = _QPointF
    QRect = _QRect
    QRectF = _QRectF
    QBrush = _QBrush
    QColor = _QColor
    QFont = _QFont
    QImage = _QImage
    QPainter = _QPainter
    QPen = _QPen
    QPixmap = _QPixmap
    QRegion = _QRegion
    QWidget = _QWidget
    _PYSIDE6_AVAILABLE = True
    return True


def parse_hex_tint(tint_str: str) -> tuple[float, float, float] | None:
    """Parse '#rrggbb' hex color into normalized RGB floats (#87)."""
    s = (tint_str or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    except ValueError:
        return None


def convert_shadow_pil(
    tile: Image.Image,
    shadow_size: int = 1,
) -> tuple[Image.Image | None, tuple[float, float] | None]:
    """Convert a PMD *-Shadow.png frame into a dark translucent RGBA Image & extract white center offset (#79/#83)."""
    rgba = tile.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out_px = out.load()
    center_xs: list[int] = []
    center_ys: list[int] = []
    any_shadow = False

    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            if r >= 240 and g >= 240 and b >= 240:
                center_xs.append(x)
                center_ys.append(y)
                out_px[x, y] = (10, 12, 24, 115)
                any_shadow = True
            elif g >= 200 and r < 80 and b < 80:
                out_px[x, y] = (10, 12, 24, 105)
                any_shadow = True
            elif shadow_size >= 1 and b >= 200 and r < 80 and g < 80:
                out_px[x, y] = (10, 12, 24, 95)
                any_shadow = True
            elif shadow_size >= 2 and r >= 200 and g < 80 and b < 80:
                out_px[x, y] = (10, 12, 24, 85)
                any_shadow = True

    offset: tuple[float, float] | None = None
    if center_xs and center_ys:
        cx = sum(center_xs) / len(center_xs)
        cy = sum(center_ys) / len(center_ys)
        offset = (cx - (w * 0.5), cy - (h * 0.5))

    if not any_shadow:
        return None, offset
    return out, offset


def pil_to_qpixmap(img: Image.Image) -> Any:
    """Convert a Pillow RGBA image into an owned PySide6 QPixmap (nearest-neighbor ready)."""
    if not ensure_pyside6_loaded():
        raise RuntimeError("PySide6 est requis pour créer des QPixmap.")
    rgba = img.convert("RGBA")
    w, h = rgba.size
    data = rgba.tobytes("raw", "RGBA")
    fmt = getattr(QImage.Format, "Format_RGBA8888", None) if hasattr(QImage, "Format") else None
    if fmt is None:
        fmt = getattr(QImage, "Format_RGBA8888")
    qimg = QImage(data, w, h, w * 4, fmt)
    return QPixmap.fromImage(qimg.copy())


def compute_local_rect(
    gx0: float,
    gy0: float,
    gx1: float,
    gy1: float,
    mon_x: int,
    mon_y: int,
    surface_width: int,
    surface_height: int,
    coord_scale_x: float = 1.0,
    coord_scale_y: float = 1.0,
) -> tuple[int, int, int, int] | None:
    """Map a global bounding box to clipped integer local window coordinates (outward rounded)."""
    lx0 = max(0, int(math.floor((gx0 - mon_x) * coord_scale_x)))
    ly0 = max(0, int(math.floor((gy0 - mon_y) * coord_scale_y)))
    lx1 = min(surface_width, int(math.ceil((gx1 - mon_x) * coord_scale_x)))
    ly1 = min(surface_height, int(math.ceil((gy1 - mon_y) * coord_scale_y)))
    if lx1 <= lx0 or ly1 <= ly0:
        return None
    return (lx0, ly0, lx1 - lx0, ly1 - ly0)


def compute_dirty_rects(
    prev_rects: dict[int, tuple[int, int, int, int]],
    pet_entries: list[tuple[int, tuple[float, float, float, float], bool]],
    mon_x: int,
    mon_y: int,
    surface_width: int,
    surface_height: int,
    coord_scale_x: float = 1.0,
    coord_scale_y: float = 1.0,
) -> tuple[dict[int, tuple[int, int, int, int]], list[tuple[int, int, int, int]]]:
    """Compute union of frame N-1 and frame N dirty rects for event-driven QWidget.update(QRect) (#92)."""
    new_map: dict[int, tuple[int, int, int, int]] = {}
    changed_rects: list[tuple[int, int, int, int]] = []

    for pet_key, (gx0, gy0, gx1, gy1), is_dirty in pet_entries:
        rect = compute_local_rect(
            gx0,
            gy0,
            gx1,
            gy1,
            mon_x,
            mon_y,
            surface_width,
            surface_height,
            coord_scale_x,
            coord_scale_y,
        )
        if rect is not None:
            new_map[pet_key] = rect
            prev = prev_rects.get(pet_key)
            if is_dirty or prev != rect:
                if prev is not None:
                    px, py, pw, ph = prev
                    rx, ry, rw, rh = rect
                    if not (px + pw < rx or rx + rw < px or py + ph < ry or ry + rh < py):
                        ux0 = min(px, rx)
                        uy0 = min(py, ry)
                        ux1 = max(px + pw, rx + rw)
                        uy1 = max(py + ph, ry + rh)
                        changed_rects.append((ux0, uy0, ux1 - ux0, uy1 - uy0))
                    else:
                        changed_rects.append(prev)
                        changed_rects.append(rect)
                else:
                    changed_rects.append(rect)

    for old_key, old_rect in prev_rects.items():
        if old_key not in new_map:
            changed_rects.append(old_rect)

    return new_map, changed_rects


class ScaledPixmapCache:
    """Bounded LRU cache of pre-scaled nearest-neighbor QPixmaps for crisp pixel-art blitting (#91/#94)."""

    def __init__(
        self,
        max_entries: int = 256,
        scaler: Callable[[Any, float], Any] | None = None,
    ) -> None:
        self.max_entries = max(16, int(max_entries))
        self._scaler = scaler
        self._cache: OrderedDict[tuple[int, float, float], Any] = OrderedDict()

    def get_scaled(self, src: Any, scale: float, dpr: float = 1.0) -> Any:
        s_key = round(float(scale), 2)
        dpr_key = round(max(1.0, float(dpr)), 2)
        if abs(s_key - 1.0) < 1e-3 and abs(dpr_key - 1.0) < 1e-3:
            return src
        key = (id(src), s_key, dpr_key)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit

        if self._scaler is not None:
            dst = self._scaler(src, round(s_key * dpr_key, 2))
        else:
            ensure_pyside6_loaded()
            sw = max(1, int(round(src.width() * s_key * dpr_key)))
            sh = max(1, int(round(src.height() * s_key * dpr_key)))
            aspect = getattr(Qt.AspectRatioMode, "IgnoreAspectRatio", None) if hasattr(Qt, "AspectRatioMode") else getattr(Qt, "IgnoreAspectRatio")
            mode = getattr(Qt.TransformationMode, "FastTransformation", None) if hasattr(Qt, "TransformationMode") else getattr(Qt, "FastTransformation")
            dst = src.scaled(sw, sh, aspect, mode)
            if abs(dpr_key - 1.0) >= 1e-3 and hasattr(dst, "setDevicePixelRatio"):
                dst.setDevicePixelRatio(dpr_key)

        self._cache[key] = dst
        while len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)
        return dst

    def purge(self) -> int:
        n = len(self._cache)
        self._cache.clear()
        return n

    def __len__(self) -> int:
        return len(self._cache)


@dataclass
class AnimMeta:
    name: str
    frame_width: int
    frame_height: int
    durations_ms: list[float]
    png_path: Path
    shadow_path: Path | None = None


@dataclass
class LoadedAnim:
    name: str
    fw: int
    fh: int
    durations_ms: list[float]
    frames_right: list[Any]
    frames_left: list[Any]
    shadow_right: list[Any | None] = field(default_factory=list)
    shadow_left: list[Any | None] = field(default_factory=list)
    shadow_offset_right: list[tuple[float, float]] = field(default_factory=list)
    shadow_offset_left: list[tuple[float, float]] = field(default_factory=list)

    @property
    def surface_count(self) -> int:
        sh = sum(1 for s in self.shadow_right if s is not None) + sum(1 for s in self.shadow_left if s is not None)
        return len(self.frames_right) + len(self.frames_left) + sh


class WindowsSpritePack:
    """Lazy-loading sprite, shadow & AnimData.xml manager producing QPixmaps for PokemonPet."""

    def __init__(
        self,
        entry: dict[str, Any],
        sprite_dir: Path,
        image_converter: Callable[[Image.Image], Any] | None = None,
    ) -> None:
        self.entry = entry
        self.id: str = entry["id"]
        self.display_name: str = entry["display_name"]
        self.sprite_dir = sprite_dir
        self._image_converter = image_converter or pil_to_qpixmap
        self.shadow_size: int = 1
        self.metas: dict[str, AnimMeta] = {}
        self.loaded: dict[str, LoadedAnim | None] = {}
        self.feet_offset: float = 12.0
        self.base_shadow_offset: tuple[float, float] = (0.0, 0.0)
        self.max_top_reach: float = 32.0

        self._parse_xml()
        self._compute_feet_offset()

    def total_cached_surfaces(self) -> int:
        seen: set[int] = set()
        total = 0
        for anim in self.loaded.values():
            if anim is not None and id(anim) not in seen:
                seen.add(id(anim))
                total += anim.surface_count
        return total

    def _parse_xml(self) -> None:
        xml_path = self.sprite_dir / "AnimData.xml"
        if not xml_path.is_file():
            LOG.warning("AnimData.xml manquant pour %s (%s)", self.display_name, xml_path)
            return

        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except (ET.ParseError, OSError) as exc:
            LOG.warning("AnimData.xml invalide pour %s: %s", self.display_name, exc)
            return

        try:
            ss = int((root.findtext("ShadowSize") or "1").strip())
            self.shadow_size = max(0, min(2, ss))
        except ValueError:
            self.shadow_size = 1

        direct: dict[str, AnimMeta] = {}
        copies: dict[str, str] = {}

        for anim_el in root.findall(".//Anim"):
            name = (anim_el.findtext("Name") or "").strip()
            if not name:
                continue
            copy_of = (anim_el.findtext("CopyOf") or "").strip()
            if copy_of:
                copies[name] = copy_of
                continue

            try:
                fw = int((anim_el.findtext("FrameWidth") or "0").strip())
                fh = int((anim_el.findtext("FrameHeight") or "0").strip())
            except ValueError:
                continue
            if fw <= 0 or fh <= 0:
                continue

            png_path = self.sprite_dir / f"{name}-Anim.png"
            if not png_path.is_file():
                continue

            sh_path = self.sprite_dir / f"{name}-Shadow.png"
            shadow_path = sh_path if sh_path.is_file() else None

            raw_durs: list[float] = []
            for d_el in anim_el.findall("./Durations/Duration"):
                try:
                    ticks = int((d_el.text or "0").strip())
                except ValueError:
                    ticks = 6
                if ticks <= 0:
                    ticks = 4
                ms = max(16.0, (ticks / TICKS_PER_SECOND) * 1000.0)
                raw_durs.append(ms)

            direct[name] = AnimMeta(
                name=name,
                frame_width=fw,
                frame_height=fh,
                durations_ms=raw_durs,
                png_path=png_path,
                shadow_path=shadow_path,
            )

        self.metas.update(direct)

        for name, target in copies.items():
            seen = {name}
            cur = target
            while cur in copies and cur not in seen:
                seen.add(cur)
                cur = copies[cur]
            if cur in direct:
                src = direct[cur]
                self.metas[name] = AnimMeta(
                    name=name,
                    frame_width=src.frame_width,
                    frame_height=src.frame_height,
                    durations_ms=list(src.durations_ms),
                    png_path=src.png_path,
                    shadow_path=src.shadow_path,
                )

    def _compute_feet_offset(self) -> None:
        probe_name = self.pick_first_available(["Walk", "Idle", "CarefulWalk", "Hover", "Float"])
        if not probe_name:
            probe_name = next(iter(self.metas.keys()), None)
        if not probe_name:
            return
        meta = self.metas[probe_name]
        try:
            with Image.open(meta.png_path) as im:
                rgba = im.convert("RGBA")
                fw, fh = meta.frame_width, meta.frame_height
                rows = max(1, rgba.height // fh)
                cols = max(1, rgba.width // fw)
                row_idx = DIR_RIGHT_8 if rows >= 8 else (1 if rows == 4 else 0)
                bottoms: list[int] = []
                tops: list[int] = []
                for c in range(cols):
                    crop = rgba.crop((c * fw, row_idx * fh, (c + 1) * fw, (row_idx + 1) * fh))
                    bbox = crop.getbbox()
                    if bbox:
                        tops.append(bbox[1])
                        bottoms.append(bbox[3])
                if bottoms:
                    max_bottom = max(bottoms)
                    self.feet_offset = float(max_bottom - (fh / 2.0))
                    min_top = min(tops)
                    self.max_top_reach = max(self.max_top_reach, float(max_bottom - min_top + 8))
        except Exception as exc:
            LOG.debug("Impossible de mesurer feet_offset pour %s: %s", self.display_name, exc)

        if probe_name:
            loaded = self.get_anim(probe_name)
            if loaded and loaded.shadow_offset_right:
                self.base_shadow_offset = loaded.shadow_offset_right[0]

    def pick_first_available(self, candidates: list[str]) -> str | None:
        for name in candidates:
            if name in self.metas:
                return name
        return None

    def available_attacks(self) -> list[str]:
        indexed_attacks = [a for a in self.entry.get("attack_anims", []) if a in self.metas]
        if indexed_attacks:
            return indexed_attacks
        non_attack = {"Walk", "Idle", "Sleep", "EventSleep", "Wake", "Hurt", "Faint", "Fainted", "CarefulWalk"}
        return [a for a in self.metas if a not in non_attack]

    def get_anim(self, name: str) -> LoadedAnim | None:
        if name in self.loaded:
            return self.loaded[name]

        meta = self.metas.get(name)
        if meta is None:
            self.loaded[name] = None
            return None

        for existing in self.loaded.values():
            if (
                existing is not None
                and self.metas.get(existing.name)
                and self.metas[existing.name].png_path == meta.png_path
            ):
                self.loaded[name] = existing
                return existing

        try:
            with Image.open(meta.png_path) as raw_im:
                sheet = raw_im.convert("RGBA")
                fw, fh = meta.frame_width, meta.frame_height
                cols = sheet.width // fw
                rows = sheet.height // fh
                if cols <= 0 or rows <= 0:
                    self.loaded[name] = None
                    return None

                if rows >= 8:
                    right_row, left_row, mirror_left = DIR_RIGHT_8, DIR_LEFT_8, False
                elif rows == 4:
                    right_row, left_row, mirror_left = 1, 3, False
                elif rows == 2:
                    right_row, left_row, mirror_left = 0, 1, False
                else:
                    right_row, left_row, mirror_left = 0, 0, True

                shadow_sheet: Image.Image | None = None
                if meta.shadow_path is not None:
                    try:
                        with Image.open(meta.shadow_path) as s_im:
                            sh_rgba = s_im.convert("RGBA")
                            if sh_rgba.width >= cols * fw and sh_rgba.height >= rows * fh:
                                shadow_sheet = sh_rgba
                    except Exception:
                        shadow_sheet = None

                frames_r: list[Any] = []
                frames_l: list[Any] = []
                shadow_r: list[Any | None] = []
                shadow_l: list[Any | None] = []
                sh_off_r: list[tuple[float, float]] = []
                sh_off_l: list[tuple[float, float]] = []

                for c in range(cols):
                    x0 = c * fw
                    y0_r = right_row * fh
                    tile_r = sheet.crop((x0, y0_r, x0 + fw, y0_r + fh))
                    frames_r.append(self._image_converter(tile_r))

                    if mirror_left:
                        tile_l = tile_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                    else:
                        y0_l = left_row * fh
                        tile_l = sheet.crop((x0, y0_l, x0 + fw, y0_l + fh))
                    frames_l.append(self._image_converter(tile_l))

                    if shadow_sheet is not None:
                        sh_tile_r = shadow_sheet.crop((x0, y0_r, x0 + fw, y0_r + fh))
                        s_img_r, off_r = convert_shadow_pil(sh_tile_r, self.shadow_size)
                        shadow_r.append(self._image_converter(s_img_r) if s_img_r is not None else None)
                        sh_off_r.append(off_r or (0.0, 0.0))

                        if mirror_left:
                            sh_tile_l = sh_tile_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        else:
                            sh_tile_l = shadow_sheet.crop((x0, left_row * fh, x0 + fw, (left_row + 1) * fh))
                        s_img_l, off_l = convert_shadow_pil(sh_tile_l, self.shadow_size)
                        shadow_l.append(self._image_converter(s_img_l) if s_img_l is not None else None)
                        sh_off_l.append(off_l or (0.0, 0.0))
                    else:
                        shadow_r.append(None)
                        shadow_l.append(None)
                        sh_off_r.append((0.0, 0.0))
                        sh_off_l.append((0.0, 0.0))

                durations = list(meta.durations_ms)
                if not durations:
                    durations = [100.0] * cols
                elif len(durations) < cols:
                    durations.extend([durations[-1]] * (cols - len(durations)))
                elif len(durations) > cols:
                    durations = durations[:cols]

                top_reach = (fh / 2.0) + self.feet_offset
                if top_reach > self.max_top_reach:
                    self.max_top_reach = top_reach

                loaded = LoadedAnim(
                    name=name,
                    fw=fw,
                    fh=fh,
                    durations_ms=durations,
                    frames_right=frames_r,
                    frames_left=frames_l,
                    shadow_right=shadow_r,
                    shadow_left=shadow_l,
                    shadow_offset_right=sh_off_r,
                    shadow_offset_left=sh_off_l,
                )
                self.loaded[name] = loaded
                return loaded
        except Exception as exc:
            LOG.warning("Erreur chargement sprite %s/%s: %s", self.display_name, name, exc)
            self.loaded[name] = None
            return None


def _qcolor_rgba(r: float, g: float, b: float, a: float = 1.0) -> Any:
    return QColor(
        max(0, min(255, int(round(r * 255)))),
        max(0, min(255, int(round(g * 255)))),
        max(0, min(255, int(round(b * 255)))),
        max(0, min(255, int(round(a * 255)))),
    )


def _create_overlay_window_class() -> type[Any]:
    """Build the QWidget subclass lazily once PySide6 is imported."""
    if not ensure_pyside6_loaded():
        raise RuntimeError("PySide6 est requis pour créer une fenêtre overlay Windows.")

    class _WindowsMonitorOverlayWindow(QWidget):
        """Full-screen per-monitor transparent, click-through PySide6/Win32 overlay window."""

        def __init__(self, engine: Any, monitor: MonitorInfo) -> None:
            super().__init__(None)
            self.engine = engine
            self.monitor = monitor
            _qx, _qy, qw, qh = qt_window_geometry_for_monitor(monitor)
            self.surface_width: int = max(1, int(qw))
            self.surface_height: int = max(1, int(qh))
            self.coord_scale_x: float = self.surface_width / float(max(1, int(monitor.width)))
            self.coord_scale_y: float = self.surface_height / float(max(1, int(monitor.height)))
            self._last_pet_rects: dict[int, tuple[int, int, int, int]] = {}
            self._debug_dirty_rects: list[tuple[int, int, int, int]] = []
            self.redraw_area_calls: int = 0
            self._click_through: bool = True
            self._stealth_excluded: bool = False
            self._win32_hwnd: int = 0
            self._win32_click_through: bool | None = None
            self._win32_stealth_excluded: bool = False

            self._setup_window()

        def _target_qt_geometry(self) -> Any:
            qx, qy, qw, qh = qt_window_geometry_for_monitor(self.monitor)
            return QRect(qx, qy, qw, qh)

        def _setup_window(self) -> None:
            self.setWindowTitle(f"pokepet-{self.monitor.name}")
            wt = getattr(Qt, "WindowType", Qt)
            flags = (
                getattr(wt, "FramelessWindowHint")
                | getattr(wt, "WindowStaysOnTopHint")
                | getattr(wt, "Tool")
            )
            no_focus = getattr(wt, "WindowDoesNotAcceptFocus", None)
            if no_focus is not None:
                flags |= no_focus
            self.setWindowFlags(flags)

            wa = getattr(Qt, "WidgetAttribute", Qt)
            self.setAttribute(getattr(wa, "WA_TranslucentBackground"), True)
            self.setAttribute(getattr(wa, "WA_TransparentForMouseEvents"), True)
            self.setAttribute(getattr(wa, "WA_ShowWithoutActivating"), True)
            self.setAutoFillBackground(False)

            self.setGeometry(self._target_qt_geometry())
            self.setMouseTracking(True)

        def _hwnd(self) -> int:
            try:
                return int(self.winId())
            except Exception:
                return 0

        def _sync_win32_flags(self) -> None:
            hwnd = self._hwnd()
            if not hwnd:
                return
            hwnd_changed = hwnd != self._win32_hwnd
            if hwnd_changed:
                self._win32_hwnd = hwnd
                self._win32_click_through = None
                self._win32_stealth_excluded = False
            if self._win32_click_through is not self._click_through:
                apply_overlay_window_flags(hwnd, click_through=self._click_through)
                self._win32_click_through = self._click_through
            if self._win32_stealth_excluded != self._stealth_excluded:
                if set_window_stealth_affinity(hwnd, self._stealth_excluded):
                    self._win32_stealth_excluded = self._stealth_excluded

        def apply_click_through(self) -> None:
            self._click_through = True
            wa = getattr(Qt, "WidgetAttribute", Qt)
            attr = getattr(wa, "WA_TransparentForMouseEvents")
            if not self.testAttribute(attr):
                self.setAttribute(attr, True)
            self._sync_win32_flags()

        def set_interactive_hitboxes(
            self,
            _global_bboxes: list[tuple[float, float, float, float]],
        ) -> None:
            """Temporarily remove WS_EX_TRANSPARENT so pet/grab mouse clicks reach the overlay."""
            self._click_through = False
            wa = getattr(Qt, "WidgetAttribute", Qt)
            attr = getattr(wa, "WA_TransparentForMouseEvents")
            if self.testAttribute(attr):
                self.setAttribute(attr, False)
            self._sync_win32_flags()

        def apply_stealth_affinity(self, exclude_from_capture: bool) -> bool:
            want = bool(exclude_from_capture)
            self._stealth_excluded = want
            hwnd = self._hwnd()
            if not hwnd:
                return False
            if hwnd == self._win32_hwnd and self._win32_stealth_excluded == want:
                return True
            ok = set_window_stealth_affinity(hwnd, want)
            if ok:
                self._win32_hwnd = hwnd
                self._win32_stealth_excluded = want
            return ok

        def showEvent(self, event: Any) -> None:
            super().showEvent(event)
            target_geo = self._target_qt_geometry()
            if self.geometry() != target_geo:
                self.setGeometry(target_geo)
            self._sync_win32_flags()

        def resizeEvent(self, event: Any) -> None:
            super().resizeEvent(event)
            w = max(1, int(self.width()))
            h = max(1, int(self.height()))
            if w != self.surface_width or h != self.surface_height:
                self.surface_width = w
                self.surface_height = h
                self.coord_scale_x = self.surface_width / float(max(1, self.monitor.width))
                self.coord_scale_y = self.surface_height / float(max(1, self.monitor.height))
                self._last_pet_rects.clear()
                self.update()

        def nativeEvent(self, event_type: Any, message: Any) -> tuple[bool, int]:
            """Detect Windows WM_POWERBROADCAST suspend/resume notifications (#60)."""
            try:
                import ctypes as _ct

                if isinstance(event_type, (bytes, bytearray)) and b"windows" in bytes(event_type).lower():
                    class _MSG(_ct.Structure):
                        _fields_ = [
                            ("hwnd", _ct.c_void_p),
                            ("message", _ct.c_uint),
                            ("wParam", _ct.c_size_t),
                            ("lParam", _ct.c_ssize_t),
                        ]

                    msg_ptr = int(message)
                    if msg_ptr:
                        msg = _MSG.from_address(msg_ptr)
                        if msg.message == WM_POWERBROADCAST:
                            if msg.wParam == PBT_APMSUSPEND:
                                self.engine.on_power_suspend(True)
                            elif msg.wParam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                                self.engine.on_power_suspend(False)
            except Exception:
                pass
            return super().nativeEvent(event_type, message)

        def _event_global_xy(self, event: Any) -> tuple[float, float]:
            pos = event.position() if hasattr(event, "position") else event.localPos()
            gx = self.monitor.x + float(pos.x()) / max(1e-3, self.coord_scale_x)
            gy = self.monitor.y + float(pos.y()) / max(1e-3, self.coord_scale_y)
            return gx, gy

        def mousePressEvent(self, event: Any) -> None:
            if getattr(self.engine, "interactive_mode", None):
                gx, gy = self._event_global_xy(event)
                self.engine.on_interactive_press(gx, gy)
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event: Any) -> None:
            if getattr(self.engine, "interactive_mode", None) == "grab":
                gx, gy = self._event_global_xy(event)
                self.engine.on_interactive_motion(gx, gy)
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event: Any) -> None:
            if getattr(self.engine, "interactive_mode", None) == "grab":
                gx, gy = self._event_global_xy(event)
                self.engine.on_interactive_release(gx, gy)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def queue_dirty_redraw(
            self,
            pet_entries: list[tuple[int, tuple[float, float, float, float], bool]],
            force_full: bool = False,
        ) -> None:
            new_map, changed_rects = compute_dirty_rects(
                self._last_pet_rects,
                pet_entries,
                self.monitor.x,
                self.monitor.y,
                self.surface_width,
                self.surface_height,
                self.coord_scale_x,
                self.coord_scale_y,
            )
            self._last_pet_rects = new_map

            if force_full or self.engine.debug_overlay:
                self._debug_dirty_rects = list(new_map.values())
                self.redraw_area_calls += max(1, len(new_map))
                self.update()
                return

            if not changed_rects:
                return

            dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
            dpi_pad = 1 if abs(dpr - 1.0) >= 1e-3 else 0
            region = QRegion()
            for rx, ry, rw, rh in changed_rects:
                if dpi_pad:
                    x0 = max(0, rx - dpi_pad)
                    y0 = max(0, ry - dpi_pad)
                    x1 = min(self.surface_width, rx + rw + dpi_pad)
                    y1 = min(self.surface_height, ry + rh + dpi_pad)
                    if x1 > x0 and y1 > y0:
                        region = region.united(QRect(x0, y0, x1 - x0, y1 - y0))
                else:
                    region = region.united(QRect(rx, ry, rw, rh))

            if not region.isEmpty():
                self.update(region)
                self.redraw_area_calls += 1

        # --- Pixel-art QPainter drawing helpers (parity with Linux Cairo) ---

        def _fill_rect(self, p: Any, x: float, y: float, w: float, h: float, color: Any) -> None:
            p.fillRect(QRectF(x, y, w, h), color)

        def _draw_sparkles(self, p: Any, pet: PokemonPet, scale: float) -> None:
            if not pet.sparkles:
                return
            ultra = bool(getattr(pet, "is_ultra_shiny", False))
            p.save()
            for sp in pet.sparkles:
                progress = max(0.0, min(1.0, sp.age / max(0.01, sp.lifetime)))
                pulse = math.sin(progress * math.pi)
                if pulse <= 0.03:
                    continue
                ps = max(1, int(round(sp.size * scale * 0.75)))
                sx = round(sp.lx * scale)
                sy = round(sp.ly * scale)
                r, g, b = sp.color
                outline = _qcolor_rgba(0.06, 0.05, 0.12, pulse * 0.75)
                main_col = _qcolor_rgba(r, g, b, pulse * 0.96)
                white_col = _qcolor_rgba(1.0, 1.0, 1.0, min(1.0, pulse * 1.05))

                if ultra:
                    sz = max(2, int(round(ps * (1.2 + pulse * 1.4))))
                    self._fill_rect(p, sx - sz - 1, sy - sz - 1, sz * 2 + 2, sz * 2 + 2, outline)
                    self._fill_rect(p, sx - sz, sy - sz, sz * 2, sz * 2, main_col)
                    if sz >= 3:
                        self._fill_rect(p, sx - sz // 2, sy - sz // 2, max(1, sz), max(1, sz), white_col)
                    continue

                if pulse < 0.28:
                    self._fill_rect(p, sx - 1, sy - 1, ps + 2, ps + 2, outline)
                    self._fill_rect(p, sx, sy, ps, ps, main_col)
                elif pulse < 0.70 or sp.size == 1:
                    self._fill_rect(p, sx - ps - 1, sy - 1, ps * 3 + 2, ps + 2, outline)
                    self._fill_rect(p, sx - 1, sy - ps - 1, ps + 2, ps * 3 + 2, outline)
                    self._fill_rect(p, sx - ps, sy, ps * 3, ps, main_col)
                    self._fill_rect(p, sx, sy - ps, ps, ps * 3, main_col)
                    self._fill_rect(p, sx, sy, ps, ps, white_col)
                else:
                    self._fill_rect(p, sx - ps * 2 - 1, sy - 1, ps * 5 + 2, ps + 2, outline)
                    self._fill_rect(p, sx - 1, sy - ps * 2 - 1, ps + 2, ps * 5 + 2, outline)
                    self._fill_rect(p, sx - ps * 2, sy, ps * 5, ps, main_col)
                    self._fill_rect(p, sx, sy - ps * 2, ps, ps * 5, main_col)
                    self._fill_rect(p, sx - ps, sy, ps * 3, ps, white_col)
                    self._fill_rect(p, sx, sy - ps, ps, ps * 3, white_col)
            p.restore()

        def _draw_mega_legendary_aura(self, p: Any, pet: PokemonPet, fw: int, fh: int, scale: float) -> None:
            if (
                not getattr(self.engine, "mega_legendary_aura", self.engine.config.mega_legendary_aura)
                or not pet.is_mega_or_legendary
            ):
                return
            pulse = 0.5 + 0.5 * math.sin(pet.aura_phase)
            is_mega = "mega" in str(pet.pack.entry.get("form") or "").lower()
            r, g, b = (0.72, 0.38, 1.0) if is_mega else (1.0, 0.82, 0.28)
            p.save()
            no_pen = getattr(Qt.PenStyle, "NoPen", None) if hasattr(Qt, "PenStyle") else getattr(Qt, "NoPen")
            p.setPen(no_pen)
            rad = max(12.0, min(fw, fh) * 0.36 * scale)
            cy = -(fh * 0.32) * scale
            for ring in range(2):
                alpha = (0.14 - ring * 0.04) * (0.7 + 0.3 * pulse)
                p.setBrush(QBrush(_qcolor_rgba(r, g, b, alpha)))
                rr = rad + ring * (4.0 * scale)
                p.drawEllipse(QPointF(0.0, cy), rr, rr)
            p.restore()

        def _draw_heart_particles(self, p: Any, pet: PokemonPet, scale: float) -> None:
            if not getattr(pet, "heart_particles", None):
                return
            for hp in pet.heart_particles:
                prog = max(0.0, min(1.0, hp.age / max(0.01, hp.lifetime)))
                alpha = math.sin(prog * math.pi) * 0.95
                if alpha <= 0.02:
                    continue
                ps = max(1, int(round(scale)))
                px = round(hp.lx * scale)
                py = round(hp.ly * scale)
                col = _qcolor_rgba(0.98, 0.24, 0.52, alpha)
                self._fill_rect(p, px - 2 * ps, py - ps, ps * 2, ps * 2, col)
                self._fill_rect(p, px + ps, py - ps, ps * 2, ps * 2, col)
                self._fill_rect(p, px - ps, py, ps * 3, ps * 2, col)
                self._fill_rect(p, px, py + ps * 2, ps, ps, col)

        def _draw_ambient_particles(self, p: Any, pet: PokemonPet, scale: float) -> None:
            if not pet.ambient_particles:
                return
            for pt in pet.ambient_particles:
                prog = max(0.0, min(1.0, pt.age / max(0.01, pt.lifetime)))
                alpha = math.sin(prog * math.pi) * 0.78
                if alpha <= 0.02:
                    continue
                ps = max(1, int(round(scale)))
                px = round(pt.lx * scale)
                py = round(pt.ly * scale)
                r, g, b = pt.color
                col = _qcolor_rgba(r, g, b, alpha)
                if pt.kind in ("snow", "glint"):
                    self._fill_rect(p, px - ps, py, ps * 3, ps, col)
                    self._fill_rect(p, px, py - ps, ps, ps * 3, col)
                else:
                    self._fill_rect(p, px, py, ps * 2, ps * 2, col)

        def _draw_dust_particles(self, p: Any, pet: PokemonPet, scale: float) -> None:
            if not pet.dust_particles:
                return
            for dp in pet.dust_particles:
                prog = max(0.0, min(1.0, dp.age / max(0.01, dp.lifetime)))
                alpha = (1.0 - prog) * 0.72
                if alpha <= 0.02:
                    continue
                ps = max(1, int(round(dp.size * scale * 0.9)))
                px = round(dp.lx * scale)
                py = round(dp.ly * scale)
                self._fill_rect(p, px - ps, py - ps, ps * 2, ps * 2, _qcolor_rgba(0.86, 0.84, 0.78, alpha))
                self._fill_rect(p, px, py - ps, ps, ps, _qcolor_rgba(0.98, 0.97, 0.94, alpha * 0.7))

        def _draw_attack_particles(self, p: Any, pet: PokemonPet, scale: float) -> None:
            if not pet.attack_particles:
                return
            p.save()
            no_brush = getattr(Qt.BrushStyle, "NoBrush", None) if hasattr(Qt, "BrushStyle") else getattr(Qt, "NoBrush")
            for ap in pet.attack_particles:
                prog = max(0.0, min(1.0, ap.age / max(0.01, ap.lifetime)))
                alpha = (1.0 - prog) * 0.94
                if alpha <= 0.02:
                    continue
                ps = max(1, int(round(ap.size * scale * 0.85)))
                px = round(ap.lx * scale)
                py = round(ap.ly * scale)
                r, g, b = ap.color
                outline = _qcolor_rgba(0.06, 0.05, 0.10, alpha * 0.65)
                main_col = _qcolor_rgba(r, g, b, alpha)
                self._fill_rect(p, px - ps - 1, py - ps - 1, ps * 2 + 2, ps * 2 + 2, outline)
                if ap.shape == "bolt":
                    self._fill_rect(p, px - ps, py - ps * 2, ps, ps * 2, main_col)
                    self._fill_rect(p, px, py - ps, ps, ps * 2, main_col)
                    self._fill_rect(p, px + ps, py, ps, ps * 2, main_col)
                elif ap.shape == "flame":
                    self._fill_rect(p, px - ps, py - ps, ps * 2, ps * 2, main_col)
                    self._fill_rect(p, px, py - ps, ps, ps, _qcolor_rgba(1.0, 0.92, 0.35, alpha))
                elif ap.shape == "ring":
                    p.setBrush(no_brush)
                    p.setPen(QPen(main_col, max(1.0, scale * 0.7)))
                    rad = ps * 1.8
                    p.drawEllipse(QPointF(px, py), rad, rad)
                elif ap.shape == "leaf":
                    self._fill_rect(p, px - ps * 2, py, ps * 3, ps, main_col)
                    self._fill_rect(p, px - ps, py - ps, ps * 2, ps, main_col)
                else:
                    self._fill_rect(p, px - ps, py - ps, ps * 2, ps * 2, main_col)
            p.restore()

        def _draw_pokeball_fx(self, p: Any, fx: Any, scale: float) -> None:
            prog = max(0.0, min(1.0, fx.age / max(0.01, fx.duration)))
            p.save()
            no_pen = getattr(Qt.PenStyle, "NoPen", None) if hasattr(Qt, "PenStyle") else getattr(Qt, "NoPen")
            p.setPen(no_pen)
            if fx.kind == "spawn":
                if prog < 0.45:
                    u = prog / 0.45
                    bx = -22.0 * (1.0 - u) * scale
                    by = -(12.0 + math.sin(u * math.pi) * 26.0) * scale
                    rad = max(4.0, 4.5 * scale)
                    rect = QRectF(bx - rad, by - rad, rad * 2.0, rad * 2.0)
                    p.setBrush(QBrush(_qcolor_rgba(0.92, 0.16, 0.18, 0.95)))
                    p.drawPie(rect, 0, 180 * 16)
                    p.setBrush(QBrush(_qcolor_rgba(0.98, 0.98, 0.98, 0.95)))
                    p.drawPie(rect, 180 * 16, 180 * 16)
                    self._fill_rect(p, bx - rad, by - 1, rad * 2, 2, _qcolor_rgba(0.1, 0.1, 0.12, 0.95))
                    p.setBrush(QBrush(_qcolor_rgba(1.0, 1.0, 1.0, 0.98)))
                    p.drawEllipse(QPointF(bx, by), rad * 0.32, rad * 0.32)
                else:
                    u = (prog - 0.45) / 0.55
                    alpha = (1.0 - u) * 0.85
                    rad = (8.0 + u * 26.0) * scale
                    p.setBrush(QBrush(_qcolor_rgba(1.0, 1.0, 1.0, alpha)))
                    p.drawEllipse(QPointF(0.0, -18.0 * scale), rad, rad)
            else:
                alpha = (1.0 - prog) * 0.82
                w = max(4.0, (1.0 - prog * 0.6) * 14.0 * scale)
                h = (44.0 + prog * 28.0) * scale
                self._fill_rect(p, -w * 0.5, -h, w, h, _qcolor_rgba(1.0, 0.20, 0.25, alpha))
                self._fill_rect(p, -w * 0.22, -h, w * 0.44, h, _qcolor_rgba(1.0, 0.72, 0.75, alpha * 0.9))
            p.restore()

        def _draw_label(
            self,
            p: Any,
            pet: PokemonPet,
            pose: PerimeterPose,
            fh: int,
            scale: float,
            bounds_rect: tuple[float, float, float, float] | None = None,
        ) -> None:
            name = format_pet_label(pet)
            geom = compute_label_geometry(
                pose.x,
                pose.y,
                pose.edge,
                fh,
                pet.pack.feet_offset,
                scale,
                name,
                bounds_rect=bounds_rect,
            )
            lx = (geom["x"] - self.monitor.x) * self.coord_scale_x
            ly = (geom["y"] - self.monitor.y) * self.coord_scale_y
            bw = geom["w"]
            bh = geom["h"]
            if (
                lx + bw * self.coord_scale_x <= 0.0
                or lx >= self.surface_width
                or ly + bh * self.coord_scale_y <= 0.0
                or ly >= self.surface_height
            ):
                return

            p.save()
            p.translate(round(lx), round(ly))
            if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
                p.scale(self.coord_scale_x, self.coord_scale_y)
            self._fill_rect(p, 0.0, 0.0, bw, bh, _qcolor_rgba(0.08, 0.08, 0.14, 0.82))
            border_col = _qcolor_rgba(1.0, 0.88, 0.35, 0.9) if pet.is_shiny else _qcolor_rgba(0.85, 0.88, 0.95, 0.7)
            no_brush = getattr(Qt.BrushStyle, "NoBrush", None) if hasattr(Qt, "BrushStyle") else getattr(Qt, "NoBrush")
            p.setBrush(no_brush)
            p.setPen(QPen(border_col, 1.0))
            p.drawRect(QRectF(0.5, 0.5, bw - 1.0, bh - 1.0))

            font = QFont("Consolas")
            font.setStyleHint(getattr(QFont.StyleHint, "Monospace", 0) if hasattr(QFont, "StyleHint") else 0)
            font.setBold(True)
            font.setPixelSize(max(9, int(round(geom["font_size"]))))
            p.setFont(font)
            p.setPen(_qcolor_rgba(1.0, 1.0, 1.0, 0.96))
            align = getattr(Qt.AlignmentFlag, "AlignCenter", None) if hasattr(Qt, "AlignmentFlag") else getattr(Qt, "AlignCenter")
            p.drawText(QRectF(0.0, 0.0, bw, bh), align, name)
            p.restore()

        def _draw_emotion_bubble(
            self,
            p: Any,
            pet: PokemonPet,
            pose: PerimeterPose,
            fh: int,
            scale: float,
            bounds_rect: tuple[float, float, float, float] | None = None,
            has_label: bool = False,
        ) -> None:
            bub = pet.emotion_bubble
            if bub is None:
                return
            prog = max(0.0, min(1.0, bub.age / max(0.01, bub.duration)))
            alpha = min(1.0, (1.0 - prog) * 2.5, prog * 5.0)
            if alpha <= 0.02:
                return
            geom = compute_emotion_bubble_geometry(
                pose.x,
                pose.y,
                pose.edge,
                fh,
                pet.pack.feet_offset,
                scale,
                bub.kind,
                progress=prog,
                bounds_rect=bounds_rect,
                has_label=has_label,
            )
            lx = (geom["x"] - self.monitor.x) * self.coord_scale_x
            ly = (geom["y"] - self.monitor.y) * self.coord_scale_y
            bw = geom["w"]
            bh = geom["h"]
            if (
                lx + bw * self.coord_scale_x <= 0.0
                or lx >= self.surface_width
                or ly + bh * self.coord_scale_y <= 0.0
                or ly >= self.surface_height
            ):
                return

            p.save()
            p.translate(round(lx), round(ly))
            if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
                p.scale(self.coord_scale_x, self.coord_scale_y)
            self._fill_rect(p, 0.0, 0.0, bw, bh, _qcolor_rgba(0.98, 0.98, 1.0, alpha * 0.92))
            no_brush = getattr(Qt.BrushStyle, "NoBrush", None) if hasattr(Qt, "BrushStyle") else getattr(Qt, "NoBrush")
            p.setBrush(no_brush)
            p.setPen(QPen(_qcolor_rgba(0.12, 0.12, 0.18, alpha * 0.92), 1.5))
            p.drawRect(QRectF(0.5, 0.5, bw - 1.0, bh - 1.0))

            font = QFont("Consolas")
            font.setBold(True)
            font.setPixelSize(max(9, int(round(geom["font_size"]))))
            p.setFont(font)
            sr, sg, sb = geom["color"]
            p.setPen(_qcolor_rgba(sr, sg, sb, alpha))
            align = getattr(Qt.AlignmentFlag, "AlignCenter", None) if hasattr(Qt, "AlignmentFlag") else getattr(Qt, "AlignCenter")
            p.drawText(QRectF(0.0, 0.0, bw, bh), align, geom["symbol"])
            p.restore()

        def _draw_hp_bar(
            self,
            p: Any,
            pet: PokemonPet,
            pose: PerimeterPose,
            fh: int,
            scale: float,
            bounds_rect: tuple[float, float, float, float] | None = None,
        ) -> None:
            if pet.hp_ratio is None:
                return
            ratio = max(0.0, min(1.0, float(pet.hp_ratio)))
            geom = compute_hp_bar_geometry(
                pose.x,
                pose.y,
                pose.edge,
                fh,
                pet.pack.feet_offset,
                scale,
                bounds_rect=bounds_rect,
            )
            lx = (geom["x"] - self.monitor.x) * self.coord_scale_x
            ly = (geom["y"] - self.monitor.y) * self.coord_scale_y
            bw = geom["w"]
            bh = geom["h"]
            if (
                lx + bw * self.coord_scale_x <= 0.0
                or lx >= self.surface_width
                or ly + bh * self.coord_scale_y <= 0.0
                or ly >= self.surface_height
            ):
                return

            p.save()
            p.translate(round(lx), round(ly))
            if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
                p.scale(self.coord_scale_x, self.coord_scale_y)
            self._fill_rect(p, 0.0, 0.0, bw, bh, _qcolor_rgba(0.10, 0.10, 0.14, 0.90))
            if ratio > 0.5:
                fill_col = _qcolor_rgba(0.22, 0.88, 0.36, 0.96)
            elif ratio > 0.2:
                fill_col = _qcolor_rgba(0.98, 0.78, 0.18, 0.96)
            else:
                fill_col = _qcolor_rgba(0.95, 0.22, 0.20, 0.96)
            fill_w = max(0, int(round(geom["inner_w"] * ratio)))
            if fill_w > 0:
                self._fill_rect(p, 1.0, 1.0, fill_w, geom["inner_h"], fill_col)
            p.restore()

        def _draw_debug_overlay(self, p: Any) -> None:
            p.save()
            no_brush = getattr(Qt.BrushStyle, "NoBrush", None) if hasattr(Qt, "BrushStyle") else getattr(Qt, "NoBrush")
            p.setBrush(no_brush)
            mx, my = float(self.monitor.x), float(self.monitor.y)
            sx, sy = self.coord_scale_x, self.coord_scale_y

            p.setPen(QPen(_qcolor_rgba(0.1, 0.92, 0.95, 0.85), 3.0))
            for seg in self.engine.track.segments:
                p.drawLine(
                    QPointF((seg.x0 - mx) * sx, (seg.y0 - my) * sy),
                    QPointF((seg.x1 - mx) * sx, (seg.y1 - my) * sy),
                )

            p.setPen(QPen(_qcolor_rgba(1.0, 0.85, 0.15, 0.65), 1.5))
            for win in getattr(self.engine, "debug_windows", []):
                lx = (win.x - mx) * sx
                ly = (win.y - my) * sy
                lw = win.width * sx
                lh = win.height * sy
                if lx + lw <= 0 or lx >= self.surface_width or ly + lh <= 0 or ly >= self.surface_height:
                    continue
                p.drawRect(QRectF(lx, ly, lw, lh))

            p.setPen(QPen(_qcolor_rgba(1.0, 0.2, 0.75, 0.8), 1.5))
            for rx, ry, rw, rh in self._debug_dirty_rects:
                p.drawRect(QRectF(rx + 0.5, ry + 0.5, max(1, rw - 1), max(1, rh - 1)))

            vec_col = _qcolor_rgba(0.25, 1.0, 0.35, 0.9)
            p.setPen(QPen(vec_col, 2.5))
            p.setBrush(QBrush(vec_col))
            for pet in self.engine.pets:
                pose = self.engine.track.pose_at(pet.s)
                ax = (pose.x - mx) * sx
                ay = (pose.y - my) * sy
                if ax < -40 or ax > self.surface_width + 40 or ay < -40 or ay > self.surface_height + 40:
                    continue
                dx, dy = rotate_local_to_global(float(pet.facing) * 34.0, -18.0, pose.edge)
                in_dx, in_dy = rotate_local_to_global(0.0, -18.0, pose.edge)
                p.drawLine(QPointF(ax + in_dx * sx, ay + in_dy * sy), QPointF(ax + dx * sx, ay + dy * sy))
                p.drawEllipse(QPointF(ax + dx * sx, ay + dy * sy), 3.5 * sx, 3.5 * sy)
            p.restore()

        def _draw_tinted_pixmap(
            self,
            p: Any,
            pixmap: Any,
            tint_rgb: tuple[float, float, float],
            alpha: float,
        ) -> None:
            """Draw a QPixmap with a light ATOP hex color tint while keeping alpha clean."""
            pm_dpr = float(pixmap.devicePixelRatio()) if hasattr(pixmap, "devicePixelRatio") else 1.0
            if pm_dpr <= 0.0:
                pm_dpr = 1.0
            buf = QPixmap(pixmap.size())
            if abs(pm_dpr - 1.0) >= 1e-3 and hasattr(buf, "setDevicePixelRatio"):
                buf.setDevicePixelRatio(pm_dpr)
            transparent = getattr(Qt.GlobalColor, "transparent", None) if hasattr(Qt, "GlobalColor") else getattr(Qt, "transparent")
            buf.fill(transparent)
            bp = QPainter(buf)
            bp.setRenderHint(getattr(QPainter.RenderHint, "SmoothPixmapTransform", 0) if hasattr(QPainter, "RenderHint") else 0, False)
            bp.drawPixmap(0, 0, pixmap)
            comp_atop = (
                getattr(QPainter.CompositionMode, "CompositionMode_SourceAtop")
                if hasattr(QPainter, "CompositionMode")
                else getattr(QPainter, "CompositionMode_SourceAtop")
            )
            bp.setCompositionMode(comp_atop)
            bp.fillRect(
                QRectF(0.0, 0.0, buf.width() / pm_dpr, buf.height() / pm_dpr),
                _qcolor_rgba(tint_rgb[0], tint_rgb[1], tint_rgb[2], 0.18),
            )
            bp.end()
            p.setOpacity(alpha)
            p.drawPixmap(0, 0, buf)

        def paintEvent(self, event: Any) -> None:
            if self.surface_width <= 1 or self.surface_height <= 1:
                return

            p = QPainter(self)
            try:
                rh = getattr(QPainter, "RenderHint", QPainter)
                p.setRenderHint(getattr(rh, "Antialiasing"), False)
                p.setRenderHint(getattr(rh, "SmoothPixmapTransform"), False)

                # With WA_TranslucentBackground, Qt's backing store automatically clears ONLY
                # event.region() to transparent before calling paintEvent. Never clear event.rect()
                # manually, as event.rect() is the bounding box spanning gaps between disjoint dirty rects.
                paint_region = event.region()
                if paint_region.isEmpty():
                    paint_region = QRegion(event.rect())

                if self.engine.debug_overlay:
                    self._draw_debug_overlay(p)

                pets = self.engine.pets
                recall_fxs = getattr(self.engine, "recall_fxs", [])
                berries = getattr(self.engine, "berries", [])
                eggs = getattr(self.engine, "eggs", [])
                cap = getattr(self.engine, "capture_attempt", None)
                if not pets and not recall_fxs and not berries and not eggs and cap is None:
                    return

                scale = self.engine.scale
                dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
                if dpr <= 0.0:
                    dpr = 1.0
                has_coord_scale = abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4
                # Net physical scale factor after applying coord_scale inside QPainter:
                # when world coords are physical pixels (coord_scale = 1/dpr), eff_dpr == 1.0 -> exact 1:1 pixel art.
                eff_dpr = max(1.0, round(self.coord_scale_x * dpr, 2))
                show_labels = time.monotonic() < getattr(self.engine, "labels_until", 0.0)
                tint_rgb = getattr(self.engine, "tint_rgb", None)
                pixmap_cache: ScaledPixmapCache | None = getattr(self.engine, "scaled_cache", None)
                use_shadows = bool(getattr(self.engine, "shadows", self.engine.config.shadows))
                no_pen = getattr(Qt.PenStyle, "NoPen", None) if hasattr(Qt, "PenStyle") else getattr(Qt, "NoPen")

                ordered_pets = sorted(pets, key=lambda item: item.z_order)

                for pet in ordered_pets:
                    cur = pet.current_surface()
                    if cur is None:
                        continue
                    pixmap, fw, fh = cur
                    pet_scale = pet.effective_scale()
                    pose = pet.world_pose(self.engine.track)
                    monitors = getattr(self.engine.track, "monitors", None)
                    gx0, gy0, gx1, gy1 = compute_pet_global_bbox(
                        pet=pet,
                        pose=pose,
                        fw=fw,
                        fh=fh,
                        show_labels=show_labels,
                        monitors=monitors,
                    )
                    local_rect = compute_local_rect(
                        gx0,
                        gy0,
                        gx1,
                        gy1,
                        self.monitor.x,
                        self.monitor.y,
                        self.surface_width,
                        self.surface_height,
                        self.coord_scale_x,
                        self.coord_scale_y,
                    )
                    if local_rect is None:
                        continue
                    lx0, ly0, lw, lh = local_rect
                    if not paint_region.intersects(QRect(lx0, ly0, lw, lh)):
                        continue

                    local_ax = round((pose.x - self.monitor.x) * self.coord_scale_x * dpr) / dpr
                    local_ay = round((pose.y - self.monitor.y) * self.coord_scale_y * dpr) / dpr
                    alpha = pet.effective_alpha(getattr(self.engine, "opacity", 1.0))

                    anim = pet.current_anim
                    sh_pm = None
                    sh_dx = 0.0
                    sh_dy = 0.0
                    if anim is not None:
                        idx = pet.frame_idx % max(1, len(anim.frames_right))
                        sh_list = anim.shadow_right if pet.facing >= 0 else anim.shadow_left
                        off_list = anim.shadow_offset_right if pet.facing >= 0 else anim.shadow_offset_left
                        if idx < len(sh_list):
                            sh_pm = sh_list[idx]
                        if idx < len(off_list):
                            base_ox, base_oy = pet.pack.base_shadow_offset
                            cur_ox, cur_oy = off_list[idx]
                            sh_dx = (base_ox - cur_ox) * pet_scale
                            sh_dy = (base_oy - cur_oy) * pet_scale

                    draw_lx = round(-fw * 0.5 * pet_scale + sh_dx)
                    draw_ly = round(-(fh * 0.5 + pet.pack.feet_offset) * pet_scale + sh_dy)

                    p.save()
                    p.translate(float(local_ax), float(local_ay))
                    if has_coord_scale:
                        p.scale(self.coord_scale_x, self.coord_scale_y)
                    if pet.free_body is None and pet.is_turning_corner():
                        p.rotate(pet.current_render_angle_deg(pose.edge))
                    else:
                        p.rotate(float(EDGE_ROTATION_DEG.get(pose.edge, 0)))

                    self._draw_mega_legendary_aura(p, pet, fw, fh, pet_scale)

                    if use_shadows and sh_pm is not None and (pet.free_body is None or pet.free_body.mode == "window"):
                        p.save()
                        p.translate(draw_lx, draw_ly)
                        p.setOpacity(alpha)
                        if pixmap_cache is not None:
                            p.drawPixmap(0, 0, pixmap_cache.get_scaled(sh_pm, pet_scale, dpr=eff_dpr))
                        else:
                            p.scale(pet_scale, pet_scale)
                            p.drawPixmap(0, 0, sh_pm)
                        p.restore()

                    if pet.dust_particles:
                        self._draw_dust_particles(p, pet, pet_scale)

                    hide_for_ball = (
                        pet.pokeball_fx is not None
                        and pet.pokeball_fx.kind == "spawn"
                        and (pet.pokeball_fx.age / max(0.01, pet.pokeball_fx.duration)) < 0.42
                    )
                    if not hide_for_ball:
                        p.save()
                        if abs(pet.x_offset_px) > 1e-3 or abs(pet.y_offset_px) > 1e-3:
                            p.translate(round(pet.x_offset_px), round(pet.y_offset_px))
                        if abs(pet.proc_scale_x - 1.0) > 1e-4 or abs(pet.proc_scale_y - 1.0) > 1e-4:
                            p.scale(pet.proc_scale_x, pet.proc_scale_y)
                        p.translate(draw_lx, draw_ly)

                        if (
                            pixmap_cache is not None
                            and abs(pet.proc_scale_x - 1.0) <= 1e-4
                            and abs(pet.proc_scale_y - 1.0) <= 1e-4
                        ):
                            scaled_pm = pixmap_cache.get_scaled(pixmap, pet_scale, dpr=eff_dpr)
                            if tint_rgb is not None:
                                self._draw_tinted_pixmap(p, scaled_pm, tint_rgb, alpha)
                            else:
                                p.setOpacity(alpha)
                                p.drawPixmap(0, 0, scaled_pm)
                        else:
                            p.scale(pet_scale, pet_scale)
                            if tint_rgb is not None:
                                self._draw_tinted_pixmap(p, pixmap, tint_rgb, alpha)
                            else:
                                p.setOpacity(alpha)
                                p.drawPixmap(0, 0, pixmap)
                        p.restore()

                    if pet.attack_particles:
                        self._draw_attack_particles(p, pet, pet_scale)
                    if pet.ambient_particles:
                        self._draw_ambient_particles(p, pet, pet_scale)
                    if getattr(pet, "heart_particles", None):
                        self._draw_heart_particles(p, pet, pet_scale)
                    if pet.sparkles:
                        self._draw_sparkles(p, pet, pet_scale)
                    if pet.pokeball_fx is not None:
                        self._draw_pokeball_fx(p, pet.pokeball_fx, pet_scale)
                    if getattr(pet, "evolution_flash_s", 0.0) > 0.0:
                        u = min(1.0, pet.evolution_flash_s / 0.85)
                        p.setPen(no_pen)
                        p.setBrush(QBrush(_qcolor_rgba(1.0, 1.0, 1.0, u * 0.90)))
                        rad = (14.0 + (1.0 - u) * 26.0) * pet_scale
                        p.drawEllipse(QPointF(0.0, -18.0 * pet_scale), rad, rad)
                    if getattr(pet, "mega_flash_s", 0.0) > 0.0:
                        u = min(1.0, pet.mega_flash_s / 1.0)
                        p.setPen(no_pen)
                        rainbow = ((1.0, 0.25, 0.45), (1.0, 0.82, 0.2), (0.35, 0.92, 0.65), (0.48, 0.42, 1.0))
                        for idx_c, (rr, gg, bb) in enumerate(rainbow):
                            p.setBrush(QBrush(_qcolor_rgba(rr, gg, bb, u * 0.52)))
                            rad = (10.0 + idx_c * 7.0 + (1.0 - u) * 18.0) * pet_scale
                            p.drawEllipse(QPointF(0.0, -18.0 * pet_scale), rad, rad)

                    p.restore()

                    owner_bounds = owner_monitor_bounds(pose.x, pose.y, monitors)
                    draw_label = bool(show_labels or getattr(pet, "is_wild", False))
                    if pet.hp_ratio is not None:
                        self._draw_hp_bar(p, pet, pose, fh, pet_scale, bounds_rect=owner_bounds)
                    if pet.emotion_bubble is not None:
                        self._draw_emotion_bubble(
                            p,
                            pet,
                            pose,
                            fh,
                            pet_scale,
                            bounds_rect=owner_bounds,
                            has_label=draw_label,
                        )
                    if draw_label:
                        self._draw_label(p, pet, pose, fh, pet_scale, bounds_rect=owner_bounds)

                # Standalone recall beams (#11)
                for rfx in recall_fxs:
                    lx = round((rfx.gx - self.monitor.x) * self.coord_scale_x * dpr) / dpr
                    ly = round((rfx.gy - self.monitor.y) * self.coord_scale_y * dpr) / dpr
                    if -120 <= lx <= self.surface_width + 120 and -120 <= ly <= self.surface_height + 120:
                        p.save()
                        p.translate(float(lx), float(ly))
                        if has_coord_scale:
                            p.scale(self.coord_scale_x, self.coord_scale_y)
                        p.rotate(float(EDGE_ROTATION_DEG.get(rfx.edge, 0)))
                        self._draw_pokeball_fx(p, rfx, scale)
                        p.restore()

                # Falling pixel-art berries (#42)
                for berry in berries:
                    bx = round((berry.gx - self.monitor.x) * self.coord_scale_x * dpr) / dpr
                    by = round((berry.gy - self.monitor.y) * self.coord_scale_y * dpr) / dpr
                    if -40 <= bx <= self.surface_width + 40 and -40 <= by <= self.surface_height + 40:
                        p.save()
                        p.translate(float(bx), float(by))
                        if has_coord_scale:
                            p.scale(self.coord_scale_x, self.coord_scale_y)
                        p.setPen(no_pen)
                        rad = max(4.0, 4.2 * scale)
                        r, g, b = berry.color
                        p.setBrush(QBrush(_qcolor_rgba(0.12, 0.10, 0.14, 0.88)))
                        p.drawEllipse(QPointF(0.0, -rad), rad + 1.5, rad + 1.5)
                        p.setBrush(QBrush(_qcolor_rgba(r, g, b, 0.96)))
                        p.drawEllipse(QPointF(0.0, -rad), rad, rad)
                        self._fill_rect(p, -2.0, -rad * 2.2, 5.0, 3.0, _qcolor_rgba(0.24, 0.80, 0.30, 0.96))
                        p.restore()

                # Trembling Pokémon Eggs (#43)
                for egg in eggs:
                    ex = round((egg.gx - self.monitor.x) * self.coord_scale_x * dpr) / dpr
                    ey = round((egg.gy - self.monitor.y) * self.coord_scale_y * dpr) / dpr
                    if -50 <= ex <= self.surface_width + 50 and -50 <= ey <= self.surface_height + 50:
                        p.save()
                        p.setPen(no_pen)
                        wob = math.degrees(math.sin(egg.wobble_phase) * (0.06 + egg.progress * 0.24))
                        p.translate(float(ex), float(ey))
                        if has_coord_scale:
                            p.scale(self.coord_scale_x, self.coord_scale_y)
                        p.rotate(wob)
                        ew, eh = 9.0 * scale, 11.5 * scale
                        p.setBrush(QBrush(_qcolor_rgba(0.14, 0.12, 0.16, 0.92)))
                        p.drawEllipse(QPointF(0.0, -eh), ew + 1.5, eh + 1.5)
                        p.setBrush(QBrush(_qcolor_rgba(0.96, 0.95, 0.86, 0.98)))
                        p.drawEllipse(QPointF(0.0, -eh), ew, eh)
                        spot_col = _qcolor_rgba(0.28, 0.72, 0.36, 0.95)
                        self._fill_rect(p, -ew * 0.55, -eh * 1.15, ew * 0.42, ew * 0.42, spot_col)
                        self._fill_rect(p, ew * 0.15, -eh * 0.72, ew * 0.38, ew * 0.38, spot_col)
                        p.restore()

                # Active Wild Capture Poké Ball shake (#37)
                if cap is not None:
                    cx = round((cap.gx - self.monitor.x) * self.coord_scale_x * dpr) / dpr
                    cy = round((cap.gy - self.monitor.y) * self.coord_scale_y * dpr) / dpr
                    if -60 <= cx <= self.surface_width + 60 and -60 <= cy <= self.surface_height + 60:
                        prog = cap.age / max(0.01, cap.duration)
                        shake = math.degrees(math.sin(prog * math.tau * 3.0) * 0.35) if 0.2 <= prog <= 0.85 else 0.0
                        rad = max(5.0, 5.5 * scale)
                        p.save()
                        p.setPen(no_pen)
                        p.translate(float(cx), float(cy))
                        if has_coord_scale:
                            p.scale(self.coord_scale_x, self.coord_scale_y)
                        p.translate(0.0, -rad)
                        p.rotate(shake)
                        rect = QRectF(-rad, -rad, rad * 2.0, rad * 2.0)
                        p.setBrush(QBrush(_qcolor_rgba(0.92, 0.16, 0.18, 0.98)))
                        p.drawPie(rect, 0, 180 * 16)
                        p.setBrush(QBrush(_qcolor_rgba(0.98, 0.98, 0.98, 0.98)))
                        p.drawPie(rect, 180 * 16, 180 * 16)
                        self._fill_rect(p, -rad, -1.5, rad * 2, 3, _qcolor_rgba(0.12, 0.12, 0.14, 0.98))
                        btn_col = _qcolor_rgba(1.0, 0.95, 0.35, 0.98) if prog > 0.85 else _qcolor_rgba(1.0, 1.0, 1.0, 0.98)
                        p.setBrush(QBrush(btn_col))
                        p.drawEllipse(QPointF(0.0, 0.0), rad * 0.32, rad * 0.32)
                        p.restore()
            finally:
                p.end()

    return _WindowsMonitorOverlayWindow


_WINDOW_CLASS_CACHE: type[Any] | None = None


def create_monitor_overlay_window(engine: Any, monitor: MonitorInfo) -> Any:
    """Instantiate a WindowsMonitorOverlayWindow for the given monitor (lazy PySide6 import)."""
    global _WINDOW_CLASS_CACHE
    if _WINDOW_CLASS_CACHE is None:
        _WINDOW_CLASS_CACHE = _create_overlay_window_class()
    return _WINDOW_CLASS_CACHE(engine=engine, monitor=monitor)


__all__ = [
    "AnimMeta",
    "DIR_LEFT_8",
    "DIR_RIGHT_8",
    "LoadedAnim",
    "ScaledPixmapCache",
    "TICKS_PER_SECOND",
    "WindowsSpritePack",
    "compute_dirty_rects",
    "compute_local_rect",
    "convert_shadow_pil",
    "create_monitor_overlay_window",
    "ensure_pyside6_loaded",
    "parse_hex_tint",
    "pil_to_qpixmap",
]
