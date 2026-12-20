"""Permanent Vague 4 tests: cursor tracking/dodge (#16/#22/#28), grab/throw bounces (#19),
peek-a-boo (#21), corner guardians (#27), caress/joy (#18), stealth (#24), and Zen mode (#59)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet.index import PokemonIndex
from pokepet.interactions import (
    CursorState,
    CursorTracker,
    ThrowBody,
    away_facing_on_edge,
    compute_corner_positions,
    detect_screencast_active,
    step_throw_body,
)
from pokepet.physics import MonitorInfo, PerimeterTrack, PokemonPet
from pokepet.platform.linux.render import _CAIRO_AVAILABLE
from pokepet.platform.windows.render import WindowsSpritePack
from pokepet.render import SpritePack
from tests.synthetic_index import create_synthetic_pokemon_index


def _make_sprite_pack(entry: dict, sprite_dir):
    if _CAIRO_AVAILABLE:
        return SpritePack(entry, sprite_dir)
    return WindowsSpritePack(entry, sprite_dir, image_converter=lambda im: im)


class TestVague4Interactions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_cursor_fast_approach_dodge(self) -> None:
        ct = CursorTracker()
        ct.state = CursorState(x=100.0, y=500.0, vx=600.0, vy=0.0, speed=600.0, valid=True, updated_at=1.0)
        # Moving right toward pet at x=180, y=500 -> approaching fast
        self.assertTrue(ct.is_approaching_fast(180.0, 500.0))
        # Pet behind cursor at x=20 -> not approaching
        self.assertFalse(ct.is_approaching_fast(20.0, 500.0))
        # Pet far away -> not approaching
        self.assertFalse(ct.is_approaching_fast(500.0, 500.0))

    def test_throw_body_edge_bounces_and_settle(self) -> None:
        tb = ThrowBody(gx=1890.0, gy=500.0, vx=450.0, vy=-100.0, bounces_left=3)
        bounced_x = False
        settled = False
        for _ in range(250):
            if step_throw_body(tb, 0.02, 24.0, 1896.0, 48.0, 1080.0):
                settled = True
                break
            if tb.vx < 0:
                bounced_x = True
        self.assertTrue(bounced_x)
        self.assertTrue(settled)
        self.assertAlmostEqual(tb.gy, 1080.0, delta=2.0)

    def test_corner_guardians_positions(self) -> None:
        mons = [MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)]
        track = PerimeterTrack(mons)
        corners = compute_corner_positions(track)
        self.assertGreaterEqual(len(corners), 4)

        pika = self.idx.resolve("pikachu")
        pet = PokemonPet(_make_sprite_pack(pika, self.idx.sprite_dir(pika)), s=corners[0], scale=2.0)
        pet.corner_guardian = True
        pet.update(0.05, track.total_length, closed=True)
        self.assertIn(pet.state, (PokemonPet.STATE_SLEEP_ENTER, PokemonPet.STATE_SLEEP, PokemonPet.STATE_IDLE))

    def test_caress_joy_peek_and_cursor_fade(self) -> None:
        pika = self.idx.resolve("pikachu")
        pet = PokemonPet(_make_sprite_pack(pika, self.idx.sprite_dir(pika)), s=100.0, scale=2.0)
        pet.trigger_joy()
        self.assertGreaterEqual(len(pet.heart_particles), 5)
        self.assertEqual(pet.emotion_bubble.kind, "heart")

        pet.trigger_peek(1.0)
        self.assertGreater(pet.peek_remaining_s, 0.0)
        pet.update(0.1, 4000.0, closed=True)
        self.assertGreater(pet.y_offset_px, 0.0)

        pet.cursor_fade_mult = 0.25
        self.assertAlmostEqual(pet.effective_alpha(1.0), 0.25)

    def test_away_facing_on_all_perimeter_edges(self) -> None:
        self.assertEqual(away_facing_on_edge("BOTTOM", 500.0, 1080.0, 400.0, 1050.0), 1)
        self.assertEqual(away_facing_on_edge("TOP", 500.0, 0.0, 400.0, 20.0), -1)
        self.assertEqual(away_facing_on_edge("RIGHT", 1920.0, 300.0, 1880.0, 450.0), 1)
        self.assertEqual(away_facing_on_edge("LEFT", 0.0, 600.0, 20.0, 450.0), 1)

    def test_detect_screencast_runs_safely(self) -> None:
        val = detect_screencast_active()
        self.assertIsInstance(val, bool)


if __name__ == "__main__":
    unittest.main()
