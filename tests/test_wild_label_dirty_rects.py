"""Regression tests for wild encounter badge geometry, pet_global_bbox containment, and dirty-rect cleanup."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.physics import (
    EDGE_BOTTOM,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_TOP,
    LABEL_BBOX_MARGIN,
    MonitorInfo,
    PerimeterPose,
    compute_emotion_bubble_geometry,
    compute_hp_bar_geometry,
    compute_label_geometry,
    compute_pet_global_bbox,
    format_pet_label,
    owner_monitor_bounds,
    pet_global_bbox,
)
from pokepet.render import MonitorOverlayWindow


class _FakeDrawingArea:
    def __init__(self) -> None:
        self.areas: list[tuple[int, int, int, int]] = []
        self.full_draws: int = 0

    def queue_draw_area(self, x: int, y: int, w: int, h: int) -> None:
        self.areas.append((x, y, w, h))

    def queue_draw(self) -> None:
        self.full_draws += 1


def _make_dummy_window(monitor: MonitorInfo, coord_scale: float = 1.0) -> object:
    class DummyWin:
        _global_to_local_rect = MonitorOverlayWindow._global_to_local_rect
        queue_dirty_redraw = MonitorOverlayWindow.queue_dirty_redraw

    win = DummyWin()
    win.monitor = monitor
    win.surface_width = int(round(monitor.width * coord_scale))
    win.surface_height = int(round(monitor.height * coord_scale))
    win.coord_scale_x = coord_scale
    win.coord_scale_y = coord_scale
    win._last_pet_rects = {}
    win._debug_dirty_rects = []
    win.redraw_area_calls = 0
    win.drawing_area = _FakeDrawingArea()
    win.engine = SimpleNamespace(debug_overlay=False)
    return win


def _make_wild_pet(
    name_fr: str = "Charmilly",
    form: str = "Ruby Cream Flower Sweet",
    is_shiny: bool = True,
    is_wild: bool = True,
    scale: float = 2.0,
    z_order: int = 42,
) -> SimpleNamespace:
    pack = SimpleNamespace(
        entry={
            "name_fr": name_fr,
            "form": form,
            "is_shiny": False,
        },
        display_name=f"{name_fr} ({form})",
        feet_offset=12.0,
    )
    return SimpleNamespace(
        pack=pack,
        z_order=z_order,
        nickname="",
        is_shiny=is_shiny,
        is_ultra_shiny=False,
        is_wild=is_wild,
        is_mega_or_legendary=False,
        x_offset_px=0.0,
        y_offset_px=0.0,
        proc_scale_x=1.0,
        proc_scale_y=1.0,
        sparkles=[],
        attack_particles=[],
        ambient_particles=[],
        dust_particles=[],
        heart_particles=[],
        emotion_bubble=None,
        hp_ratio=None,
        pokeball_fx=None,
        evolution_flash_s=0.0,
        mega_flash_s=0.0,
        free_body=None,
        effective_scale=lambda: scale,
        has_active_sparkles=lambda: False,
        is_turning_corner=lambda: False,
    )


class TestWildLabelDirtyRects(unittest.TestCase):
    def test_wild_long_name_contained_in_pet_global_bbox_on_all_4_edges(self) -> None:
        """Wild Pokémon with a long name on BOTTOM, RIGHT, TOP, LEFT must stay on-screen and 100% inside bbox."""
        mon = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)
        bounds = owner_monitor_bounds(960.0, 540.0, [mon])
        assert bounds is not None
        pet = _make_wild_pet(
            name_fr="Charmilly",
            form="Ruby Cream Flower Sweet",
            is_shiny=True,
            is_wild=True,
            scale=2.0,
        )
        label = format_pet_label(pet)
        self.assertTrue(label.startswith("[SAUVAGE] ✨ "))

        # Test center and near-corner positions on all 4 edges
        edge_poses = [
            (EDGE_BOTTOM, 960.0, 1080.0),
            (EDGE_BOTTOM, 30.0, 1080.0),
            (EDGE_BOTTOM, 1890.0, 1080.0),
            (EDGE_RIGHT, 1920.0, 540.0),
            (EDGE_RIGHT, 1920.0, 40.0),
            (EDGE_TOP, 960.0, 0.0),
            (EDGE_TOP, 40.0, 0.0),
            (EDGE_LEFT, 0.0, 540.0),
            (EDGE_LEFT, 0.0, 1040.0),
        ]

        fw, fh = 48, 48
        for edge, px, py in edge_poses:
            pose = PerimeterPose(x=px, y=py, edge=edge, rotation_deg=0, rotation_rad=0.0, s=0.0)
            lg = compute_label_geometry(px, py, edge, fh, pet.pack.feet_offset, 2.0, label, bounds_rect=bounds)

            # Badge must never be clipped outside the monitor on any edge
            self.assertGreaterEqual(lg["x"], bounds[0], f"Clipped left on {edge} @ ({px},{py})")
            self.assertGreaterEqual(lg["y"], bounds[1], f"Clipped top on {edge} @ ({px},{py})")
            self.assertLessEqual(lg["x1"], bounds[2], f"Clipped right on {edge} @ ({px},{py})")
            self.assertLessEqual(lg["y1"], bounds[3], f"Clipped bottom on {edge} @ ({px},{py})")

            # Direct pet_global_bbox AND compute_pet_global_bbox must strictly contain the badge + safety margin
            gx0, gy0, gx1, gy1 = pet_global_bbox(
                pose=pose,
                fw=fw,
                fh=fh,
                feet_offset=pet.pack.feet_offset,
                scale=2.0,
                label_text=label,
                bounds_rect=bounds,
            )
            self.assertLessEqual(gx0, lg["x"] - LABEL_BBOX_MARGIN, f"gx0 failed on {edge}")
            self.assertLessEqual(gy0, lg["y"] - LABEL_BBOX_MARGIN, f"gy0 failed on {edge}")
            self.assertGreaterEqual(gx1, lg["x1"] + LABEL_BBOX_MARGIN, f"gx1 failed on {edge}")
            self.assertGreaterEqual(gy1, lg["y1"] + LABEL_BBOX_MARGIN, f"gy1 failed on {edge}")

            # compute_pet_global_bbox must automatically include is_wild even when show_labels=False
            cgx0, cgy0, cgx1, cgy1 = compute_pet_global_bbox(
                pet=pet,
                pose=pose,
                fw=fw,
                fh=fh,
                show_labels=False,
                monitors=[mon],
            )
            self.assertLessEqual(cgx0, lg["x"] - LABEL_BBOX_MARGIN)
            self.assertLessEqual(cgy0, lg["y"] - LABEL_BBOX_MARGIN)
            self.assertGreaterEqual(cgx1, lg["x1"] + LABEL_BBOX_MARGIN)
            self.assertGreaterEqual(cgy1, lg["y1"] + LABEL_BBOX_MARGIN)

    def test_combined_wild_label_emotion_bubble_and_hp_bar_in_bbox(self) -> None:
        """All floating elements active simultaneously (label + emotion bubble + HP bar) stay inside bbox."""
        mon = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)
        bounds = owner_monitor_bounds(960.0, 1080.0, [mon])
        pet = _make_wild_pet(name_fr="Dracaufeu", form="Mega X", is_shiny=True, is_wild=True, scale=2.0)
        pet.emotion_bubble = SimpleNamespace(kind="exclaim", age=0.4, duration=1.8)
        pet.hp_ratio = 0.65
        pose = PerimeterPose(x=960.0, y=1080.0, edge=EDGE_BOTTOM, rotation_deg=0, rotation_rad=0.0, s=960.0)
        fw, fh = 48, 48

        gx0, gy0, gx1, gy1 = compute_pet_global_bbox(pet, pose, fw, fh, show_labels=False, monitors=[mon])
        lg = compute_label_geometry(pose.x, pose.y, pose.edge, fh, pet.pack.feet_offset, 2.0, format_pet_label(pet), bounds_rect=bounds)
        eg = compute_emotion_bubble_geometry(pose.x, pose.y, pose.edge, fh, pet.pack.feet_offset, 2.0, "exclaim", progress=0.5, bounds_rect=bounds, has_label=True)
        hg = compute_hp_bar_geometry(pose.x, pose.y, pose.edge, fh, pet.pack.feet_offset, 2.0, bounds_rect=bounds)

        for geom in (lg, eg, hg):
            self.assertLessEqual(gx0, geom["x"] - LABEL_BBOX_MARGIN)
            self.assertLessEqual(gy0, geom["y"] - LABEL_BBOX_MARGIN)
            self.assertGreaterEqual(gx1, geom["x1"] + LABEL_BBOX_MARGIN)
            self.assertGreaterEqual(gy1, geom["y1"] + LABEL_BBOX_MARGIN)

    def test_wild_capture_disappearance_invalidates_full_old_bbox(self) -> None:
        """Removing/capturing a wild Pokémon invalidates its entire previous bounding box (including badge)."""
        mon1 = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1200)
        mon2 = MonitorInfo(name="HDMI-A-2", x=1920, y=0, width=1920, height=1080)
        win1 = _make_dummy_window(mon1)
        win2 = _make_dummy_window(mon2)

        pet = _make_wild_pet(
            name_fr="Charmilly",
            form="Ruby Cream Flower Sweet",
            is_shiny=True,
            is_wild=True,
            scale=2.0,
            z_order=77,
        )
        pose1 = PerimeterPose(x=900.0, y=1200.0, edge=EDGE_BOTTOM, rotation_deg=0, rotation_rad=0.0, s=900.0)
        bbox1 = compute_pet_global_bbox(pet, pose1, 48, 48, show_labels=False, monitors=[mon1, mon2])
        expected_old_rect = win1._global_to_local_rect(*bbox1)
        assert expected_old_rect is not None

        # Frame 1: wild pet appears on monitor 1
        win1.queue_dirty_redraw([(pet.z_order, bbox1, True)])
        win2.queue_dirty_redraw([(pet.z_order, bbox1, True)])
        self.assertEqual(len(win1.drawing_area.areas), 1)
        self.assertEqual(win1.drawing_area.areas[0], expected_old_rect)
        self.assertEqual(len(win2.drawing_area.areas), 0)

        # Frame 2: wild pet is captured / disappears -> old full rect MUST be invalidated on monitor 1
        win1.drawing_area.areas.clear()
        win1.queue_dirty_redraw([])
        self.assertEqual(len(win1.drawing_area.areas), 1)
        self.assertEqual(win1.drawing_area.areas[0], expected_old_rect)
        self.assertEqual(win1._last_pet_rects, {})

    def test_wild_crossing_monitor_and_label_turning_off_invalidates_old_rect(self) -> None:
        """Crossing monitors or turning off the label invalidates the full old label rect."""
        mon1 = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1200)
        mon2 = MonitorInfo(name="HDMI-A-2", x=1920, y=0, width=1920, height=1080)
        win1 = _make_dummy_window(mon1)
        win2 = _make_dummy_window(mon2)

        pet = _make_wild_pet(name_fr="Dracaufeu", form="Mega Y", is_wild=True, scale=2.0, z_order=88)
        pose_m1 = PerimeterPose(x=1850.0, y=1200.0, edge=EDGE_BOTTOM, rotation_deg=0, rotation_rad=0.0, s=1850.0)
        bbox_m1 = compute_pet_global_bbox(pet, pose_m1, 48, 48, show_labels=False, monitors=[mon1, mon2])
        old_rect_m1 = win1._global_to_local_rect(*bbox_m1)
        assert old_rect_m1 is not None

        win1.queue_dirty_redraw([(pet.z_order, bbox_m1, True)])
        win2.queue_dirty_redraw([(pet.z_order, bbox_m1, True)])
        win1.drawing_area.areas.clear()
        win2.drawing_area.areas.clear()

        # Pet moves strictly onto monitor 2
        pose_m2 = PerimeterPose(x=2400.0, y=1080.0, edge=EDGE_BOTTOM, rotation_deg=0, rotation_rad=0.0, s=2400.0)
        bbox_m2 = compute_pet_global_bbox(pet, pose_m2, 48, 48, show_labels=False, monitors=[mon1, mon2])
        win1.queue_dirty_redraw([(pet.z_order, bbox_m2, True)])
        win2.queue_dirty_redraw([(pet.z_order, bbox_m2, True)])

        self.assertIn(old_rect_m1, win1.drawing_area.areas)
        self.assertEqual(len(win2.drawing_area.areas), 1)

        # Now turn off wild/label while pet remains stationary on monitor 2 (even with is_dirty=False!)
        rect_with_label = win2._last_pet_rects[pet.z_order]
        pet.is_wild = False
        bbox_no_label = compute_pet_global_bbox(pet, pose_m2, 48, 48, show_labels=False, monitors=[mon1, mon2])
        win2.drawing_area.areas.clear()
        win2.queue_dirty_redraw([(pet.z_order, bbox_no_label, False)])

        self.assertEqual(len(win2.drawing_area.areas), 1)
        inv_x, inv_y, inv_w, inv_h = win2.drawing_area.areas[0]
        # Invalidated union rect must fully cover the old rect that held the label
        self.assertLessEqual(inv_x, rect_with_label[0])
        self.assertLessEqual(inv_y, rect_with_label[1])
        self.assertGreaterEqual(inv_x + inv_w, rect_with_label[0] + rect_with_label[2])
        self.assertGreaterEqual(inv_y + inv_h, rect_with_label[1] + rect_with_label[3])

    def test_fractional_scale_outward_rounding(self) -> None:
        """Fractional coord_scale rounds floor on x/y and ceil on right/bottom with safety guard."""
        mon = MonitorInfo(name="eDP-1", x=0, y=0, width=1920, height=1080)
        win = _make_dummy_window(mon, coord_scale=1.25)
        gx0, gy0, gx1, gy1 = 100.3, 200.7, 350.2, 260.4
        rect = win._global_to_local_rect(gx0, gy0, gx1, gy1)
        assert rect is not None
        rx, ry, rw, rh = rect
        self.assertLessEqual(rx, math.floor(gx0 * 1.25))
        self.assertLessEqual(ry, math.floor(gy0 * 1.25))
        self.assertGreaterEqual(rx + rw, math.ceil(gx1 * 1.25))
        self.assertGreaterEqual(ry + rh, math.ceil(gy1 * 1.25))


if __name__ == "__main__":
    unittest.main()
