"""Vague 6 system integrations: CPU/GPU without waking D3cold (#47), battery/eco (#48/#55),
MPRIS music dance (#49), DBus notifications (#50), Pomodoro (#52), Webhook/MQTT (#57),
logind PrepareForSleep (#60), night tint (#61), wallpaper palette (#62), daily welcome (#63)."""

from __future__ import annotations

import colorsys
import datetime
import json
import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from PIL import Image

LOG = logging.getLogger("pokepet")


# --- #47 CPU & dGPU-safe GPU Load Monitor ---

class CpuGpuMonitor:
    """Read /proc/stat CPU % and sysfs GPU load WITHOUT ever waking a D3cold dGPU (#47)."""

    def __init__(self) -> None:
        self._prev_total: int = 0
        self._prev_idle: int = 0

    def read_cpu_pct(self) -> float:
        try:
            line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
            parts = [int(x) for x in line.split()[1:9]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            total = sum(parts)
        except Exception:
            return 0.0
        if self._prev_total <= 0:
            self._prev_total = total
            self._prev_idle = idle
            return 0.0
        dt = max(1, total - self._prev_total)
        di = max(0, idle - self._prev_idle)
        self._prev_total = total
        self._prev_idle = idle
        return max(0.0, min(100.0, (1.0 - di / dt) * 100.0))

    @staticmethod
    def is_nvidia_dgpu_awake() -> bool:
        """Return True ONLY if an NVIDIA DRM card is explicitly 'active' (never wake D3cold!)."""
        drm = Path("/sys/class/drm")
        if not drm.is_dir():
            return False
        for card in sorted(drm.glob("card[0-9]")):
            dev = card / "device"
            try:
                vendor = (dev / "vendor").read_text(encoding="utf-8").strip().lower()
                if vendor != "0x10de":
                    continue
                status = (dev / "power" / "runtime_status").read_text(encoding="utf-8").strip().lower()
                if status == "active":
                    return True
            except OSError:
                continue
        return False

    def read_gpu_pct(self) -> float | None:
        """Read GPU utilization safely via sysfs; only call nvidia-smi when dGPU is already active."""
        drm = Path("/sys/class/drm")
        if drm.is_dir():
            for card in sorted(drm.glob("card[0-9]")):
                busy = card / "device" / "gpu_busy_percent"
                if busy.is_file():
                    try:
                        status_p = card / "device" / "power" / "runtime_status"
                        if status_p.is_file() and status_p.read_text(encoding="utf-8").strip().lower() != "active":
                            continue
                        return float(busy.read_text(encoding="utf-8").strip())
                    except Exception:
                        pass
        if self.is_nvidia_dgpu_awake():
            try:
                r = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                    check=False,
                )
                if r.returncode == 0 and r.stdout.strip():
                    return float(r.stdout.strip().splitlines()[0])
            except Exception:
                pass
        return None


# --- #48 & #55 Battery & Power Supply ---

@dataclass
class BatteryStatus:
    has_battery: bool = False
    capacity: int = 100
    on_ac: bool = True
    charging: bool = False


def read_battery_status() -> BatteryStatus:
    """Read /sys/class/power_supply for battery level and AC status (#48/#55)."""
    ps = Path("/sys/class/power_supply")
    if not ps.is_dir():
        return BatteryStatus()
    cap = 100
    has_bat = False
    charging = False
    on_ac: bool | None = None

    for item in sorted(ps.iterdir()):
        try:
            ptype = (item / "type").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if ptype == "battery" and item.name.upper().startswith("BAT"):
            has_bat = True
            try:
                cap = int((item / "capacity").read_text(encoding="utf-8").strip())
            except Exception:
                pass
            try:
                st = (item / "status").read_text(encoding="utf-8").strip().lower()
                charging = st == "charging"
                if st in ("charging", "full", "not charging"):
                    on_ac = True
                elif st == "discharging":
                    on_ac = False
            except OSError:
                pass
        elif ptype == "mains":
            try:
                if (item / "online").read_text(encoding="utf-8").strip() == "1":
                    on_ac = True
                elif on_ac is None:
                    on_ac = False
            except OSError:
                pass

    return BatteryStatus(
        has_battery=has_bat,
        capacity=max(0, min(100, cap)),
        on_ac=True if on_ac is None else on_ac,
        charging=charging,
    )


# --- #49 Music Dance via playerctl / MPRIS ---

def is_music_playing() -> bool:
    """Return True if an MPRIS media player reports 'Playing' via playerctl (#49)."""
    try:
        r = subprocess.run(
            ["playerctl", "status"],
            capture_output=True,
            text=True,
            timeout=0.35,
            check=False,
        )
        return r.returncode == 0 and r.stdout.strip().lower() == "playing"
    except (OSError, subprocess.SubprocessError):
        return False


# --- #50 DBus Notifications & #60 logind PrepareForSleep ---

class LogindSleepWatcher:
    """Listen to org.freedesktop.login1.Manager PrepareForSleep over system DBus (#60)."""

    def __init__(self, on_sleep_change: Callable[[bool], None]) -> None:
        self.on_sleep_change = on_sleep_change
        self._conn: Any = None
        self._sub_id: int | None = None

    def start(self) -> bool:
        try:
            from gi.repository import Gio
            conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._conn = conn
            self._sub_id = conn.signal_subscribe(
                "org.freedesktop.login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                "/org/freedesktop/login1",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_signal,
            )
            return True
        except Exception as exc:
            LOG.debug("DBus logind PrepareForSleep indisponible: %s", exc)
            return False

    def _on_signal(self, _conn: Any, _sender: Any, _path: Any, _iface: Any, _sig: Any, params: Any) -> None:
        try:
            going_to_sleep = bool(params.unpack()[0])
            self.on_sleep_change(going_to_sleep)
        except Exception:
            pass

    def stop(self) -> None:
        if self._conn is not None and self._sub_id is not None:
            try:
                self._conn.signal_unsubscribe(self._sub_id)
            except Exception:
                pass
        self._sub_id = None
        self._conn = None


class DBusNotificationWatcher:
    """Optional light watcher on org.freedesktop.Notifications signals (#50, OFF by default)."""

    def __init__(self, on_notify: Callable[[], None]) -> None:
        self.on_notify = on_notify
        self._conn: Any = None
        self._sub_id: int | None = None

    def start(self) -> bool:
        try:
            from gi.repository import Gio
            conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._conn = conn
            self._sub_id = conn.signal_subscribe(
                None,
                "org.freedesktop.Notifications",
                None,
                "/org/freedesktop/Notifications",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_signal,
            )
            return True
        except Exception as exc:
            LOG.debug("DBus Notifications watcher indisponible: %s", exc)
            return False

    def _on_signal(self, *_args: Any) -> None:
        try:
            self.on_notify()
        except Exception:
            pass

    def stop(self) -> None:
        if self._conn is not None and self._sub_id is not None:
            try:
                self._conn.signal_unsubscribe(self._sub_id)
            except Exception:
                pass
        self._sub_id = None
        self._conn = None


# --- #52 Pomodoro ---

@dataclass
class PomodoroTimer:
    work_s: float = 1500.0
    break_s: float = 300.0
    phase: str = "work"  # "work" or "break"
    remaining_s: float = 1500.0
    active: bool = False
    cycles: int = 0

    def start(self, work_min: float = 25.0, break_min: float = 5.0) -> None:
        self.work_s = max(5.0, float(work_min) * 60.0)
        self.break_s = max(5.0, float(break_min) * 60.0)
        self.phase = "work"
        self.remaining_s = self.work_s
        self.active = True

    def stop(self) -> None:
        self.active = False

    def tick(self, dt_s: float) -> str | None:
        """Advance timer; returns 'break_start' or 'work_start' on phase transition."""
        if not self.active:
            return None
        self.remaining_s -= dt_s
        if self.remaining_s <= 0.0:
            if self.phase == "work":
                self.phase = "break"
                self.remaining_s = self.break_s
                self.cycles += 1
                return "break_start"
            self.phase = "work"
            self.remaining_s = self.work_s
            return "work_start"
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "phase": self.phase,
            "remaining_s": round(max(0.0, self.remaining_s), 1),
            "cycles": self.cycles,
        }


# --- #57 Local HTTP Webhook & optional MQTT ---

class WebhookServer:
    """Lightweight local HTTP webhook endpoint for Home Assistant / homelab (#57, OFF by default)."""

    def __init__(self, host: str, port: int, on_payload: Callable[[dict[str, Any]], None]) -> None:
        self.host = host
        self.port = int(port)
        self.on_payload = on_payload
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        cb = self.on_payload

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(min(length, 65536)).decode("utf-8", errors="replace")
                try:
                    data = json.loads(raw) if raw.strip() else {}
                except json.JSONDecodeError:
                    self.send_response(400)
                    self.end_headers()
                    return
                if isinstance(data, dict):
                    cb(data)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}\n')

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
            self._server.daemon_threads = True
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="pokepet-webhook")
            self._thread.start()
            return True
        except OSError as exc:
            LOG.warning("Impossible de démarrer le webhook sur %s:%d (%s)", self.host, self.port, exc)
            return False

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


class OptionalMqttBridge:
    """Optional MQTT subscriber using paho-mqtt if installed (#57, OFF by default)."""

    def __init__(self, host: str, port: int, topic: str, on_payload: Callable[[dict[str, Any]], None]) -> None:
        self.host = host
        self.port = int(port)
        self.topic = topic
        self.on_payload = on_payload
        self._client: Any = None

    def start(self) -> bool:
        try:
            import paho.mqtt.client as mqtt  # type: ignore
        except ImportError:
            LOG.debug("paho-mqtt non installé, bridge MQTT ignoré.")
            return False
        try:
            client = mqtt.Client()

            def _on_msg(_c: Any, _u: Any, msg: Any) -> None:
                try:
                    data = json.loads(msg.payload.decode("utf-8", errors="replace"))
                    if isinstance(data, dict):
                        self.on_payload(data)
                except Exception:
                    pass

            client.on_message = _on_msg
            client.connect(self.host, self.port, keepalive=60)
            client.subscribe(self.topic)
            client.loop_start()
            self._client = client
            return True
        except Exception as exc:
            LOG.debug("Bridge MQTT indisponible: %s", exc)
            return False

    def stop(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None


# --- #61 Auto Night Tint, #62 Wallpaper Palette Bias, #63 Daily Welcome ---

def night_tint_hex(hour: int | None = None) -> str:
    """Return gentle warm-dim hex tint after 23:00 until 06:00 (#61)."""
    h = datetime.datetime.now().hour if hour is None else int(hour) % 24
    if h >= 23 or h < 6:
        return "#40385c"
    return ""


def dominant_rgb_to_pokemon_types(r: int, g: int, b: int) -> set[str]:
    """Map an RGB dominant wallpaper color to matching Pokémon types via HSV (#62)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v < 0.22:
        return {"dark", "ghost"}
    if s < 0.16:
        return {"normal", "steel", "ice"} if v > 0.72 else {"rock", "steel", "normal"}
    deg = h * 360.0
    if deg < 28 or deg >= 340:
        return {"fire", "fighting"}
    if deg < 65:
        return {"electric", "ground"}
    if deg < 155:
        return {"grass", "bug"}
    if deg < 205:
        return {"ice", "water"}
    if deg < 255:
        return {"water", "dragon"}
    if deg < 305:
        return {"ghost", "poison", "psychic"}
    return {"fairy", "psychic"}


def detect_active_wallpaper() -> Path | None:
    """Detect current wallpaper under Hyprland (swww / hyprpaper / standard wallpaper dirs) (#62)."""
    for cmd in (["swww", "query"], ["hyprctl", "hyprpaper", "listactive"]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=0.6, check=False)
            if r.returncode == 0 and r.stdout:
                for token in r.stdout.replace("=", " ").split():
                    p = Path(token.strip())
                    if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                        return p
        except (OSError, subprocess.SubprocessError):
            continue
    for pic_dir in (
        Path.home() / "Pictures" / "Wallpapers",
        Path.home() / "Pictures",
        Path.home() / ".config" / "hypr" / "wallpapers",
    ):
        if pic_dir.is_dir():
            for p in sorted(pic_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    return p
    return None


def wallpaper_palette_types(image_path: Path | None = None) -> set[str]:
    """Extract dominant color of active wallpaper with Pillow and return matching Pokémon types (#62)."""
    path = image_path or detect_active_wallpaper()
    if path is None or not path.is_file():
        return set()
    try:
        with Image.open(path) as im:
            small = im.convert("RGB").resize((24, 24), Image.Resampling.BILINEAR)
            pixels = list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())
            if not pixels:
                return set()
            avg_r = sum(p[0] for p in pixels) // len(pixels)
            avg_g = sum(p[1] for p in pixels) // len(pixels)
            avg_b = sum(p[2] for p in pixels) // len(pixels)
            return dominant_rgb_to_pokemon_types(avg_r, avg_g, avg_b)
    except Exception:
        return set()


def check_and_mark_daily_welcome(db: Any) -> bool:
    """Return True on the first launch of the current calendar day (#63)."""
    if db is None:
        return False
    today = datetime.date.today().isoformat()
    try:
        st = db.load_session("daily_welcome") or {}
        if st.get("date") == today:
            return False
        db.save_session("daily_welcome", {"date": today})
        return True
    except Exception:
        return False
