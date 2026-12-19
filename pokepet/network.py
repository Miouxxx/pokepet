"""Vague 7 networking: mobile Web UI & HTTP API (#99), multi-PC screen crossing Link (#100),
and pure-Python local Discord Rich Presence IPC (#101). All disabled by default."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

LOG = logging.getLogger("pokepet")

# --- #99 Mini HTTP API & Responsive Mobile Web UI ---

MOBILE_UI_HTML = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Pokepet Remote</title>
<style>
  :root{--bg:#11111b;--card:#1e1e2e;--fg:#cdd6f4;--acc:#89b4fa;--gold:#f9e2af;--ok:#a6e3a1;--err:#f38ba8;}
  *{box-sizing:border-box;font-family:system-ui,-apple-system,sans-serif;}
  body{margin:0;padding:16px;background:var(--bg);color:var(--fg);max-width:520px;margin-inline:auto;}
  h1{margin:0 0 12px;font-size:1.3rem;display:flex;align-items:center;justify-content:space-between;}
  .card{background:var(--card);border-radius:14px;padding:14px;margin-bottom:12px;}
  .grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;}
  button{background:#313244;color:var(--fg);border:none;border-radius:10px;padding:12px 10px;font-size:.95rem;font-weight:600;cursor:pointer;}
  button:active{transform:scale(.97);background:var(--acc);color:#11111b;}
  .row{display:flex;gap:8px;margin-top:8px;}
  input{flex:1;background:#181825;color:var(--fg);border:1px solid #45475a;border-radius:10px;padding:10px;}
  .pet{padding:6px 0;border-bottom:1px solid #313244;display:flex;justify-content:space-between;font-size:.92rem;}
  .pet:last-child{border-bottom:none;}
  .shiny{color:var(--gold);}
  #msg{font-size:.85rem;color:var(--ok);min-height:1.2em;margin-top:6px;}
</style>
</head>
<body>
  <h1><span>🐾 Pokepet Remote</span><small id="mode" style="color:#a6adc8"></small></h1>
  <div class="card">
    <div id="pets">Chargement…</div>
    <div id="msg"></div>
  </div>
  <div class="card">
    <div class="grid">
      <button onclick="act('attack')">⚔️ Attaque</button>
      <button onclick="act('random')">🎲 Aléatoire</button>
      <button onclick="act('pet',{instant:true})">💖 Caresser</button>
      <button onclick="act('duel')">🥊 Duel</button>
      <button onclick="act('berry')">🫐 Baie</button>
      <button onclick="act('egg',{seconds:12})">🥚 Œuf</button>
      <button onclick="act('mega')">🧬 Méga</button>
      <button onclick="act('zen')">🧘 Mode Zen</button>
      <button onclick="act('labels',{seconds:5})">🏷️ Noms</button>
      <button onclick="act('celebrate')">🎉 Célébrer</button>
    </div>
    <div class="row">
      <input id="addName" placeholder="Ajouter un Pokémon (FR/EN)…"/>
      <button onclick="addPoke()">+ Ajouter</button>
    </div>
  </div>
<script>
async function refresh(){
  try{
    const r=await fetch('/api/status'); const d=await r.json();
    document.getElementById('mode').textContent=d.ok?(d.mode+' · '+d.scale+'x'):'arrêté';
    const box=document.getElementById('pets');
    if(!d.ok||!d.pets||!d.pets.length){box.textContent='Aucun Pokémon actif.';return;}
    box.innerHTML=d.pets.map(p=>`<div class="pet"><span class="${p.is_shiny?'shiny':''}">${p.is_shiny?'✨ ':''}${p.nickname||p.bilingual_name||p.name}</span><small>${p.state} · ${p.edge_fr||''}</small></div>`).join('');
  }catch(e){document.getElementById('pets').textContent='Erreur de connexion';}
}
async function act(cmd, extra){
  const body=Object.assign({cmd}, extra||{});
  const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json();
  document.getElementById('msg').textContent=d.ok?'OK ('+cmd+')':('Erreur: '+(d.error||'?'));
  setTimeout(refresh, 200);
}
function addPoke(){
  const v=document.getElementById('addName').value.trim();
  if(!v)return;
  act('add',{targets:[v]});
  document.getElementById('addName').value='';
}
refresh(); setInterval(refresh, 2500);
</script>
</body>
</html>
"""


class WebControlServer:
    """Local HTTP API + responsive mobile Web UI forwarding commands to Pokepet (#99)."""

    def __init__(
        self,
        host: str,
        port: int,
        dispatch_ipc: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self.host = host
        self.port = int(port)
        self.dispatch_ipc = dispatch_ipc
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        return self._server.server_port if self._server is not None else self.port

    def start(self) -> bool:
        dispatcher = self.dispatch_ipc

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def _send_json(self, code: int, obj: dict[str, Any]) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path in ("/", "/index.html"):
                    raw = MOBILE_UI_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if self.path == "/api/status":
                    resp = dispatcher({"cmd": "status"})
                    self._send_json(200, resp or {"ok": False, "error": "inactive"})
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:
                if self.path != "/api/action":
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(min(length, 65536)).decode("utf-8", errors="replace")
                try:
                    req = json.loads(raw) if raw.strip() else {}
                except json.JSONDecodeError:
                    self._send_json(400, {"ok": False, "error": "invalid json"})
                    return
                if not isinstance(req, dict):
                    self._send_json(400, {"ok": False, "error": "object expected"})
                    return
                if req.get("cmd") == "random":
                    req = {"cmd": "replace", "random": True, "count": int(req.get("count") or 2)}
                resp = dispatcher(req)
                self._send_json(200, resp or {"ok": False, "error": "dispatch failed"})

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
            self._server.daemon_threads = True
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="pokepet-web")
            self._thread.start()
            return True
        except OSError as exc:
            LOG.warning("Impossible de démarrer pokepet web sur %s:%d (%s)", self.host, self.port, exc)
            return False

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


# --- #100 Multi-PC Screen Crossing Protocol (TCP/JSON + HMAC shared secret) ---

def sign_link_payload(payload: dict[str, Any], secret: str) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def verify_link_message(msg: dict[str, Any], secret: str) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return None
    payload = msg.get("payload")
    sig = str(msg.get("sig") or "")
    if not isinstance(payload, dict):
        return None
    if secret:
        expected = sign_link_payload(payload, secret)
        if not hmac.compare_digest(sig, expected):
            return None
    return payload


def send_pet_to_peer(
    peer_addr: str,
    secret: str,
    pet_payload: dict[str, Any],
    timeout: float = 1.5,
) -> bool:
    """Send a Pokémon crossing packet to a remote Pokepet peer over LAN/Tailscale TCP (#100)."""
    if ":" not in peer_addr:
        return False
    host, port_s = peer_addr.rsplit(":", 1)
    try:
        port = int(port_s)
    except ValueError:
        return False
    envelope = {
        "payload": pet_payload,
        "sig": sign_link_payload(pet_payload, secret) if secret else "",
    }
    raw = (json.dumps(envelope, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        with socket.create_connection((host.strip(), port), timeout=timeout) as s:
            s.sendall(raw)
            ack = s.recv(1024).decode("utf-8", errors="replace").strip()
            return '"ok": true' in ack or '"ok":true' in ack
    except OSError as exc:
        LOG.debug("Échec envoi pokepet link vers %s: %s", peer_addr, exc)
        return False


class LinkPeerServer:
    """TCP/JSON listener receiving Pokémon crossing from a paired PC (#100)."""

    def __init__(
        self,
        host: str,
        port: int,
        secret: str,
        on_pet_arrival: Callable[[dict[str, Any]], None],
    ) -> None:
        self.host = host
        self.port = int(port)
        self.secret = secret
        self.on_pet_arrival = on_pet_arrival
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_ev = threading.Event()

    @property
    def bound_port(self) -> int:
        if self._sock is not None:
            return int(self._sock.getsockname()[1])
        return self.port

    def start(self) -> bool:
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self.port))
            srv.listen(4)
            srv.settimeout(0.5)
            self._sock = srv
            self._stop_ev.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="pokepet-link")
            self._thread.start()
            return True
        except OSError as exc:
            LOG.warning("Impossible d'ouvrir le serveur pokepet link (%s:%d): %s", self.host, self.port, exc)
            return False

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop_ev.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(1.5)
                try:
                    raw = conn.recv(16384).decode("utf-8", errors="replace").strip()
                    msg = json.loads(raw) if raw else {}
                    payload = verify_link_message(msg, self.secret)
                    if payload is not None:
                        self.on_pet_arrival(payload)
                        conn.sendall(b'{"ok":true}\n')
                    else:
                        conn.sendall(b'{"ok":false,"error":"unauthorized"}\n')
                except Exception:
                    try:
                        conn.sendall(b'{"ok":false}\n')
                    except OSError:
                        pass

    def stop(self) -> None:
        self._stop_ev.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


# --- #101 Pure-Python Discord Rich Presence IPC ---

class DiscordRichPresence:
    """Pure-Python local Discord IPC Rich Presence client (zero external deps, OFF by default #101)."""

    DEFAULT_CLIENT_ID = "1234567890123456789"

    def __init__(self, client_id: str = DEFAULT_CLIENT_ID) -> None:
        self.client_id = client_id
        self._sock: socket.socket | None = None
        self._nonce = 0

    @staticmethod
    def find_ipc_socket() -> Path | None:
        if not hasattr(socket, "AF_UNIX"):
            return None
        uid = os.getuid() if hasattr(os, "getuid") else 0
        bases = [
            os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}",
            "/tmp",
        ]
        for base in bases:
            for i in range(10):
                for sub in ("", "app/com.discordapp.Discord", "snap.discord"):
                    p = Path(base) / sub / f"discord-ipc-{i}" if sub else Path(base) / f"discord-ipc-{i}"
                    if p.exists():
                        return p
        return None

    @staticmethod
    def encode_frame(opcode: int, payload: dict[str, Any]) -> bytes:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return struct.pack("<II", opcode, len(body)) + body

    def connect(self) -> bool:
        if not hasattr(socket, "AF_UNIX"):
            return False
        p = self.find_ipc_socket()
        if p is None:
            return False
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(1.0)
            s.connect(str(p))
            s.sendall(self.encode_frame(0, {"v": 1, "client_id": self.client_id}))
            s.recv(4096)
            self._sock = s
            return True
        except OSError:
            self.close()
            return False

    def update_activity(self, details: str, state: str = "Sur Hyprland") -> bool:
        if self._sock is None and not self.connect():
            return False
        assert self._sock is not None
        self._nonce += 1
        payload = {
            "cmd": "SET_ACTIVITY",
            "args": {
                "pid": os.getpid(),
                "activity": {
                    "details": details[:128],
                    "state": state[:128],
                    "timestamps": {"start": int(time.time())},
                },
            },
            "nonce": f"pokepet-{self._nonce}",
        }
        try:
            self._sock.sendall(self.encode_frame(1, payload))
            return True
        except OSError:
            self.close()
            return False

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
