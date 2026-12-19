"""Unix domain socket IPC client and daemon process helpers."""

from __future__ import annotations

import json
import os
import socket
from typing import Any

from . import pid_path, socket_path


def send_ipc(payload: dict[str, Any], timeout: float = 1.5) -> dict[str, Any] | None:
    sp = socket_path()
    if not sp.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(sp))
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            chunks: list[bytes] = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        return json.loads(raw) if raw else {"ok": True}
    except OSError:
        return None
    except json.JSONDecodeError:
        return {"ok": False, "error": "Réponse IPC invalide"}


def read_pid() -> int | None:
    pp = pid_path()
    if not pp.is_file():
        return None
    try:
        pid = int(pp.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except (ValueError, OSError):
        return None


def is_running() -> bool:
    resp = send_ipc({"cmd": "status"}, timeout=0.6)
    if resp and resp.get("ok"):
        return True
    return read_pid() is not None


def find_layer_shell_lib() -> str | None:
    for candidate in (
        "/usr/lib/libgtk-layer-shell.so",
        "/usr/lib/libgtk-layer-shell.so.0",
        "/usr/lib64/libgtk-layer-shell.so",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None
