"""Linux-runnable unit tests for the Windows 10/11 PySide6/Win32 backend, autostart, packaging, and installers."""

from __future__ import annotations

import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet.cli import TOGGLE_SPECS
from pokepet.cli import main as cli_main
from pokepet.config import PokepetConfig
from pokepet.index import PokemonIndex
from tests.synthetic_index import build_synthetic_index
from pokepet.ipc import send_ipc_tcp
from pokepet.physics import MonitorInfo, PerimeterTrack, compute_pet_global_bbox
from pokepet.platform import clear_backend_cache
from pokepet.platform.linux.engine import parse_args as linux_parse_args
from pokepet.platform.windows.engine import WindowsPokepetOverlay
from pokepet.platform.windows.menu import filter_menu_items
from pokepet.platform.windows.render import (
    ScaledPixmapCache,
    WindowsSpritePack,
    compute_dirty_rects,
    compute_local_rect,
    convert_shadow_pil,
)
from pokepet.platform.windows.system import (
    GWL_EXSTYLE,
    HWND_TOPMOST,
    OVERLAY_EX_BASE_FLAGS,
    OVERLAY_EX_CLICKTHROUGH_FLAGS,
    QUNS_ACCEPTS_NOTIFICATIONS,
    QUNS_BUSY,
    QUNS_PRESENTATION_MODE,
    QUNS_RUNNING_D3D_FULL_SCREEN,
    WDA_EXCLUDEFROMCAPTURE,
    WDA_NONE,
    WS_EX_LAYERED,
    WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST,
    WS_EX_TRANSPARENT,
    RawWin32Window,
    WindowsSystemBackend,
    apply_overlay_window_flags,
    build_powershell_toast_script,
    build_windows_autostart_vbs,
    compute_cpu_pct_from_times,
    compute_overlay_ex_style,
    evaluate_fullscreen_state,
    filter_win32_windows,
    monitors_from_qt_screens,
    parse_system_power_status,
    qt_window_geometry_for_monitor,
    set_window_click_through,
    set_window_stealth_affinity,
)


class _FakeUser32:
    """In-memory mock of Win32 user32.dll for testing WS_EX_* and SetWindowDisplayAffinity on Linux."""

    def __init__(self, initial_style: int = 0) -> None:
        self.styles: dict[int, int] = {}
        self.initial_style = initial_style
        self.pos_calls: list[tuple[int, int, int, int, int, int, int]] = []
        self.affinity_calls: list[tuple[int, int]] = []

    def GetWindowLongPtrW(self, hwnd: int, index: int) -> int:
        assert index == GWL_EXSTYLE
        return self.styles.get(hwnd, self.initial_style)

    def SetWindowLongPtrW(self, hwnd: int, index: int, value: int) -> int:
        assert index == GWL_EXSTYLE
        prev = self.styles.get(hwnd, self.initial_style)
        self.styles[hwnd] = value
        return prev

    def SetWindowPos(self, hwnd: int, insert_after: int, x: int, y: int, cx: int, cy: int, flags: int) -> int:
        self.pos_calls.append((hwnd, insert_after, x, y, cx, cy, flags))
        return 1

    def SetWindowDisplayAffinity(self, hwnd: int, affinity: int) -> int:
        self.affinity_calls.append((hwnd, affinity))
        return 1


class _FakeOverlayWindow:
    """Lightweight fake WindowsMonitorOverlayWindow for testing WindowsPokepetOverlay on Linux."""

    def __init__(self, engine: WindowsPokepetOverlay, monitor: MonitorInfo) -> None:
        self.engine = engine
        self.monitor = monitor
        self.surface_width = monitor.width
        self.surface_height = monitor.height
        self.coord_scale_x = 1.0
        self.coord_scale_y = 1.0
        self._last_pet_rects: dict[int, tuple[int, int, int, int]] = {}
        self.redraw_area_calls = 0
        self.dirty_history: list[list[tuple[int, int, int, int]]] = []
        self.click_through = True
        self.stealth_excluded = False
        self.visible = False
        self.closed = False

    def show(self) -> None:
        self.visible = True

    def hide(self) -> None:
        self.visible = False

    def close(self) -> None:
        self.closed = True
        self.visible = False

    def apply_click_through(self) -> None:
        self.click_through = True

    def set_interactive_hitboxes(self, _bboxes: list[tuple[float, float, float, float]]) -> None:
        self.click_through = False

    def apply_stealth_affinity(self, exclude_from_capture: bool) -> bool:
        self.stealth_excluded = bool(exclude_from_capture)
        return True

    def queue_dirty_redraw(
        self,
        pet_entries: list[tuple[int, tuple[float, float, float, float], bool]],
        force_full: bool = False,
    ) -> None:
        new_map, changed = compute_dirty_rects(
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
        if force_full:
            self.redraw_area_calls += max(1, len(new_map))
            self.dirty_history.append(list(new_map.values()))
        elif changed:
            self.redraw_area_calls += len(changed)
            self.dirty_history.append(changed)


class _FakeWindowsSystem(WindowsSystemBackend):
    def __init__(self, monitors: list[MonitorInfo]) -> None:
        super().__init__()
        self._monitors = monitors
        self._fs = False

    def query_monitors(self) -> list[MonitorInfo]:
        return list(self._monitors)

    def is_fullscreen_active(self) -> bool:
        return self._fs

    def detect_screencast_active(self) -> bool:
        return False


class TestWindowsBackend(unittest.TestCase):
    def tearDown(self) -> None:
        clear_backend_cache()

    def test_win32_overlay_ex_style_and_stealth_affinity(self) -> None:
        # Pure flag computation
        ct = compute_overlay_ex_style(0, click_through=True)
        self.assertEqual(ct & OVERLAY_EX_CLICKTHROUGH_FLAGS, OVERLAY_EX_CLICKTHROUGH_FLAGS)
        self.assertTrue(ct & WS_EX_LAYERED)
        self.assertTrue(ct & WS_EX_TRANSPARENT)
        self.assertTrue(ct & WS_EX_TOPMOST)
        self.assertTrue(ct & WS_EX_TOOLWINDOW)
        self.assertTrue(ct & WS_EX_NOACTIVATE)

        interactive = compute_overlay_ex_style(ct, click_through=False)
        self.assertEqual(interactive & OVERLAY_EX_BASE_FLAGS, OVERLAY_EX_BASE_FLAGS)
        self.assertEqual(interactive & WS_EX_TRANSPARENT, 0)

        # Mocked Win32 user32 calls
        u32 = _FakeUser32(initial_style=0x00000100)
        hwnd = 0x123456
        applied = apply_overlay_window_flags(hwnd, click_through=True, user32=u32)
        self.assertTrue(applied & WS_EX_TRANSPARENT)
        self.assertTrue(applied & WS_EX_LAYERED)
        self.assertTrue(applied & WS_EX_TOPMOST)
        self.assertTrue(applied & WS_EX_TOOLWINDOW)
        self.assertTrue(applied & WS_EX_NOACTIVATE)
        self.assertEqual(u32.pos_calls[-1][0], hwnd)
        self.assertEqual(u32.pos_calls[-1][1], HWND_TOPMOST)

        # Temporarily disable WS_EX_TRANSPARENT for pet/grab, then re-enable
        inter_style = set_window_click_through(hwnd, False, user32=u32)
        self.assertEqual(inter_style & WS_EX_TRANSPARENT, 0)
        restored_style = set_window_click_through(hwnd, True, user32=u32)
        self.assertTrue(restored_style & WS_EX_TRANSPARENT)

        # Redundant call with identical flags must not trigger another SetWindowPos
        pos_calls_before = len(u32.pos_calls)
        again_style = apply_overlay_window_flags(hwnd, click_through=True, user32=u32)
        self.assertEqual(again_style, restored_style)
        self.assertEqual(len(u32.pos_calls), pos_calls_before)

        # Stealth SetWindowDisplayAffinity WDA_EXCLUDEFROMCAPTURE
        self.assertTrue(set_window_stealth_affinity(hwnd, True, user32=u32))
        self.assertTrue(set_window_stealth_affinity(hwnd, False, user32=u32))
        self.assertEqual(
            u32.affinity_calls,
            [(hwnd, WDA_EXCLUDEFROMCAPTURE), (hwnd, WDA_NONE)],
        )

    def test_win32_window_filtering_ignores_fullscreen_maximized_shell_and_own(self) -> None:
        mons = [MonitorInfo(name="DISPLAY1", x=0, y=0, width=1920, height=1080)]
        my_pid = 4242
        candidates = [
            # Valid floating window -> KEEP
            RawWin32Window(hwnd=1, title="Notepad", window_class="Notepad", x=200, y=180, width=700, height=500, pid=100),
            # Maximized window -> IGNORE
            RawWin32Window(hwnd=2, title="Chrome", window_class="Chrome_WidgetWin_1", x=0, y=0, width=1920, height=1040, zoomed=True, pid=101),
            # Borderless fullscreen -> IGNORE
            RawWin32Window(hwnd=3, title="Game", window_class="UnityWndClass", x=0, y=0, width=1920, height=1080, pid=102),
            # Quasi-fullscreen (>=85% screen width) -> IGNORE
            RawWin32Window(hwnd=4, title="IDE", window_class="SunAwtFrame", x=40, y=80, width=1750, height=900, pid=103),
            # Minimized -> IGNORE
            RawWin32Window(hwnd=5, title="Calc", window_class="ApplicationFrameWindow", x=100, y=100, width=350, height=450, iconic=True, pid=104),
            # Cloaked UWP / other virtual desktop -> IGNORE
            RawWin32Window(hwnd=6, title="Settings", window_class="SettingsWnd", x=300, y=200, width=600, height=450, cloaked=True, pid=105),
            # Tool window -> IGNORE
            RawWin32Window(hwnd=7, title="FloatingToolbar", window_class="ToolCls", x=300, y=200, width=300, height=100, ex_style=WS_EX_TOOLWINDOW, pid=106),
            # Shell / Desktop -> IGNORE
            RawWin32Window(hwnd=8, title="Program Manager", window_class="Progman", x=0, y=0, width=800, height=600, pid=107),
            RawWin32Window(hwnd=9, title="Taskbar", window_class="Shell_TrayWnd", x=0, y=1040, width=1920, height=40, pid=108),
            # Own Pokepet overlay -> IGNORE
            RawWin32Window(hwnd=10, title="pokepet-DISPLAY1", window_class="Qt6QWindowIcon", x=100, y=150, width=400, height=300, pid=my_pid),
            # Too close to top of monitor (< 48px) -> IGNORE
            RawWin32Window(hwnd=11, title="TopBanner", window_class="BannerCls", x=200, y=10, width=500, height=200, pid=109),
        ]

        filtered = filter_win32_windows(candidates, monitors=mons, floating_only=True, own_pid=my_pid)
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].title, "Notepad")
        self.assertEqual(filtered[0].x, 200)
        self.assertEqual(filtered[0].y, 180)
        self.assertTrue(filtered[0].floating)

    def test_windows_dirty_rects_and_mixed_dpi_geometry(self) -> None:
        # Mixed DPI outward rounding
        rect = compute_local_rect(100.2, 50.8, 160.1, 110.3, mon_x=0, mon_y=0, surface_width=1920, surface_height=1080, coord_scale_x=1.25, coord_scale_y=1.25)
        self.assertEqual(rect, (125, 63, 76, 75))

        # Dirty rect union (frame N-1 + frame N) and zero redraw when idle
        prev: dict[int, tuple[int, int, int, int]] = {}
        new_map, dirty1 = compute_dirty_rects(prev, [(1, (100.0, 200.0, 180.0, 280.0), True)], 0, 0, 1920, 1080)
        self.assertEqual(dirty1, [(100, 200, 80, 80)])

        # Unchanged idle pet -> empty dirty list
        new_map2, dirty_idle = compute_dirty_rects(new_map, [(1, (100.0, 200.0, 180.0, 280.0), False)], 0, 0, 1920, 1080)
        self.assertEqual(dirty_idle, [])
        self.assertEqual(new_map2, new_map)

        # Moved 10px right -> single merged union rect covering both old & new positions
        new_map3, dirty_move = compute_dirty_rects(new_map2, [(1, (110.0, 200.0, 190.0, 280.0), True)], 0, 0, 1920, 1080)
        self.assertEqual(dirty_move, [(100, 200, 90, 80)])

        # Wild pet disappears (caught) -> old rect invalidated to prevent ghosting
        new_map4, dirty_gone = compute_dirty_rects(new_map3, [], 0, 0, 1920, 1080)
        self.assertEqual(new_map4, {})
        self.assertEqual(dirty_gone, [(110, 200, 80, 80)])

        # Qt screen conversion helper: maps logical QScreen rects to contiguous physical coords
        fake_screens = [
            SimpleNamespace(
                name=lambda: "\\\\.\\DISPLAY1",
                devicePixelRatio=lambda: 1.0,
                geometry=lambda: SimpleNamespace(x=lambda: 0, y=lambda: 0, width=lambda: 1920, height=lambda: 1080),
            ),
            SimpleNamespace(
                name=lambda: "\\\\.\\DISPLAY2",
                devicePixelRatio=lambda: 1.5,
                geometry=lambda: SimpleNamespace(x=lambda: 1920, y=lambda: 0, width=lambda: 2560, height=lambda: 1440),
            ),
        ]
        qt_mons = monitors_from_qt_screens(fake_screens)
        self.assertEqual(len(qt_mons), 2)
        self.assertEqual((qt_mons[1].x, qt_mons[1].y, qt_mons[1].width, qt_mons[1].height), (1920, 0, 3840, 2160))
        self.assertEqual(qt_mons[1].hypr_scale, 1.5)
        self.assertEqual(qt_window_geometry_for_monitor(qt_mons[1]), (1920, 0, 2560, 1440))

    def test_multi_monitor_mixed_dpi_negative_origins_unified_perimeter_and_cursor(self) -> None:
        """Adjacent mixed-DPI monitors (125% left at negative X + 100% right) must form ONE seamless perimeter."""
        scr_left = SimpleNamespace(
            name=lambda: "NE153WUM-NY1",
            devicePixelRatio=lambda: 1.25,
            geometry=lambda: SimpleNamespace(x=lambda: -1920, y=lambda: 0, width=lambda: 1536, height=lambda: 960),
        )
        scr_right = SimpleNamespace(
            name=lambda: "24E6CA",
            devicePixelRatio=lambda: 1.0,
            geometry=lambda: SimpleNamespace(x=lambda: 0, y=lambda: 0, width=lambda: 1920, height=lambda: 1080),
        )
        win32_mons = [
            MonitorInfo(name="DISPLAY1", x=-1920, y=0, width=1920, height=1200),
            MonitorInfo(name="DISPLAY2", x=0, y=0, width=1920, height=1080),
        ]
        mons = monitors_from_qt_screens([scr_right, scr_left], win32_monitors=win32_mons)
        track = PerimeterTrack(mons, floor_only=False)

        # Must cover BOTH screens (1920 + 120 + 1920 + 1080 + 3840 + 1200 = 10080), never 6000!
        self.assertEqual(len(track.monitors), 2)
        self.assertAlmostEqual(track.total_length, 10080.0, places=2)
        # No internal wall along x == 0 from y=0..1080 (only the 120px outer step y=1200..1080)
        for seg in track.segments:
            if seg.x0 == 0.0 and seg.x1 == 0.0:
                self.assertAlmostEqual(seg.length, 120.0, places=2)
        # Top edge must run continuously across both monitors from x=1920 to x=-1920
        top_segs = [s for s in track.segments if s.edge == "TOP"]
        self.assertEqual(len(top_segs), 1)
        self.assertEqual((top_segs[0].x0, top_segs[0].x1), (1920.0, -1920.0))

        # Qt overlay window geometry covers 100% of QScreen logical geometry while world coords are physical
        mon_left = next(m for m in mons if m.name == "NE153WUM-NY1")
        self.assertEqual(qt_window_geometry_for_monitor(mon_left), (-1920, 0, 1536, 960))
        # Negative-Y monitor stacked above primary at 150% DPI
        scr_top = SimpleNamespace(
            name=lambda: "TOP-4K",
            devicePixelRatio=lambda: 1.5,
            geometry=lambda: SimpleNamespace(x=lambda: 0, y=lambda: -2160, width=lambda: 2560, height=lambda: 1440),
        )
        mons_vert = monitors_from_qt_screens([scr_top, scr_right])
        track_vert = PerimeterTrack(mons_vert, floor_only=False)
        # Union of [0..3840]x[-2160..0] and [0..1920]x[0..1080]: perimeter = 2*(3840 + 3240) = 14160
        self.assertAlmostEqual(track_vert.total_length, 14160.0, places=2)

        # Win32 GetCursorPos returns physical virtual-desktop coordinates directly matching MonitorInfo
        class _CursorUser32:
            def GetCursorPos(self, pt_ref: object) -> int:
                pt = pt_ref._obj  # type: ignore[attr-defined]
                pt.x = -628
                pt.y = 74
                return 1

        be = WindowsSystemBackend()
        with patch("pokepet.platform.windows.system._get_win32_dll", return_value=_CursorUser32()):
            pos = be.query_cursor_pos()
        self.assertEqual(pos, (-628.0, 74.0))
        # Cursor (-628, 74) falls strictly inside NE153WUM-NY1 [-1920..0, 0..1200]
        self.assertTrue(mon_left.x <= pos[0] <= mon_left.x + mon_left.width)
        self.assertTrue(mon_left.y <= pos[1] <= mon_left.y + mon_left.height)

    def test_windows_all_19_cli_toggles_and_paused_interactive_timeout_parity(self) -> None:
        """All 19 CLI --[no-]* flags and paused pet/grab click-through timeout must match Linux behavior."""
        # Verify all 19 CLI toggles parse cleanly and propagate into WindowsPokepetOverlay + status IPC
        cfg = PokepetConfig()
        cli_flags = [flag for _k, flag, _a, _h in TOGGLE_SPECS]
        parsed_on = linux_parse_args(cli_flags, cfg=cfg)
        cli_no_flags = ["--no-" + flag[2:] for _k, flag, _a, _h in TOGGLE_SPECS]
        parsed_off = linux_parse_args(cli_no_flags, cfg=cfg)
        for key, _flag, _aliases, _help in TOGGLE_SPECS:
            dest = "windows" if key == "walk_on_windows" else key
            self.assertTrue(getattr(parsed_on, dest), key)
            self.assertFalse(getattr(parsed_off, dest), key)

        mons = [MonitorInfo(name="DISPLAY1", x=0, y=0, width=1920, height=1080)]
        sys_be = _FakeWindowsSystem(mons)

        def fake_pack_factory(entry: dict, sprite_dir: Path) -> WindowsSpritePack:
            return WindowsSpritePack(entry, sprite_dir, image_converter=lambda im: SimpleNamespace(width=lambda: im.width, height=lambda: im.height))

        with tempfile.TemporaryDirectory() as tmp:
            index_path = build_synthetic_index(Path(tmp) / "synth_index")
            idx = PokemonIndex(index_path)
            pikachu = idx.resolve("pikachu")
            assert pikachu is not None

            ipc_file = Path(tmp) / "ipc.json"
            pid_file = Path(tmp) / "pokepet.pid"
            state_file = Path(tmp) / "last_state.json"
            with (
                patch("pokepet.platform.windows.engine.STATE_FILE", state_file),
                patch("pokepet.platform.windows.engine.pid_path", return_value=pid_file),
                patch("pokepet.ipc.ipc_info_path", return_value=ipc_file),
            ):
                overlay = WindowsPokepetOverlay(
                    index=idx,
                    initial_entries=[pikachu],
                    scale=2.0,
                    shuffle_minutes=2.0,
                    shiny_rate=0.25,
                    walk_on_windows=parsed_on.windows,
                    screen_jumps=parsed_on.screen_jumps,
                    free_flight=parsed_on.free_flight,
                    real_scale=parsed_on.real_scale,
                    shiny_sound=parsed_on.shiny_sound,
                    shiny_notify=parsed_on.shiny_notify,
                    shadows=parsed_on.shadows,
                    pokeball_fx=parsed_on.pokeball_fx,
                    type_particles=parsed_on.type_particles,
                    mega_legendary_aura=parsed_on.mega_legendary_aura,
                    music_dance=parsed_on.music_dance,
                    cursor_reaction=parsed_on.cursor_reaction,
                    cursor_fade=parsed_on.cursor_fade,
                    auto_pause_fullscreen=parsed_on.auto_pause_fullscreen,
                    night_tint=parsed_on.night_tint,
                    day_night_cycle=parsed_on.day_night_cycle,
                    evolution_enabled=parsed_on.evolution_enabled,
                    wild_encounters=parsed_on.wild_encounters,
                    falling_berries=parsed_on.falling_berries,
                    config=PokepetConfig(shiny_sound=False, shiny_notify=False),
                    db=None,
                    qt_app=None,
                    system_backend=sys_be,
                    window_factory=_FakeOverlayWindow,
                    pack_factory=fake_pack_factory,
                )
                try:
                    st = send_ipc_tcp({"cmd": "status"}, info_path=ipc_file)
                    assert st is not None and st["ok"]
                    for key, _flag, _aliases, _help in TOGGLE_SPECS:
                        self.assertTrue(st[key], f"Status missing or False for {key}")
                    self.assertEqual(st["shiny_rate"], 0.25)
                    self.assertEqual(st["monitors"][0]["scale"], 1.0)

                    # Even when paused, expired interactive mode MUST restore click-through on tick
                    overlay.set_paused(True)
                    overlay.enter_interactive_mode("pet", duration_s=1.0)
                    self.assertTrue(all(not w.click_through for w in overlay.windows))
                    overlay._interactive_until = 0.0
                    overlay._on_tick()
                    self.assertIsNone(overlay.interactive_mode)
                    self.assertTrue(all(w.click_through for w in overlay.windows))
                finally:
                    overlay.shutdown()

    def test_scaled_pixmap_cache_lru_and_shadow_conversion(self) -> None:
        calls = 0

        def fake_scale(src: object, s: float) -> tuple[int, float]:
            nonlocal calls
            calls += 1
            return (id(src), s)

        cache = ScaledPixmapCache(max_entries=16, scaler=fake_scale)
        objs = [object() for _ in range(25)]
        for obj in objs:
            cache.get_scaled(obj, 2.0)
        self.assertEqual(len(cache), 16)
        self.assertEqual(calls, 25)
        # 1.0x pass-through does not allocate
        self.assertIs(cache.get_scaled(objs[0], 1.0), objs[0])
        # Fractional DPI (125% / 150%) scales in a single pass with scale * dpr
        scaled_dpi = cache.get_scaled(objs[0], 2.0, dpr=1.25)
        self.assertEqual(scaled_dpi, (id(objs[0]), 2.5))
        self.assertEqual(cache.purge(), 16)
        self.assertEqual(len(cache), 0)

        # Native shadow tile conversion + white center offset
        tile = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        tile.putpixel((10, 12), (255, 255, 255, 255))
        tile.putpixel((9, 12), (0, 255, 0, 255))
        sh_img, offset = convert_shadow_pil(tile, shadow_size=1)
        self.assertIsNotNone(sh_img)
        self.assertEqual(offset, (2.0, 4.0))

    def test_system_helpers_fullscreen_battery_cpu_toast_and_menu_filter(self) -> None:
        # QUNS_BUSY alone must NOT return True because Windows triggers it for Pokepet's own overlay
        self.assertFalse(evaluate_fullscreen_state(QUNS_BUSY))
        self.assertFalse(evaluate_fullscreen_state(QUNS_BUSY, (148, 156, 1277, 791), (0, 0, 1920, 1080), "CASCADIA_HOSTING_WINDOW_CLASS"))
        self.assertTrue(evaluate_fullscreen_state(QUNS_BUSY, (0, 0, 1920, 1080), (0, 0, 1920, 1080), "BorderlessGame"))
        self.assertTrue(evaluate_fullscreen_state(QUNS_RUNNING_D3D_FULL_SCREEN))
        self.assertTrue(evaluate_fullscreen_state(QUNS_PRESENTATION_MODE))
        self.assertFalse(evaluate_fullscreen_state(QUNS_ACCEPTS_NOTIFICATIONS, (100, 100, 700, 500), (0, 0, 1920, 1080), "Notepad"))
        self.assertTrue(evaluate_fullscreen_state(QUNS_ACCEPTS_NOTIFICATIONS, (0, 0, 1920, 1080), (0, 0, 1920, 1080), "BorderlessGame"))
        # Maximized framed window on a monitor without taskbar must NOT be mistaken for fullscreen
        self.assertFalse(
            evaluate_fullscreen_state(
                QUNS_ACCEPTS_NOTIFICATIONS,
                (-1927, -7, -377, 967),
                (-1920, 0, -384, 960),
                "MozillaWindowClass",
                fg_is_maximized_framed=True,
            )
        )
        self.assertFalse(evaluate_fullscreen_state(QUNS_ACCEPTS_NOTIFICATIONS, (0, 0, 1920, 1080), (0, 0, 1920, 1080), "Progman"))

        bat_discharging = parse_system_power_status(ac_line_status=0, battery_flag=1, battery_life_percent=42)
        self.assertTrue(bat_discharging.has_battery)
        self.assertFalse(bat_discharging.on_ac)
        self.assertEqual(bat_discharging.capacity, 42)

        bat_charging = parse_system_power_status(ac_line_status=1, battery_flag=9, battery_life_percent=80)
        self.assertTrue(bat_charging.has_battery)
        self.assertTrue(bat_charging.on_ac)
        self.assertTrue(bat_charging.charging)

        desktop = parse_system_power_status(ac_line_status=1, battery_flag=128, battery_life_percent=255)
        self.assertFalse(desktop.has_battery)
        self.assertTrue(desktop.on_ac)

        self.assertAlmostEqual(compute_cpu_pct_from_times(100, 200, 100, 150, 300, 200), 75.0, places=2)

        ps = build_powershell_toast_script("Shiny <Pikachu>!", "Apparu & brillant", icon_path=Path("C:/tmp/pika.png"))
        self.assertIn("ToastNotificationManager", ps)
        self.assertIn("&lt;Pikachu&gt;", ps)
        self.assertIn("&amp;", ps)
        self.assertIn("file:///C:/tmp/pika.png", ps)

        items = ["#0006 Dracaufeu / Charizard [Feu/Vol]", "#0133 Évoli / Eevee [Normal]", "#0025 Pikachu [Électrik]"]
        self.assertEqual(len(filter_menu_items(items, "evoli")), 1)
        self.assertEqual(len(filter_menu_items(items, "dracaufeu feu")), 1)

    def test_windows_overlay_engine_ipc_and_features_with_mocks(self) -> None:
        mons = [
            MonitorInfo(name="DISPLAY1", x=0, y=0, width=1920, height=1080, hypr_scale=1.0),
            MonitorInfo(name="DISPLAY2", x=1920, y=0, width=2560, height=1440, hypr_scale=1.25),
        ]
        sys_be = _FakeWindowsSystem(mons)

        def fake_pack_factory(entry: dict, sprite_dir: Path) -> WindowsSpritePack:
            return WindowsSpritePack(entry, sprite_dir, image_converter=lambda im: SimpleNamespace(width=lambda: im.width, height=lambda: im.height))

        with tempfile.TemporaryDirectory() as tmp:
            index_path = build_synthetic_index(Path(tmp) / "synth_index")
            idx = PokemonIndex(index_path)
            pikachu = idx.resolve("pikachu")
            self.assertIsNotNone(pikachu)
            assert pikachu is not None

            ipc_file = Path(tmp) / "ipc.json"
            pid_file = Path(tmp) / "pokepet.pid"
            state_file = Path(tmp) / "last_state.json"

            with (
                patch("pokepet.platform.windows.engine.STATE_FILE", state_file),
                patch("pokepet.platform.windows.engine.pid_path", return_value=pid_file),
                patch("pokepet.ipc.ipc_info_path", return_value=ipc_file),
            ):
                overlay = WindowsPokepetOverlay(
                    index=idx,
                    initial_entries=[pikachu],
                    scale=2.0,
                    shuffle_minutes=2.0,
                    config=PokepetConfig(shiny_sound=False, shiny_notify=False),
                    db=None,
                    qt_app=None,
                    system_backend=sys_be,
                    window_factory=_FakeOverlayWindow,
                    pack_factory=fake_pack_factory,
                )
                try:
                    self.assertEqual(len(overlay.windows), 2)
                    self.assertEqual(len(overlay.pets), 1)
                    self.assertIsNotNone(overlay._ipc_server)

                    # Roundtrip over real authenticated TCP loopback IPC
                    st = send_ipc_tcp({"cmd": "status"}, info_path=ipc_file)
                    self.assertIsNotNone(st)
                    assert st is not None
                    self.assertTrue(st["ok"])
                    self.assertEqual(st["backend"], "windows-win32")
                    self.assertEqual(st["monitor_count"], 2)
                    self.assertEqual(len(st["pets"]), 1)

                    # Stealth mode toggles WDA_EXCLUDEFROMCAPTURE on windows
                    st_stealth = send_ipc_tcp({"cmd": "stealth", "mode": "on"}, info_path=ipc_file)
                    self.assertTrue(st_stealth and st_stealth["excluded_from_capture"])
                    self.assertTrue(all(w.stealth_excluded for w in overlay.windows))

                    # Interactive 5s grab removes WS_EX_TRANSPARENT, then release restores click-through
                    send_ipc_tcp({"cmd": "grab", "duration": 5.0}, info_path=ipc_file)
                    self.assertTrue(all(not w.click_through for w in overlay.windows))
                    overlay.on_interactive_press(100.0, 100.0)
                    overlay.on_interactive_release(150.0, 120.0)
                    self.assertTrue(all(w.click_through for w in overlay.windows))

                    # Wild + catch + berry + egg + attack
                    self.assertTrue(send_ipc_tcp({"cmd": "attack"}, info_path=ipc_file)["ok"])
                    self.assertTrue(send_ipc_tcp({"cmd": "wild"}, info_path=ipc_file)["ok"])
                    self.assertTrue(any(p.is_wild for p in overlay.pets))
                    self.assertTrue(send_ipc_tcp({"cmd": "catch"}, info_path=ipc_file)["ok"])
                    self.assertTrue(send_ipc_tcp({"cmd": "berry"}, info_path=ipc_file)["ok"])
                    self.assertTrue(send_ipc_tcp({"cmd": "egg", "seconds": 10}, info_path=ipc_file)["ok"])

                    # Verify shared bbox includes wild label cleanly
                    wild_pet = next(p for p in overlay.pets if p.is_wild)
                    bbox = compute_pet_global_bbox(wild_pet, wild_pet.world_pose(overlay.track), 48, 48, show_labels=False, monitors=mons)
                    self.assertGreater(bbox[2] - bbox[0], 48.0)
                finally:
                    overlay.shutdown()
                    self.assertFalse(ipc_file.exists())

    def test_windows_autostart_vbs_creation_and_removal_via_backend_and_cli(self) -> None:
        vbs = build_windows_autostart_vbs(
            command=["--count", "10", "--shuffle", "2", "--sound"],
            pythonw_exe=r"C:\Users\Max\pokepet\.venv\Scripts\python.exe",
        )
        self.assertIn("pythonw.exe", vbs)
        self.assertIn("-m pokepet.engine", vbs)
        self.assertIn("--count 10 --shuffle 2 --sound", vbs)
        self.assertIn(", 0, False", vbs)

        with tempfile.TemporaryDirectory() as tmp:
            roaming = Path(tmp) / "Roaming"
            win_env = {"APPDATA": str(roaming), "LOCALAPPDATA": str(Path(tmp) / "Local")}
            with (
                patch.object(sys, "platform", "win32"),
                patch.dict(os.environ, win_env, clear=False),
            ):
                clear_backend_cache()
                be = WindowsSystemBackend()
                self.assertFalse(be.autostart_status()["enabled"])

                rc_en = cli_main(["autostart", "enable", "--count", "10", "--shuffle", "2", "--sound"])
                self.assertEqual(rc_en, 0)
                st = be.autostart_status()
                self.assertTrue(st["enabled"])
                self.assertEqual(st["method"], "startup-vbs")
                vbs_path = Path(st["path"])
                self.assertEqual(
                    vbs_path,
                    roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "pokepet.vbs",
                )
                content = vbs_path.read_text(encoding="utf-8")
                self.assertIn("pythonw.exe", content)
                self.assertIn("--count 10", content)
                self.assertIn("--shuffle 2.0", content)
                self.assertIn("--sound", content)

                rc_st = cli_main(["autostart", "status"])
                self.assertEqual(rc_st, 0)

                rc_dis = cli_main(["autostart", "disable"])
                self.assertEqual(rc_dis, 0)
                self.assertFalse(vbs_path.exists())
                self.assertFalse(be.autostart_status()["enabled"])

    def test_pyproject_toml_windows_extras_and_entrypoints(self) -> None:
        pyproject_path = ROOT_DIR / "pyproject.toml"
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        proj = data["project"]

        self.assertEqual(proj["scripts"]["pokepet"], "pokepet.cli:main")
        self.assertEqual(proj["gui-scripts"]["pokepetw"], "pokepet.cli:main_gui")
        self.assertEqual(proj["license"], "MIT")
        self.assertEqual(proj["license-files"], ["LICENSE"])

        win_extras = proj["optional-dependencies"]["windows"]
        self.assertTrue(any(dep.startswith("PySide6") for dep in win_extras))
        self.assertTrue(any(dep.startswith("Pillow") for dep in win_extras))
        self.assertTrue(any(dep.startswith("psutil") for dep in win_extras))

        dev_extras = proj["optional-dependencies"]["dev"]
        self.assertTrue(any(dep.startswith("pytest") for dep in dev_extras))

        # Linux-only GTK/Cairo dependencies must not break Windows pip install
        base_deps = proj["dependencies"]
        for dep in base_deps:
            if dep.startswith(("pycairo", "PyGObject")):
                self.assertIn("win32", dep)

    def test_powershell_install_and_uninstall_scripts_validity(self) -> None:
        install_ps1 = ROOT_DIR / "install.ps1"
        uninstall_ps1 = ROOT_DIR / "uninstall.ps1"
        self.assertTrue(install_ps1.is_file())
        self.assertTrue(uninstall_ps1.is_file())

        inst_txt = install_ps1.read_text(encoding="utf-8")
        uninst_txt = uninstall_ps1.read_text(encoding="utf-8")

        for label, txt in (("install.ps1", inst_txt), ("uninstall.ps1", uninst_txt)):
            self.assertIn("Set-StrictMode -Version Latest", txt, label)
            self.assertEqual(txt.count("{"), txt.count("}"), f"Unbalanced braces in {label}")
            self.assertEqual(txt.count("("), txt.count(")"), f"Unbalanced parens in {label}")

        # Required install.ps1 features
        self.assertIn("[switch]$Autostart", inst_txt)
        self.assertIn("pip install -e \".[windows]\"", inst_txt)
        self.assertIn("PMDCollab/SpriteCollab.git", inst_txt)
        self.assertIn("sparse-checkout", inst_txt)
        self.assertIn("LOCALAPPDATA", inst_txt)
        self.assertIn("build_index.py", inst_txt)
        self.assertIn("SetEnvironmentVariable(\"Path\"", inst_txt)
        self.assertIn("autostart", inst_txt)
        self.assertIn("config.toml", inst_txt)
        self.assertIn("@'", inst_txt)
        self.assertIn("| & $VenvPython -", inst_txt)
        self.assertNotIn("-c $CfgScript", inst_txt)
        self.assertIn("count = {count_val}", inst_txt)
        self.assertIn("shuffle_minutes = {shuffle_val}", inst_txt)
        self.assertIn("shiny_sound = {sound_toml}", inst_txt)

        # Required uninstall.ps1 features
        self.assertIn("[switch]$PurgeData", uninst_txt)
        self.assertIn("pokepet.vbs", uninst_txt)
        self.assertIn("SetEnvironmentVariable(\"Path\"", uninst_txt)
        self.assertIn(".venv", uninst_txt)


if __name__ == "__main__":
    unittest.main()
