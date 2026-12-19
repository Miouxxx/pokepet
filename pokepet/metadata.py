"""Fetch and cache official Pokémon metadata (French names, types, gen, height, speed, color, evolutions) (#65)."""

from __future__ import annotations

import csv
import io
import json
import urllib.request
from pathlib import Path
from typing import Any

from . import SHARE_DIR

META_CACHE_PATH = SHARE_DIR / "pokeapi_meta.json"
POKEAPI_CSV_BASE = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv"

TYPE_EN_TO_FR: dict[str, str] = {
    "normal": "Normal",
    "fighting": "Combat",
    "flying": "Vol",
    "poison": "Poison",
    "ground": "Sol",
    "rock": "Roche",
    "bug": "Insecte",
    "ghost": "Spectre",
    "steel": "Acier",
    "fire": "Feu",
    "water": "Eau",
    "grass": "Plante",
    "electric": "Électrik",
    "psychic": "Psy",
    "ice": "Glace",
    "dragon": "Dragon",
    "dark": "Ténèbres",
    "fairy": "Fée",
}

COLOR_EN_TO_FR: dict[str, str] = {
    "black": "Noir",
    "blue": "Bleu",
    "brown": "Marron",
    "gray": "Gris",
    "green": "Vert",
    "pink": "Rose",
    "purple": "Violet",
    "red": "Rouge",
    "white": "Blanc",
    "yellow": "Jaune",
}

STARTER_DEX_IDS: frozenset[int] = frozenset({
    1, 2, 3, 4, 5, 6, 7, 8, 9,
    152, 153, 154, 155, 156, 157, 158, 159, 160,
    252, 253, 254, 255, 256, 257, 258, 259, 260,
    387, 388, 389, 390, 391, 392, 393, 394, 395,
    495, 496, 497, 498, 499, 500, 501, 502, 503,
    650, 651, 652, 653, 654, 655, 656, 657, 658,
    722, 723, 724, 725, 726, 727, 728, 729, 730,
    810, 811, 812, 813, 814, 815, 816, 817, 818,
    906, 907, 908, 909, 910, 911, 912, 913, 914,
})


def _fetch_csv(filename: str, timeout: float = 15.0) -> list[dict[str, str]]:
    url = f"{POKEAPI_CSV_BASE}/{filename}"
    req = urllib.request.Request(url, headers={"User-Agent": "pokepet/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def fetch_and_cache_metadata(cache_path: Path = META_CACHE_PATH) -> dict[str, Any]:
    """Download compact official PokéAPI CSVs once and store unified per-dex metadata JSON."""
    species_rows = _fetch_csv("pokemon_species.csv")
    names_rows = _fetch_csv("pokemon_species_names.csv")
    pokemon_rows = _fetch_csv("pokemon.csv")
    types_rows = _fetch_csv("types.csv")
    poke_types_rows = _fetch_csv("pokemon_types.csv")
    stats_rows = _fetch_csv("pokemon_stats.csv")
    colors_rows = _fetch_csv("pokemon_colors.csv")

    type_id_to_en = {int(r["id"]): r["identifier"].strip().lower() for r in types_rows if r.get("id")}
    color_id_to_en = {int(r["id"]): r["identifier"].strip().lower() for r in colors_rows if r.get("id")}

    # Names (language_id 5 = French, 9 = English)
    fr_names: dict[int, str] = {}
    en_names: dict[int, str] = {}
    for r in names_rows:
        try:
            sid = int(r["pokemon_species_id"])
            lid = int(r["local_language_id"])
        except (ValueError, KeyError):
            continue
        if lid == 5:
            fr_names[sid] = r["name"].strip()
        elif lid == 9:
            en_names[sid] = r["name"].strip()

    # Default pokemon_id -> species_id + height (decimeters)
    default_poke_for_species: dict[int, int] = {}
    height_dm: dict[int, int] = {}
    for r in pokemon_rows:
        try:
            pid = int(r["id"])
            sid = int(r["species_id"])
            is_def = r.get("is_default") == "1"
            h = int(r.get("height") or 10)
        except (ValueError, KeyError):
            continue
        if is_def or sid not in default_poke_for_species:
            default_poke_for_species[sid] = pid
            height_dm[sid] = h

    pid_to_species = {pid: sid for sid, pid in default_poke_for_species.items()}

    # Types for default form
    species_types: dict[int, list[tuple[int, str]]] = {}
    for r in poke_types_rows:
        try:
            pid = int(r["pokemon_id"])
            tid = int(r["type_id"])
            slot = int(r.get("slot") or 1)
        except (ValueError, KeyError):
            continue
        sid = pid_to_species.get(pid)
        if sid is not None and tid in type_id_to_en:
            species_types.setdefault(sid, []).append((slot, type_id_to_en[tid]))

    # Speed stat (stat_id == 6)
    species_speed: dict[int, int] = {}
    for r in stats_rows:
        try:
            if int(r["stat_id"]) != 6:
                continue
            pid = int(r["pokemon_id"])
            val = int(r["base_stat"])
        except (ValueError, KeyError):
            continue
        sid = pid_to_species.get(pid)
        if sid is not None:
            species_speed[sid] = val

    # Evolution graph (evolves_from -> evolves_to)
    evolves_from: dict[int, int] = {}
    evolves_to: dict[int, list[int]] = {}
    for r in species_rows:
        try:
            sid = int(r["id"])
        except (ValueError, KeyError):
            continue
        parent_str = (r.get("evolves_from_species_id") or "").strip()
        if parent_str.isdigit():
            parent = int(parent_str)
            evolves_from[sid] = parent
            evolves_to.setdefault(parent, []).append(sid)

    for children in evolves_to.values():
        children.sort()

    def _build_chain(sid: int) -> list[int]:
        root = sid
        seen: set[int] = {root}
        while root in evolves_from and evolves_from[root] not in seen:
            root = evolves_from[root]
            seen.add(root)
        order: list[int] = []
        queue = [root]
        visited = {root}
        while queue:
            cur = queue.pop(0)
            order.append(cur)
            for ch in evolves_to.get(cur, []):
                if ch not in visited:
                    visited.add(ch)
                    queue.append(ch)
        return order

    by_dex: dict[str, dict[str, Any]] = {}
    for r in species_rows:
        try:
            sid = int(r["id"])
        except (ValueError, KeyError):
            continue
        gen = int(r.get("generation_id") or 1) if (r.get("generation_id") or "").isdigit() else 1
        color_id = int(r.get("color_id") or 0) if (r.get("color_id") or "").isdigit() else 0
        color_en = color_id_to_en.get(color_id, "")
        raw_types = [t for _slot, t in sorted(species_types.get(sid, []))]
        types_fr = [TYPE_EN_TO_FR.get(t, t.title()) for t in raw_types]
        by_dex[str(sid)] = {
            "dex": sid,
            "name_en": en_names.get(sid, r.get("identifier", "").title()),
            "name_fr": fr_names.get(sid, en_names.get(sid, "")),
            "generation": gen,
            "types": raw_types,
            "types_fr": types_fr,
            "height_m": round(height_dm.get(sid, 10) / 10.0, 1),
            "speed": species_speed.get(sid, 60),
            "color": color_en,
            "color_fr": COLOR_EN_TO_FR.get(color_en, color_en.title()),
            "is_legendary": r.get("is_legendary") == "1",
            "is_mythical": r.get("is_mythical") == "1",
            "is_starter": sid in STARTER_DEX_IDS,
            "evolves_from": evolves_from.get(sid),
            "evolves_to": evolves_to.get(sid, []),
            "evolution_chain": _build_chain(sid),
        }

    payload = {"version": 1, "source": "PokeAPI CSV", "species": by_dex}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(cache_path)
    return payload


def load_metadata(cache_path: Path = META_CACHE_PATH) -> dict[int, dict[str, Any]]:
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        species = data.get("species") or {}
        return {int(k): v for k, v in species.items() if isinstance(v, dict)}
    except Exception:
        return {}
