"""Permanent Vague 5 tests: Pokédex/Shiny stats (#29/#30/#40), 8-bit WAV chime (#31),
evolution & Mega lookup (#32/#41), advanced filters & rarity weights (#33/#39),
teams & PC box (#34/#38/#45), weather mapping (#46), berries & eggs (#42/#43), Ultra-Shiny (#44)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet.index import PokemonIndex
from pokepet.rpg import (
    FallingBerry,
    PokemonEgg,
    find_mega_form,
    find_next_evolution,
    shiny_charm_status,
    synthesize_shiny_chime_wav,
    weather_code_to_types,
)
from pokepet.storage import PokepetDB
from tests.synthetic_index import create_synthetic_pokemon_index


class TestVague5RPG(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_advanced_random_filters_and_rarity_weights(self) -> None:
        gen1_fire = self.idx.pick_random(5, gens={1}, types={"feu"}, shiny_rate=0.0)
        self.assertGreater(len(gen1_fire), 0)
        for e in gen1_fire:
            self.assertEqual(e["generation"], 1)
            self.assertIn("fire", [t.lower() for t in e["types"]])

        megas = self.idx.pick_random(4, megas_only=True, shiny_rate=0.0)
        self.assertGreater(len(megas), 0)
        for e in megas:
            self.assertIn("mega", str(e.get("form") or "").lower())

        starters = self.idx.pick_random(4, starters_only=True, shiny_rate=0.0)
        self.assertGreater(len(starters), 0)
        for e in starters:
            self.assertTrue(e.get("is_starter"))

        legs = self.idx.pick_random(4, legendaries_only=True, shiny_rate=0.0)
        self.assertGreater(len(legs), 0)
        for e in legs:
            self.assertTrue(e.get("is_legendary") or e.get("is_mythical"))

        weighted = self.idx.pick_random(10, rarity_weights=True, shiny_rate=0.1)
        self.assertEqual(len(weighted), 10)

    def test_evolution_and_mega_lookup(self) -> None:
        charmander = self.idx.resolve("salamèche")
        self.assertIsNotNone(charmander)
        nxt = find_next_evolution(charmander, self.idx)
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["dex"], 5)  # Charmeleon

        charizard = self.idx.resolve("dracaufeu")
        self.assertIsNotNone(charizard)
        mega = find_mega_form(charizard, self.idx)
        self.assertIsNotNone(mega)
        self.assertIn("mega", str(mega.get("form") or "").lower())

    def test_shiny_charm_and_chime_wav(self) -> None:
        locked = shiny_charm_status(10, 1025)
        self.assertFalse(locked["unlocked"])
        self.assertEqual(locked["bonus_rate"], 0.0)

        unlocked = shiny_charm_status(60, 1025)
        self.assertTrue(unlocked["unlocked"])
        self.assertGreater(unlocked["bonus_rate"], 0.0)

        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "chime.wav"
            synthesize_shiny_chime_wav(wav_p, volume=0.4)
            self.assertTrue(wav_p.is_file())
            self.assertGreater(wav_p.stat().st_size, 1000)

    def test_weather_code_mapping(self) -> None:
        self.assertIn("water", weather_code_to_types(63, 12.0, True))
        self.assertIn("ice", weather_code_to_types(73, -2.0, True))
        self.assertIn("fire", weather_code_to_types(0, 26.0, True))
        self.assertIn("ghost", weather_code_to_types(0, 14.0, False))

    def test_teams_pc_box_and_nickname_persistence(self) -> None:
        pika = self.idx.resolve("pikachu")
        eevee = self.idx.resolve("evoli")
        self.assertIsNotNone(pika)
        self.assertIsNotNone(eevee)
        with tempfile.TemporaryDirectory() as td:
            db = PokepetDB(Path(td) / "test.db")
            try:
                db.save_team("alpha", [pika["id"], eevee["id"]])
                self.assertEqual(db.load_team("alpha"), [pika["id"], eevee["id"]])
                self.assertEqual(len(db.list_teams()), 1)

                bid = db.add_pc_pokemon(pika, nickname="Sparky", ultra_shiny=True)
                rows = db.list_pc_box()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["nickname"], "Sparky")
                self.assertEqual(rows[0]["ultra_shiny"], 1)

                db.rename_pc_pokemon(bid, "Zappy")
                self.assertEqual(db.list_pc_box()[0]["nickname"], "Zappy")
                db.release_pc_pokemon(bid)
                self.assertEqual(len(db.list_pc_box()), 0)
            finally:
                db.close()

    def test_berry_and_egg_dataclasses(self) -> None:
        b = FallingBerry(name="Oran", gx=100.0, gy=50.0, target_y=1080.0)
        self.assertFalse(b.landed)
        egg = PokemonEgg(s=100.0, gx=100.0, gy=1080.0, age=7.5, hatch_seconds=15.0)
        self.assertAlmostEqual(egg.progress, 0.5)


if __name__ == "__main__":
    unittest.main()
