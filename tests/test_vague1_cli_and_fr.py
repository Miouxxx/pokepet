"""Permanent tests for Vague 1: FR/EN names (#65), fuzzy search (#66), Kitty preview (#71), launcher (#67), fav/blacklist (#70)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.index import PokemonIndex, format_bilingual_name, get_dedup_key
from pokepet.menu import detect_launcher
from pokepet.preview import encode_kitty_graphics, extract_preview_png
from tests.synthetic_index import create_synthetic_pokemon_index


class TestVague1Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_french_names_and_metadata(self) -> None:
        drac = self.idx.resolve("Dracaufeu")
        assert drac is not None
        self.assertEqual(drac["name"], "Charizard")
        self.assertEqual(drac["name_fr"], "Dracaufeu")
        self.assertEqual(drac["generation"], 1)
        self.assertIn("Feu", drac["types_fr"])
        self.assertEqual(drac["speed"], 100)
        self.assertEqual(drac["evolution_chain"], [4, 5, 6])
        self.assertEqual(format_bilingual_name(drac), "Dracaufeu / Charizard")

        # Accent-insensitive French lookup
        evoli = self.idx.resolve("evoli")
        assert evoli is not None
        self.assertEqual(evoli["name"], "Eevee")

        # French + form lookup
        mega_fr = self.idx.resolve("Dracaufeu Mega X")
        assert mega_fr is not None
        self.assertEqual(mega_fr["display_name"], "Charizard (Mega X)")

    def test_fuzzy_search_and_resolve(self) -> None:
        # Typos in FR and EN
        r1 = self.idx.resolve("dracofeu")
        assert r1 is not None
        self.assertEqual(r1["dex"], 6)

        r2 = self.idx.resolve("pikatchu")
        assert r2 is not None
        self.assertEqual(r2["dex"], 25)

        sr = self.idx.search("dracofeu", limit=5)
        self.assertTrue(any(e["dex"] == 6 for e in sr))

    def test_favorites_and_blacklist_pool_filters(self) -> None:
        pika = self.idx.resolve("Pikachu")
        char = self.idx.resolve("Charizard")
        assert pika is not None and char is not None
        pk_key = get_dedup_key(pika)
        ch_key = get_dedup_key(char)

        # Favorites-only pool
        fav_pick = self.idx.pick_random(2, include_keys={pk_key, ch_key}, shiny_rate=0.0)
        self.assertEqual({get_dedup_key(e) for e in fav_pick}, {pk_key, ch_key})

        # Blacklist exclusion
        pool = self.idx.eligible_random_pool(exclude_keys={pk_key})
        self.assertNotIn(pk_key, {get_dedup_key(e) for e in pool})

    def test_kitty_graphics_preview_encoding(self) -> None:
        pika = self.idx.resolve("Pikachu")
        assert pika is not None
        png = extract_preview_png(self.idx.sprite_dir(pika), scale=2)
        assert png is not None
        self.assertTrue(png.startswith(b"\x89PNG"))
        seq = encode_kitty_graphics(png)
        self.assertTrue(seq.startswith("\x1b_Ga=T,f=100,m="))
        self.assertTrue(seq.endswith("\x1b\\"))

    def test_launcher_detection(self) -> None:
        # Returns either a valid tuple or None gracefully without crashing
        det = detect_launcher()
        if det is not None:
            self.assertIsInstance(det[0], str)
            self.assertIsInstance(det[1], list)


if __name__ == "__main__":
    unittest.main()
