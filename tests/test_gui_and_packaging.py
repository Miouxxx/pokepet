"""Unit tests for frozen PyInstaller mode, Poké Ball .ico generator, GUI config persistence, and Windows packaging."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet import get_bundle_dir, is_frozen
from pokepet.config import PokepetConfig, load_config, save_config
from pokepet.gui import is_gui_available
from pokepet.gui.app import apply_config_hot, build_hot_apply_ipc_commands, extract_sprite_preview_image
from pokepet.platform.windows.system import build_windows_autostart_vbs
from pokepet.sprite_setup import sprites_ready
from tests.synthetic_index import build_synthetic_index


def _load_make_icon_module():
    path = ROOT_DIR / "packaging" / "windows" / "make_icon.py"
    spec = importlib.util.spec_from_file_location("pokepet_make_icon", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestGuiAndPackaging(unittest.TestCase):
    def test_frozen_mode_helpers_and_autostart_exe_target(self) -> None:
        self.assertFalse(is_frozen())
        self.assertEqual(get_bundle_dir(), ROOT_DIR)

        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "_MEIPASS", r"C:\Temp\_MEI1234", create=True),
        ):
            self.assertTrue(is_frozen())
            self.assertEqual(get_bundle_dir(), Path(r"C:\Temp\_MEI1234"))

        # Autostart VBS in frozen mode must target Pokepet.exe --autostart (not pythonw -m pokepet.engine)
        vbs = build_windows_autostart_vbs(
            command=["--count", "10", "--shuffle", "2", "--sound"],
            pythonw_exe=r"C:\Users\Max\AppData\Local\Programs\Pokepet\Pokepet.exe",
            frozen=True,
        )
        self.assertIn("Pokepet.exe", vbs)
        self.assertIn("--autostart", vbs)
        self.assertIn("--count 10 --shuffle 2 --sound", vbs)
        self.assertNotIn("pythonw.exe", vbs)
        self.assertNotIn("-m pokepet.engine", vbs)

    def test_make_icon_generates_valid_multisize_ico(self) -> None:
        mod = _load_make_icon_module()
        with tempfile.TemporaryDirectory() as tmp:
            ico_path = Path(tmp) / "pokepet.ico"
            out = mod.generate_pokeball_ico(ico_path)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 1000)
            with Image.open(out) as im:
                self.assertEqual(im.format, "ICO")
                sizes = set(im.info.get("sizes") or ())
                self.assertIn((16, 16), sizes)
                self.assertIn((32, 32), sizes)
                self.assertIn((48, 48), sizes)
                self.assertIn((256, 256), sizes)

    def test_config_save_load_roundtrip_and_hot_apply_ipc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg = PokepetConfig(
                count=8,
                scale=2.5,
                shuffle_minutes=3.5,
                shiny_rate=0.2,
                speed_multiplier=1.3,
                opacity=0.85,
                tint="#334455",
                floor_only=True,
                debug_overlay=True,
                shadows=False,
                mega_legendary_aura=False,
                type_particles=True,
                pokeball_fx=False,
                night_tint=False,
                day_night_cycle=False,
                walk_on_windows=True,
                windows_floating_only=False,
                screen_jumps=True,
                free_flight=False,
                real_scale=False,
                cursor_reaction=False,
                cursor_fade=False,
                auto_pause_fullscreen=False,
                stealth_mode="on",
                battery_eco=False,
                evolution_enabled=False,
                wild_encounters=False,
                falling_berries=False,
                shiny_sound=True,
                shiny_sound_volume=0.5,
                shiny_notify=True,
                music_dance=False,
            )
            save_config(cfg, cfg_path)
            reloaded = load_config(cfg_path, create_if_missing=False)

            self.assertEqual(reloaded.count, 8)
            self.assertAlmostEqual(reloaded.scale, 2.5)
            self.assertAlmostEqual(reloaded.shuffle_minutes, 3.5)
            self.assertAlmostEqual(reloaded.shiny_rate, 0.2)
            self.assertAlmostEqual(reloaded.speed_multiplier, 1.3)
            self.assertAlmostEqual(reloaded.opacity, 0.85)
            self.assertEqual(reloaded.tint, "#334455")
            self.assertTrue(reloaded.floor_only)
            self.assertTrue(reloaded.debug_overlay)
            self.assertFalse(reloaded.shadows)
            self.assertEqual(reloaded.stealth_mode, "on")
            self.assertTrue(reloaded.shiny_sound)
            self.assertTrue(reloaded.shiny_notify)
            self.assertFalse(reloaded.free_flight)
            self.assertFalse(reloaded.real_scale)
            self.assertTrue(reloaded.walk_on_windows)

            # Verify hot-apply IPC dispatch
            sent: list[dict] = []

            def fake_send(req: dict) -> dict:
                sent.append(req)
                if req.get("cmd") == "status":
                    return {"ok": True, "pets": [{"id": "0025"}]}
                return {"ok": True}

            cmds = build_hot_apply_ipc_commands(reloaded)
            self.assertGreaterEqual(len(cmds), 8)
            ok = apply_config_hot(reloaded, send_fn=fake_send)
            self.assertTrue(ok)
            cmd_names = [c["cmd"] for c in sent]
            self.assertIn("scale", cmd_names)
            self.assertIn("shuffle", cmd_names)
            self.assertIn("stealth", cmd_names)
            self.assertIn("replace", cmd_names)

    def test_sprite_preview_extraction_and_sprites_ready_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            self.assertFalse(sprites_ready(tdir))

            # Create a tiny valid sprite dir with AnimData.xml + Idle-Anim.png
            sdir = tdir / "sprite"
            sdir.mkdir()
            (sdir / "AnimData.xml").write_text(
                "<AnimData><Anims><Anim><Name>Idle</Name><FrameWidth>16</FrameWidth><FrameHeight>16</FrameHeight></Anim></Anims></AnimData>",
                encoding="utf-8",
            )
            sheet = Image.new("RGBA", (32, 16), (0, 0, 0, 0))
            sheet.putpixel((8, 8), (255, 220, 40, 255))
            sheet.save(sdir / "Idle-Anim.png")

            prev = extract_sprite_preview_image(sdir, target_size=48)
            self.assertIsNotNone(prev)
            assert prev is not None
            self.assertEqual(prev.size, (48, 48))

    def test_packaging_files_and_gitignore_validity(self) -> None:
        spec_path = ROOT_DIR / "packaging" / "windows" / "pokepet.spec"
        iss_path = ROOT_DIR / "packaging" / "windows" / "pokepet.iss"
        build_ps1 = ROOT_DIR / "packaging" / "windows" / "build_exe.ps1"
        entry_py = ROOT_DIR / "packaging" / "windows" / "pokepet_entry.py"
        wf_yml = ROOT_DIR / ".github" / "workflows" / "build-windows.yml"
        gitignore = ROOT_DIR / ".gitignore"

        for p in (spec_path, iss_path, build_ps1, entry_py, wf_yml, gitignore):
            self.assertTrue(p.is_file(), f"Missing packaging file: {p}")

        spec_txt = spec_path.read_text(encoding="utf-8")
        self.assertIn("console=False", spec_txt)
        self.assertIn("PySide6.QtWebEngineCore", spec_txt)
        self.assertIn("PySide6.QtPdf", spec_txt)
        self.assertIn("PySide6.QtQml", spec_txt)
        self.assertIn("PySide6.QtQuick", spec_txt)
        self.assertIn('name="Pokepet"', spec_txt)

        iss_txt = iss_path.read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequired=lowest", iss_txt)
        self.assertIn("OutputBaseFilename=Pokepet-Setup", iss_txt)
        self.assertIn("Pokepet.exe", iss_txt)
        self.assertIn("--autostart", iss_txt)
        self.assertIn("AddToUserPath", iss_txt)
        self.assertIn("RemoveFromUserPath", iss_txt)

        ps1_txt = build_ps1.read_text(encoding="utf-8")
        self.assertIn("Set-StrictMode -Version Latest", ps1_txt)
        self.assertEqual(ps1_txt.count("{"), ps1_txt.count("}"))
        self.assertEqual(ps1_txt.count("("), ps1_txt.count(")"))
        self.assertIn("make_icon.py", ps1_txt)
        self.assertIn("PyInstaller", ps1_txt)
        self.assertIn("ISCC.exe", ps1_txt)
        self.assertIn("winget install --id JRSoftware.InnoSetup -e --source winget", ps1_txt)

        wf_txt = wf_yml.read_text(encoding="utf-8")
        self.assertIn("windows-latest", wf_txt)
        self.assertIn("contents: write", wf_txt)
        self.assertIn("pytest", wf_txt)
        self.assertIn("ISCC.exe", wf_txt)
        self.assertIn("-RequireInstaller", wf_txt)
        self.assertIn("Pokepet-Setup.exe", wf_txt)
        self.assertIn("Pokepet-Windows-Portable.zip", wf_txt)
        self.assertIn("upload-artifact", wf_txt)

        gi_txt = gitignore.read_text(encoding="utf-8")
        self.assertIn("dist/", gi_txt)
        self.assertIn("build/", gi_txt)

    @unittest.skipUnless(is_gui_available(), "PySide6 GUI widget test runs when PySide6 is installed")
    def test_control_center_window_instantiation_and_close_to_tray(self) -> None:
        from PySide6.QtGui import QCloseEvent
        from PySide6.QtWidgets import QApplication
        from pokepet.gui.app import PokepetControlCenterWindow

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            index_path = build_synthetic_index(tmp_path / "synth_index")
            env_patch = {
                "LOCALAPPDATA": str(tmp_path / "Local"),
                "APPDATA": str(tmp_path / "Roaming"),
                "XDG_DATA_HOME": str(tmp_path / "xdg_data"),
                "XDG_CONFIG_HOME": str(tmp_path / "xdg_config"),
            }
            with (
                patch.dict(os.environ, env_patch, clear=False),
                patch("pokepet.index.INDEX_PATH", index_path),
                patch("pokepet.gui.app.send_ipc", return_value=None),
            ):
                win = PokepetControlCenterWindow(engine=None, standalone_tray=False)
                try:
                    self.assertEqual(win.tabs.count(), 4)
                    self.assertIsNotNone(win._index)
                    # Normal close hides to tray (event ignored)
                    ev = QCloseEvent()
                    win.closeEvent(ev)
                    self.assertFalse(ev.isAccepted())
                    # Force quit accepts close
                    win._force_quit = True
                    ev2 = QCloseEvent()
                    win.closeEvent(ev2)
                    self.assertTrue(ev2.isAccepted())
                finally:
                    win._poll_timer.stop()
                    win._batch_timer.stop()
                    win.deleteLater()


if __name__ == "__main__":
    unittest.main()
