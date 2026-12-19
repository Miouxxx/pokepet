"""Permanent Vague 6 tests: CPU/GPU D3cold safety (#47), battery (#48/#55),
Pomodoro (#52), Webhook HTTP (#57), userdata separation (#58), night tint (#61),
wallpaper palette (#62), daily welcome (#63), systemd & integration files (#51/#53/#54/#56)."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.request
from pathlib import Path

from PIL import Image

from pokepet import ensure_userdata_layout
from pokepet.integrations import (
    CpuGpuMonitor,
    PomodoroTimer,
    WebhookServer,
    check_and_mark_daily_welcome,
    dominant_rgb_to_pokemon_types,
    night_tint_hex,
    read_battery_status,
    wallpaper_palette_types,
)
from pokepet.storage import PokepetDB


class TestVague6Integrations(unittest.TestCase):
    def test_cpu_and_battery_monitors_safe(self) -> None:
        mon = CpuGpuMonitor()
        c1 = mon.read_cpu_pct()
        c2 = mon.read_cpu_pct()
        self.assertGreaterEqual(c1, 0.0)
        self.assertLessEqual(c2, 100.0)
        bat = read_battery_status()
        self.assertGreaterEqual(bat.capacity, 0)
        self.assertLessEqual(bat.capacity, 100)

    def test_pomodoro_transitions(self) -> None:
        p = PomodoroTimer()
        p.start(work_min=0.1, break_min=0.1)  # 6s each
        self.assertTrue(p.active)
        self.assertIsNone(p.tick(3.0))
        self.assertEqual(p.tick(3.5), "break_start")
        self.assertEqual(p.phase, "break")
        self.assertEqual(p.cycles, 1)
        self.assertEqual(p.tick(6.5), "work_start")
        self.assertEqual(p.phase, "work")
        p.stop()
        self.assertFalse(p.active)

    def test_night_tint_and_wallpaper_palette(self) -> None:
        self.assertEqual(night_tint_hex(14), "")
        self.assertTrue(night_tint_hex(23).startswith("#"))
        self.assertTrue(night_tint_hex(2).startswith("#"))

        self.assertIn("fire", dominant_rgb_to_pokemon_types(230, 40, 20))
        self.assertIn("water", dominant_rgb_to_pokemon_types(20, 90, 220))
        self.assertIn("grass", dominant_rgb_to_pokemon_types(40, 200, 60))

        with tempfile.TemporaryDirectory() as td:
            img_p = Path(td) / "wall.png"
            Image.new("RGB", (32, 32), (20, 80, 230)).save(img_p)
            types = wallpaper_palette_types(img_p)
            self.assertIn("water", types)

    def test_daily_welcome_triggers_once_per_day(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = PokepetDB(Path(td) / "w.db")
            try:
                self.assertTrue(check_and_mark_daily_welcome(db))
                self.assertFalse(check_and_mark_daily_welcome(db))
            finally:
                db.close()

    def test_webhook_server_local_dispatch(self) -> None:
        received: list[dict] = []
        srv = WebhookServer("127.0.0.1", 0, lambda d: received.append(d))
        self.assertTrue(srv.start())
        try:
            port = srv._server.server_port
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/event",
                data=json.dumps({"action": "celebrate"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                self.assertEqual(resp.status, 200)
            self.assertEqual(received, [{"action": "celebrate"}])
        finally:
            srv.stop()

    def test_userdata_layout_and_integration_files_exist(self) -> None:
        ud = ensure_userdata_layout()
        self.assertTrue(ud.is_dir())
        integ_dir = Path(__file__).resolve().parent.parent / "integrations"
        self.assertTrue((integ_dir / "pokepet-hook.zsh").is_file())
        self.assertTrue((integ_dir / "PokepetModule.qml").is_file())
        self.assertTrue((integ_dir / "waybar-pokepet.jsonc").is_file())


if __name__ == "__main__":
    unittest.main()
