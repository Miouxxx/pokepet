"""Permanent tests for PokemonIndex, dedup_key, shiny_rate, and has_real_walk filtering."""

from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.index import PokemonIndex, entry_has_real_walk, get_dedup_key
from tests.synthetic_index import create_synthetic_pokemon_index


class TestIndexAndShiny(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_dedup_keys_and_shiny_variants(self) -> None:
        self.assertEqual(self.idx.get_dedup_key("Charizard"), self.idx.get_dedup_key("Charizard (Shiny)"))
        self.assertEqual(self.idx.get_dedup_key("Charizard"), self.idx.get_dedup_key("Charizard (Altcolor)"))
        self.assertEqual(
            self.idx.get_dedup_key("Charizard (Mega X)"),
            self.idx.get_dedup_key("Charizard (Mega X Shiny)"),
        )
        keys = {
            self.idx.get_dedup_key("Charizard"),
            self.idx.get_dedup_key("Charizard (Mega X)"),
            self.idx.get_dedup_key("Charizard (Gigantamax)"),
        }
        self.assertEqual(len(keys), 3)

        mega_x = self.idx.resolve("Charizard (Mega X)")
        assert mega_x is not None
        mega_sh = self.idx.get_shiny_variant(mega_x)
        assert mega_sh is not None
        self.assertEqual(mega_sh["display_name"], "Charizard (Mega X Shiny)")

    def test_random_pool_has_real_walk_and_no_dups(self) -> None:
        pool = self.idx.eligible_random_pool(complete_only=True, base_only=False)
        names = {e["display_name"] for e in pool}
        self.assertIn("Sceptile (Mega)", names)
        self.assertIn("Copperajah", names)
        self.assertNotIn("Charizard (Gigantamax)", names)
        self.assertNotIn("Eternatus (Eternamax)", names)
        self.assertNotIn("Stunfisk", names)
        for e in pool:
            self.assertTrue(entry_has_real_walk(e))

        random.seed(42)
        batch = self.idx.pick_random(50, shiny_rate=0.25)
        self.assertEqual(len(batch), 50)
        self.assertEqual(len({get_dedup_key(e) for e in batch}), 50)

    def test_shiny_rates_statistical(self) -> None:
        random.seed(99)
        n = 1000
        c10 = sum(1 for _ in range(n) if self.idx.pick_random(1, shiny_rate=0.1)[0]["is_shiny"])
        c0 = sum(1 for _ in range(200) if self.idx.pick_random(1, shiny_rate=0.0)[0]["is_shiny"])
        c100 = sum(1 for _ in range(200) if self.idx.pick_random(1, shiny_rate=1.0)[0]["is_shiny"])
        self.assertTrue(0.065 <= c10 / n <= 0.135, f"Got {c10}/{n}")
        self.assertEqual(c0, 0)
        self.assertEqual(c100, 200)


if __name__ == "__main__":
    unittest.main()
