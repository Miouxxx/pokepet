"""Permanent tests for TOML config (#69), SQLite WAL storage (#93), IPC, and Obsidian docs."""

from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokepet.config import load_config
from pokepet.docs import render_obsidian_markdown, sync_docs
from pokepet.storage import PokepetDB


class TestConfigStorageIpcDocs(unittest.TestCase):
    def test_toml_config_defaults_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg = load_config(cfg_path, create_if_missing=True)
            self.assertTrue(cfg_path.is_file())
            self.assertEqual(cfg.scale, 2.0)
            self.assertEqual(cfg.shiny_rate, 0.1)
            # Heavy/intrusive features and tiling-incompatible window/screen jumps must be OFF by default
            self.assertFalse(cfg.walk_on_windows)
            self.assertTrue(cfg.windows_floating_only)
            self.assertFalse(cfg.screen_jumps)
            self.assertFalse(cfg.free_flight)
            self.assertFalse(cfg.weather_enabled)
            self.assertFalse(cfg.web_enabled)
            self.assertFalse(cfg.webhook_enabled)
            self.assertFalse(cfg.discord_rpc)
            self.assertFalse(cfg.shiny_sound)
            self.assertFalse(cfg.typing_reaction)

            cfg_path.write_text(
                "[general]\nscale = 3.5\nshiny_rate = 0.25\nfloor_only = true\n"
                "[behavior]\nwindows = true\nwindows_floating_only = false\nscreen_jumps = true\n",
                encoding="utf-8",
            )
            cfg2 = load_config(cfg_path, create_if_missing=False)
            self.assertEqual(cfg2.scale, 3.5)
            self.assertEqual(cfg2.shiny_rate, 0.25)
            self.assertTrue(cfg2.floor_only)
            self.assertTrue(cfg2.walk_on_windows)
            self.assertFalse(cfg2.windows_floating_only)
            self.assertTrue(cfg2.screen_jumps)

    def test_sqlite_wal_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = PokepetDB(Path(tmp) / "test.db")
            try:
                self.assertEqual(db.journal_mode(), "wal")
                db.record_encounter({"id": "0025", "dex": 25, "form": "", "display_name": "Pikachu", "is_shiny": False})
                db.record_encounter({"id": "0025/0000/0001", "dex": 25, "form": "Shiny", "display_name": "Pikachu (Shiny)", "is_shiny": True})
                self.assertEqual(len(db.get_history(10)), 2)
                self.assertEqual(len(db.get_pokedex(shiny_only=True)), 1)
                st = db.get_shiny_stats()
                self.assertEqual(st["total_encounters"], 2)
                self.assertEqual(st["total_shinies"], 1)
                self.assertEqual(st["encounters_since_shiny"], 0)

                db.add_favorite("0025:", "0025", "Pikachu")
                self.assertEqual(len(db.list_favorites()), 1)
                db.save_team("main", ["0025", "0448"])
                self.assertEqual(db.load_team("main"), ["0025", "0448"])
                box_id = db.add_pc_pokemon({"id": "0025", "dex": 25, "form": "", "display_name": "Pikachu", "is_shiny": False}, nickname="Pika")
                self.assertGreater(box_id, 0)
                db.save_session("last", {"scale": 2.5})
                self.assertEqual(db.load_session("last"), {"scale": 2.5})
            finally:
                db.close()

    def test_unix_socket_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "test.sock"
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(sp))
            srv.listen(1)

            def _serve() -> None:
                conn, _ = srv.accept()
                with conn:
                    req = json.loads(conn.recv(4096).decode())
                    conn.sendall((json.dumps({"ok": True, "echo": req["cmd"]}) + "\n").encode())
                srv.close()

            th = threading.Thread(target=_serve, daemon=True)
            th.start()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
                cli.connect(str(sp))
                cli.sendall(b'{"cmd":"ping"}\n')
                resp = json.loads(cli.recv(4096).decode())
            th.join(timeout=2.0)
            self.assertEqual(resp, {"ok": True, "echo": "ping"})

    def test_obsidian_docs_generation(self) -> None:
        md = render_obsidian_markdown()
        self.assertIn("pokepet doc", md)
        self.assertIn("config.toml", md)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(Path(tmp) / "cfg.toml", create_if_missing=True)
            cfg.obsidian_vault = tmp
            cfg.obsidian_folder = "Pokepet"
            info = sync_docs(cfg)
            self.assertTrue(info["vault_doc"].is_file())
            self.assertIn("obsidian://open?vault=", info["uri"])


if __name__ == "__main__":
    unittest.main()
