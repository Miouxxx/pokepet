"""Permanent Vague 3 tests: window physics (#1-#3), free flight (#4), day/night (#6),
emotion bubbles (#7/#8), Pokédex speed (#9) & real scale (#10), Poké Ball FX (#11),
type attack particles (#12), mini-battle/Duel states (#13/#14), and dust (#15)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet.behaviors import (
    FreeBodyState,
    day_night_sleep_weight,
    emit_attack_particles,
    emit_dust_burst,
    find_landing_surface,
    is_flying_or_levitating,
    is_night_time,
    launch_parabolic_jump,
    pokedex_real_scale_factor,
    pokedex_speed_factor,
    start_free_flight,
    start_gravity_fall,
    step_free_bodies,
)
from pokepet.hypr import WindowRect, filter_walkable_windows, parse_hyprland_clients
from pokepet.index import PokemonIndex
from pokepet.physics import MonitorInfo, PerimeterTrack, PokemonPet
from pokepet.platform.linux.render import _CAIRO_AVAILABLE
from pokepet.platform.windows.render import WindowsSpritePack
from pokepet.render import SpritePack
from tests.synthetic_index import create_synthetic_pokemon_index


def _make_sprite_pack(entry: dict, sprite_dir: Path):
    if _CAIRO_AVAILABLE:
        return SpritePack(entry, sprite_dir)
    return WindowsSpritePack(entry, sprite_dir, image_converter=lambda im: im)


class TestVague3Behaviors(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_pokedex_speed_and_real_scale(self) -> None:
        self.assertGreater(pokedex_speed_factor(160), pokedex_speed_factor(30))
        self.assertGreaterEqual(pokedex_speed_factor(5), 0.68)
        self.assertLessEqual(pokedex_speed_factor(255), 1.50)

        self.assertGreater(pokedex_real_scale_factor(14.5), pokedex_real_scale_factor(0.1))
        self.assertGreaterEqual(pokedex_real_scale_factor(0.1), 0.70)
        self.assertLessEqual(pokedex_real_scale_factor(20.0), 1.50)

    def test_day_night_rhythm(self) -> None:
        self.assertTrue(is_night_time(23))
        self.assertTrue(is_night_time(2))
        self.assertFalse(is_night_time(14))
        night_w = day_night_sleep_weight(23)
        day_w = day_night_sleep_weight(14)
        self.assertGreater(night_w, day_w)
        # Moderate night sleep bonus so Pokémon remain active even late at night
        self.assertLessEqual(night_w, 1.6)

    def test_flying_or_levitating_detection(self) -> None:
        charizard = self.idx.resolve("charizard")
        gengar = self.idx.resolve("gengar")
        snorlax = self.idx.resolve("snorlax")
        self.assertIsNotNone(charizard)
        self.assertIsNotNone(gengar)
        self.assertIsNotNone(snorlax)
        self.assertTrue(is_flying_or_levitating(charizard))
        self.assertTrue(is_flying_or_levitating(gengar))
        self.assertFalse(is_flying_or_levitating(snorlax))

    def test_parabolic_jump_and_window_landing(self) -> None:
        mons = [MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)]
        track = PerimeterTrack(mons)
        floating_win = WindowRect(
            "0x1", "term", "kitty", x=300, y=400, width=600, height=400, workspace_id=1, monitor_id=0, floating=True
        )
        tiling_win = WindowRect(
            "0x2", "tiled", "kitty", x=300, y=400, width=600, height=400, workspace_id=1, monitor_id=0, floating=False
        )

        fb = launch_parabolic_jump(500.0, 1080.0, 500.0, 400.0, flight_time=0.6)
        self.assertEqual(fb.mode, "air")
        self.assertLess(fb.vy, -190.0)

        # Falling across y=400 within a valid floating window x=[300, 900] lands on window
        surf, y_land, obj = find_landing_surface(500.0, 396.0, 404.0, [floating_win], track)
        self.assertEqual(surf, "window")
        self.assertEqual(y_land, 400.0)
        self.assertIs(obj, floating_win)

        # Tiling window (floating=False) must be ignored when falling
        surf_t, _, obj_t = find_landing_surface(500.0, 396.0, 404.0, [tiling_win], track)
        self.assertEqual(surf_t, "none")
        self.assertIsNone(obj_t)

        # Falling to floor when window is gone lands on floor
        fb_fall = start_gravity_fall(500.0, 400.0)
        self.assertEqual(fb_fall.mode, "air")
        surf2, y_land2, _ = find_landing_surface(500.0, 1070.0, 1085.0, [], track)
        self.assertEqual(surf2, "floor")
        self.assertEqual(y_land2, 1080.0)

    def test_windows_filter_ignores_tiling_and_quasi_fullscreen(self) -> None:
        mons = [MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)]
        raw_clients = [
            # Tiling window (floating=False) -> ignored
            {"address": "0x1", "mapped": True, "hidden": False, "floating": False, "fullscreen": False, "workspace": {"id": 1}, "at": [200, 200], "size": [600, 400]},
            # Fullscreen floating -> ignored
            {"address": "0x2", "mapped": True, "hidden": False, "floating": True, "fullscreen": True, "workspace": {"id": 1}, "at": [0, 0], "size": [1920, 1080]},
            # Quasi-fullscreen width (>= 85% of 1920 = 1632) -> ignored
            {"address": "0x3", "mapped": True, "hidden": False, "floating": True, "fullscreen": False, "workspace": {"id": 1}, "at": [100, 200], "size": [1650, 500]},
            # Quasi-fullscreen height (>= 85% of 1080 = 918) -> ignored
            {"address": "0x4", "mapped": True, "hidden": False, "floating": True, "fullscreen": False, "workspace": {"id": 1}, "at": [300, 100], "size": [600, 920]},
            # Top edge too close to screen top (y < 48) -> ignored
            {"address": "0x5", "mapped": True, "hidden": False, "floating": True, "fullscreen": False, "workspace": {"id": 1}, "at": [300, 20], "size": [500, 350]},
            # Narrow popup (< 120 px) -> ignored
            {"address": "0x6", "mapped": True, "hidden": False, "floating": True, "fullscreen": False, "workspace": {"id": 1}, "at": [300, 300], "size": [100, 200]},
            # Valid floating window -> kept!
            {"address": "0x7", "mapped": True, "hidden": False, "floating": True, "fullscreen": False, "workspace": {"id": 1}, "at": [400, 320], "size": [640, 420]},
        ]
        parsed = parse_hyprland_clients(raw_clients, active_workspaces={1})
        self.assertEqual(len(parsed), 7)

        filtered = filter_walkable_windows(parsed, monitors=mons, floating_only=True)
        self.assertEqual([w.address for w in filtered], ["0x7"])

    def test_default_mode_keeps_pets_strictly_on_perimeter(self) -> None:
        mons = [MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)]
        track = PerimeterTrack(mons)
        pika_e = self.idx.resolve("pikachu")
        zard_e = self.idx.resolve("charizard")
        # Place one pet on bottom edge (s=500) and one on top edge (s=1920+1080+500)
        pet_bottom = PokemonPet(_make_sprite_pack(pika_e, self.idx.sprite_dir(pika_e)), s=500.0, scale=2.0)
        pet_top = PokemonPet(_make_sprite_pack(zard_e, self.idx.sprite_dir(zard_e)), s=3500.0, scale=2.0)
        pet_bottom.enter_walk(facing=1)
        pet_top.enter_walk(facing=1)
        self.assertEqual(track.pose_at(pet_bottom.s).edge, "BOTTOM")
        self.assertEqual(track.pose_at(pet_top.s).edge, "TOP")

        windows = [
            WindowRect("0x1", "tiled", "kitty", x=0, y=30, width=1920, height=1050, workspace_id=1, monitor_id=0, floating=False),
            WindowRect("0x2", "float", "pavucontrol", x=300, y=350, width=600, height=400, workspace_id=1, monitor_id=0, floating=True),
        ]

        # Default mode: walk_on_windows=False, screen_jumps=False, free_flight=False
        for _ in range(500):
            step_free_bodies([pet_bottom, pet_top], 0.5, track, windows)
            self.assertIsNone(pet_bottom.free_body)
            self.assertIsNone(pet_top.free_body)

        # Even if a stale detached body existed, default mode snaps it cleanly back to perimeter
        pet_bottom.free_body = FreeBodyState(mode="window", gx=500.0, gy=350.0, window_addr="0x2")
        step_free_bodies([pet_bottom], 0.05, track, windows)
        self.assertIsNone(pet_bottom.free_body)

        # Discreet hop reaction (workspace switch / dodge) stays anchored on perimeter
        pet_bottom.trigger_hop_reaction()
        pet_bottom.update(0.14, track.total_length, closed=True)
        self.assertIsNone(pet_bottom.free_body)
        self.assertLessEqual(abs(pet_bottom.y_offset_px), 8.5 * pet_bottom.scale)

        # In --windows mode with ONLY tiling / quasi-fullscreen windows, pets also stay on perimeter (no ceiling drop)
        tiling_only = [
            WindowRect("0x1", "tiled", "kitty", x=0, y=30, width=1920, height=1050, workspace_id=1, monitor_id=0, floating=False),
            WindowRect("0x3", "bigfloat", "browser", x=40, y=60, width=1800, height=960, workspace_id=1, monitor_id=0, floating=True),
        ]
        for _ in range(300):
            step_free_bodies([pet_bottom, pet_top], 0.5, track, tiling_only, walk_on_windows=True, windows_floating_only=True, screen_jumps=False)
            self.assertIsNone(pet_bottom.free_body)
            self.assertIsNone(pet_top.free_body)

        # In --windows mode WITH a valid floating window nearby, bottom pet can jump onto it, while top pet never ceiling-drops
        pet_bottom.s = 500.0
        pet_bottom.enter_walk(facing=1)
        jumped = False
        for _ in range(300):
            step_free_bodies([pet_bottom, pet_top], 0.5, track, windows, walk_on_windows=True, windows_floating_only=True, screen_jumps=False)
            self.assertIsNone(pet_top.free_body)
            if pet_bottom.free_body is not None:
                self.assertEqual(pet_bottom.free_body.mode, "air")
                jumped = True
                break
        self.assertTrue(jumped)

    def test_free_flight_body(self) -> None:
        mons = [MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)]
        fb = start_free_flight(400.0, 1080.0, 1, mons, duration_s=5.0)
        self.assertEqual(fb.mode, "flight")
        self.assertGreater(fb.vx, 0.0)

    def test_type_attack_particles_and_dust(self) -> None:
        fire_p = emit_attack_particles(["fire"], 1, count=6)
        self.assertEqual(len(fire_p), 6)
        self.assertEqual(fire_p[0].shape, "flame")
        elec_p = emit_attack_particles(["electric"], -1, count=5)
        self.assertEqual(elec_p[0].shape, "bolt")
        self.assertLess(elec_p[0].vx, 0.0)

        dust = emit_dust_burst(1, count=4, landing=True)
        self.assertEqual(len(dust), 4)

    def test_pet_bubbles_pokeball_fx_and_hurt_faint(self) -> None:
        pika = self.idx.resolve("pikachu")
        pack = _make_sprite_pack(pika, self.idx.sprite_dir(pika))
        pet = PokemonPet(pack, s=100.0, scale=2.0, real_scale=True, spawn_fx=True)
        self.assertIsNotNone(pet.pokeball_fx)
        self.assertEqual(pet.pokeball_fx.kind, "spawn")
        self.assertNotEqual(pet.effective_scale(), 0.0)

        pet.show_emotion("exclaim", duration=1.0)
        self.assertIsNotNone(pet.emotion_bubble)
        pet.trigger_attack()
        self.assertGreater(len(pet.attack_particles), 0)

        pet.trigger_hurt()
        self.assertEqual(pet.state, PokemonPet.STATE_HURT)
        pet.trigger_faint()
        self.assertEqual(pet.state, PokemonPet.STATE_FAINT)


if __name__ == "__main__":
    unittest.main()
