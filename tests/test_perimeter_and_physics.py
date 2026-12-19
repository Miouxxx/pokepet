"""Permanent tests for multi-monitor union perimeter, Hyprland parsing, and Cairo matrices."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.hypr import GdkMonitorSnapshot, match_gdk_and_hypr_monitors, parse_hyprland_monitors
from pokepet.physics import (
    EDGE_BOTTOM,
    EDGE_INWARD_NORMAL,
    EDGE_LEFT,
    EDGE_RIGHT,
    EDGE_TOP,
    MonitorInfo,
    PerimeterTrack,
    pet_global_bbox,
    reposition_pets_on_track,
)
from pokepet.render import cairo_edge_matrix


def _assert_closed_no_internal(tc: unittest.TestCase, track: PerimeterTrack, monitors: list[MonitorInfo]) -> None:
    segs = track.segments
    tc.assertGreaterEqual(len(segs), 4)
    for i, seg in enumerate(segs):
        nxt = segs[(i + 1) % len(segs)]
        tc.assertEqual((seg.x1, seg.y1), (nxt.x0, nxt.y0))
        mx = 0.5 * (seg.x0 + seg.x1)
        my = 0.5 * (seg.y0 + seg.y1)
        nx, ny = EDGE_INWARD_NORMAL[seg.edge]
        ox, oy = mx - nx * 0.5, my - ny * 0.5
        for m in monitors:
            tc.assertFalse((m.x < ox < m.x + m.width) and (m.y < oy < m.y + m.height))
        ix, iy = mx + nx * 0.5, my + ny * 0.5
        tc.assertTrue(any((m.x <= ix <= m.x + m.width) and (m.y <= iy <= m.y + m.height) for m in monitors))


class TestPerimeterAndPhysics(unittest.TestCase):
    def test_equal_dual_monitors_perimeter_and_rotations(self) -> None:
        mons = [
            MonitorInfo(name="DP-1", x=1920, y=0, width=1920, height=1080),
            MonitorInfo(name="HDMI-A-1", x=0, y=0, width=1920, height=1080),
        ]
        track = PerimeterTrack(mons, floor_only=False)
        self.assertEqual(track.total_length, 9840.0)
        _assert_closed_no_internal(self, track, mons)
        self.assertFalse(any(s.x0 == 1920.0 and s.x1 == 1920.0 for s in track.segments))

        p_bot = track.pose_at(1000.0)
        p_right = track.pose_at(3840.0 + 500.0)
        p_top = track.pose_at(3840.0 + 1080.0 + 1920.0)
        p_left = track.pose_at(3840.0 + 1080.0 + 3840.0 + 500.0)

        self.assertEqual((p_bot.edge, p_bot.rotation_deg), (EDGE_BOTTOM, 0))
        self.assertEqual((p_right.edge, p_right.rotation_deg), (EDGE_RIGHT, -90))
        self.assertEqual((p_top.edge, p_top.rotation_deg), (EDGE_TOP, 180))
        self.assertEqual((p_left.edge, p_left.rotation_deg), (EDGE_LEFT, 90))

        from pokepet.platform.linux.render import _CAIRO_AVAILABLE

        expected = {
            EDGE_BOTTOM: ((1.0, 0.0), (0.0, -1.0)),
            EDGE_RIGHT: ((0.0, -1.0), (-1.0, 0.0)),
            EDGE_TOP: ((-1.0, 0.0), (0.0, 1.0)),
            EDGE_LEFT: ((0.0, 1.0), (1.0, 0.0)),
        }
        if _CAIRO_AVAILABLE:
            for edge, (exp_fwd, exp_in) in expected.items():
                mat = cairo_edge_matrix(edge, 100.0, 200.0)
                self.assertEqual(mat.transform_distance(1.0, 0.0), exp_fwd)
                self.assertEqual(mat.transform_distance(0.0, -1.0), exp_in)

        # Ceiling straddle across x=1920 visible on both monitors simultaneously
        gx0, gy0, gx1, gy1 = pet_global_bbox(p_top, fw=40, fh=40, feet_offset=12.0, scale=2.0)
        left_mon, right_mon = track.monitors[0], track.monitors[1]
        self.assertIsNotNone(left_mon.intersect_local_rect(gx0, gy0, gx1, gy1))
        self.assertIsNotNone(right_mon.intersect_local_rect(gx0, gy0, gx1, gy1))

    def test_mismatched_heights_and_hotplug(self) -> None:
        mons = [
            MonitorInfo(name="HDMI-A-1", x=0, y=0, width=1920, height=1080),
            MonitorInfo(name="DP-1", x=1920, y=0, width=2560, height=1440),
        ]
        track = PerimeterTrack(mons, floor_only=False)
        _assert_closed_no_internal(self, track, mons)
        self.assertEqual(track.total_length, 2 * (1920 + 2560 + 1440))

        floor_track = PerimeterTrack(mons, floor_only=True)
        self.assertFalse(floor_track.closed)
        self.assertEqual(floor_track.total_length, 1920.0 + 360.0 + 2560.0)

        pets = [SimpleNamespace(s=500.0), SimpleNamespace(s=1920.0 + 360.0 + 1500.0)]
        old_poses = [track.pose_at(p.s) for p in pets]
        single = PerimeterTrack([mons[0]], floor_only=False)
        reposition_pets_on_track(pets, old_poses, single, scale=2.0)
        p0 = single.pose_at(pets[0].s)
        p1 = single.pose_at(pets[1].s)
        self.assertAlmostEqual(p0.x, 500.0, places=4)
        self.assertTrue(0.0 <= p1.x <= 1920.0 and 0.0 <= p1.y <= 1080.0)

    def test_hyprland_parse_and_gdk_fallback(self) -> None:
        raw = [
            {"name": "DP-1", "x": 1920, "y": 0, "width": 3840, "height": 2160, "scale": 1.5, "transform": 1, "disabled": False},
            {"name": "OFF", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "transform": 0, "disabled": True},
        ]
        parsed = parse_hyprland_monitors(raw)
        self.assertEqual(len(parsed), 1)
        self.assertEqual((parsed[0].logical_width, parsed[0].logical_height), (1440, 2560))

        gdk = [
            GdkMonitorSnapshot(index=0, x=0, y=0, width=1920, height=1080, model="M1"),
            GdkMonitorSnapshot(index=1, x=1920, y=0, width=2560, height=1440, model="M2"),
        ]
        fb = match_gdk_and_hypr_monitors(gdk, [])
        self.assertEqual([m.name for m in fb.monitors], ["M1", "M2"])


if __name__ == "__main__":
    unittest.main()
