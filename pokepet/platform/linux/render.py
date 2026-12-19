"""Cairo/GTK3 sprite loading, native shadows (#79/#83), LRU cache (#91), effects (#80-#92/#102/#103), and debug overlay (#98)."""

from __future__ import annotations

import ctypes
import logging
import math
import sys
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# MUST load libgtk-layer-shell BEFORE importing Gtk so Wayland layer-shell interposition works.
_CAIRO_AVAILABLE = False
_GTK_AVAILABLE = False

if sys.platform != "win32":
    for _lib_name in ("libgtk-layer-shell.so", "libgtk-layer-shell.so.0"):
        try:
            ctypes.CDLL(_lib_name, mode=ctypes.RTLD_GLOBAL)
            break
        except OSError:
            continue

    try:
        import cairo  # type: ignore  # noqa: E402

        _CAIRO_AVAILABLE = True
    except ImportError:
        cairo = None  # type: ignore

    try:
        import gi  # type: ignore  # noqa: E402

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import Gdk, Gtk, GtkLayerShell  # type: ignore  # noqa: E402

        _GTK_AVAILABLE = True
    except (ImportError, ValueError, OSError):
        gi = None  # type: ignore
        Gdk = Gtk = GtkLayerShell = None  # type: ignore
else:
    cairo = None  # type: ignore
    gi = None  # type: ignore
    Gdk = Gtk = GtkLayerShell = None  # type: ignore

from PIL import Image  # noqa: E402

from ...physics import (  # noqa: E402
    EDGE_LEFT,
    EDGE_RIGHT,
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

LOG = logging.getLogger("pokepet")

DIR_RIGHT_8 = 2
DIR_LEFT_8 = 6
TICKS_PER_SECOND = 60.0


def parse_hex_tint(tint_str: str) -> tuple[float, float, float] | None:
    """Parse '#rrggbb' hex color into normalized RGB floats (#87)."""
    s = (tint_str or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    except ValueError:
        return None


def pil_to_cairo_surface(img: Image.Image) -> tuple[cairo.ImageSurface, bytearray]:
    """Convert a Pillow RGBA image into a premultiplied Cairo ARGB32 ImageSurface."""
    rgba = img.convert("RGBA")
    premul = rgba.convert("RGBa")
    r, g, b, a = premul.split()
    if sys.byteorder == "little":
        reordered = Image.merge("RGBA", (b, g, r, a))
    else:
        reordered = Image.merge("RGBA", (a, r, g, b))
    buf = bytearray(reordered.tobytes())
    w, h = rgba.size
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, w)
    surface = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, stride)
    return surface, buf


def convert_shadow_tile(tile: Image.Image, shadow_size: int = 1) -> tuple[cairo.ImageSurface | None, bytearray | None, tuple[float, float] | None]:
    """Convert a PMD *-Shadow.png frame into a translucent dark shadow surface & extract white center offset (#79/#83)."""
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
        return None, None, offset
    surf, buf = pil_to_cairo_surface(out)
    return surf, buf, offset


def cairo_edge_matrix(edge: str, ax: float, ay: float) -> cairo.Matrix:
    """Exact integer-angle Cairo matrix translating to (ax, ay) and rotating for the edge."""
    if edge == EDGE_RIGHT:
        return cairo.Matrix(0.0, -1.0, 1.0, 0.0, ax, ay)
    if edge == EDGE_TOP:
        return cairo.Matrix(-1.0, 0.0, 0.0, -1.0, ax, ay)
    if edge == EDGE_LEFT:
        return cairo.Matrix(0.0, 1.0, -1.0, 0.0, ax, ay)
    return cairo.Matrix(1.0, 0.0, 0.0, 1.0, ax, ay)


class ScaledSurfaceCache:
    """Bounded LRU cache of pre-scaled Cairo surfaces for nearest-neighbor 1:1 blitting (#91/#94)."""

    def __init__(self, max_entries: int = 256) -> None:
        self.max_entries = max(16, int(max_entries))
        self._cache: OrderedDict[tuple[int, float], cairo.ImageSurface] = OrderedDict()

    def get_scaled(self, src: cairo.ImageSurface, scale: float) -> cairo.ImageSurface:
        s_key = round(float(scale), 2)
        if abs(s_key - 1.0) < 1e-3:
            return src
        key = (id(src), s_key)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit

        sw = max(1, int(round(src.get_width() * s_key)))
        sh = max(1, int(round(src.get_height() * s_key)))
        dst = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw, sh)
        cr = cairo.Context(dst)
        cr.scale(s_key, s_key)
        cr.set_source_surface(src, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()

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
    frames_right: list[cairo.ImageSurface]
    frames_left: list[cairo.ImageSurface]
    shadow_right: list[cairo.ImageSurface | None] = field(default_factory=list)
    shadow_left: list[cairo.ImageSurface | None] = field(default_factory=list)
    shadow_offset_right: list[tuple[float, float]] = field(default_factory=list)
    shadow_offset_left: list[tuple[float, float]] = field(default_factory=list)
    _buffers: list[bytearray] = field(default_factory=list, repr=False)

    @property
    def surface_count(self) -> int:
        sh = sum(1 for s in self.shadow_right if s is not None) + sum(1 for s in self.shadow_left if s is not None)
        return len(self.frames_right) + len(self.frames_left) + sh


class SpritePack:
    """Lazy-loading sprite, shadow & AnimData.xml manager for a single active Pokémon."""

    def __init__(self, entry: dict[str, Any], sprite_dir: Path) -> None:
        self.entry = entry
        self.id: str = entry["id"]
        self.display_name: str = entry["display_name"]
        self.sprite_dir = sprite_dir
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
            if existing is not None and self.metas.get(existing.name) and self.metas[existing.name].png_path == meta.png_path:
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

                frames_r: list[cairo.ImageSurface] = []
                frames_l: list[cairo.ImageSurface] = []
                shadow_r: list[cairo.ImageSurface | None] = []
                shadow_l: list[cairo.ImageSurface | None] = []
                sh_off_r: list[tuple[float, float]] = []
                sh_off_l: list[tuple[float, float]] = []
                buffers: list[bytearray] = []

                for c in range(cols):
                    x0 = c * fw
                    y0_r = right_row * fh
                    tile_r = sheet.crop((x0, y0_r, x0 + fw, y0_r + fh))
                    surf_r, buf_r = pil_to_cairo_surface(tile_r)
                    frames_r.append(surf_r)
                    buffers.append(buf_r)

                    if mirror_left:
                        tile_l = tile_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                    else:
                        y0_l = left_row * fh
                        tile_l = sheet.crop((x0, y0_l, x0 + fw, y0_l + fh))
                    surf_l, buf_l = pil_to_cairo_surface(tile_l)
                    frames_l.append(surf_l)
                    buffers.append(buf_l)

                    if shadow_sheet is not None:
                        sh_tile_r = shadow_sheet.crop((x0, y0_r, x0 + fw, y0_r + fh))
                        s_surf_r, s_buf_r, off_r = convert_shadow_tile(sh_tile_r, self.shadow_size)
                        shadow_r.append(s_surf_r)
                        sh_off_r.append(off_r or (0.0, 0.0))
                        if s_buf_r is not None:
                            buffers.append(s_buf_r)

                        if mirror_left:
                            sh_tile_l = sh_tile_r.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        else:
                            sh_tile_l = shadow_sheet.crop((x0, left_row * fh, x0 + fw, (left_row + 1) * fh))
                        s_surf_l, s_buf_l, off_l = convert_shadow_tile(sh_tile_l, self.shadow_size)
                        shadow_l.append(s_surf_l)
                        sh_off_l.append(off_l or (0.0, 0.0))
                        if s_buf_l is not None:
                            buffers.append(s_buf_l)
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
                    _buffers=buffers,
                )
                self.loaded[name] = loaded
                return loaded
        except Exception as exc:
            LOG.warning("Erreur chargement sprite %s/%s: %s", self.display_name, name, exc)
            self.loaded[name] = None
            return None


_OverlayWindowBase: type[Any] = Gtk.Window if _GTK_AVAILABLE else object


class MonitorOverlayWindow(_OverlayWindowBase):
    """Full-screen per-monitor transparent, click-through GTK Layer Shell window."""

    def __init__(
        self,
        engine: Any,
        monitor: MonitorInfo,
        layer_name: str,
    ) -> None:
        if not _GTK_AVAILABLE or not _CAIRO_AVAILABLE:
            raise RuntimeError("GTK3, pycairo et gtk-layer-shell sont requis pour l'overlay Wayland Linux.")
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.engine = engine
        self.monitor = monitor
        self.layer_name = layer_name
        self.surface_width: int = monitor.width
        self.surface_height: int = monitor.height
        self.coord_scale_x: float = 1.0
        self.coord_scale_y: float = 1.0
        self._last_pet_rects: dict[int, tuple[int, int, int, int]] = {}
        self._debug_dirty_rects: list[tuple[int, int, int, int]] = []
        self.redraw_area_calls: int = 0

        self._setup_window()
        self._setup_layer_shell()
        self._setup_drawing_area()

    def _setup_window(self) -> None:
        self.set_title(f"pokepet-{self.monitor.name}")
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_app_paintable(True)

        screen = self.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.set_default_size(self.monitor.width, self.monitor.height)
        self.connect("realize", self._on_realize)
        self.connect("map-event", self._on_map_or_alloc)
        self.connect("size-allocate", self._on_size_allocate)

    def _setup_layer_shell(self) -> None:
        GtkLayerShell.init_for_window(self)
        if self.monitor.gdk_monitor is not None:
            GtkLayerShell.set_monitor(self, self.monitor.gdk_monitor)
        layer = (
            GtkLayerShell.Layer.TOP
            if self.layer_name.lower() == "top"
            else GtkLayerShell.Layer.OVERLAY
        )
        GtkLayerShell.set_layer(self, layer)
        GtkLayerShell.set_namespace(self, "pokepet")
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_exclusive_zone(self, -1)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)

    def _setup_drawing_area(self) -> None:
        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_app_paintable(True)
        self.drawing_area.set_hexpand(True)
        self.drawing_area.set_vexpand(True)
        self.drawing_area.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self.drawing_area.connect("draw", self._on_draw)
        self.drawing_area.connect("button-press-event", self._on_button_press)
        self.drawing_area.connect("motion-notify-event", self._on_motion)
        self.drawing_area.connect("button-release-event", self._on_button_release)
        self.add(self.drawing_area)

    def _on_button_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if getattr(self.engine, "interactive_mode", None):
            gx = self.monitor.x + event.x / max(1e-3, self.coord_scale_x)
            gy = self.monitor.y + event.y / max(1e-3, self.coord_scale_y)
            self.engine.on_interactive_press(gx, gy)
            return True
        return False

    def _on_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        if getattr(self.engine, "interactive_mode", None) == "grab":
            gx = self.monitor.x + event.x / max(1e-3, self.coord_scale_x)
            gy = self.monitor.y + event.y / max(1e-3, self.coord_scale_y)
            self.engine.on_interactive_motion(gx, gy)
            return True
        return False

    def _on_button_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if getattr(self.engine, "interactive_mode", None) == "grab":
            gx = self.monitor.x + event.x / max(1e-3, self.coord_scale_x)
            gy = self.monitor.y + event.y / max(1e-3, self.coord_scale_y)
            self.engine.on_interactive_release(gx, gy)
            return True
        return False

    def apply_click_through(self) -> None:
        empty = cairo.Region()
        self.input_shape_combine_region(empty)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(empty, 0, 0)
        da_win = self.drawing_area.get_window()
        if da_win is not None:
            da_win.input_shape_combine_region(empty, 0, 0)

    def set_interactive_hitboxes(self, global_bboxes: list[tuple[float, float, float, float]]) -> None:
        """Temporarily make ONLY active pet hitboxes clickable for pet/grab modes (#18/#19)."""
        region = cairo.Region()
        for gx0, gy0, gx1, gy1 in global_bboxes:
            rect = self._global_to_local_rect(gx0, gy0, gx1, gy1)
            if rect is not None:
                rx, ry, rw, rh = rect
                region.union(cairo.RectangleInt(rx, ry, rw, rh))
        self.input_shape_combine_region(region)
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(region, 0, 0)
        da_win = self.drawing_area.get_window()
        if da_win is not None:
            da_win.input_shape_combine_region(region, 0, 0)

    def _on_realize(self, *_args: Any) -> None:
        self.apply_click_through()

    def _on_map_or_alloc(self, *_args: Any) -> bool:
        self.apply_click_through()
        return False

    def _on_size_allocate(self, _widget: Gtk.Widget, allocation: Gdk.Rectangle) -> None:
        if allocation.width > 1 and allocation.height > 1:
            size_changed = (
                allocation.width != self.surface_width
                or allocation.height != self.surface_height
            )
            self.surface_width = allocation.width
            self.surface_height = allocation.height
            # Support mixed fractional scaling between Hyprland logical coords and GTK allocation (#103)
            self.coord_scale_x = self.surface_width / float(max(1, self.monitor.width))
            self.coord_scale_y = self.surface_height / float(max(1, self.monitor.height))
            if size_changed:
                self.drawing_area.queue_draw()
        self.apply_click_through()

    def _global_to_local_rect(self, gx0: float, gy0: float, gx1: float, gy1: float) -> tuple[int, int, int, int] | None:
        lx0 = max(0, int(math.floor((gx0 - self.monitor.x) * self.coord_scale_x)))
        ly0 = max(0, int(math.floor((gy0 - self.monitor.y) * self.coord_scale_y)))
        lx1 = min(self.surface_width, int(math.ceil((gx1 - self.monitor.x) * self.coord_scale_x)))
        ly1 = min(self.surface_height, int(math.ceil((gy1 - self.monitor.y) * self.coord_scale_y)))
        if lx1 <= lx0 or ly1 <= ly0:
            return None
        return (lx0, ly0, lx1 - lx0, ly1 - ly0)

    def queue_dirty_redraw(
        self,
        pet_entries: list[tuple[int, tuple[float, float, float, float], bool]],
        force_full: bool = False,
    ) -> None:
        """Event-driven per-monitor dirty redraw (#92): invalidates union of frame N-1 and frame N bboxes."""
        new_map: dict[int, tuple[int, int, int, int]] = {}
        changed_rects: list[tuple[int, int, int, int]] = []

        for pet_key, (gx0, gy0, gx1, gy1), is_dirty in pet_entries:
            rect = self._global_to_local_rect(gx0, gy0, gx1, gy1)
            if rect is not None:
                new_map[pet_key] = rect
                prev = self._last_pet_rects.get(pet_key)
                if is_dirty or prev != rect:
                    if prev is not None:
                        px, py, pw, ph = prev
                        rx, ry, rw, rh = rect
                        # Merge overlapping/adjacent previous & current rects into a single union rect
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

        # Erase any pets that disappeared, were caught, shuffled away, or moved to another monitor
        for old_key, old_rect in self._last_pet_rects.items():
            if old_key not in new_map:
                changed_rects.append(old_rect)

        self._last_pet_rects = new_map

        if force_full or self.engine.debug_overlay:
            self._debug_dirty_rects = list(new_map.values())
            self.redraw_area_calls += max(1, len(new_map))
            self.drawing_area.queue_draw()
            return

        if not changed_rects:
            return

        for rx, ry, rw, rh in changed_rects:
            self.drawing_area.queue_draw_area(rx, ry, rw, rh)
            self.redraw_area_calls += 1

    def _draw_sparkles(self, cr: cairo.Context, pet: PokemonPet, scale: float) -> None:
        """Draw crisp pixel-art shiny stars (or Ultra-Shiny squares #44) with 1px dark outline (#102)."""
        if not pet.sparkles:
            return
        ultra = bool(getattr(pet, "is_ultra_shiny", False))
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for sp in pet.sparkles:
            progress = max(0.0, min(1.0, sp.age / max(0.01, sp.lifetime)))
            pulse = math.sin(progress * math.pi)
            if pulse <= 0.03:
                continue
            ps = max(1, int(round(sp.size * scale * 0.75)))
            sx = round(sp.lx * scale)
            sy = round(sp.ly * scale)
            r, g, b = sp.color

            if ultra:
                # Ultra-Shiny bright hollow/filled squares (1/16 shinies #44)
                sz = max(2, int(round(ps * (1.2 + pulse * 1.4))))
                cr.set_source_rgba(0.06, 0.05, 0.12, pulse * 0.75)
                cr.rectangle(sx - sz - 1, sy - sz - 1, sz * 2 + 2, sz * 2 + 2)
                cr.fill()
                cr.set_source_rgba(r, g, b, pulse * 0.96)
                cr.rectangle(sx - sz, sy - sz, sz * 2, sz * 2)
                cr.fill()
                if sz >= 3:
                    cr.set_source_rgba(1.0, 1.0, 1.0, min(1.0, pulse * 1.05))
                    cr.rectangle(sx - sz // 2, sy - sz // 2, max(1, sz), max(1, sz))
                    cr.fill()
                continue

            # 1px adaptive dark outline so stars stay visible on pure white & pure black backgrounds (#102)
            cr.set_source_rgba(0.06, 0.05, 0.10, pulse * 0.72)
            if pulse < 0.28:
                cr.rectangle(sx - 1, sy - 1, ps + 2, ps + 2)
                cr.fill()
                cr.set_source_rgba(r, g, b, pulse * 0.95)
                cr.rectangle(sx, sy, ps, ps)
                cr.fill()
            elif pulse < 0.70 or sp.size == 1:
                cr.rectangle(sx - ps - 1, sy - 1, ps * 3 + 2, ps + 2)
                cr.rectangle(sx - 1, sy - ps - 1, ps + 2, ps * 3 + 2)
                cr.fill()
                cr.set_source_rgba(r, g, b, pulse * 0.92)
                cr.rectangle(sx - ps, sy, ps * 3, ps)
                cr.rectangle(sx, sy - ps, ps, ps * 3)
                cr.fill()
                cr.set_source_rgba(1.0, 1.0, 1.0, min(1.0, pulse * 1.05))
                cr.rectangle(sx, sy, ps, ps)
                cr.fill()
            else:
                cr.rectangle(sx - ps * 2 - 1, sy - 1, ps * 5 + 2, ps + 2)
                cr.rectangle(sx - 1, sy - ps * 2 - 1, ps + 2, ps * 5 + 2)
                cr.fill()
                cr.set_source_rgba(r, g, b, pulse * 0.90)
                cr.rectangle(sx - ps * 2, sy, ps * 5, ps)
                cr.rectangle(sx, sy - ps * 2, ps, ps * 5)
                cr.fill()
                cr.set_source_rgba(1.0, 1.0, 1.0, min(1.0, pulse * 1.05))
                cr.rectangle(sx - ps, sy, ps * 3, ps)
                cr.rectangle(sx, sy - ps, ps, ps * 3)
                cr.fill()
        cr.restore()

    def _draw_mega_legendary_aura(self, cr: cairo.Context, pet: PokemonPet, fw: int, fh: int, scale: float) -> None:
        """Subtle pixel-art halo behind Mega Evolutions & Legendaries (#80)."""
        if not getattr(self.engine, "mega_legendary_aura", self.engine.config.mega_legendary_aura) or not pet.is_mega_or_legendary:
            return
        pulse = 0.5 + 0.5 * math.sin(pet.aura_phase)
        is_mega = "mega" in str(pet.pack.entry.get("form") or "").lower()
        r, g, b = (0.72, 0.38, 1.0) if is_mega else (1.0, 0.82, 0.28)
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        rad = max(12.0, min(fw, fh) * 0.36 * scale)
        cy = -(fh * 0.32) * scale
        for ring in range(2):
            alpha = (0.14 - ring * 0.04) * (0.7 + 0.3 * pulse)
            cr.set_source_rgba(r, g, b, alpha)
            cr.arc(0.0, cy, rad + ring * (4.0 * scale), 0.0, math.tau)
            cr.fill()
        cr.restore()

    def _draw_heart_particles(self, cr: cairo.Context, pet: PokemonPet, scale: float) -> None:
        """Draw pixel-art floating hearts for caress/joy mode (#18)."""
        if not getattr(pet, "heart_particles", None):
            return
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for hp in pet.heart_particles:
            prog = max(0.0, min(1.0, hp.age / max(0.01, hp.lifetime)))
            alpha = math.sin(prog * math.pi) * 0.95
            if alpha <= 0.02:
                continue
            ps = max(1, int(round(scale)))
            px = round(hp.lx * scale)
            py = round(hp.ly * scale)
            cr.set_source_rgba(0.98, 0.24, 0.52, alpha)
            # Crisp 5x4 pixel heart
            cr.rectangle(px - 2 * ps, py - ps, ps * 2, ps * 2)
            cr.rectangle(px + ps, py - ps, ps * 2, ps * 2)
            cr.rectangle(px - ps, py, ps * 3, ps * 2)
            cr.rectangle(px, py + ps * 2, ps, ps)
            cr.fill()
        cr.restore()

    def _draw_ambient_particles(self, cr: cairo.Context, pet: PokemonPet, scale: float) -> None:
        """Optional elemental micro-particles by Pokémon type (#81)."""
        if not pet.ambient_particles:
            return
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for p in pet.ambient_particles:
            prog = max(0.0, min(1.0, p.age / max(0.01, p.lifetime)))
            alpha = math.sin(prog * math.pi) * 0.78
            if alpha <= 0.02:
                continue
            ps = max(1, int(round(scale)))
            px = round(p.lx * scale)
            py = round(p.ly * scale)
            r, g, b = p.color
            cr.set_source_rgba(r, g, b, alpha)
            if p.kind in ("snow", "glint"):
                cr.rectangle(px - ps, py, ps * 3, ps)
                cr.rectangle(px, py - ps, ps, ps * 3)
            else:
                cr.rectangle(px, py, ps * 2, ps * 2)
            cr.fill()
        cr.restore()

    def _draw_label(
        self,
        cr: cairo.Context,
        pet: PokemonPet,
        pose: PerimeterPose,
        fh: int,
        scale: float,
        bounds_rect: tuple[float, float, float, float] | None = None,
    ) -> None:
        """Temporary/wild upright pixel-art name pill using exact shared geometry (#88/#45/#37)."""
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
        scaled_bw = bw * self.coord_scale_x
        scaled_bh = bh * self.coord_scale_y
        if lx + scaled_bw <= 0.0 or lx >= self.surface_width or ly + scaled_bh <= 0.0 or ly >= self.surface_height:
            return

        cr.save()
        cr.translate(round(lx), round(ly))
        if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
            cr.scale(self.coord_scale_x, self.coord_scale_y)
        cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(geom["font_size"])

        cr.set_source_rgba(0.08, 0.08, 0.14, 0.82)
        cr.rectangle(0.0, 0.0, bw, bh)
        cr.fill()
        cr.set_line_width(1.0)
        cr.set_source_rgba(1.0, 0.88, 0.35, 0.9) if pet.is_shiny else cr.set_source_rgba(0.85, 0.88, 0.95, 0.7)
        cr.rectangle(0.5, 0.5, bw - 1.0, bh - 1.0)
        cr.stroke()

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.96)
        cr.move_to(round(geom["pad_x"] - geom["x_bearing"]), round(geom["pad_y"] - geom["y_bearing"]))
        cr.show_text(name)
        cr.restore()

    def _draw_dust_particles(self, cr: cairo.Context, pet: PokemonPet, scale: float) -> None:
        """Small pixel-art dust clouds on fast starts, landings and dashes (#15)."""
        if not pet.dust_particles:
            return
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for dp in pet.dust_particles:
            prog = max(0.0, min(1.0, dp.age / max(0.01, dp.lifetime)))
            alpha = (1.0 - prog) * 0.72
            if alpha <= 0.02:
                continue
            ps = max(1, int(round(dp.size * scale * 0.9)))
            px = round(dp.lx * scale)
            py = round(dp.ly * scale)
            cr.set_source_rgba(0.86, 0.84, 0.78, alpha)
            cr.rectangle(px - ps, py - ps, ps * 2, ps * 2)
            cr.fill()
            cr.set_source_rgba(0.98, 0.97, 0.94, alpha * 0.7)
            cr.rectangle(px, py - ps, ps, ps)
            cr.fill()
        cr.restore()

    def _draw_attack_particles(self, cr: cairo.Context, pet: PokemonPet, scale: float) -> None:
        """Type-adapted pixel-art Cairo attack particles (#12)."""
        if not pet.attack_particles:
            return
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for ap in pet.attack_particles:
            prog = max(0.0, min(1.0, ap.age / max(0.01, ap.lifetime)))
            alpha = (1.0 - prog) * 0.94
            if alpha <= 0.02:
                continue
            ps = max(1, int(round(ap.size * scale * 0.85)))
            px = round(ap.lx * scale)
            py = round(ap.ly * scale)
            r, g, b = ap.color
            cr.set_source_rgba(0.06, 0.05, 0.10, alpha * 0.65)
            cr.rectangle(px - ps - 1, py - ps - 1, ps * 2 + 2, ps * 2 + 2)
            cr.fill()
            cr.set_source_rgba(r, g, b, alpha)
            if ap.shape == "bolt":
                cr.rectangle(px - ps, py - ps * 2, ps, ps * 2)
                cr.rectangle(px, py - ps, ps, ps * 2)
                cr.rectangle(px + ps, py, ps, ps * 2)
            elif ap.shape == "flame":
                cr.rectangle(px - ps, py - ps, ps * 2, ps * 2)
                cr.set_source_rgba(1.0, 0.92, 0.35, alpha)
                cr.rectangle(px, py - ps, ps, ps)
            elif ap.shape == "ring":
                cr.set_line_width(max(1.0, scale * 0.7))
                cr.arc(px, py, ps * 1.8, 0.0, math.tau)
                cr.stroke()
                continue
            elif ap.shape == "leaf":
                cr.rectangle(px - ps * 2, py, ps * 3, ps)
                cr.rectangle(px - ps, py - ps, ps * 2, ps)
            else:
                cr.rectangle(px - ps, py - ps, ps * 2, ps * 2)
            cr.fill()
        cr.restore()

    def _draw_pokeball_fx(self, cr: cairo.Context, fx: Any, scale: float) -> None:
        """Poké Ball throw + white flash on spawn, or red recall beam (#11)."""
        prog = max(0.0, min(1.0, fx.age / max(0.01, fx.duration)))
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        if fx.kind == "spawn":
            if prog < 0.45:
                u = prog / 0.45
                bx = -22.0 * (1.0 - u) * scale
                by = -(12.0 + math.sin(u * math.pi) * 26.0) * scale
                rad = max(4.0, 4.5 * scale)
                cr.set_source_rgba(0.92, 0.16, 0.18, 0.95)
                cr.arc(bx, by, rad, math.pi, math.tau)
                cr.fill()
                cr.set_source_rgba(0.98, 0.98, 0.98, 0.95)
                cr.arc(bx, by, rad, 0.0, math.pi)
                cr.fill()
                cr.set_source_rgba(0.1, 0.1, 0.12, 0.95)
                cr.rectangle(bx - rad, by - 1, rad * 2, 2)
                cr.fill()
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.98)
                cr.arc(bx, by, rad * 0.32, 0.0, math.tau)
                cr.fill()
            else:
                u = (prog - 0.45) / 0.55
                alpha = (1.0 - u) * 0.85
                rad = (8.0 + u * 26.0) * scale
                cr.set_source_rgba(1.0, 1.0, 1.0, alpha)
                cr.arc(0.0, -18.0 * scale, rad, 0.0, math.tau)
                cr.fill()
        else:
            # Red recall beam
            alpha = (1.0 - prog) * 0.82
            w = max(4.0, (1.0 - prog * 0.6) * 14.0 * scale)
            h = (44.0 + prog * 28.0) * scale
            cr.set_source_rgba(1.0, 0.20, 0.25, alpha)
            cr.rectangle(-w * 0.5, -h, w, h)
            cr.fill()
            cr.set_source_rgba(1.0, 0.72, 0.75, alpha * 0.9)
            cr.rectangle(-w * 0.22, -h, w * 0.44, h)
            cr.fill()
        cr.restore()

    def _draw_emotion_bubble(
        self,
        cr: cairo.Context,
        pet: PokemonPet,
        pose: PerimeterPose,
        fh: int,
        scale: float,
        bounds_rect: tuple[float, float, float, float] | None = None,
        has_label: bool = False,
    ) -> None:
        """Draw upright pixel-art emotion bubble using exact shared geometry (#6/#7/#8)."""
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

        cr.save()
        cr.translate(round(lx), round(ly))
        if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
            cr.scale(self.coord_scale_x, self.coord_scale_y)
        cr.set_antialias(cairo.ANTIALIAS_NONE)

        cr.set_source_rgba(0.98, 0.98, 1.0, alpha * 0.92)
        cr.rectangle(0.0, 0.0, bw, bh)
        cr.fill()
        cr.set_line_width(1.5)
        cr.set_source_rgba(0.12, 0.12, 0.18, alpha * 0.92)
        cr.rectangle(0.5, 0.5, bw - 1.0, bh - 1.0)
        cr.stroke()

        cr.select_font_face("monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(geom["font_size"])
        sr, sg, sb = geom["color"]
        cr.set_source_rgba(sr, sg, sb, alpha)
        cr.move_to(
            bw * 0.5 - geom["text_w"] * 0.5 - geom["x_bearing"],
            bh * 0.5 + geom["text_h"] * 0.5 - (geom["text_h"] + geom["y_bearing"]),
        )
        cr.show_text(geom["symbol"])
        cr.restore()

    def _draw_hp_bar(
        self,
        cr: cairo.Context,
        pet: PokemonPet,
        pose: PerimeterPose,
        fh: int,
        scale: float,
        bounds_rect: tuple[float, float, float, float] | None = None,
    ) -> None:
        """Draw temporary pixel-art HP bar during Duel mode using exact shared geometry (#14)."""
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

        cr.save()
        cr.translate(round(lx), round(ly))
        if abs(self.coord_scale_x - 1.0) > 1e-4 or abs(self.coord_scale_y - 1.0) > 1e-4:
            cr.scale(self.coord_scale_x, self.coord_scale_y)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        cr.set_source_rgba(0.10, 0.10, 0.14, 0.90)
        cr.rectangle(0.0, 0.0, bw, bh)
        cr.fill()
        if ratio > 0.5:
            cr.set_source_rgba(0.22, 0.88, 0.36, 0.96)
        elif ratio > 0.2:
            cr.set_source_rgba(0.98, 0.78, 0.18, 0.96)
        else:
            cr.set_source_rgba(0.95, 0.22, 0.20, 0.96)
        fill_w = max(0, int(round(geom["inner_w"] * ratio)))
        if fill_w > 0:
            cr.rectangle(1.0, 1.0, fill_w, geom["inner_h"])
            cr.fill()
        cr.restore()

    def _draw_debug_overlay(self, cr: cairo.Context) -> None:
        cr.save()
        mx, my = float(self.monitor.x), float(self.monitor.y)
        sx, sy = self.coord_scale_x, self.coord_scale_y

        cr.set_line_width(3.0)
        cr.set_source_rgba(0.1, 0.92, 0.95, 0.85)
        for seg in self.engine.track.segments:
            cr.move_to((seg.x0 - mx) * sx, (seg.y0 - my) * sy)
            cr.line_to((seg.x1 - mx) * sx, (seg.y1 - my) * sy)
            cr.stroke()

        cr.set_line_width(1.5)
        cr.set_source_rgba(1.0, 0.85, 0.15, 0.65)
        for win in getattr(self.engine, "debug_windows", []):
            lx = (win.x - mx) * sx
            ly = (win.y - my) * sy
            lw = win.width * sx
            lh = win.height * sy
            if lx + lw <= 0 or lx >= self.surface_width or ly + lh <= 0 or ly >= self.surface_height:
                continue
            cr.rectangle(lx, ly, lw, lh)
            cr.stroke()

        cr.set_line_width(1.5)
        cr.set_source_rgba(1.0, 0.2, 0.75, 0.8)
        for rx, ry, rw, rh in self._debug_dirty_rects:
            cr.rectangle(rx + 0.5, ry + 0.5, max(1, rw - 1), max(1, rh - 1))
            cr.stroke()

        cr.set_line_width(2.5)
        cr.set_source_rgba(0.25, 1.0, 0.35, 0.9)
        for pet in self.engine.pets:
            pose = self.engine.track.pose_at(pet.s)
            ax = (pose.x - mx) * sx
            ay = (pose.y - my) * sy
            if ax < -40 or ax > self.surface_width + 40 or ay < -40 or ay > self.surface_height + 40:
                continue
            dx, dy = rotate_local_to_global(float(pet.facing) * 34.0, -18.0, pose.edge)
            in_dx, in_dy = rotate_local_to_global(0.0, -18.0, pose.edge)
            cr.move_to(ax + in_dx, ay + in_dy)
            cr.line_to(ax + dx, ay + dy)
            cr.stroke()
            cr.arc(ax + dx, ay + dy, 3.5, 0.0, math.tau)
            cr.fill()

        cr.restore()

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        if self.surface_width <= 1 or self.surface_height <= 1:
            return False

        cr.set_operator(cairo.OPERATOR_OVER)

        if self.engine.debug_overlay:
            self._draw_debug_overlay(cr)

        pets = self.engine.pets
        if not pets:
            return False

        cx0, cy0, cx1, cy1 = cr.clip_extents()
        scale = self.engine.scale
        show_labels = time.monotonic() < getattr(self.engine, "labels_until", 0.0)
        tint_rgb = getattr(self.engine, "tint_rgb", None)
        surface_cache: ScaledSurfaceCache | None = getattr(self.engine, "scaled_cache", None)
        use_shadows = bool(getattr(self.engine, "shadows", self.engine.config.shadows))

        # Deterministic Z-order (#86)
        ordered_pets = sorted(pets, key=lambda p: p.z_order)

        for pet in ordered_pets:
            cur = pet.current_surface()
            if cur is None:
                continue
            surface, fw, fh = cur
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
            local_rect = self._global_to_local_rect(gx0, gy0, gx1, gy1)
            if local_rect is None:
                continue
            lx0, ly0, lw, lh = local_rect
            if lx0 + lw <= cx0 or lx0 >= cx1 or ly0 + lh <= cy0 or ly0 >= cy1:
                continue

            local_ax = round((pose.x - self.monitor.x) * self.coord_scale_x)
            local_ay = round((pose.y - self.monitor.y) * self.coord_scale_y)
            alpha = pet.effective_alpha(getattr(self.engine, "opacity", 1.0))

            # Fine per-frame shadow-center anchor adjustment (#83)
            anim = pet.current_anim
            sh_surf = None
            sh_dx = 0.0
            sh_dy = 0.0
            if anim is not None:
                idx = pet.frame_idx % max(1, len(anim.frames_right))
                sh_list = anim.shadow_right if pet.facing >= 0 else anim.shadow_left
                off_list = anim.shadow_offset_right if pet.facing >= 0 else anim.shadow_offset_left
                if idx < len(sh_list):
                    sh_surf = sh_list[idx]
                if idx < len(off_list):
                    base_ox, base_oy = pet.pack.base_shadow_offset
                    cur_ox, cur_oy = off_list[idx]
                    sh_dx = (base_ox - cur_ox) * pet_scale
                    sh_dy = (base_oy - cur_oy) * pet_scale

            draw_lx = round(-fw * 0.5 * pet_scale + sh_dx)
            draw_ly = round(-(fh * 0.5 + pet.pack.feet_offset) * pet_scale + sh_dy)

            cr.save()
            if pet.free_body is None and pet.is_turning_corner():
                cr.translate(float(local_ax), float(local_ay))
                cr.rotate(math.radians(pet.current_render_angle_deg(pose.edge)))
            else:
                cr.transform(cairo_edge_matrix(pose.edge, float(local_ax), float(local_ay)))

            self._draw_mega_legendary_aura(cr, pet, fw, fh, pet_scale)

            # Native drop shadow (#79) (hidden while mid-air/flying)
            if use_shadows and sh_surf is not None and (pet.free_body is None or pet.free_body.mode == "window"):
                cr.save()
                cr.translate(round(-fw * 0.5 * pet_scale + sh_dx), round(-(fh * 0.5 + pet.pack.feet_offset) * pet_scale + sh_dy))
                if surface_cache is not None:
                    scaled_sh = surface_cache.get_scaled(sh_surf, pet_scale)
                    cr.set_source_surface(scaled_sh, 0, 0)
                else:
                    cr.scale(pet_scale, pet_scale)
                    cr.set_source_surface(sh_surf, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_NEAREST)
                cr.paint_with_alpha(alpha)
                cr.restore()

            if pet.dust_particles:
                self._draw_dust_particles(cr, pet, pet_scale)

            # Main Pokémon sprite (hide briefly while spawn pokeball is mid-throw)
            hide_for_ball = pet.pokeball_fx is not None and pet.pokeball_fx.kind == "spawn" and (pet.pokeball_fx.age / max(0.01, pet.pokeball_fx.duration)) < 0.42
            if not hide_for_ball:
                cr.save()
                if abs(pet.x_offset_px) > 1e-3 or abs(pet.y_offset_px) > 1e-3:
                    cr.translate(round(pet.x_offset_px), round(pet.y_offset_px))
                if abs(pet.proc_scale_x - 1.0) > 1e-4 or abs(pet.proc_scale_y - 1.0) > 1e-4:
                    cr.scale(pet.proc_scale_x, pet.proc_scale_y)
                cr.translate(draw_lx, draw_ly)

                if tint_rgb is not None:
                    cr.push_group()
                if surface_cache is not None and abs(pet.proc_scale_x - 1.0) <= 1e-4 and abs(pet.proc_scale_y - 1.0) <= 1e-4:
                    scaled_surf = surface_cache.get_scaled(surface, pet_scale)
                    cr.set_source_surface(scaled_surf, 0, 0)
                else:
                    cr.scale(pet_scale, pet_scale)
                    cr.set_source_surface(surface, 0, 0)
                cr.get_source().set_filter(cairo.FILTER_NEAREST)
                if tint_rgb is not None:
                    cr.paint()
                    cr.set_operator(cairo.OPERATOR_ATOP)
                    cr.set_source_rgba(tint_rgb[0], tint_rgb[1], tint_rgb[2], 0.18)
                    cr.paint()
                    cr.pop_group_to_source()
                    cr.paint_with_alpha(alpha)
                elif alpha < 0.999:
                    cr.paint_with_alpha(alpha)
                else:
                    cr.paint()
                cr.restore()

            if pet.attack_particles:
                self._draw_attack_particles(cr, pet, pet_scale)
            if pet.ambient_particles:
                self._draw_ambient_particles(cr, pet, pet_scale)
            if getattr(pet, "heart_particles", None):
                self._draw_heart_particles(cr, pet, pet_scale)
            if pet.sparkles:
                self._draw_sparkles(cr, pet, pet_scale)
            if pet.pokeball_fx is not None:
                self._draw_pokeball_fx(cr, pet.pokeball_fx, pet_scale)
            # Evolution white flash (#32) & Mega rainbow flash (#41)
            if getattr(pet, "evolution_flash_s", 0.0) > 0.0:
                u = min(1.0, pet.evolution_flash_s / 0.85)
                cr.set_source_rgba(1.0, 1.0, 1.0, u * 0.90)
                cr.arc(0.0, -18.0 * pet_scale, (14.0 + (1.0 - u) * 26.0) * pet_scale, 0.0, math.tau)
                cr.fill()
            if getattr(pet, "mega_flash_s", 0.0) > 0.0:
                u = min(1.0, pet.mega_flash_s / 1.0)
                rainbow = ((1.0, 0.25, 0.45), (1.0, 0.82, 0.2), (0.35, 0.92, 0.65), (0.48, 0.42, 1.0))
                for idx_c, (rr, gg, bb) in enumerate(rainbow):
                    cr.set_source_rgba(rr, gg, bb, u * 0.52)
                    cr.arc(0.0, -18.0 * pet_scale, (10.0 + idx_c * 7.0 + (1.0 - u) * 18.0) * pet_scale, 0.0, math.tau)
                    cr.fill()

            cr.restore()

            owner_bounds = owner_monitor_bounds(pose.x, pose.y, monitors)
            draw_label = bool(show_labels or getattr(pet, "is_wild", False))
            if pet.hp_ratio is not None:
                self._draw_hp_bar(cr, pet, pose, fh, pet_scale, bounds_rect=owner_bounds)
            if pet.emotion_bubble is not None:
                self._draw_emotion_bubble(
                    cr,
                    pet,
                    pose,
                    fh,
                    pet_scale,
                    bounds_rect=owner_bounds,
                    has_label=draw_label,
                )
            if draw_label:
                self._draw_label(cr, pet, pose, fh, pet_scale, bounds_rect=owner_bounds)

        # Standalone recall beams (#11)
        for rfx in getattr(self.engine, "recall_fxs", []):
            lx = round((rfx.gx - self.monitor.x) * self.coord_scale_x)
            ly = round((rfx.gy - self.monitor.y) * self.coord_scale_y)
            if -120 <= lx <= self.surface_width + 120 and -120 <= ly <= self.surface_height + 120:
                cr.save()
                cr.transform(cairo_edge_matrix(rfx.edge, float(lx), float(ly)))
                self._draw_pokeball_fx(cr, rfx, scale)
                cr.restore()

        # Falling pixel-art berries (#42)
        for berry in getattr(self.engine, "berries", []):
            bx = round((berry.gx - self.monitor.x) * self.coord_scale_x)
            by = round((berry.gy - self.monitor.y) * self.coord_scale_y)
            if -40 <= bx <= self.surface_width + 40 and -40 <= by <= self.surface_height + 40:
                cr.save()
                cr.set_antialias(cairo.ANTIALIAS_NONE)
                rad = max(4.0, 4.2 * scale)
                r, g, b = berry.color
                cr.set_source_rgba(0.12, 0.10, 0.14, 0.88)
                cr.arc(bx, by - rad, rad + 1.5, 0.0, math.tau)
                cr.fill()
                cr.set_source_rgba(r, g, b, 0.96)
                cr.arc(bx, by - rad, rad, 0.0, math.tau)
                cr.fill()
                cr.set_source_rgba(0.24, 0.80, 0.30, 0.96)
                cr.rectangle(bx - 2, by - rad * 2.2, 5, 3)
                cr.fill()
                cr.restore()

        # Trembling Pokémon Eggs (#43)
        for egg in getattr(self.engine, "eggs", []):
            ex = round((egg.gx - self.monitor.x) * self.coord_scale_x)
            ey = round((egg.gy - self.monitor.y) * self.coord_scale_y)
            if -50 <= ex <= self.surface_width + 50 and -50 <= ey <= self.surface_height + 50:
                cr.save()
                cr.set_antialias(cairo.ANTIALIAS_NONE)
                wob = math.sin(egg.wobble_phase) * (0.06 + egg.progress * 0.24)
                cr.translate(ex, ey)
                cr.rotate(wob)
                ew, eh = 9.0 * scale, 11.5 * scale
                cr.set_source_rgba(0.14, 0.12, 0.16, 0.92)
                cr.save()
                cr.scale(1.0, eh / max(1.0, ew))
                cr.arc(0.0, -ew, ew + 1.5, 0.0, math.tau)
                cr.fill()
                cr.set_source_rgba(0.96, 0.95, 0.86, 0.98)
                cr.arc(0.0, -ew, ew, 0.0, math.tau)
                cr.fill()
                cr.restore()
                # Classic green egg spots
                cr.set_source_rgba(0.28, 0.72, 0.36, 0.95)
                cr.rectangle(-ew * 0.55, -eh * 1.15, ew * 0.42, ew * 0.42)
                cr.rectangle(ew * 0.15, -eh * 0.72, ew * 0.38, ew * 0.38)
                cr.fill()
                cr.restore()

        # Active Wild Capture Poké Ball shake animation (#37)
        cap = getattr(self.engine, "capture_attempt", None)
        if cap is not None:
            cx = round((cap.gx - self.monitor.x) * self.coord_scale_x)
            cy = round((cap.gy - self.monitor.y) * self.coord_scale_y)
            if -60 <= cx <= self.surface_width + 60 and -60 <= cy <= self.surface_height + 60:
                prog = cap.age / max(0.01, cap.duration)
                shake = math.sin(prog * math.tau * 3.0) * 0.35 if 0.2 <= prog <= 0.85 else 0.0
                rad = max(5.0, 5.5 * scale)
                cr.save()
                cr.translate(cx, cy - rad)
                cr.rotate(shake)
                cr.set_source_rgba(0.92, 0.16, 0.18, 0.98)
                cr.arc(0, 0, rad, math.pi, math.tau)
                cr.fill()
                cr.set_source_rgba(0.98, 0.98, 0.98, 0.98)
                cr.arc(0, 0, rad, 0.0, math.pi)
                cr.fill()
                cr.set_source_rgba(0.12, 0.12, 0.14, 0.98)
                cr.rectangle(-rad, -1.5, rad * 2, 3)
                cr.fill()
                cr.set_source_rgba(1.0, 0.95, 0.35, 0.98) if prog > 0.85 else cr.set_source_rgba(1.0, 1.0, 1.0, 0.98)
                cr.arc(0, 0, rad * 0.32, 0.0, math.tau)
                cr.fill()
                cr.restore()

        return False
