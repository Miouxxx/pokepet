"""Cross-platform IPC client/server (Unix domain socket on Linux, authenticated TCP loopback on Windows)."""

from __future__ import annotations

import ctypes
import hmac
import json
import os
import secrets
import socket
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from . import ipc_info_path, pid_path, socket_path

IPC_TOKEN_FIELD = "_ipc_token"
LOOPBACK_HOST = "127.0.0.1"
MAX_IPC_PAYLOAD_BYTES = 65536


def _recv_json_line(sock: socket.socket, max_bytes: int = MAX_IPC_PAYLOAD_BYTES) -> str:
    chunks: list[bytes] = []
    total = 0
    while total < max_bytes:
        data = sock.recv(min(65536, max_bytes - total))
        if not data:
            break
        chunks.append(data)
        total += len(data)
        if b"\n" in data:
            break
    raw = b"".join(chunks)
    if b"\n" in raw:
        raw = raw.split(b"\n", 1)[0]
    return raw.decode("utf-8", errors="replace").strip()


# --- Linux Unix Domain Socket Client ---

def send_ipc_unix(
    payload: dict[str, Any],
    timeout: float = 1.5,
    sock_path: Path | None = None,
) -> dict[str, Any] | None:
    """Send a JSON command over the Linux Unix domain socket."""
    if not hasattr(socket, "AF_UNIX"):
        return None
    sp = socket_path() if sock_path is None else Path(sock_path)
    if not sp.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(sp))
            sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            raw = _recv_json_line(sock)
        return json.loads(raw) if raw else {"ok": True}
    except OSError:
        return None
    except json.JSONDecodeError:
        return {"ok": False, "error": "Réponse IPC invalide"}


# --- Windows TCP Loopback (127.0.0.1 + ephemeral port + secret token in ipc.json) ---

def write_ipc_info(
    host: str,
    port: int,
    token: str,
    pid: int | None = None,
    path: Path | None = None,
) -> Path:
    """Persist TCP loopback IPC connection metadata to ipc.json atomically."""
    target = ipc_info_path() if path is None else Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "host": host,
        "port": int(port),
        "token": str(token),
        "pid": int(os.getpid() if pid is None else pid),
    }
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def read_ipc_info(path: Path | None = None) -> dict[str, Any] | None:
    """Read and validate TCP loopback IPC metadata from ipc.json."""
    target = ipc_info_path() if path is None else Path(path)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    host = str(data.get("host") or "").strip()
    token = str(data.get("token") or "")
    try:
        port = int(data.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if host != LOOPBACK_HOST or port <= 0 or port > 65535 or not token:
        return None
    return {
        "host": host,
        "port": port,
        "token": token,
        "pid": data.get("pid"),
    }


def clear_ipc_info(path: Path | None = None, expected_port: int | None = None) -> None:
    """Remove ipc.json if present (optionally only when matching expected_port)."""
    target = ipc_info_path() if path is None else Path(path)
    if not target.exists():
        return
    if expected_port is not None:
        info = read_ipc_info(target)
        if info is not None and int(info["port"]) != int(expected_port):
            return
    try:
        target.unlink()
    except OSError:
        pass


def send_ipc_tcp(
    payload: dict[str, Any],
    timeout: float = 1.5,
    info_path: Path | None = None,
    token_override: str | None = None,
) -> dict[str, Any] | None:
    """Send a JSON command over authenticated TCP loopback 127.0.0.1 using ipc.json."""
    info = read_ipc_info(info_path)
    if info is None:
        return None
    token = info["token"] if token_override is None else token_override
    wire_payload = dict(payload)
    wire_payload[IPC_TOKEN_FIELD] = token
    try:
        with socket.create_connection((info["host"], info["port"]), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall((json.dumps(wire_payload, ensure_ascii=False) + "\n").encode("utf-8"))
            raw = _recv_json_line(sock)
        return json.loads(raw) if raw else {"ok": True}
    except OSError:
        return None
    except json.JSONDecodeError:
        return {"ok": False, "error": "Réponse IPC invalide"}


class TcpLoopbackIPCServer:
    """Authenticated TCP loopback (127.0.0.1) IPC server speaking the same JSON protocol as Unix socket IPC."""

    def __init__(
        self,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        info_path: Path | None = None,
        token: str | None = None,
        host: str = LOOPBACK_HOST,
        port: int = 0,
    ) -> None:
        if host != LOOPBACK_HOST:
            raise ValueError(f"TcpLoopbackIPCServer only binds to {LOOPBACK_HOST}, got {host!r}")
        self.handler = handler
        self.info_path = ipc_info_path() if info_path is None else Path(info_path)
        self.token = token if token is not None else secrets.token_hex(32)
        self.host = LOOPBACK_HOST
        self._requested_port = int(port)
        self._bound_port: int = 0
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_ev = threading.Event()

    @property
    def port(self) -> int:
        return self._bound_port

    def start(self) -> bool:
        if self._sock is not None:
            return True
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self._requested_port))
            srv.listen(8)
            srv.settimeout(0.25)
            self._bound_port = int(srv.getsockname()[1])
            self._sock = srv
            self._stop_ev.clear()
            write_ipc_info(self.host, self._bound_port, self.token, path=self.info_path)
            self._thread = threading.Thread(
                target=self._accept_loop,
                daemon=True,
                name="pokepet-ipc-tcp",
            )
            self._thread.start()
            return True
        except OSError:
            self.stop()
            return False

    def _accept_loop(self) -> None:
        while not self._stop_ev.is_set():
            srv = self._sock
            if srv is None:
                break
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._serve_connection(conn)

    def _serve_connection(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(1.0)
            try:
                raw = _recv_json_line(conn)
                req = json.loads(raw) if raw else {}
            except Exception as exc:
                resp: dict[str, Any] = {"ok": False, "error": f"Requête invalide: {exc}"}
            else:
                if not isinstance(req, dict):
                    resp = {"ok": False, "error": "Requête invalide: objet JSON attendu"}
                else:
                    provided = req.pop(IPC_TOKEN_FIELD, None)
                    if not isinstance(provided, str) or not hmac.compare_digest(provided, self.token):
                        resp = {"ok": False, "error": "unauthorized"}
                    else:
                        try:
                            resp = self.handler(req)
                        except Exception as exc:
                            resp = {"ok": False, "error": str(exc)}
            try:
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass

    def stop(self) -> None:
        self._stop_ev.set()
        srv = self._sock
        self._sock = None
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive():
            th.join(timeout=1.5)
        if self._bound_port:
            clear_ipc_info(self.info_path, expected_port=self._bound_port)
            self._bound_port = 0

    def __enter__(self) -> TcpLoopbackIPCServer:
        if not self.start():
            raise OSError("Impossible de démarrer le serveur IPC TCP loopback")
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()


# --- Cross-platform IPC Router & Daemon Helpers ---

def send_ipc(payload: dict[str, Any], timeout: float = 1.5) -> dict[str, Any] | None:
    """Send an IPC JSON command using the active platform transport (Unix socket on Linux, TCP loopback on Windows)."""
    if sys.platform == "win32":
        return send_ipc_tcp(payload, timeout=timeout)
    return send_ipc_unix(payload, timeout=timeout)


def is_process_alive(pid: int) -> bool:
    """Check whether a process PID is currently running on Linux or Windows."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == 259  # STILL_ACTIVE
                return True
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_pid() -> int | None:
    pp = pid_path()
    if pp.is_file():
        try:
            pid = int(pp.read_text(encoding="utf-8").strip())
            if is_process_alive(pid):
                return pid
        except (ValueError, OSError):
            pass
    if sys.platform == "win32":
        info = read_ipc_info()
        if info and info.get("pid") is not None:
            try:
                pid = int(info["pid"])
                if is_process_alive(pid):
                    return pid
            except (TypeError, ValueError):
                pass
    return None


def is_running() -> bool:
    resp = send_ipc({"cmd": "status"}, timeout=0.6)
    if resp and resp.get("ok"):
        return True
    return read_pid() is not None


def find_layer_shell_lib() -> str | None:
    if sys.platform == "win32":
        return None
    for candidate in (
        "/usr/lib/libgtk-layer-shell.so",
        "/usr/lib/libgtk-layer-shell.so.0",
        "/usr/lib64/libgtk-layer-shell.so",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None
