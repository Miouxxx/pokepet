"""Vague 5 RPG & Shiny Hunting mechanics: retro 8-bit shiny chime (#31), evolution (#32),
Shiny Charm (#40), Mega Evolution (#41), falling berries (#42), Pokémon Egg (#43),
Ultra-Shiny squares (#44), Open-Meteo weather bias (#46), wild catch (#37), and desktop notifications (#76)."""

from __future__ import annotations

import json
import math
import random
import struct
import subprocess
import time
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from . import SHARE_DIR

WEATHER_CACHE_FILE = SHARE_DIR / "weather_cache.json"
SHINY_WAV_PATH = Path("/tmp/pokepet_shiny_chime.wav")

BERRY_COLORS: dict[str, tuple[float, float, float]] = {
    "Oran": (0.20, 0.56, 0.96),
    "Sitrus": (0.98, 0.84, 0.22),
    "Pecha": (0.98, 0.56, 0.78),
    "Cheri": (0.94, 0.22, 0.24),
    "Lum": (0.32, 0.84, 0.42),
}


def shiny_charm_status(unique_dex_seen: int, total_species: int = 1025) -> dict[str, Any]:
    """Compute local Pokédex completion and Shiny Charm unlock status (#40)."""
    total = max(1, int(total_species))
    pct = (unique_dex_seen / total) * 100.0
    threshold_species = 50
    unlocked = unique_dex_seen >= threshold_species or pct >= 15.0
    bonus_rate = 0.05 if unlocked else 0.0
    return {
        "unique_species": unique_dex_seen,
        "total_species": total,
        "completion_pct": round(pct, 2),
        "unlocked": unlocked,
        "threshold_species": threshold_species,
        "bonus_rate": bonus_rate,
    }


def synthesize_shiny_chime_wav(path: Path = SHINY_WAV_PATH, volume: float = 0.35) -> Path:
    """Synthesize a crisp copyright-free 8-bit sparkle arpeggio WAV in pure Python (#31)."""
    sample_rate = 22050
    vol = max(0.02, min(1.0, float(volume)))
    # Bright 8-bit square-wave arpeggio: C6 -> E6 -> G6 -> B6 -> C7
    notes = [(1046.5, 0.065), (1318.5, 0.065), (1568.0, 0.065), (1975.5, 0.075), (2093.0, 0.16)]
    frames = bytearray()
    for freq, dur in notes:
        n_samples = int(sample_rate * dur)
        for i in range(n_samples):
            t = i / sample_rate
            env = max(0.0, 1.0 - (i / max(1, n_samples))) ** 0.7
            # Softened square wave (fundamental + 3rd harmonic)
            val = (math.sin(math.tau * freq * t) + 0.30 * math.sin(math.tau * 3.0 * freq * t)) * 0.72
            sample = int(max(-32767, min(32767, val * env * vol * 24000)))
            frames.extend(struct.pack("<h", sample))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return path


def play_shiny_chime(volume: float = 0.35) -> bool:
    """Play the synthesized 8-bit shiny chime non-blocking via pw-play / paplay (#31)."""
    try:
        wav = synthesize_shiny_chime_wav(volume=volume)
    except OSError:
        return False
    for player in ("pw-play", "paplay", "aplay"):
        try:
            subprocess.Popen(
                [player, str(wav)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            return True
        except OSError:
            continue
    return False


def notify_shiny_encounter(entry: dict[str, Any], sprite_dir: Path, ultra_shiny: bool = False) -> bool:
    """Send a discreet desktop notification with a sprite PNG thumbnail via notify-send (#76)."""
    icon_arg: list[str] = []
    thumb_path = Path(f"/tmp/pokepet_shiny_{entry['dex']}.png")
    for anim_name in ("Idle-Anim.png", "Walk-Anim.png"):
        sheet = sprite_dir / anim_name
        if sheet.is_file():
            try:
                with Image.open(sheet) as im:
                    rgba = im.convert("RGBA")
                    # Grab a clean upper-left tile
                    tw = min(rgba.width, max(24, rgba.width // max(1, rgba.width // 40)))
                    th = min(rgba.height, max(24, rgba.height // max(1, rgba.height // 40)))
                    crop = rgba.crop((0, 0, min(tw, rgba.width), min(th, rgba.height)))
                    crop = crop.resize((64, 64), Image.Resampling.NEAREST)
                    crop.save(thumb_path)
                    icon_arg = ["-i", str(thumb_path)]
                    break
            except Exception:
                pass

    title = "✨ Ultra-Shiny apparu !" if ultra_shiny else "✨ Pokémon Shiny apparu !"
    name_fr = entry.get("display_name_fr") or entry.get("display_name") or "Pokémon"
    body = f"{name_fr} (#{entry.get('dex_str', '0000')}) vient d'apparaître sur ton bureau !"
    try:
        subprocess.Popen(
            ["notify-send", "-a", "Pokepet", "-t", "4500", *icon_arg, title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except OSError:
        return False


def find_next_evolution(entry: dict[str, Any], index: Any) -> dict[str, Any] | None:
    """Find the next evolutionary stage in index from entry['evolution_chain'] (#32)."""
    chain = entry.get("evolution_chain") or []
    if not isinstance(chain, list) or len(chain) < 2:
        return None
    cur_dex = int(entry.get("dex") or 0)
    try:
        pos = [int(x) for x in chain].index(cur_dex)
    except ValueError:
        return None
    if pos + 1 >= len(chain):
        return None
    next_dex = int(chain[pos + 1])
    next_base = index.get_by_dex(next_dex)
    if next_base is None:
        return None
    if entry.get("is_shiny"):
        sh = index.get_shiny_variant(next_base, complete_only=False)
        if sh is not None:
            return sh
    return next_base


def find_mega_form(entry: dict[str, Any], index: Any) -> dict[str, Any] | None:
    """Find a playable Mega Evolution form for the given Pokémon (#41)."""
    cur_form = str(entry.get("form") or "").lower()
    if "mega" in cur_form:
        return None
    dex = int(entry.get("dex") or 0)
    want_shiny = bool(entry.get("is_shiny"))
    candidates = []
    for f in index.all_forms_for_dex(dex):
        fl = str(f.get("form") or "").lower()
        if "mega" not in fl:
            continue
        if bool(f.get("is_shiny")) == want_shiny:
            candidates.append(f)
    if not candidates:
        candidates = [f for f in index.all_forms_for_dex(dex) if "mega" in str(f.get("form") or "").lower()]
    if not candidates:
        return None
    return random.choice(candidates)


def weather_code_to_types(wmo_code: int, temp_c: float, is_day: bool) -> set[str]:
    """Map WMO Open-Meteo weather code + temperature + day/night to Pokémon types (#46)."""
    if wmo_code in (71, 73, 75, 77, 85, 86) or temp_c <= 1.0:
        return {"ice"}
    if wmo_code in (95, 96, 99):
        return {"electric", "water"}
    if wmo_code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return {"water", "electric"}
    if not is_day:
        return {"ghost", "dark", "psychic"}
    if wmo_code in (45, 48):
        return {"ghost", "fairy", "poison"}
    if wmo_code in (0, 1) and temp_c >= 20.0:
        return {"fire", "grass"}
    if wmo_code in (0, 1):
        return {"grass", "flying", "fire"}
    return {"normal", "flying", "grass"}


def fetch_weather_types(
    lat: float,
    lon: float,
    cache_path: Path = WEATHER_CACHE_FILE,
    ttl_s: float = 1800.0,
) -> tuple[set[str], str]:
    """Fetch Open-Meteo current weather (no API key, 30-min cache) and return (types, summary) (#46)."""
    now = time.time()
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if now - float(cached.get("ts", 0)) < ttl_s:
                return set(cached.get("types") or []), str(cached.get("summary") or "cache")
        except Exception:
            pass

    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat:.4f}&longitude={lon:.4f}"
        f"&current=temperature_2m,weather_code,is_day"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "pokepet/1.0"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cur = data.get("current") or {}
        code = int(cur.get("weather_code", 0))
        temp = float(cur.get("temperature_2m", 15.0))
        is_day = bool(int(cur.get("is_day", 1)))
        types = weather_code_to_types(code, temp, is_day)
        summary = f"WMO={code}, {temp:.1f}°C, {'jour' if is_day else 'nuit'}"
        try:
            cache_path.write_text(
                json.dumps({"ts": now, "types": sorted(types), "summary": summary}),
                encoding="utf-8",
            )
        except OSError:
            pass
        return types, summary
    except Exception:
        return set(), "indisponible"


@dataclass
class FallingBerry:
    """Pixel-art berry falling onto a floor for Pokémon to chase & eat (#42)."""
    name: str
    gx: float
    gy: float
    target_y: float
    vy: float = 0.0
    landed: bool = False
    age: float = 0.0
    max_age: float = 25.0
    color: tuple[float, float, float] = (0.20, 0.56, 0.96)


@dataclass
class PokemonEgg:
    """Pokémon Egg trembling progressively before hatching into a new Pokémon (#43)."""
    s: float
    gx: float
    gy: float
    age: float = 0.0
    hatch_seconds: float = 15.0
    wobble_phase: float = 0.0

    @property
    def progress(self) -> float:
        return max(0.0, min(1.0, self.age / max(1.0, self.hatch_seconds)))


@dataclass
class CaptureAttempt:
    """Visual Poké Ball shake & capture animation for wild Pokémon (#37)."""
    target_pet: Any
    gx: float
    gy: float
    age: float = 0.0
    duration: float = 1.65
    caught: bool = True
    done: bool = False
