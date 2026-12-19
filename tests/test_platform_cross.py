"""Cross-platform architecture tests: OS routing, Windows paths, TCP loopback IPC, and Linux-free imports."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pokepet
from pokepet.config import load_config
from pokepet.docs import detect_obsidian_vault, open_docs
from pokepet.ipc import (
    IPC_TOKEN_FIELD,
    TcpLoopbackIPCServer,
    read_ipc_info,
    send_ipc,
    send_ipc_tcp,
)
from pokepet.platform import (
    MenuBackend,
    OverlayEngineBackend,
    PlatformBackend,
    SystemBackend,
    clear_backend_cache,
    get_backend,
    get_engine_backend,
    get_menu_backend,
    get_platform_name,
    get_system_backend,
    is_windows,
)
from pokepet.storage import PokepetDB


class TestPlatformCross(unittest.TestCase):
    def tearDown(self) -> None:
        clear_backend_cache()

    def test_platform_routing_linux_and_windows(self) -> None:
        clear_backend_cache()
        self.assertEqual(get_platform_name("linux"), "linux")
        self.assertFalse(is_windows("linux"))
        self.assertEqual(get_platform_name("win32"), "windows")
        self.assertTrue(is_windows("win32"))

        linux_be = get_backend("linux")
        win_be = get_backend("win32")

        self.assertIsInstance(linux_be, PlatformBackend)
        self.assertIsInstance(win_be, PlatformBackend)
        self.assertEqual(linux_be.name, "linux")
        self.assertEqual(win_be.name, "windows")

        for be in (linux_be, win_be):
            self.assertIsInstance(be.system, SystemBackend)
            self.assertIsInstance(be.menu, MenuBackend)
            self.assertIsInstance(be.engine, OverlayEngineBackend)

        # Automatic routing based on sys.platform == "win32"
        with patch.object(sys, "platform", "win32"):
            clear_backend_cache()
            self.assertTrue(is_windows())
            self.assertEqual(get_backend().name, "windows")
            self.assertEqual(get_engine_backend().name, "windows-win32")
            self.assertIsInstance(get_system_backend(), SystemBackend)
            self.assertIsInstance(get_menu_backend(), MenuBackend)
            if not get_engine_backend().is_available():
                with self.assertRaises(RuntimeError):
                    get_engine_backend().main([])

        with patch.object(sys, "platform", "linux"):
            clear_backend_cache()
            self.assertFalse(is_windows())
            self.assertEqual(get_backend().name, "linux")
            self.assertEqual(get_engine_backend().name, "linux-wayland-gtk3")

    def test_linux_reexports_backward_compatibility(self) -> None:
        import pokepet.engine as compat_engine
        import pokepet.hypr as compat_hypr
        import pokepet.menu as compat_menu
        import pokepet.render as compat_render
        import pokepet.platform.linux.engine as linux_engine
        import pokepet.platform.linux.hypr as linux_hypr
        import pokepet.platform.linux.render as linux_render

        self.assertIs(compat_engine.PokepetOverlay, linux_engine.PokepetOverlay)
        self.assertIs(compat_engine.parse_args, linux_engine.parse_args)
        self.assertIs(compat_render.SpritePack, linux_render.SpritePack)
        self.assertIs(compat_render.MonitorOverlayWindow, linux_render.MonitorOverlayWindow)
        self.assertIs(compat_hypr.WindowRect, linux_hypr.WindowRect)
        self.assertIs(compat_hypr.match_gdk_and_hypr_monitors, linux_hypr.match_gdk_and_hypr_monitors)
        self.assertTrue(callable(compat_menu.detect_launcher))
        self.assertTrue(callable(compat_menu.run_menu))

    def test_simulated_windows_and_linux_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            local_app = tmp_path / "AppData" / "Local"
            roaming_app = tmp_path / "AppData" / "Roaming"
            xdg_data = tmp_path / "xdg_data"
            xdg_cfg = tmp_path / "xdg_config"
            xdg_rt = tmp_path / "xdg_runtime"
            xdg_rt.mkdir(parents=True, exist_ok=True)

            win_env = {
                "LOCALAPPDATA": str(local_app),
                "APPDATA": str(roaming_app),
            }
            self.assertEqual(pokepet.get_share_dir("win32", win_env), local_app / "pokepet")
            self.assertEqual(pokepet.get_config_dir("win32", win_env), roaming_app / "pokepet")
            self.assertEqual(pokepet.get_config_file("win32", win_env), roaming_app / "pokepet" / "config.toml")
            self.assertEqual(pokepet.get_db_path("win32", win_env), local_app / "pokepet" / "pokepet.db")
            self.assertEqual(pokepet.runtime_dir("win32", win_env), local_app / "pokepet")
            self.assertEqual(pokepet.log_path("win32", win_env), local_app / "pokepet" / "pokepet.log")
            self.assertEqual(pokepet.ipc_info_path("win32", win_env), local_app / "pokepet" / "ipc.json")
            self.assertEqual(
                pokepet.get_obsidian_json_path("win32", win_env),
                roaming_app / "obsidian" / "obsidian.json",
            )

            # Linux XDG paths remain strictly preserved
            linux_env = {
                "XDG_DATA_HOME": str(xdg_data),
                "XDG_CONFIG_HOME": str(xdg_cfg),
                "XDG_RUNTIME_DIR": str(xdg_rt),
            }
            self.assertEqual(pokepet.get_share_dir("linux", linux_env), xdg_data / "pokepet")
            self.assertEqual(pokepet.get_config_file("linux", linux_env), xdg_cfg / "pokepet" / "config.toml")
            self.assertEqual(pokepet.runtime_dir("linux", linux_env), xdg_rt)
            self.assertEqual(pokepet.socket_path("linux", linux_env), xdg_rt / "pokepet.sock")
            self.assertEqual(pokepet.log_path("linux", linux_env), xdg_rt / "pokepet.log")
            self.assertEqual(
                pokepet.get_obsidian_json_path("linux", linux_env),
                xdg_cfg / "obsidian" / "obsidian.json",
            )

            # Simulate Windows dynamically for config.py, storage.py, and docs.py
            vault_dir = tmp_path / "MyVault"
            vault_dir.mkdir(parents=True, exist_ok=True)
            obs_json = roaming_app / "obsidian" / "obsidian.json"
            obs_json.parent.mkdir(parents=True, exist_ok=True)
            obs_json.write_text(
                json.dumps({"vaults": {"abc": {"path": str(vault_dir), "open": True, "ts": 100}}}),
                encoding="utf-8",
            )

            started_targets: list[str] = []

            def fake_startfile(target: str) -> None:
                started_targets.append(target)

            with (
                patch.object(sys, "platform", "win32"),
                patch.dict(os.environ, win_env, clear=False),
                patch.object(os, "startfile", fake_startfile, create=True),
            ):
                clear_backend_cache()
                cfg = load_config(create_if_missing=True)
                self.assertTrue((roaming_app / "pokepet" / "config.toml").is_file())

                db = PokepetDB()
                try:
                    self.assertEqual(db.db_path, local_app / "pokepet" / "pokepet.db")
                    self.assertTrue(db.db_path.is_file())
                finally:
                    db.close()

                detected_path, detected_name = detect_obsidian_vault(cfg)
                self.assertEqual(detected_path, vault_dir)
                self.assertEqual(detected_name, "MyVault")

                doc_info = open_docs(cfg=cfg, no_launch=False)
                self.assertTrue(doc_info["launched"])
                self.assertEqual(doc_info["method"], "startfile-obsidian")
                self.assertEqual(doc_info["local_doc"], local_app / "pokepet" / "docs" / "Pokepet.md")
                self.assertEqual(len(started_targets), 1)
                self.assertTrue(started_targets[0].startswith("obsidian://open?"))
                self.assertIn("vault=MyVault", started_targets[0])

    def test_tcp_loopback_ipc_roundtrip_and_secret_rejection(self) -> None:
        received_requests: list[dict] = []

        def handler(req: dict) -> dict:
            received_requests.append(dict(req))
            if req.get("cmd") == "status":
                return {"ok": True, "mode": "périmètre", "pets": ["Pikachu"]}
            return {"ok": True, "echo": req}

        # Non-loopback host must be refused
        with self.assertRaises(ValueError):
            TcpLoopbackIPCServer(handler, host="0.0.0.0")

        with tempfile.TemporaryDirectory() as tmp:
            info_file = Path(tmp) / "ipc.json"
            with TcpLoopbackIPCServer(handler, info_path=info_file) as srv:
                self.assertGreater(srv.port, 0)
                self.assertTrue(info_file.is_file())
                meta = read_ipc_info(info_file)
                self.assertIsNotNone(meta)
                assert meta is not None
                self.assertEqual(meta["host"], "127.0.0.1")
                self.assertEqual(meta["port"], srv.port)
                self.assertEqual(meta["token"], srv.token)
                self.assertEqual(len(meta["token"]), 64)

                # Valid client request via send_ipc_tcp
                resp = send_ipc_tcp({"cmd": "status"}, info_path=info_file)
                self.assertEqual(resp, {"ok": True, "mode": "périmètre", "pets": ["Pikachu"]})
                # Handler receives clean JSON command without internal token field
                self.assertEqual(len(received_requests), 1)
                self.assertEqual(received_requests[0], {"cmd": "status"})
                self.assertNotIn(IPC_TOKEN_FIELD, received_requests[0])

                # Wrong secret via client helper must be rejected and NOT invoke handler
                bad_resp = send_ipc_tcp(
                    {"cmd": "stop"},
                    info_path=info_file,
                    token_override="bad-secret-token",
                )
                self.assertEqual(bad_resp, {"ok": False, "error": "unauthorized"})
                self.assertEqual(len(received_requests), 1)

                # Missing secret on raw TCP socket must also be rejected
                with socket.create_connection(("127.0.0.1", srv.port), timeout=1.5) as raw_sock:
                    raw_sock.sendall(b'{"cmd":"stop"}\n')
                    raw_reply = json.loads(raw_sock.recv(4096).decode("utf-8").strip())
                self.assertEqual(raw_reply, {"ok": False, "error": "unauthorized"})
                self.assertEqual(len(received_requests), 1)

                # Automatic routing of send_ipc() when sys.platform == "win32"
                local_app = Path(tmp) / "LocalApp"
                win_ipc = local_app / "pokepet" / "ipc.json"
                win_ipc.parent.mkdir(parents=True, exist_ok=True)
                win_ipc.write_text(info_file.read_text(encoding="utf-8"), encoding="utf-8")
                with (
                    patch.object(sys, "platform", "win32"),
                    patch.dict(os.environ, {"LOCALAPPDATA": str(local_app)}, clear=False),
                ):
                    routed = send_ipc({"cmd": "add", "targets": ["Évoli"]})
                self.assertEqual(routed, {"ok": True, "echo": {"cmd": "add", "targets": ["Évoli"]}})
                self.assertEqual(len(received_requests), 2)

            # After server stops, ipc.json is cleaned up and client returns None
            self.assertFalse(info_file.exists())
            self.assertIsNone(send_ipc_tcp({"cmd": "status"}, info_path=info_file))

    def test_common_modules_importable_without_linux_dependencies(self) -> None:
        """All common modules and shims must import cleanly on Windows with gi/cairo/fcntl/termios blocked."""
        with tempfile.TemporaryDirectory() as tmp:
            probe = f"""
import importlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
from http.server import ThreadingHTTPServer
from importlib.abc import MetaPathFinder

BLOCKED = {{"gi", "cairo", "fcntl", "termios", "pwd", "grp", "resource"}}

# Drop any pre-loaded Linux-only stdlib modules if present
for mod in list(sys.modules):
    if mod.split(".", 1)[0] in BLOCKED:
        sys.modules.pop(mod, None)

class BlockLinuxModules(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split(".", 1)[0]
        if root in BLOCKED:
            raise ModuleNotFoundError(f"Blocked Linux module: {{fullname}}")
        return None

sys.meta_path.insert(0, BlockLinuxModules())
sys.platform = "win32"
os.environ["LOCALAPPDATA"] = {str(Path(tmp) / "Local")!r}
os.environ["APPDATA"] = {str(Path(tmp) / "Roaming")!r}
sys.path.insert(0, {str(ROOT_DIR)!r})

modules = [
    "pokepet",
    "pokepet.config",
    "pokepet.storage",
    "pokepet.docs",
    "pokepet.ipc",
    "pokepet.index",
    "pokepet.metadata",
    "pokepet.physics",
    "pokepet.behaviors",
    "pokepet.interactions",
    "pokepet.integrations",
    "pokepet.rpg",
    "pokepet.network",
    "pokepet.preview",
    "pokepet.bench",
    "pokepet.platform",
    "pokepet.platform.base",
    "pokepet.platform.windows",
    "pokepet.menu",
    "pokepet.hypr",
    "pokepet.render",
    "pokepet.engine",
    "pokepet.cli",
]
for mod_name in modules:
    importlib.import_module(mod_name)

import pokepet.platform as plat
import pokepet.engine as eng
assert plat.get_backend().name == "windows"
assert eng.parse_args(["Pikachu"]).pokemon == ["Pikachu"]
assert not any(m.split(".", 1)[0] in BLOCKED for m in sys.modules)
print("IMPORT_OK")
"""
            proc = subprocess.run(
                [sys.executable, "-c", probe],
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Linux-free import check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("IMPORT_OK", proc.stdout)

    def test_gitignore_contains_venv_entries(self) -> None:
        gi_lines = {
            line.strip()
            for line in (ROOT_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
        }
        self.assertIn(".venv/", gi_lines)
        self.assertIn("venv/", gi_lines)


if __name__ == "__main__":
    unittest.main()
