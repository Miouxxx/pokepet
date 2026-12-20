"""Permanent tests for AnimData.xml parsing, continuous shiny sparkles, and procedural animations."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.index import PokemonIndex
from pokepet.physics import (
    EDGE_BOTTOM,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_ROTATION_DEG,
    EDGE_TOP,
    PerimeterPose,
    PokemonPet,
    pet_global_bbox,
    rotate_local_to_global,
)
from pokepet.platform.linux.render import _CAIRO_AVAILABLE
from pokepet.platform.windows.render import WindowsSpritePack
from pokepet.render import SpritePack
from tests.synthetic_index import create_synthetic_pokemon_index


def _make_pack(entry: dict, sprite_dir: Path):
    if _CAIRO_AVAILABLE:
        return SpritePack(entry, sprite_dir)
    return WindowsSpritePack(entry, sprite_dir, image_converter=lambda im: im)


class TestXmlAndProcedural(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._idx_tmpdir, cls._index_path, cls.idx = create_synthetic_pokemon_index()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._idx_tmpdir.cleanup()

    def test_sprite_pack_xml_parse_and_continuous_sparkles(self) -> None:
        entry = self.idx.resolve("Charizard (Shiny)")
        assert entry is not None
        pack = _make_pack(entry, self.idx.sprite_dir(entry))
        self.assertIn("Walk", pack.metas)
        walk = pack.get_anim("Walk")
        assert walk is not None
        self.assertGreaterEqual(len(walk.frames_right), 2)
        self.assertGreater(pack.total_cached_surfaces(), 0)

        pet = PokemonPet(pack, s=400.0, scale=2.0)
        self.assertTrue(pet.is_shiny)
        for step in range(200):  # 4 seconds
            pet.update(0.02, track_length=4000.0, closed=True)
            if step >= 100:
                self.assertTrue(3 <= len(pet.sparkles) <= 5)

        for edge in (EDGE_BOTTOM, EDGE_RIGHT, EDGE_TOP, EDGE_LEFT):
            pose = PerimeterPose(1000.0, 500.0, edge, EDGE_ROTATION_DEG[edge], 0.0, 100.0)
            gx0, gy0, gx1, gy1 = pet_global_bbox(
                pose=pose,
                fw=walk.fw,
                fh=walk.fh,
                feet_offset=pack.feet_offset,
                scale=2.0,
                extra_pad_px=24.0,
                sparkles=pet.sparkles,
            )
            for sp in pet.sparkles:
                dx, dy = rotate_local_to_global(sp.lx * 2.0, sp.ly * 2.0, edge)
                self.assertTrue(gx0 <= pose.x + dx <= gx1)
                self.assertTrue(gy0 <= pose.y + dy <= gy1)

    def test_procedural_fallback_for_gigantamax(self) -> None:
        entry = self.idx.resolve("Charizard (Gigantamax)")
        assert entry is not None
        pack = _make_pack(entry, self.idx.sprite_dir(entry))
        pet = PokemonPet(pack, s=500.0, scale=2.0)
        self.assertFalse(pet.has_real_walk)
        self.assertFalse(pet.has_real_attack)

        pet.enter_walk(facing=1)
        ys = []
        for _ in range(25):
            pet.update(0.02, track_length=4000.0, closed=True)
            ys.append(pet.y_offset_px)
        self.assertLess(min(ys), -5.0)

        pet.trigger_attack(facing=1)
        self.assertTrue(pet.procedural_attack)
        max_x = 0.0
        for _ in range(25):
            pet.update(0.02, track_length=4000.0, closed=True)
            max_x = max(max_x, abs(pet.x_offset_px))
        self.assertGreater(max_x, 10.0)


if __name__ == "__main__":
    unittest.main()
