"""Permanent Vague 3 tests: window physics (#1-#3), free flight (#4), day/night (#6),
emotion bubbles (#7/#8), Pokédex speed (#9) & real scale (#10), Poké Ball FX (#11),
type attack particles (#12), mini-battle/Duel states (#13/#14), and dust (#15)."""

from __future__ import annotations

import unittest

from pokepet.behaviors import (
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
)
from pokepet.hypr import WindowRect
from pokepet.index import PokemonIndex
from pokepet.physics import MonitorInfo, PerimeterTrack, PokemonPet
from pokepet.render import SpritePack


class TestVague3Behaviors(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.idx = PokemonIndex()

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
        self.assertGreater(day_night_sleep_weight(23), day_night_sleep_weight(14))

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
        win = WindowRect("0x1", "term", "kitty", x=300, y=400, width=600, height=400, workspace_id=1, monitor_id=0)

        fb = launch_parabolic_jump(500.0, 1080.0, 500.0, 400.0, flight_time=0.6)
        self.assertEqual(fb.mode, "air")
        self.assertLess(fb.vy, -190.0)

        # Falling across y=400 within window x=[300, 900] lands on window
        surf, y_land, obj = find_landing_surface(500.0, 396.0, 404.0, [win], track)
        self.assertEqual(surf, "window")
        self.assertEqual(y_land, 400.0)
        self.assertIs(obj, win)

        # Falling to floor when window is gone lands on floor
        fb_fall = start_gravity_fall(500.0, 400.0)
        self.assertEqual(fb_fall.mode, "air")
        surf2, y_land2, _ = find_landing_surface(500.0, 1070.0, 1085.0, [], track)
        self.assertEqual(surf2, "floor")
        self.assertEqual(y_land2, 1080.0)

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
        pack = SpritePack(pika, self.idx.sprite_dir(pika))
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
