#!/usr/bin/env python3
"""Scan PMD SpriteCollab tracker.json and sprite/ once to build index.json."""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
import argparse
from typing import Any

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pokepet import get_share_dir  # noqa: E402
from pokepet.metadata import fetch_and_cache_metadata, load_metadata  # noqa: E402

_SCRIPT_DIR = Path(__file__).resolve().parent
BASE_DIR = _SCRIPT_DIR if (_SCRIPT_DIR / "SpriteCollab").is_dir() else get_share_dir()
REPO_DIR = BASE_DIR / "SpriteCollab"
TRACKER_PATH = REPO_DIR / "tracker.json"
SPRITE_ROOT = REPO_DIR / "sprite"
CUSTOM_DIR = BASE_DIR / "custom"
INDEX_PATH = BASE_DIR / "index.json"

# Animations considered offensive / attack actions in PMD SpriteCollab.
OFFENSIVE_ANIMATIONS = {
    "Attack",
    "Strike",
    "QuickStrike",
    "Shoot",
    "Charge",
    "Swing",
    "Double",
    "Twirl",
    "Hop",
    "SpAttack",
    "Chop",
    "Scratch",
    "Punch",
    "Slap",
    "Slice",
    "MultiScratch",
    "MultiStrike",
    "Uppercut",
    "Ricochet",
    "Bite",
    "Shake",
    "Jab",
    "Kick",
    "Lick",
    "Slam",
    "Stomp",
    "TailWhip",
    "Shock",
    "Emit",
    "Gas",
    "Rumble",
    "RearUp",
    "Swell",
    "Rotate",
    "LeapForth",
    "Head",
    "Roar",
    "Sound",
    "Sing",
    "FlapAround",
    "Appeal",
    "Dance",
    "Withdraw",
    *(f"Special{i}" for i in range(32)),
}

# Preferred attack order for readability in search output (still keeps all others).
PREFERRED_ATTACK_ORDER = [
    "Attack",
    "QuickStrike",
    "Strike",
    "Shoot",
    "Charge",
    "SpAttack",
    "Swing",
    "Double",
    "Twirl",
    "Hop",
    "Shock",
    "Scratch",
    "Punch",
    "Kick",
    "Bite",
    "Slam",
    "Stomp",
    "Chop",
    "Slice",
    "TailWhip",
    "Roar",
    "Rumble",
    "RearUp",
]


def parse_sprite_dir(sprite_dir: Path) -> dict[str, int]:
    """Return mapping {anim_name: playable_frame_count} for valid animations in sprite_dir."""
    anim_xml = sprite_dir / "AnimData.xml"
    if not anim_xml.is_file():
        return {}

    try:
        tree = ET.parse(anim_xml)
        root = tree.getroot()
    except (ET.ParseError, OSError):
        return {}

    # Collect declared animations with frame counts and CopyOf references
    direct_frames: dict[str, int] = {}
    copy_refs: dict[str, str] = {}

    for anim_el in root.findall(".//Anim"):
        name = (anim_el.findtext("Name") or "").strip()
        if not name:
            continue
        copy_of = (anim_el.findtext("CopyOf") or "").strip()
        if copy_of:
            copy_refs[name] = copy_of
            continue
        try:
            fw = int((anim_el.findtext("FrameWidth") or "0").strip())
            fh = int((anim_el.findtext("FrameHeight") or "0").strip())
        except ValueError:
            continue
        if fw <= 0 or fh <= 0:
            continue
        png_path = sprite_dir / f"{name}-Anim.png"
        if not png_path.is_file() or png_path.stat().st_size <= 0:
            continue
        try:
            with Image.open(png_path) as im:
                cols = im.width // fw
                rows = im.height // fh
        except Exception:
            continue
        if cols <= 0 or rows <= 0:
            continue
        durs_count = len(anim_el.findall("./Durations/Duration"))
        frame_count = max(1, min(cols, durs_count)) if durs_count > 0 else cols
        direct_frames[name] = frame_count

    valid_frames = dict(direct_frames)
    # Resolve CopyOf chains safely (with cycle protection)
    for name in copy_refs:
        seen = {name}
        cur = copy_refs[name]
        while cur in copy_refs and cur not in seen:
            seen.add(cur)
            cur = copy_refs[cur]
        if cur in direct_frames:
            valid_frames[name] = direct_frames[cur]

    return dict(sorted(valid_frames.items()))


def format_form_label(parts: list[str]) -> str:
    cleaned = [p.replace("_", " ").strip() for p in parts if p and p.strip()]
    return " ".join(cleaned)


def collect_entries(
    dex_str: str,
    dex_num: int,
    base_name: str,
    node: dict[str, Any],
    rel_parts: list[str],
    form_parts: list[str],
    out: list[dict[str, Any]],
    meta_by_dex: dict[int, dict[str, Any]],
) -> None:
    rel_path = "/".join(rel_parts)
    sprite_dir = SPRITE_ROOT / rel_path

    if sprite_dir.is_dir() and (sprite_dir / "AnimData.xml").is_file():
        anim_frames = parse_sprite_dir(sprite_dir)
        if anim_frames:
            anims = list(anim_frames.keys())
            anim_set = set(anims)
            attacks = [a for a in anims if a in OFFENSIVE_ANIMATIONS]
            order_map = {name: i for i, name in enumerate(PREFERRED_ATTACK_ORDER)}
            attacks.sort(key=lambda a: (order_map.get(a, 999), a))
            real_attacks = [a for a in attacks if a != "Rotate"]

            walk_anims = [a for a in ("Walk", "CarefulWalk") if a in anim_set]
            idle_anims = [a for a in ("Idle", "Hover", "Float") if a in anim_set]
            sleep_anims = [a for a in ("Sleep", "EventSleep") if a in anim_set]

            walk_frames = anim_frames.get("Walk", 0)
            idle_frames = anim_frames.get(idle_anims[0], 0) if idle_anims else 0
            has_walk = "Walk" in anim_set
            has_real_walk = walk_frames >= 2
            has_idle = bool(idle_anims)
            has_sleep = bool(sleep_anims)
            has_attack = bool(attacks)
            has_real_attack = bool(real_attacks)

            form_label = format_form_label(form_parts)
            is_base = len(rel_parts) == 1
            is_shiny = any(p.lower() == "shiny" for p in form_parts)
            is_female = any(p.lower() == "female" for p in form_parts)
            display_name = f"{base_name} ({form_label})" if form_label else base_name

            meta = meta_by_dex.get(dex_num, {})
            name_fr = str(meta.get("name_fr") or base_name)
            display_name_fr = f"{name_fr} ({form_label})" if form_label else name_fr

            out.append(
                {
                    "id": rel_path,
                    "dex": dex_num,
                    "dex_str": dex_str,
                    "name": base_name,
                    "name_fr": name_fr,
                    "form": form_label,
                    "display_name": display_name,
                    "display_name_fr": display_name_fr,
                    "rel_path": rel_path,
                    "is_base": is_base,
                    "is_shiny": is_shiny,
                    "is_female": is_female,
                    "generation": int(meta.get("generation", 1)),
                    "types": list(meta.get("types", [])),
                    "types_fr": list(meta.get("types_fr", [])),
                    "height_m": float(meta.get("height_m", 1.0)),
                    "speed": int(meta.get("speed", 60)),
                    "color": str(meta.get("color", "")),
                    "color_fr": str(meta.get("color_fr", "")),
                    "is_legendary": bool(meta.get("is_legendary", False)),
                    "is_mythical": bool(meta.get("is_mythical", False)),
                    "is_starter": bool(meta.get("is_starter", False)),
                    "evolves_from": meta.get("evolves_from"),
                    "evolves_to": list(meta.get("evolves_to", [])),
                    "evolution_chain": list(meta.get("evolution_chain", [dex_num])),
                    "animations": anims,
                    "anim_frames": anim_frames,
                    "walk_anims": walk_anims,
                    "idle_anims": idle_anims,
                    "sleep_anims": sleep_anims,
                    "attack_anims": attacks,
                    "real_attack_anims": real_attacks,
                    "walk_frames": walk_frames,
                    "idle_frames": idle_frames,
                    "has_walk": has_walk,
                    "has_real_walk": has_real_walk,
                    "has_idle": has_idle,
                    "has_sleep": has_sleep,
                    "has_attack": has_attack,
                    "has_real_attack": has_real_attack,
                    "complete": has_real_walk and has_real_attack,
                }
            )

    subgroups = node.get("subgroups") or {}
    for sub_key in sorted(subgroups.keys()):
        sub_node = subgroups[sub_key]
        if not isinstance(sub_node, dict):
            continue
        sub_name = (sub_node.get("name") or "").strip()
        next_forms = list(form_parts)
        if sub_name:
            next_forms.append(sub_name)
        collect_entries(
            dex_str=dex_str,
            dex_num=dex_num,
            base_name=base_name,
            node=sub_node,
            rel_parts=rel_parts + [sub_key],
            form_parts=next_forms,
            out=out,
            meta_by_dex=meta_by_dex,
        )


def collect_custom_entries(custom_dir: Path, out: list[dict[str, Any]], start_dex: int = 90001) -> int:
    """Scan ~/.local/share/pokepet/custom/ for user custom spritesheets (#89)."""
    if not custom_dir.is_dir():
        return 0
    added = 0
    order_map = {name: i for i, name in enumerate(PREFERRED_ATTACK_ORDER)}
    for idx_i, subdir in enumerate(sorted(p for p in custom_dir.iterdir() if p.is_dir())):
        if not (subdir / "AnimData.xml").is_file():
            continue
        anim_frames = parse_sprite_dir(subdir)
        if not anim_frames:
            continue
        meta_file = subdir / "meta.json"
        meta: dict[str, Any] = {}
        if meta_file.is_file():
            try:
                loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    meta = loaded
            except Exception:
                pass
        slug = subdir.name
        name = str(meta.get("name") or slug.replace("_", " ").replace("-", " ").title())
        name_fr = str(meta.get("name_fr") or name)
        form_label = str(meta.get("form") or "").strip()
        dex_num = int(meta.get("dex") or (start_dex + idx_i))
        anims = list(anim_frames.keys())
        anim_set = set(anims)
        attacks = [a for a in anims if a in OFFENSIVE_ANIMATIONS]
        attacks.sort(key=lambda a: (order_map.get(a, 999), a))
        real_attacks = [a for a in attacks if a != "Rotate"]
        walk_anims = [a for a in ("Walk", "CarefulWalk") if a in anim_set]
        idle_anims = [a for a in ("Idle", "Hover", "Float") if a in anim_set]
        sleep_anims = [a for a in ("Sleep", "EventSleep") if a in anim_set]
        walk_frames = anim_frames.get("Walk", 0)
        idle_frames = anim_frames.get(idle_anims[0], 0) if idle_anims else 0
        display_name = f"{name} ({form_label})" if form_label else name
        display_name_fr = f"{name_fr} ({form_label})" if form_label else name_fr

        out.append(
            {
                "id": f"custom/{slug}",
                "dex": dex_num,
                "dex_str": f"{dex_num:04d}",
                "name": name,
                "name_fr": name_fr,
                "form": form_label,
                "display_name": display_name,
                "display_name_fr": display_name_fr,
                "rel_path": f"custom/{slug}",
                "custom_dir": str(subdir.resolve()),
                "is_custom": True,
                "is_base": not bool(form_label),
                "is_shiny": bool(meta.get("is_shiny", False)),
                "is_female": bool(meta.get("is_female", False)),
                "generation": int(meta.get("generation", 0)),
                "types": list(meta.get("types", [])),
                "types_fr": list(meta.get("types_fr", meta.get("types", []))),
                "height_m": float(meta.get("height_m", 1.0)),
                "speed": int(meta.get("speed", 60)),
                "color": str(meta.get("color", "")),
                "color_fr": str(meta.get("color_fr", "")),
                "is_legendary": bool(meta.get("is_legendary", False)),
                "is_mythical": bool(meta.get("is_mythical", False)),
                "is_starter": bool(meta.get("is_starter", False)),
                "evolves_from": None,
                "evolves_to": [],
                "evolution_chain": [dex_num],
                "animations": anims,
                "anim_frames": anim_frames,
                "walk_anims": walk_anims,
                "idle_anims": idle_anims,
                "sleep_anims": sleep_anims,
                "attack_anims": attacks,
                "real_attack_anims": real_attacks,
                "walk_frames": walk_frames,
                "idle_frames": idle_frames,
                "has_walk": "Walk" in anim_set,
                "has_real_walk": walk_frames >= 2,
                "has_idle": bool(idle_anims),
                "has_sleep": bool(sleep_anims),
                "has_attack": bool(attacks),
                "has_real_attack": bool(real_attacks),
                "complete": (walk_frames >= 2) and bool(real_attacks),
            }
        )
        added += 1
    return added


def build_index() -> dict[str, Any]:
    if not TRACKER_PATH.is_file():
        raise FileNotFoundError(f"tracker.json not found at {TRACKER_PATH}")
    if not SPRITE_ROOT.is_dir():
        raise FileNotFoundError(f"sprite directory not found at {SPRITE_ROOT}")

    with TRACKER_PATH.open("r", encoding="utf-8") as f:
        tracker = json.load(f)

    meta_path = BASE_DIR / "pokeapi_meta.json"
    meta_by_dex = load_metadata(meta_path)
    if not meta_by_dex:
        try:
            print(f"Téléchargement des métadonnées PokéAPI FR/EN -> {meta_path} ...")
            fetch_and_cache_metadata(meta_path)
            meta_by_dex = load_metadata(meta_path)
        except Exception as exc:
            print(f"Avertissement: impossible de récupérer PokéAPI ({exc}), poursuite sans métadonnées FR.")
            meta_by_dex = {}
    entries: list[dict[str, Any]] = []
    for dex_str in sorted(tracker.keys()):
        node = tracker[dex_str]
        if not isinstance(node, dict):
            continue
        try:
            dex_num = int(dex_str)
        except ValueError:
            continue
        if dex_num <= 0:
            continue
        base_name = (node.get("name") or "").strip()
        if not base_name:
            continue
        collect_entries(
            dex_str=dex_str,
            dex_num=dex_num,
            base_name=base_name,
            node=node,
            rel_parts=[dex_str],
            form_parts=[],
            out=entries,
            meta_by_dex=meta_by_dex,
        )

    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    custom_count = collect_custom_entries(CUSTOM_DIR, entries)

    base_entries = [e for e in entries if e["is_base"]]
    stats = {
        "total_entries": len(entries),
        "base_pokemon": len(base_entries),
        "variants": len(entries) - len(base_entries),
        "custom_entries": custom_count,
        "with_fr_names": sum(1 for e in base_entries if e.get("name_fr")),
        "with_walk": sum(1 for e in entries if e["has_walk"]),
        "with_real_walk": sum(1 for e in entries if e["has_real_walk"]),
        "with_attack": sum(1 for e in entries if e["has_attack"]),
        "with_real_attack": sum(1 for e in entries if e["has_real_attack"]),
        "with_sleep": sum(1 for e in entries if e["has_sleep"]),
        "complete_entries": sum(1 for e in entries if e["complete"]),
        "complete_base_pokemon": sum(1 for e in base_entries if e["complete"]),
        "base_with_walk": sum(1 for e in base_entries if e["has_walk"]),
        "base_with_real_walk": sum(1 for e in base_entries if e["has_real_walk"]),
        "base_with_attack": sum(1 for e in base_entries if e["has_attack"]),
        "base_with_real_attack": sum(1 for e in base_entries if e["has_real_attack"]),
        "base_with_sleep": sum(1 for e in base_entries if e["has_sleep"]),
    }

    return {
        "version": 3,
        "sprite_root": str(SPRITE_ROOT),
        "stats": stats,
        "pokemon": entries,
    }


def main(argv: list[str] | None = None) -> int:
    global BASE_DIR, REPO_DIR, TRACKER_PATH, SPRITE_ROOT, CUSTOM_DIR, INDEX_PATH
    parser = argparse.ArgumentParser(description="Build Pokepet index.json from PMD SpriteCollab")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Dossier contenant SpriteCollab/ et où écrire index.json",
    )
    args = parser.parse_args(argv)
    if args.data_dir is not None:
        BASE_DIR = args.data_dir.expanduser().resolve()
        REPO_DIR = BASE_DIR / "SpriteCollab"
        TRACKER_PATH = REPO_DIR / "tracker.json"
        SPRITE_ROOT = REPO_DIR / "sprite"
        CUSTOM_DIR = BASE_DIR / "custom"
        INDEX_PATH = BASE_DIR / "index.json"

    BASE_DIR.mkdir(parents=True, exist_ok=True)
    index = build_index()
    tmp_path = INDEX_PATH.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, INDEX_PATH)

    st = index["stats"]
    print(f"Index written to {INDEX_PATH}")
    print(f"  Base Pokémon indexed : {st['base_pokemon']} (complete walk+attack: {st['complete_base_pokemon']})")
    print(f"  Variants/forms/shiny : {st['variants']}")
    print(f"  Total entries        : {st['total_entries']} (complete walk+attack: {st['complete_entries']})")
    print(f"  With Walk            : {st['with_walk']} (base: {st['base_with_walk']})")
    print(f"  With Attack          : {st['with_attack']} (base: {st['base_with_attack']})")
    print(f"  With Sleep           : {st['with_sleep']} (base: {st['base_with_sleep']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
