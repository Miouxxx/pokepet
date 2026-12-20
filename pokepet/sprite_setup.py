"""Self-contained PMD SpriteCollab downloader (Git sparse-checkout or HTTP ZIP fallback) and in-process indexer.

Works identically in development mode and inside a frozen PyInstaller executable without requiring Git.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from . import get_share_dir
from .metadata import fetch_and_cache_metadata, load_metadata

SPRITECOLLAB_GIT_URL = "https://github.com/PMDCollab/SpriteCollab.git"
SPRITECOLLAB_ZIP_URL = "https://github.com/PMDCollab/SpriteCollab/archive/refs/heads/master.zip"

OFFENSIVE_ANIMATIONS = {
    "Attack", "Strike", "QuickStrike", "Shoot", "Charge", "Swing", "Double", "Twirl",
    "Hop", "SpAttack", "Chop", "Scratch", "Punch", "Slap", "Slice", "MultiScratch",
    "MultiStrike", "Uppercut", "Ricochet", "Bite", "Shake", "Jab", "Kick", "Lick",
    "Slam", "Stomp", "TailWhip", "Shock", "Emit", "Gas", "Rumble", "RearUp", "Swell",
    "Rotate", "LeapForth", "Head", "Roar", "Sound", "Sing", "FlapAround", "Appeal",
    "Dance", "Withdraw", *(f"Special{i}" for i in range(32)),
}

PREFERRED_ATTACK_ORDER = [
    "Attack", "QuickStrike", "Strike", "Shoot", "Charge", "SpAttack", "Swing",
    "Double", "Twirl", "Hop", "Shock", "Scratch", "Punch", "Kick", "Bite",
    "Slam", "Stomp", "Chop", "Slice", "TailWhip", "Roar", "Rumble", "RearUp",
]

ProgressCB = Callable[[int, str], None]
CancelCheck = Callable[[], bool]


def _emit(cb: ProgressCB | None, pct: int, msg: str) -> None:
    if cb is not None:
        cb(max(0, min(100, int(pct))), msg)


def _check_cancel(cancel_check: CancelCheck | None) -> None:
    if cancel_check is not None and cancel_check():
        raise RuntimeError("Opération annulée par l'utilisateur.")


def sprites_ready(data_dir: Path | None = None) -> bool:
    """Return True when SpriteCollab/tracker.json and index.json exist and are non-empty."""
    base = get_share_dir() if data_dir is None else Path(data_dir)
    idx = base / "index.json"
    tracker = base / "SpriteCollab" / "tracker.json"
    sprite_dir = base / "SpriteCollab" / "sprite"
    return idx.is_file() and idx.stat().st_size > 100 and tracker.is_file() and sprite_dir.is_dir()


def _run_hidden(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run(cmd, **kwargs)
    return proc.returncode, (proc.stdout or "").strip()


def _download_spritecollab_zip(
    repo_dir: Path,
    progress_cb: ProgressCB | None = None,
    cancel_check: CancelCheck | None = None,
) -> None:
    """Download PMD SpriteCollab archive over HTTP and extract tracker.json + sprite/ without Git."""
    _emit(progress_cb, 8, "Téléchargement de l'archive HTTP PMD SpriteCollab (sans Git)...")
    req = urllib.request.Request(SPRITECOLLAB_ZIP_URL, headers={"User-Agent": "pokepet/2.0"})
    tmp_zip = Path(tempfile.gettempdir()) / "pokepet_spritecollab_master.zip"
    try:
        with urllib.request.urlopen(req, timeout=60.0) as resp, tmp_zip.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            chunk_size = 256 * 1024
            while True:
                _check_cancel(cancel_check)
                buf = resp.read(chunk_size)
                if not buf:
                    break
                out.write(buf)
                downloaded += len(buf)
                if total > 0:
                    pct = 8 + int(37 * min(1.0, downloaded / total))
                    mb = downloaded / (1024 * 1024)
                    tot_mb = total / (1024 * 1024)
                    _emit(progress_cb, pct, f"Téléchargement des sprites ({mb:.1f} / {tot_mb:.1f} Mo)...")
                else:
                    mb = downloaded / (1024 * 1024)
                    _emit(progress_cb, 25, f"Téléchargement des sprites ({mb:.1f} Mo)...")

        _check_cancel(cancel_check)
        _emit(progress_cb, 46, "Extraction des sprites et de tracker.json...")
        repo_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(tmp_zip, "r") as zf:
            members = [
                m for m in zf.infolist()
                if not m.is_dir() and (
                    m.filename.endswith("/tracker.json")
                    or "/sprite/" in m.filename
                )
            ]
            total_m = max(1, len(members))
            for i, info in enumerate(members):
                if i % 250 == 0:
                    _check_cancel(cancel_check)
                    pct = 46 + int(24 * (i / total_m))
                    _emit(progress_cb, pct, f"Extraction des sprites ({i}/{total_m})...")
                parts = info.filename.split("/", 1)
                if len(parts) < 2 or not parts[1]:
                    continue
                rel = parts[1]
                # Guard against zip path traversal
                dest = (repo_dir / rel).resolve()
                if not str(dest).startswith(str(repo_dir.resolve())):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    finally:
        try:
            if tmp_zip.exists():
                tmp_zip.unlink()
        except OSError:
            pass


def download_or_update_spritecollab(
    data_dir: Path | None = None,
    progress_cb: ProgressCB | None = None,
    cancel_check: CancelCheck | None = None,
) -> str:
    """Download or update PMD SpriteCollab into data_dir/SpriteCollab (git sparse-checkout or HTTP ZIP)."""
    base = get_share_dir() if data_dir is None else Path(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    repo_dir = base / "SpriteCollab"
    git_bin = shutil.which("git")

    _check_cancel(cancel_check)

    if (repo_dir / ".git").exists() and git_bin:
        _emit(progress_cb, 15, "Mise à jour de SpriteCollab (git pull --ff-only)...")
        rc, out = _run_hidden([git_bin, "-C", str(repo_dir), "pull", "--ff-only"])
        if rc == 0:
            _emit(progress_cb, 68, "SpriteCollab mis à jour via Git.")
            return "git-pull"
        # Fall back to keeping existing repo if offline
        if (repo_dir / "tracker.json").is_file() and (repo_dir / "sprite").is_dir():
            _emit(progress_cb, 68, f"Mise à jour Git ignorée ({out[:80]}), utilisation du cache local.")
            return "local-cache"
        raise RuntimeError(f"Échec de git pull sur SpriteCollab : {out}")

    if git_bin and not (repo_dir / "tracker.json").is_file():
        if repo_dir.exists():
            shutil.rmtree(repo_dir, ignore_errors=True)
        _emit(progress_cb, 10, "Clonage sparse-checkout de PMD SpriteCollab via Git...")
        rc, out = _run_hidden([
            git_bin, "clone", "--filter=blob:none", "--no-checkout", "--depth=1",
            SPRITECOLLAB_GIT_URL, str(repo_dir),
        ])
        _check_cancel(cancel_check)
        if rc == 0:
            _emit(progress_cb, 32, "Configuration sparse-checkout (sprite + tracker.json)...")
            _run_hidden([git_bin, "-C", str(repo_dir), "sparse-checkout", "init", "--cone"])
            _run_hidden([git_bin, "-C", str(repo_dir), "sparse-checkout", "set", "sprite", "tracker.json"])
            _emit(progress_cb, 45, "Téléchargement des sprites PMD SpriteCollab...")
            rc_co, out_co = _run_hidden([git_bin, "-C", str(repo_dir), "checkout"])
            _check_cancel(cancel_check)
            if rc_co == 0 and (repo_dir / "tracker.json").is_file():
                _emit(progress_cb, 70, "SpriteCollab téléchargé via Git.")
                return "git-clone"
        # If Git failed (firewall/proxy/etc.), fall back to HTTP ZIP
        shutil.rmtree(repo_dir, ignore_errors=True)

    _download_spritecollab_zip(repo_dir, progress_cb=progress_cb, cancel_check=cancel_check)
    return "http-zip"


def _parse_sprite_dir(sprite_dir: Path) -> dict[str, int]:
    anim_xml = sprite_dir / "AnimData.xml"
    if not anim_xml.is_file():
        return {}
    try:
        tree = ET.parse(anim_xml)
        root = tree.getroot()
    except (ET.ParseError, OSError):
        return {}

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
    for name in copy_refs:
        seen = {name}
        cur = copy_refs[name]
        while cur in copy_refs and cur not in seen:
            seen.add(cur)
            cur = copy_refs[cur]
        if cur in direct_frames:
            valid_frames[name] = direct_frames[cur]
    return dict(sorted(valid_frames.items()))


def _format_form_label(parts: list[str]) -> str:
    return " ".join(p.replace("_", " ").strip() for p in parts if p and p.strip())


def build_index_for_dir(
    data_dir: Path | None = None,
    progress_cb: ProgressCB | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Scan SpriteCollab + custom/ in data_dir, fetch PokéAPI metadata if needed, and write index.json."""
    base = get_share_dir() if data_dir is None else Path(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    repo_dir = base / "SpriteCollab"
    tracker_path = repo_dir / "tracker.json"
    sprite_root = repo_dir / "sprite"
    custom_dir = base / "custom"
    index_path = base / "index.json"

    if not tracker_path.is_file():
        raise FileNotFoundError(f"tracker.json introuvable : {tracker_path}")
    if not sprite_root.is_dir():
        raise FileNotFoundError(f"Dossier sprite introuvable : {sprite_root}")

    _check_cancel(cancel_check)
    meta_path = base / "pokeapi_meta.json"
    meta_by_dex = load_metadata(meta_path)
    if not meta_by_dex:
        _emit(progress_cb, 72, "Téléchargement des métadonnées PokéAPI FR/EN...")
        try:
            fetch_and_cache_metadata(meta_path)
            meta_by_dex = load_metadata(meta_path)
        except Exception:
            meta_by_dex = {}

    _check_cancel(cancel_check)
    _emit(progress_cb, 78, "Indexation des sprites Pokémon...")
    with tracker_path.open("r", encoding="utf-8") as f:
        tracker = json.load(f)

    order_map = {name: i for i, name in enumerate(PREFERRED_ATTACK_ORDER)}
    entries: list[dict[str, Any]] = []

    def _collect(
        dex_str: str,
        dex_num: int,
        base_name: str,
        node: dict[str, Any],
        rel_parts: list[str],
        form_parts: list[str],
    ) -> None:
        rel_path = "/".join(rel_parts)
        sdir = sprite_root / rel_path
        if sdir.is_dir() and (sdir / "AnimData.xml").is_file():
            anim_frames = _parse_sprite_dir(sdir)
            if anim_frames:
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
                form_label = _format_form_label(form_parts)
                display_name = f"{base_name} ({form_label})" if form_label else base_name
                meta = meta_by_dex.get(dex_num, {})
                name_fr = str(meta.get("name_fr") or base_name)
                display_name_fr = f"{name_fr} ({form_label})" if form_label else name_fr
                entries.append(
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
                        "is_base": len(rel_parts) == 1,
                        "is_shiny": any(p.lower() == "shiny" for p in form_parts),
                        "is_female": any(p.lower() == "female" for p in form_parts),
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
                        "has_walk": "Walk" in anim_set,
                        "has_real_walk": walk_frames >= 2,
                        "has_idle": bool(idle_anims),
                        "has_sleep": bool(sleep_anims),
                        "has_attack": bool(attacks),
                        "has_real_attack": bool(real_attacks),
                        "complete": (walk_frames >= 2) and bool(real_attacks),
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
            _collect(dex_str, dex_num, base_name, sub_node, rel_parts + [sub_key], next_forms)

    keys = sorted(tracker.keys())
    total_k = max(1, len(keys))
    for ki, dex_str in enumerate(keys):
        if ki % 100 == 0:
            _check_cancel(cancel_check)
            pct = 78 + int(18 * (ki / total_k))
            _emit(progress_cb, pct, f"Indexation Pokédex ({ki}/{total_k})...")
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
        if base_name:
            _collect(dex_str, dex_num, base_name, node, [dex_str], [])

    # Custom user spritesheets
    custom_dir.mkdir(parents=True, exist_ok=True)
    custom_count = 0
    for idx_i, subdir in enumerate(sorted(p for p in custom_dir.iterdir() if p.is_dir())):
        if not (subdir / "AnimData.xml").is_file():
            continue
        anim_frames = _parse_sprite_dir(subdir)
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
        dex_num = int(meta.get("dex") or (90001 + idx_i))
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
        entries.append(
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
        custom_count += 1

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

    payload = {
        "version": 3,
        "sprite_root": str(sprite_root),
        "stats": stats,
        "pokemon": entries,
    }

    _emit(progress_cb, 97, "Écriture de index.json...")
    tmp_path = index_path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, index_path)
    _emit(progress_cb, 100, f"Terminé ! {stats['total_entries']} sprites indexés ({stats['base_pokemon']} Pokémon).")
    return payload


def sync_and_index_sprites(
    data_dir: Path | None = None,
    progress_cb: ProgressCB | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Download/update PMD SpriteCollab + PokéAPI metadata and rebuild index.json."""
    method = download_or_update_spritecollab(
        data_dir=data_dir,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    payload = build_index_for_dir(
        data_dir=data_dir,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    return {"method": method, "stats": payload["stats"]}
