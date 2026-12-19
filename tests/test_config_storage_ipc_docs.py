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

from pokepet.cli import TOGGLE_SPECS, _extract_toggles_from_args, _extract_toggles_from_dict, build_parser, load_default_toggle_config
from pokepet.config import PokepetConfig, load_config
from pokepet.docs import render_obsidian_markdown, sync_docs
from pokepet.engine import parse_args as engine_parse_args
from pokepet.storage import PokepetDB


class TestConfigStorageIpcDocs(unittest.TestCase):
    def test_toml_config_defaults_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg = load_config(cfg_path, create_if_missing=True)
            self.assertTrue(cfg_path.is_file())
            self.assertEqual(cfg.count, 1)
            self.assertEqual(cfg.scale, 2.0)
            self.assertEqual(cfg.shiny_rate, 0.1)
            # Rich passive visual, ambience, RPG, and system defaults must be ON
            self.assertTrue(cfg.free_flight)
            self.assertTrue(cfg.real_scale)
            self.assertTrue(cfg.shadows)
            self.assertTrue(cfg.mega_legendary_aura)
            self.assertTrue(cfg.type_particles)
            self.assertTrue(cfg.pokeball_fx)
            self.assertTrue(cfg.night_tint)
            self.assertTrue(cfg.day_night_cycle)
            self.assertTrue(cfg.cursor_reaction)
            self.assertTrue(cfg.cursor_fade)
            self.assertTrue(cfg.auto_pause_fullscreen)
            self.assertTrue(cfg.stealth_auto)
            self.assertEqual(cfg.stealth_mode, "auto")
            self.assertTrue(cfg.battery_eco)
            self.assertTrue(cfg.evolution_enabled)
            self.assertTrue(cfg.wild_encounters)
            self.assertTrue(cfg.falling_berries)
            self.assertTrue(cfg.music_dance)
            self.assertTrue(cfg.windows_floating_only)

            # Tiling-incompatible jumps, sound, shiny notifications, wallpaper palette & network/privacy features must stay OFF
            self.assertFalse(cfg.walk_on_windows)
            self.assertFalse(cfg.screen_jumps)
            self.assertFalse(cfg.shiny_sound)
            self.assertFalse(cfg.shiny_notify)
            self.assertFalse(cfg.wallpaper_palette)
            self.assertFalse(cfg.weather_enabled)
            self.assertFalse(cfg.web_enabled)
            self.assertFalse(cfg.webhook_enabled)
            self.assertFalse(cfg.mqtt_enabled)
            self.assertFalse(cfg.link_enabled)
            self.assertFalse(cfg.discord_rpc)
            self.assertFalse(cfg.typing_reaction)

            cfg_path.write_text(
                "[general]\ncount = 10\nscale = 3.5\nshuffle_minutes = 2.0\nshiny_rate = 0.25\nfloor_only = true\nreal_scale = false\n"
                "[behavior]\nwindows = true\nwindows_floating_only = false\nscreen_jumps = true\nfree_flight = false\nstealth = \"off\"\n"
                "[rpg]\nshiny_sound = true\nshiny_notify = true\n",
                encoding="utf-8",
            )
            cfg2 = load_config(cfg_path, create_if_missing=False)
            self.assertEqual(cfg2.count, 10)
            self.assertEqual(cfg2.shuffle_minutes, 2.0)
            self.assertEqual(cfg2.scale, 3.5)
            self.assertEqual(cfg2.shiny_rate, 0.25)
            self.assertTrue(cfg2.floor_only)
            self.assertFalse(cfg2.real_scale)
            self.assertTrue(cfg2.walk_on_windows)
            self.assertFalse(cfg2.windows_floating_only)
            self.assertTrue(cfg2.screen_jumps)
            self.assertFalse(cfg2.free_flight)
            self.assertEqual(cfg2.stealth_mode, "off")
            self.assertFalse(cfg2.stealth_auto)
            self.assertTrue(cfg2.shiny_sound)
            self.assertTrue(cfg2.shiny_notify)

            from unittest.mock import patch

            missing = Path(tmp) / "nonexistent.json"
            with patch("pokepet.cli.LEGACY_CONFIG_FILE", missing), patch("pokepet.cli.STATE_FILE", missing):
                tcfg = load_default_toggle_config(cfg2)
                tcfg_def = load_default_toggle_config(cfg)
            self.assertEqual(tcfg["count"], 10)
            self.assertEqual(tcfg["shuffle"], 2.0)
            self.assertTrue(tcfg["shiny_sound"])
            self.assertTrue(tcfg["shiny_notify"])
            self.assertFalse(tcfg_def["shiny_notify"])

    def test_cli_boolean_optional_overrides_and_toggle_state(self) -> None:
        cfg = PokepetConfig()
        parser = build_parser(cfg)

        # Default start inherits PokepetConfig defaults
        args_default = parser.parse_args(["start", "Dracaufeu"])
        self.assertTrue(args_default.free_flight)
        self.assertTrue(args_default.real_scale)
        self.assertFalse(args_default.shiny_notify)
        self.assertFalse(args_default.shiny_sound)
        self.assertFalse(args_default.walk_on_windows)
        self.assertFalse(args_default.screen_jumps)

        # Every --[no-]* flag overrides config in both CLI parser and engine parser
        disable_argv = ["start", "Dracaufeu"]
        engine_disable_argv = ["Dracaufeu"]
        enable_argv = ["start", "Dracaufeu"]
        engine_enable_argv = ["Dracaufeu"]
        for _key, flag, _aliases, _help in TOGGLE_SPECS:
            no_flag = "--no-" + flag[2:]
            disable_argv.append(no_flag)
            engine_disable_argv.append(no_flag)
            enable_argv.append(flag)
            engine_enable_argv.append(flag)

        args_off = parser.parse_args(disable_argv)
        eng_off = engine_parse_args(engine_disable_argv, cfg=cfg)
        args_on = parser.parse_args(enable_argv)
        eng_on = engine_parse_args(engine_enable_argv, cfg=cfg)

        for key, _flag, _aliases, _help in TOGGLE_SPECS:
            eng_attr = "windows" if key == "walk_on_windows" else key
            self.assertFalse(getattr(args_off, key), f"CLI --no- failed for {key}")
            self.assertFalse(getattr(eng_off, eng_attr), f"Engine --no- failed for {key}")
            self.assertTrue(getattr(args_on, key), f"CLI enable failed for {key}")
            self.assertTrue(getattr(eng_on, eng_attr), f"Engine enable failed for {key}")

        # random subcommand leaves unspecified toggles as None and overrides explicit ones
        rand_args = parser.parse_args(["random", "2", "--no-free-flight", "--sound"])
        self.assertFalse(rand_args.free_flight)
        self.assertTrue(rand_args.shiny_sound)
        self.assertIsNone(rand_args.real_scale)

        # Toggle persistence helper round-trips saved state dict cleanly
        saved = _extract_toggles_from_args(args_off)
        restored = _extract_toggles_from_dict(saved)
        self.assertEqual(len(restored), len(TOGGLE_SPECS))
        self.assertTrue(all(v is False for v in restored.values()))

    def test_shiny_spawn_does_not_notify_by_default(self) -> None:
        """Spawning a shiny Pokémon must not call notify_shiny_encounter when shiny_notify is False (default)."""
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        from pokepet.engine import PokepetOverlay

        shiny_entry = {
            "id": "0025/0000/0001",
            "dex": 25,
            "dex_str": "0025",
            "name": "Pikachu",
            "name_fr": "Pikachu",
            "display_name": "Pikachu (Shiny)",
            "form": "Shiny",
            "is_shiny": True,
            "types": ["electric"],
            "attack_anims": [],
        }
        dummy_pack = SimpleNamespace(
            entry=shiny_entry,
            id=shiny_entry["id"],
            display_name=shiny_entry["display_name"],
            feet_offset=12.0,
            pick_first_available=lambda candidates: None,
            available_attacks=lambda: [],
            get_anim=lambda name: None,
        )
        cfg = PokepetConfig()
        self.assertFalse(cfg.shiny_notify)

        fake_overlay = SimpleNamespace(
            config=cfg,
            scale=2.0,
            speed_multiplier=1.0,
            type_particles=False,
            real_scale=False,
            day_night_cycle=True,
            pokeball_fx=False,
            corner_guardians=False,
            db=None,
            track=SimpleNamespace(total_length=0.0),
            shiny_sound=False,
            shiny_notify=cfg.shiny_notify,
            index=SimpleNamespace(sprite_dir=lambda e: Path("/tmp")),
            _acquire_pack=lambda e: dummy_pack,
        )

        with patch("pokepet.engine.notify_shiny_encounter") as mock_notify, patch("pokepet.engine.play_shiny_chime"):
            pet = PokepetOverlay._make_pet(fake_overlay, shiny_entry, s=100.0, spawn_fx=False)
            self.assertTrue(pet.is_shiny)
            mock_notify.assert_not_called()

            # Explicit opt-in (--shiny-notify) triggers desktop notification
            fake_overlay.shiny_notify = True
            pet2 = PokepetOverlay._make_pet(fake_overlay, shiny_entry, s=100.0, spawn_fx=False)
            self.assertTrue(pet2.is_shiny)
            mock_notify.assert_called_once()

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

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "AF_UNIX socket IPC is Linux-only (Windows uses TCP loopback)")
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
