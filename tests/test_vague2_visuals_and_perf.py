"""Permanent Vague 2 tests: shadows (#79/#83), corner turns (#84), sleep transitions (#85),
Z-order (#86), tint (#87), Ghost fade (#90), LRU cache (#91), event-driven redraw (#92),
memory/cache stability (#94), and fractional scaling (#103)."""

from __future__ import annotations

import gc
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    import cairo
except ImportError:
    cairo = None  # type: ignore[assignment]

from pokepet.index import PokemonIndex
from tests.synthetic_index import create_synthetic_pokemon_index
from pokepet.physics import (
    EDGE_BOTTOM,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_TOP,
    MonitorInfo,
    PerimeterTrack,
    PokemonPet,
)
from pokepet.render import ScaledSurfaceCache, SpritePack, parse_hex_tint


class FakeDrawingArea:
    def __init__(self) -> None:
        self.area_calls: list[tuple[int, int, int, int]] = []
        self.full_calls: int = 0

    def queue_draw_area(self, x: int, y: int, w: int, h: int) -> None:
        self.area_calls.append((x, y, w, h))

    def queue_draw(self) -> None:
        self.full_calls += 1


@unittest.skipUnless(cairo is not None, "Cairo/GTK3 tests run on Linux")
class TestVague2VisualsAndPerf(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_native_shadow_loading_and_offset(self) -> None:
        pika = self.idx.resolve("pikachu")
        self.assertIsNotNone(pika)
        pack = SpritePack(pika, self.idx.sprite_dir(pika))
        walk = pack.get_anim("Walk")
        self.assertIsNotNone(walk)
        assert walk is not None
        # Pikachu has Walk-Shadow.png in SpriteCollab
        self.assertTrue(any(s is not None for s in walk.shadow_right))
        self.assertEqual(len(walk.shadow_offset_right), len(walk.frames_right))

    def test_smooth_corner_turn_interpolation(self) -> None:
        pika = self.idx.resolve("pikachu")
        pack = SpritePack(pika, self.idx.sprite_dir(pika))
        pet = PokemonPet(pack, s=100.0, scale=2.0)
        pet.sync_edge(EDGE_BOTTOM)
        self.assertFalse(pet.is_turning_corner())
        self.assertAlmostEqual(pet.current_render_angle_deg(EDGE_BOTTOM), 0.0)

        changed = pet.sync_edge(EDGE_RIGHT)
        self.assertTrue(changed)
        self.assertTrue(pet.is_turning_corner())
        # Mid-turn angle must lie strictly between 0 and -90
        pet.update(0.075, 4000.0, closed=True)
        mid_ang = pet.current_render_angle_deg(EDGE_RIGHT)
        self.assertLess(mid_ang, -5.0)
        self.assertGreater(mid_ang, -85.0)

        # After 0.15s total, turn completes at -90 deg
        pet.update(0.10, 4000.0, closed=True)
        self.assertFalse(pet.is_turning_corner())
        self.assertAlmostEqual(pet.current_render_angle_deg(EDGE_RIGHT), -90.0)

    def test_sleep_transitions_eventsleep_and_wake(self) -> None:
        pika = self.idx.resolve("pikachu")
        pack = SpritePack(pika, self.idx.sprite_dir(pika))
        pet = PokemonPet(pack, s=100.0, scale=2.0)
        pet.enter_sleep()
        if "EventSleep" in pack.metas:
            self.assertEqual(pet.state, PokemonPet.STATE_SLEEP_ENTER)
            # Advance until it reaches STATE_SLEEP
            for _ in range(120):
                pet.update(0.05, 4000.0, closed=True)
                if pet.state == PokemonPet.STATE_SLEEP:
                    break
            self.assertEqual(pet.state, PokemonPet.STATE_SLEEP)
        else:
            self.assertEqual(pet.state, PokemonPet.STATE_SLEEP)

        pet._begin_wake_or_next("walk")
        if "Wake" in pack.metas:
            self.assertEqual(pet.state, PokemonPet.STATE_WAKE)
        else:
            self.assertEqual(pet.state, PokemonPet.STATE_WALK)

    def test_z_order_and_ghost_translucency(self) -> None:
        gengar = self.idx.resolve("gengar")
        pika = self.idx.resolve("pikachu")
        self.assertIsNotNone(gengar)
        self.assertIsNotNone(pika)
        p1 = PokemonPet(SpritePack(pika, self.idx.sprite_dir(pika)), s=10.0, scale=2.0)
        p2 = PokemonPet(SpritePack(gengar, self.idx.sprite_dir(gengar)), s=20.0, scale=2.0)
        self.assertLess(p1.z_order, p2.z_order)
        self.assertTrue(p2.is_ghost)
        self.assertFalse(p1.is_ghost)

        p2.trigger_attack()
        self.assertGreater(p2.ghost_fade_remaining_s, 0.0)
        self.assertLess(p2.effective_alpha(1.0), 0.7)
        self.assertAlmostEqual(p1.effective_alpha(0.8), 0.8)

    def test_parse_hex_tint(self) -> None:
        rgb = parse_hex_tint("#ff8000")
        self.assertIsNotNone(rgb)
        assert rgb is not None
        self.assertAlmostEqual(rgb[0], 1.0)
        self.assertAlmostEqual(rgb[1], 128 / 255.0, places=3)
        self.assertAlmostEqual(rgb[2], 0.0)
        self.assertIsNone(parse_hex_tint(""))
        self.assertIsNone(parse_hex_tint("invalid"))

    def test_scaled_surface_lru_cache_bound(self) -> None:
        cache = ScaledSurfaceCache(max_entries=16)
        surfs = [cairo.ImageSurface(cairo.FORMAT_ARGB32, 8, 8) for _ in range(30)]
        for s in surfs:
            scaled = cache.get_scaled(s, 2.0)
            self.assertEqual(scaled.get_width(), 16)
            self.assertEqual(scaled.get_height(), 16)
        self.assertLessEqual(len(cache), 16)
        purged = cache.purge()
        self.assertEqual(purged, 16)
        self.assertEqual(len(cache), 0)

    def test_event_driven_redraw_skips_idle_monitor(self) -> None:
        from pokepet.render import MonitorOverlayWindow

        class DummyWin:
            _global_to_local_rect = MonitorOverlayWindow._global_to_local_rect
            queue_dirty_redraw = MonitorOverlayWindow.queue_dirty_redraw

        win = DummyWin()
        win.monitor = MonitorInfo(name="HDMI-A-2", x=1920, y=0, width=1920, height=1080)
        win.surface_width = 1920
        win.surface_height = 1080
        win.coord_scale_x = 1.0
        win.coord_scale_y = 1.0
        win._last_pet_rects = {}
        win._debug_dirty_rects = []
        win.redraw_area_calls = 0
        win.drawing_area = FakeDrawingArea()
        win.engine = type("E", (), {"debug_overlay": False})()

        # Pet strictly on monitor 1 (x=100..200) -> monitor 2 gets 0 redraws
        win.queue_dirty_redraw([(1, (100.0, 900.0, 200.0, 1080.0), True)])
        self.assertEqual(win.redraw_area_calls, 0)

        # Pet enters monitor 2 -> 1 redraw
        win.queue_dirty_redraw([(1, (2000.0, 900.0, 2100.0, 1080.0), True)])
        self.assertEqual(win.redraw_area_calls, 1)

        # Same rect AND is_dirty=False -> 0 additional redraws (#92)
        win.queue_dirty_redraw([(1, (2000.0, 900.0, 2100.0, 1080.0), False)])
        self.assertEqual(win.redraw_area_calls, 1)

        # Same rect AND is_dirty=True (frame changed) -> redraws
        win.queue_dirty_redraw([(1, (2000.0, 900.0, 2100.0, 1080.0), True)])
        self.assertGreater(win.redraw_area_calls, 1)

    def test_memory_and_cache_stability_across_shuffle_cycles(self) -> None:
        """Verify pack_cache & scaled_cache remain strictly bounded over 20 shuffle cycles (#94)."""
        pack_cache: dict[str, SpritePack] = {}
        scaled_cache = ScaledSurfaceCache(max_entries=64)

        for _ in range(20):
            picked = self.idx.pick_random(3, complete_only=True, shiny_rate=0.1)
            active_ids = set()
            for entry in picked:
                eid = entry["id"]
                active_ids.add(eid)
                if eid not in pack_cache:
                    pack_cache[eid] = SpritePack(entry, self.idx.sprite_dir(entry))
                walk = pack_cache[eid].get_anim("Walk")
                if walk and walk.frames_right:
                    scaled_cache.get_scaled(walk.frames_right[0], 2.0)
            # Prune stale packs as engine._prune_unused_packs() does
            for k in [k for k in pack_cache if k not in active_ids]:
                del pack_cache[k]
            scaled_cache.purge()
            gc.collect()
            self.assertLessEqual(len(pack_cache), 3)
            self.assertEqual(len(scaled_cache), 0)

    def test_fractional_scale_coordinate_mapping(self) -> None:
        from pokepet.render import MonitorOverlayWindow

        class DummyWin:
            _global_to_local_rect = MonitorOverlayWindow._global_to_local_rect

        win = DummyWin()
        win.monitor = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1200, hypr_scale=1.25)
        win.surface_width = 2400
        win.surface_height = 1500
        win.coord_scale_x = 2400 / 1920.0
        win.coord_scale_y = 1500 / 1200.0
        rect = win._global_to_local_rect(100.0, 100.0, 200.0, 200.0)
        self.assertEqual(rect, (125, 125, 125, 125))


if __name__ == "__main__":
    unittest.main()
