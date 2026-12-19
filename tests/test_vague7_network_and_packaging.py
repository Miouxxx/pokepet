"""Permanent Vague 7 tests: GitHub/Arch packaging (#95), native C prototype (#96),
mobile Web UI & HTTP API (#99), multi-PC Link protocol (#100), and Discord RPC framing (#101)."""

from __future__ import annotations

import json
import struct
import unittest
import urllib.request
from pathlib import Path

from pokepet.network import (
    DiscordRichPresence,
    LinkPeerServer,
    WebControlServer,
    send_pet_to_peer,
    sign_link_payload,
    verify_link_message,
)


class TestVague7NetworkAndPackaging(unittest.TestCase):
    def test_web_control_server_ui_and_api(self) -> None:
        calls: list[dict] = []

        def fake_ipc(req: dict) -> dict:
            calls.append(req)
            if req.get("cmd") == "status":
                return {"ok": True, "mode": "périmètre", "scale": 2.0, "pets": [{"name": "Pikachu", "state": "WALK"}]}
            return {"ok": True, "echo": req.get("cmd")}

        srv = WebControlServer("127.0.0.1", 0, fake_ipc)
        self.assertTrue(srv.start())
        try:
            base = f"http://127.0.0.1:{srv.bound_port}"
            with urllib.request.urlopen(base + "/", timeout=2.0) as r:
                html = r.read().decode("utf-8")
                self.assertIn("Pokepet Remote", html)

            with urllib.request.urlopen(base + "/api/status", timeout=2.0) as r:
                st = json.loads(r.read().decode("utf-8"))
                self.assertTrue(st["ok"])
                self.assertEqual(st["pets"][0]["name"], "Pikachu")

            req = urllib.request.Request(
                base + "/api/action",
                data=json.dumps({"cmd": "attack"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2.0) as r:
                ans = json.loads(r.read().decode("utf-8"))
                self.assertTrue(ans["ok"])
                self.assertEqual(ans["echo"], "attack")
        finally:
            srv.stop()

    def test_link_peer_hmac_auth_and_transfer(self) -> None:
        payload = {"entry_id": "0025", "nickname": "Sparky", "is_shiny": True, "facing": 1}
        sig = sign_link_payload(payload, "topsecret")
        self.assertIsNotNone(verify_link_message({"payload": payload, "sig": sig}, "topsecret"))
        self.assertIsNone(verify_link_message({"payload": payload, "sig": "bad"}, "topsecret"))

        received: list[dict] = []
        srv = LinkPeerServer("127.0.0.1", 0, "mysecret", lambda p: received.append(p))
        self.assertTrue(srv.start())
        try:
            peer = f"127.0.0.1:{srv.bound_port}"
            # Wrong secret rejected
            self.assertFalse(send_pet_to_peer(peer, "wrong", payload))
            self.assertEqual(len(received), 0)
            # Valid secret accepted
            self.assertTrue(send_pet_to_peer(peer, "mysecret", payload))
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["entry_id"], "0025")
        finally:
            srv.stop()

    def test_discord_rpc_binary_framing(self) -> None:
        frame = DiscordRichPresence.encode_frame(1, {"cmd": "SET_ACTIVITY"})
        op, length = struct.unpack("<II", frame[:8])
        self.assertEqual(op, 1)
        self.assertEqual(length, len(frame) - 8)
        decoded = json.loads(frame[8:].decode("utf-8"))
        self.assertEqual(decoded["cmd"], "SET_ACTIVITY")

    def test_github_packaging_and_native_files_exist(self) -> None:
        root = Path(__file__).resolve().parent.parent
        for rel in (
            "README.md",
            "LICENSE",
            "pyproject.toml",
            ".gitignore",
            "packaging/arch/PKGBUILD",
            "native/pokepet_native.c",
            "native/Makefile",
        ):
            self.assertTrue((root / rel).is_file(), f"Missing {rel}")
        gi = (root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("SpriteCollab/", gi)
        self.assertIn("*.db", gi)
        self.assertIn("userdata/", gi)


if __name__ == "__main__":
    unittest.main()
