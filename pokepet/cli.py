"""User-facing CLI for pokepet (~/.local/bin/pokepet)."""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import (
    CONFIG_FILE,
    ENGINE_SHIM_PATH,
    SHARE_DIR,
    STATE_FILE,
    ensure_userdata_layout,
    ipc_info_path,
    is_frozen,
    log_path,
    pid_path,
    socket_path,
)
from .bench import measure_running_instance
from .config import PokepetConfig, load_config
from .docs import open_docs
from .index import (
    DEFAULT_SHINY_RATE,
    PokemonIndex,
    dedup_key_str,
    entry_has_real_attack,
    entry_has_real_walk,
    format_bilingual_name,
    get_dedup_key,
)
from .ipc import clear_ipc_info, find_layer_shell_lib, is_process_alive, is_running, read_pid, send_ipc
from .menu import run_menu
from .platform import get_engine_backend, get_system_backend
from .preview import is_kitty_terminal, render_kitty_preview
from .rpg import shiny_charm_status
from .storage import PokepetDB

LEGACY_CONFIG_FILE = SHARE_DIR / "config.json"


def parse_non_negative_float(value: str) -> float:
    try:
        num = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Nombre invalide : {value}") from exc
    if not math.isfinite(num) or num < 0.0:
        raise argparse.ArgumentTypeError("L'intervalle doit être un nombre >= 0")
    return num


def parse_shiny_rate(value: str) -> float:
    try:
        num = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Nombre invalide : {value}") from exc
    if not math.isfinite(num) or num < 0.0 or num > 1.0:
        raise argparse.ArgumentTypeError("Le taux shiny doit être compris entre 0.0 et 1.0")
    return num


def format_shiny_rate(rate: float) -> str:
    pct = rate * 100.0
    return f"{pct:g}% ({rate:g})"


def parse_shuffle_arg(value: str) -> float:
    raw = value.strip().lower()
    if raw in ("off", "none", "disable", "disabled", "false"):
        return 0.0
    return parse_non_negative_float(value)


def extract_shuffle_minutes(status: dict[str, Any]) -> float:
    info = status.get("shuffle")
    if isinstance(info, dict):
        try:
            mins = float(info.get("minutes", 0.0))
            return mins if math.isfinite(mins) and mins > 0.0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    try:
        mins = float(info or 0.0)
        return mins if math.isfinite(mins) and mins > 0.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def format_shuffle(minutes: float) -> str:
    if not math.isfinite(minutes) or minutes <= 0.0:
        return "inactif"
    mins_str = f"{minutes:g}"
    if minutes < 1.0:
        secs_str = f"{minutes * 60.0:g}"
        return f"actif ({mins_str} min / {secs_str} s)"
    return f"actif ({mins_str} min)"


def load_default_toggle_config(cfg: PokepetConfig | None = None) -> dict[str, Any]:
    if LEGACY_CONFIG_FILE.is_file():
        try:
            return json.loads(LEGACY_CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    c = cfg or load_config(create_if_missing=False)
    return {
        "scale": c.scale,
        "layer": c.layer,
        "count": max(1, c.count),
        "ids": [],
        "shuffle": c.shuffle_minutes,
        "shiny_rate": c.shiny_rate,
        "floor_only": c.floor_only,
        "speed_multiplier": c.speed_multiplier,
        "opacity": c.opacity,
        "tint": c.tint,
        "shiny_sound": c.shiny_sound,
        "shiny_notify": c.shiny_notify,
    }


def stop_daemon(quiet: bool = False) -> int:
    pid = read_pid()
    resp = send_ipc({"cmd": "stop"}, timeout=1.0)
    if resp and resp.get("ok"):
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if read_pid() is None and not socket_path().exists() and not ipc_info_path().exists():
                break
            time.sleep(0.05)
        if not quiet:
            print("pokepet arrêté.")
        return 0

    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if not is_process_alive(pid):
                    break
                time.sleep(0.05)
        except OSError:
            pass
        for p in (socket_path(), pid_path()):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        clear_ipc_info()
        if not quiet:
            print("pokepet arrêté.")
        return 0

    if socket_path().exists():
        try:
            socket_path().unlink()
        except OSError:
            pass
    clear_ipc_info()
    if not quiet:
        print("pokepet n'est pas en cours d'exécution.")
    return 0


# (config/state key, primary CLI flag, extra aliases, help text)
TOGGLE_SPECS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    ("free_flight", "--free-flight", (), "Vol libre sinusoïdal pour les Pokémon Vol/lévitants"),
    ("real_scale", "--real-scale", (), "Échelle proportionnelle bornée selon la taille Pokédex"),
    ("shiny_sound", "--sound", (), "Son rétro 8-bit à l'apparition d'un shiny"),
    ("shiny_notify", "--shiny-notify", (), "Notification bureau à l'apparition d'un shiny"),
    ("shadows", "--shadows", (), "Ombres portées natives *-Shadow.png"),
    ("pokeball_fx", "--pokeball", (), "Animations d'apparition et de rappel en Poké Ball"),
    ("type_particles", "--particles", (), "Micro-particules élémentaires d'ambiance"),
    ("mega_legendary_aura", "--aura", (), "Aura subtile sur les Méga-Évolutions et Légendaires"),
    ("music_dance", "--music", (), "Danse sur la musique via playerctl/MPRIS"),
    ("cursor_reaction", "--cursor-react", ("--cursor-reaction",), "Réaction et esquive du curseur (100%% click-through)"),
    ("cursor_fade", "--cursor-fade", (), "Réduire l'opacité à ~25%% quand la souris est à moins de 60 px"),
    ("auto_pause_fullscreen", "--fullscreen-pause", (), "Pause automatique 0%% CPU en plein écran"),
    ("night_tint", "--night-tint", (), "Teinte nocturne douce automatique après 23h"),
    ("day_night_cycle", "--day-night", (), "Rythme jour/nuit (bonus de sommeil modéré la nuit)"),
    ("evolution_enabled", "--evolutions", (), "Évolutions progressives dans le temps passé à l'écran"),
    ("wild_encounters", "--wild", (), "Rencontres sauvages capturables"),
    ("falling_berries", "--berries", (), "Baies pixel-art qui tombent périodiquement"),
    ("walk_on_windows", "--windows", (), "Marcher/sauter sur les fenêtres flottantes visibles (ignore le tiling)"),
    ("screen_jumps", "--screen-jumps", (), "Sauts/chutes traversant le milieu de l'écran (ex. lâcher le plafond)"),
)


def _extract_toggles_from_dict(data: dict[str, Any]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for key, *_ in TOGGLE_SPECS:
        if key in data and data[key] is not None:
            out[key] = bool(data[key])
    return out


def _extract_toggles_from_args(args: argparse.Namespace) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for key, *_ in TOGGLE_SPECS:
        val = getattr(args, key, None)
        if val is not None:
            out[key] = bool(val)
    return out


def spawn_daemon(
    targets: list[str],
    count: int = 0,
    scale: float = 2.0,
    layer: str = "overlay",
    shuffle: float = 0.0,
    shiny_rate: float = DEFAULT_SHINY_RATE,
    floor_only: bool = False,
    debug_overlay: bool = False,
    favorites_only: bool = False,
    speed: float = 1.0,
    opacity: float | None = None,
    tint: str | None = None,
    walk_on_windows: bool | None = None,
    free_flight: bool | None = None,
    real_scale: bool | None = None,
    corners: bool = False,
    cursor_reaction: bool | None = None,
    cursor_fade: bool | None = None,
    toggles: dict[str, bool | None] | None = None,
    gen: str = "",
    poke_type: str = "",
    megas: bool = False,
    starters: bool = False,
    legendaries: bool = False,
    rarity_weights: bool = False,
    weather: bool = False,
    restore: bool = False,
    foreground: bool = False,
    debug: bool = False,
    quiet: bool = False,
) -> int:
    python_exe = sys.executable
    if is_frozen():
        engine_entry = [python_exe, "--engine"]
    else:
        if sys.platform == "win32" and not foreground:
            pyw_candidate = Path(sys.executable).with_name("pythonw.exe")
            if pyw_candidate.is_file():
                python_exe = str(pyw_candidate)

        if sys.platform != "win32" and ENGINE_SHIM_PATH.is_file():
            engine_entry = [python_exe, str(ENGINE_SHIM_PATH)]
        else:
            engine_entry = [python_exe, "-m", "pokepet.engine"]

    cmd = [
        *engine_entry,
        "--layer",
        layer,
        "--shiny-rate",
        str(shiny_rate),
    ]
    if not restore:
        cmd.extend(["--scale", str(scale), "--speed", str(speed)])
        if opacity is not None:
            cmd.extend(["--opacity", str(opacity)])
        if tint:
            cmd.extend(["--tint", str(tint)])
    merged_toggles: dict[str, bool | None] = dict(toggles or {})
    for k, v in (
        ("walk_on_windows", walk_on_windows),
        ("free_flight", free_flight),
        ("real_scale", real_scale),
        ("cursor_reaction", cursor_reaction),
        ("cursor_fade", cursor_fade),
    ):
        if v is not None and k not in merged_toggles:
            merged_toggles[k] = v
    for key, flag, _aliases, _help in TOGGLE_SPECS:
        val = merged_toggles.get(key)
        if val is True:
            cmd.append(flag)
        elif val is False:
            cmd.append("--no-" + flag[2:])
    if corners:
        cmd.append("--corners")
    if gen:
        cmd.extend(["--gen", gen])
    if poke_type:
        cmd.extend(["--type", poke_type])
    if megas:
        cmd.append("--megas")
    if starters:
        cmd.append("--starters")
    if legendaries:
        cmd.append("--legendaries")
    if rarity_weights:
        cmd.append("--rarity-weights")
    if weather:
        cmd.append("--weather")
    if count > 0:
        cmd.extend(["--count", str(count)])
    if shuffle > 0.0:
        cmd.extend(["--shuffle", str(shuffle)])
    if floor_only:
        cmd.append("--floor-only")
    if debug_overlay:
        cmd.append("--debug-overlay")
    if favorites_only:
        cmd.append("--favorites-only")
    if restore:
        cmd.append("--restore")
    if debug:
        cmd.append("--debug")
    cmd.extend(targets)

    env = get_engine_backend().prepare_spawn_env(os.environ)

    if foreground:
        return subprocess.call(cmd, env=env)

    lp = log_path()
    lp.parent.mkdir(parents=True, exist_ok=True)
    log_file = lp.open("w", encoding="utf-8")
    popen_kwargs: dict[str, Any] = {
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": log_file,
        "stderr": log_file,
        "close_fds": True,
    }
    if sys.platform == "win32":
        exe_low = Path(python_exe).name.lower()
        is_gui_bin = is_frozen() or exe_low in ("pythonw.exe", "pokepet.exe", "pokepetw.exe")
        base_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        if is_gui_bin:
            base_flags |= getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        else:
            base_flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
        try:
            proc = subprocess.Popen(cmd, creationflags=base_flags | breakaway, **popen_kwargs)
        except OSError:
            proc = subprocess.Popen(cmd, creationflags=base_flags, **popen_kwargs)
    else:
        popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
    log_file.close()

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            print(f"Erreur: pokepet_engine s'est terminé (code {rc}). Voir {lp}", file=sys.stderr)
            try:
                tail = lp.read_text(encoding="utf-8", errors="replace").strip()
                if tail:
                    print(tail, file=sys.stderr)
            except OSError:
                pass
            return rc or 1
        st = send_ipc({"cmd": "status"}, timeout=0.3)
        if st and st.get("ok"):
            if not quiet:
                names = ", ".join(
                    (f"✨ {p['name']}" if p.get("is_shiny") else p["name"])
                    for p in st.get("pets", [])
                )
                shuf_mins = extract_shuffle_minutes(st)
                shuf_txt = f", shuffle={format_shuffle(shuf_mins)}" if shuf_mins > 0.0 else ""
                mode_txt = f", mode={st.get('mode', 'périmètre')}"
                dbg_txt = ", debug-overlay" if st.get("debug_overlay") else ""
                print(f"pokepet démarré (PID {st['pid']}, scale={st['scale']}{mode_txt}{shuf_txt}{dbg_txt}): {names}")
            return 0
        time.sleep(0.08)

    if not quiet:
        print(f"pokepet lancé (PID {proc.pid}), logs dans {lp}")
    return 0


def dedup_cli_targets(targets: list[str]) -> tuple[list[str], list[str], list[str], list[str]]:
    if not targets:
        return [], [], [], []
    idx = PokemonIndex()
    kept: list[str] = []
    not_found: list[str] = []
    duplicates: list[str] = []
    procedural_walk: list[str] = []
    seen_keys: set[tuple[int, str]] = set()
    for raw in targets:
        found = idx.resolve(raw)
        if found is None:
            not_found.append(raw)
            continue
        dkey = get_dedup_key(found)
        if dkey in seen_keys:
            duplicates.append(found["display_name"])
            continue
        seen_keys.add(dkey)
        kept.append(found["id"])
        if not entry_has_real_walk(found):
            procedural_walk.append(found["display_name"])
    return kept, not_found, duplicates, procedural_walk


def print_procedural_walk_notes(names: list[str]) -> None:
    for name in names:
        print(f"Note : {name} n'a pas d'animation Walk native (animation procédurale activée).")


def cmd_start(args: argparse.Namespace) -> int:
    toggles = _extract_toggles_from_args(args)
    if is_running():
        if args.foreground or args.restore:
            stop_daemon(quiet=True)
        else:
            st = send_ipc({"cmd": "status"}, timeout=0.6)
            same_layer = st and st.get("layer") == args.layer
            same_scale = st and abs(float(st.get("scale", 2.0)) - float(args.scale)) < 1e-6
            if same_layer and same_scale:
                default_count = max(1, load_config(create_if_missing=False).count)
                resp = send_ipc(
                    {
                        "cmd": "replace",
                        "targets": args.pokemon,
                        "count": args.count if args.count > 0 else (0 if args.pokemon else default_count),
                        "random": not bool(args.pokemon),
                        "scale": args.scale,
                        "shuffle": args.shuffle,
                        "shiny_rate": args.shiny_rate,
                        "floor_only": args.floor_only,
                        "debug_overlay": args.debug_overlay,
                        "favorites_only": args.favorites_only,
                        "opacity": args.opacity,
                        "tint": args.tint,
                        **toggles,
                    }
                )
                if resp and resp.get("ok"):
                    if resp.get("not_found"):
                        print(f"Introuvable(s) : {', '.join(resp['not_found'])}", file=sys.stderr)
                    if resp.get("duplicates"):
                        print(
                            f"Doublon(s) de forme ignoré(s) : {', '.join(resp['duplicates'])}",
                            file=sys.stderr,
                        )
                    print_procedural_walk_notes(resp.get("procedural_walk") or [])
                    shuf_mins = extract_shuffle_minutes(resp)
                    shuf_txt = f" | shuffle={format_shuffle(shuf_mins)}" if shuf_mins > 0.0 else ""
                    print(f"pokepet mis à jour : {', '.join(resp.get('active', []))}{shuf_txt}")
                    return 0
            stop_daemon(quiet=True)

    targets = args.pokemon
    procedural_walk: list[str] = []
    if targets and not args.restore:
        kept, not_found, duplicates, procedural_walk = dedup_cli_targets(targets)
        if not_found:
            print(f"Introuvable(s) : {', '.join(not_found)}", file=sys.stderr)
        if duplicates:
            print(
                f"Doublon(s) de forme ignoré(s) : {', '.join(duplicates)}",
                file=sys.stderr,
            )
        if not kept and args.count <= 0:
            print("Erreur : aucun Pokémon valide à lancer.", file=sys.stderr)
            return 1
        targets = kept

    rc = spawn_daemon(
        targets=targets,
        count=args.count,
        scale=args.scale,
        layer=args.layer,
        shuffle=args.shuffle,
        shiny_rate=args.shiny_rate,
        floor_only=args.floor_only,
        debug_overlay=args.debug_overlay,
        favorites_only=args.favorites_only,
        speed=args.speed,
        opacity=args.opacity,
        tint=args.tint,
        corners=args.corners,
        toggles=toggles,
        gen=args.gen,
        poke_type=args.poke_type,
        megas=args.megas,
        starters=args.starters,
        legendaries=args.legendaries,
        rarity_weights=args.rarity_weights,
        weather=args.weather,
        restore=args.restore,
        foreground=args.foreground,
        debug=args.debug,
    )
    if rc == 0 and procedural_walk:
        print_procedural_walk_notes(procedural_walk)
    return rc


def cmd_stop(_args: argparse.Namespace) -> int:
    return stop_daemon(quiet=False)


def cmd_toggle(args: argparse.Namespace) -> int:
    if is_running():
        return stop_daemon(quiet=False)
    cfg = load_default_toggle_config()
    scale = args.scale if args.scale is not None else float(cfg.get("scale", 2.0))
    layer = str(cfg.get("layer", "overlay"))
    ids = [str(x) for x in (cfg.get("ids") or [])]
    count = int(cfg.get("count", 0))
    try:
        shuffle = float(cfg.get("shuffle", 0.0))
        if not math.isfinite(shuffle) or shuffle < 0.0:
            shuffle = 0.0
    except (TypeError, ValueError):
        shuffle = 0.0
    try:
        shiny_rate = float(cfg.get("shiny_rate", DEFAULT_SHINY_RATE))
        if not math.isfinite(shiny_rate) or shiny_rate < 0.0 or shiny_rate > 1.0:
            shiny_rate = DEFAULT_SHINY_RATE
    except (TypeError, ValueError):
        shiny_rate = DEFAULT_SHINY_RATE
    floor_only = bool(cfg.get("floor_only", False))
    speed = float(cfg.get("speed_multiplier", 1.0))
    opacity = float(cfg["opacity"]) if cfg.get("opacity") is not None else None
    tint = str(cfg.get("tint") or "") or None
    toggles = _extract_toggles_from_dict(cfg)
    if not ids and count <= 0:
        count = max(1, load_config(create_if_missing=False).count)
    return spawn_daemon(
        targets=ids,
        count=count,
        scale=scale,
        layer=layer,
        shuffle=shuffle,
        shiny_rate=shiny_rate,
        floor_only=floor_only,
        speed=speed,
        opacity=opacity,
        tint=tint,
        toggles=toggles,
    )


def cmd_attack(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "attack"})
    if resp and resp.get("ok"):
        print(f"Attaque déclenchée ({resp.get('count', 0)} Pokémon) !")
        return 0
    pid = read_pid()
    sigusr1 = getattr(signal, "SIGUSR1", None)
    if pid is not None and sigusr1 is not None:
        try:
            os.kill(pid, sigusr1)
            print("Signal d'attaque (SIGUSR1) envoyé.")
            return 0
        except OSError:
            pass
    print("pokepet n'est pas lancé. Utilisez 'pokepet start' d'abord.", file=sys.stderr)
    return 1


def cmd_random(args: argparse.Namespace) -> int:
    cli_toggles = _extract_toggles_from_args(args)
    st = send_ipc({"cmd": "status"}, timeout=0.6)
    if st and st.get("ok"):
        count = args.count if args.count is not None else max(1, len(st.get("pets", [])))
        cur_shuffle = extract_shuffle_minutes(st)
        effective_shuffle = args.shuffle if args.shuffle is not None else cur_shuffle
        cur_shiny = float(st.get("shiny_rate", DEFAULT_SHINY_RATE))
        effective_shiny = args.shiny_rate if args.shiny_rate is not None else cur_shiny
        cur_floor = bool(st.get("floor_only", False))
        if args.scale is not None and abs(float(st.get("scale", 2.0)) - float(args.scale)) > 1e-6:
            merged_toggles = {**_extract_toggles_from_dict(st), **cli_toggles}
            stop_daemon(quiet=True)
            return spawn_daemon(
                targets=[],
                count=count,
                scale=args.scale,
                shuffle=effective_shuffle,
                shiny_rate=effective_shiny,
                floor_only=cur_floor,
                toggles=merged_toggles,
            )
        payload: dict[str, Any] = {"cmd": "replace", "random": True, "count": count, **cli_toggles}
        if args.shuffle is not None:
            payload["shuffle"] = args.shuffle
        if args.shiny_rate is not None:
            payload["shiny_rate"] = args.shiny_rate
        if args.favorites_only:
            payload["favorites_only"] = True
        if args.gen:
            payload["gens"] = [int(x) for x in args.gen.split(",") if x.strip().isdigit()]
        if args.poke_type:
            payload["types"] = [x.strip() for x in args.poke_type.split(",") if x.strip()]
        if args.megas:
            payload["megas"] = True
        if args.starters:
            payload["starters"] = True
        if args.legendaries:
            payload["legendaries"] = True
        if args.rarity_weights:
            payload["rarity_weights"] = True
        resp = send_ipc(payload)
        if resp and resp.get("ok"):
            shuf_mins = extract_shuffle_minutes(resp)
            shuf_txt = f" | shuffle={format_shuffle(shuf_mins)}" if args.shuffle is not None else ""
            print(f"Nouveaux Pokémon aléatoires : {', '.join(resp.get('active', []))}{shuf_txt}")
            return 0

    cfg = load_default_toggle_config()
    count = args.count if args.count is not None else 1
    scale = args.scale if args.scale is not None else float(cfg.get("scale", 2.0))
    shuffle = args.shuffle if args.shuffle is not None else 0.0
    shiny_rate = (
        args.shiny_rate
        if args.shiny_rate is not None
        else float(cfg.get("shiny_rate", DEFAULT_SHINY_RATE))
    )
    floor_only = bool(cfg.get("floor_only", False))
    merged_toggles = {**_extract_toggles_from_dict(cfg), **cli_toggles}
    return spawn_daemon(
        targets=[],
        count=count,
        scale=scale,
        shuffle=shuffle,
        shiny_rate=shiny_rate,
        floor_only=floor_only,
        toggles=merged_toggles,
        favorites_only=args.favorites_only,
        gen=args.gen,
        poke_type=args.poke_type,
        megas=args.megas,
        starters=args.starters,
        legendaries=args.legendaries,
        rarity_weights=args.rarity_weights,
        weather=args.weather,
    )


def cmd_shuffle(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "shuffle", "minutes": args.interval})
    if not resp:
        print("pokepet n'est pas lancé. Utilisez 'pokepet start --shuffle <minutes>' d'abord.", file=sys.stderr)
        return 1
    if not resp.get("ok"):
        print(f"Erreur : {resp.get('error', 'échec IPC')}", file=sys.stderr)
        return 1
    mins = extract_shuffle_minutes(resp)
    if mins > 0.0:
        print(f"Shuffle automatique : {format_shuffle(mins)}")
    else:
        print("Shuffle automatique désactivé.")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    if not is_running():
        targets = args.pokemon
        procedural_walk: list[str] = []
        if targets:
            kept, not_found, duplicates, procedural_walk = dedup_cli_targets(targets)
            if not_found:
                print(f"Introuvable(s) : {', '.join(not_found)}", file=sys.stderr)
            if duplicates:
                print(
                    f"Doublon(s) de forme ignoré(s) : {', '.join(duplicates)}",
                    file=sys.stderr,
                )
            if not kept and args.count <= 0:
                print("Erreur : aucun Pokémon valide à ajouter.", file=sys.stderr)
                return 1
            targets = kept
        rc = spawn_daemon(targets=targets, count=args.count if args.count > 0 else (0 if targets else 1))
        if rc == 0 and procedural_walk:
            print_procedural_walk_notes(procedural_walk)
        return rc
    resp = send_ipc(
        {
            "cmd": "add",
            "targets": args.pokemon,
            "count": args.count,
            "random": not bool(args.pokemon),
        }
    )
    if resp and resp.get("ok"):
        if resp.get("not_found"):
            print(f"Introuvable(s) : {', '.join(resp['not_found'])}", file=sys.stderr)
        if resp.get("duplicates"):
            print(
                f"Doublon(s) de forme ignoré(s) : {', '.join(resp['duplicates'])}",
                file=sys.stderr,
            )
        print_procedural_walk_notes(resp.get("procedural_walk") or [])
        print(f"Ajouté(s) : {', '.join(resp.get('added', []))} | Actifs : {', '.join(resp.get('active', []))}")
        return 0
    print(f"Erreur : {(resp or {}).get('error', 'échec IPC')}", file=sys.stderr)
    return 1


def cmd_remove(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "remove", "target": args.target})
    if resp and resp.get("ok"):
        print(f"Retiré(s) : {resp.get('removed', 0)} | Restants : {', '.join(resp.get('active', [])) or 'aucun'}")
        return 0
    print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
    return 1


def cmd_status(_args: argparse.Namespace) -> int:
    st = send_ipc({"cmd": "status"})
    if not st or not st.get("ok"):
        print("Statut : arrêté")
        return 0
    shuf_mins = extract_shuffle_minutes(st)
    monitors = st.get("monitors") or []
    mon_count = int(st.get("monitor_count", len(monitors)))
    mode = str(st.get("mode") or ("sol" if st.get("floor_only") else "périmètre"))
    perim_len = st.get("perimeter_length")
    total_width = st.get("total_width")
    shiny_rate = float(st.get("shiny_rate", DEFAULT_SHINY_RATE))
    track_label = f"périmètre {perim_len} px" if mode == "périmètre" and perim_len is not None else f"piste {perim_len or total_width} px"
    mon_summary = f", écrans={mon_count} ({track_label})" if mon_count > 0 else ""
    dbg_txt = ", debug-overlay=on" if st.get("debug_overlay") else ""
    pause_txt = ", PAUSE" if st.get("paused") else ""
    spd = float(st.get("speed_multiplier", 1.0))
    spd_txt = f", speed={spd:g}x" if abs(spd - 1.0) > 1e-3 else ""
    op = float(st.get("opacity", 1.0))
    op_txt = f", opacité={op:g}" if op < 0.999 else ""
    tint_s = str(st.get("tint") or "")
    tint_txt = f", teinte={tint_s}" if tint_s else ""
    win_txt = (
        f", windows={'flottantes' if st.get('windows_floating_only', True) else 'toutes'}"
        if st.get("walk_on_windows")
        else ""
    )
    ff_txt = f", free-flight={'on' if st.get('free_flight') else 'off'}"
    rs_txt = f", real-scale={'on' if st.get('real_scale') else 'off'}"
    snd_txt = f", sound={'on' if st.get('shiny_sound') else 'off'}"
    print(
        f"Statut : actif (PID {st['pid']}, scale={st['scale']}{spd_txt}{op_txt}{tint_txt}, "
        f"layer={st['layer']}, mode={mode}, shiny_rate={format_shiny_rate(shiny_rate)}, "
        f"shuffle={format_shuffle(shuf_mins)}{mon_summary}{ff_txt}{rs_txt}{snd_txt}{win_txt}{dbg_txt}{pause_txt})"
    )
    if monitors:
        def _fmt_mon(m: dict[str, Any]) -> str:
            sc = m.get("scale")
            dpi_txt = f", {int(round(float(sc) * 100))}%" if sc is not None and abs(float(sc) - 1.0) > 1e-3 else ""
            return f"{m['name']} ({m['width']}x{m['height']}@{m['x']},{m['y']}{dpi_txt})"

        segs = " | ".join(
            _fmt_mon(m)
            for m in monitors
            if isinstance(m, dict)
        )
        print(f"Écrans ({mon_count}, {track_label}) : {segs}")
    edge_map = {"BOTTOM": "bas", "RIGHT": "droite", "TOP": "haut", "LEFT": "gauche"}
    for p in st.get("pets", []):
        shiny_prefix = "❖ " if p.get("is_ultra_shiny") else ("✨ " if p.get("is_shiny") else "")
        mon = p.get("monitor")
        mon_txt = f", écran={mon}" if mon else ""
        edge_fr = p.get("edge_fr") or edge_map.get(str(p.get("edge") or ""), "")
        edge_txt = f", bord={edge_fr}" if edge_fr else ""
        pos_txt = f"pos=({p['x']}, {p['y']})" if ("y" in p and p["y"] is not None) else f"x={p['x']}"
        nick = str(p.get("nickname") or "")
        base_label = p.get("bilingual_name") or p["name"]
        label = f"« {nick} » ({base_label})" if nick else base_label
        wild_txt = " [SAUVAGE]" if p.get("is_wild") else ""
        print(
            f"  - {shiny_prefix}{label}{wild_txt} [{p['id']}] : "
            f"état={p['state']}, anim={p['anim']}, {pos_txt}{edge_txt}{mon_txt}"
        )
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    idx = PokemonIndex()
    query = " ".join(args.term).strip()
    results = idx.search(query, include_variants=not args.base_only, limit=args.limit)
    if not results:
        print(f"Aucun Pokémon trouvé pour « {query} ».")
        return 1

    show_preview = bool(args.preview or (not args.no_preview and is_kitty_terminal()))
    print(f"Résultats pour « {query} » ({len(results)} affiché(s)) :")
    for i, e in enumerate(results):
        flags = []
        has_real_walk = entry_has_real_walk(e)
        if has_real_walk:
            flags.append("Walk")
        elif e.get("has_walk"):
            flags.append("Walk(1f statique)")
        if e["has_idle"]:
            flags.append("Idle")
        if e["has_sleep"]:
            flags.append("Sleep")
        flags_str = "/".join(flags) if flags else "-"
        attacks = e["attack_anims"]
        atk_preview = ", ".join(attacks[:10])
        if len(attacks) > 10:
            atk_preview += f" (+{len(attacks) - 10})"
        badge = "✓" if has_real_walk else "~"
        if not has_real_walk:
            walk_warn = "  [sans Walk natif — animation procédurale]"
        elif not entry_has_real_attack(e):
            walk_warn = "  [Walk natif — attaque procédurale]"
        else:
            walk_warn = ""
        types_fr = "/".join(e.get("types_fr") or e.get("types") or [])
        types_part = f" ({types_fr}, Gen {e.get('generation', '?')})" if types_fr else ""
        print(f"  {badge} #{e['dex_str']} [{e['id']}] {format_bilingual_name(e)}{types_part}{walk_warn}")
        print(f"      Base     : {flags_str} ({len(e['animations'])} animations au total)")
        print(f"      Attaques : {atk_preview or 'aucune (élan procédural)'}")
        if show_preview and i < 5:
            render_kitty_preview(idx.sprite_dir(e), scale=2)
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    idx = PokemonIndex()
    query = " ".join(args.term).strip()
    entry = idx.resolve(query)
    if not entry:
        print(f"Pokémon introuvable pour « {query} ».", file=sys.stderr)
        return 1

    show_preview = bool(args.preview or (not args.no_preview and is_kitty_terminal()))
    if show_preview:
        render_kitty_preview(idx.sprite_dir(entry), scale=3)

    shiny = idx.get_shiny_variant(entry, complete_only=False)
    forms = idx.all_forms_for_dex(entry["dex"])
    chain_ids = entry.get("evolution_chain") or [entry["dex"]]
    chain_names = []
    for cid in chain_ids:
        b = idx.get_by_dex(int(cid))
        chain_names.append(format_bilingual_name(b) if b else f"#{cid:04d}")

    print(f"=== #{entry['dex_str']} {format_bilingual_name(entry)} [{entry['id']}] ===")
    print(f"  Noms (FR / EN) : {entry.get('name_fr', entry['name'])} / {entry['name']}")
    if entry.get("form"):
        print(f"  Forme          : {entry['form']}")
    types_fr = ", ".join(entry.get("types_fr") or entry.get("types") or ["-"])
    print(f"  Génération     : Gen {entry.get('generation', '?')} | Types : {types_fr}")
    print(f"  Taille / Vit.  : {entry.get('height_m', '?')} m | Vitesse base : {entry.get('speed', '?')}")
    print(f"  Couleur        : {entry.get('color_fr') or entry.get('color') or '-'}")
    tags = []
    if entry.get("is_starter"):
        tags.append("Starter")
    if entry.get("is_legendary"):
        tags.append("Légendaire")
    if entry.get("is_mythical"):
        tags.append("Fabuleux")
    if entry.get("is_shiny"):
        tags.append("✨ Shiny")
    if entry.get("is_custom"):
        tags.append("Custom")
    if tags:
        print(f"  Attributs      : {', '.join(tags)}")
    print(f"  Évolutions     : {' → '.join(chain_names)}")
    print(f"  Shiny dispo    : {'Oui (' + shiny['id'] + ')' if shiny else 'Non'}")
    print(f"  Formes index   : {len(forms)} variante(s) au total")
    print(f"  Walk natif     : {'Oui (' + str(entry.get('walk_frames', 0)) + ' frames)' if entry_has_real_walk(entry) else 'Non (procédural)'}")
    anim_frames = entry.get("anim_frames") or {}
    if anim_frames:
        anim_list = ", ".join(f"{k}({v}f)" for k, v in sorted(anim_frames.items()))
    else:
        anim_list = ", ".join(entry.get("animations") or [])
    print(f"  Animations ({len(entry.get('animations', []))}) : {anim_list}")
    return 0


def cmd_scale(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "scale", "scale": args.scale})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Échelle mise à jour à chaud : {resp['scale']:g}x")
    return 0


def cmd_speed(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "speed", "speed": args.speed})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Vitesse mise à jour à chaud : {resp['speed_multiplier']:g}x")
    return 0


def cmd_opacity(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "opacity", "opacity": args.opacity})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Opacité mise à jour à chaud : {resp['opacity']:g}")
    return 0


def cmd_tint(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "tint", "tint": args.tint})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Teinte mise à jour : {resp.get('tint') or 'désactivée'}")
    return 0


def cmd_labels(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "labels", "seconds": args.seconds})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Étiquettes de noms affichées pour {resp['seconds']:g} s.")
    return 0


def cmd_duel(args: argparse.Namespace) -> int:
    if not is_running():
        targets = [x for x in (args.poke1, args.poke2) if x]
        rc = spawn_daemon(targets=targets, count=2 if len(targets) < 2 else 0, quiet=True)
        if rc != 0:
            return rc
    resp = send_ipc({"cmd": "duel", "poke1": args.poke1, "poke2": args.poke2})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'échec duel')}", file=sys.stderr)
        return 1
    fighters = resp.get("fighters") or []
    print(f"Duel lancé : {' vs '.join(fighters)} !")
    return 0


def _parse_on_off(val: str | None) -> bool | None:
    if val is None:
        return None
    low = val.strip().lower()
    if low in ("on", "true", "1", "yes"):
        return True
    if low in ("off", "false", "0", "no"):
        return False
    return None


def cmd_follow(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "follow", "enabled": _parse_on_off(args.state)})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Mode compagnon (follow) : {'activé' if resp.get('follow_mode') else 'désactivé'}")
    return 0


def cmd_pet(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "pet", "duration": args.duration, "instant": args.instant})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    if args.instant:
        print("Caresse déclenchée (Joy + pluie de cœurs) !")
    else:
        print(f"Mode caresse actif pendant {args.duration:g} s (hitbox Pokémon cliquable puis retour click-through).")
    return 0


def cmd_grab(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "grab", "duration": args.duration})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Mode attraper/lancer actif pendant {args.duration:g} s (saisis un Pokémon à la souris puis relâche).")
    return 0


def cmd_activity(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "activity", "intensity": args.intensity})
    if not resp or not resp.get("ok"):
        return 0
    return 0


def cmd_stealth(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "stealth", "mode": args.mode})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Mode stealth : {resp.get('stealth_mode')} (masqué={resp.get('hidden')})")
    return 0


def cmd_zen(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "zen", "enabled": _parse_on_off(args.state)})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    st = "activé (opacité 30%, marche calme)" if resp.get("zen_mode") else "désactivé"
    print(f"Mode Zen / Focus : {st}")
    return 0


def cmd_dex(args: argparse.Namespace) -> int:
    idx = PokemonIndex()
    db = PokepetDB()
    try:
        rows = db.get_pokedex(shiny_only=args.shiny)
        all_rows = db.get_pokedex(shiny_only=False)
    finally:
        db.close()

    total_species = int(idx.stats.get("base_pokemon", 1025))
    seen_dex = {int(r["dex"]) for r in all_rows}
    sc = shiny_charm_status(len(seen_dex), total_species)
    charm_txt = f"DÉBLOQUÉ (+{sc['bonus_rate'] * 100:g}% shiny)" if sc["unlocked"] else f"verrouillé ({len(seen_dex)}/{sc['threshold_species']} espèces)"
    print(f"=== Pokédex local Pokepet : {len(seen_dex)}/{total_species} espèces ({sc['completion_pct']:.1f}%) ===")
    print(f"Charme Chroma : {charm_txt}")

    if args.missing:
        missing = [e for e in idx.entries if e["is_base"] and int(e["dex"]) not in seen_dex]
        print(f"Espèces manquantes ({len(missing)}, 25 premières) :")
        for e in missing[:25]:
            print(f"  - #{e['dex_str']} {format_bilingual_name(e)}")
        return 0

    if not rows:
        print("Aucune entrée enregistrée pour ce filtre.")
        return 0
    for r in rows[: args.limit]:
        sh = "✨ " if r["is_shiny"] else ""
        print(f"  - #{int(r['dex']):04d} {sh}{r['display_name']} [{r['entry_id']}] (rencontres={r['encounters']})")
    if len(rows) > args.limit:
        print(f"  ... (+{len(rows) - args.limit} autres entrées)")
    return 0


def cmd_shiny_stats(_args: argparse.Namespace) -> int:
    idx = PokemonIndex()
    db = PokepetDB()
    try:
        st = db.get_shiny_stats()
        seen_dex = len({int(r["dex"]) for r in db.get_pokedex()})
    finally:
        db.close()
    sc = shiny_charm_status(seen_dex, int(idx.stats.get("base_pokemon", 1025)))
    print("=== Statistiques de Shiny Hunting ===")
    print(f"  Total rencontres          : {st['total_encounters']}")
    print(f"  Total Shinies rencontrés  : {st['total_shinies']} (taux observé : {st['observed_rate'] * 100:.2f}%)")
    print(f"  Rencontres depuis dernier : {st['encounters_since_shiny']}")
    print(f"  Plus longue phase         : {st['longest_phase']}")
    charm_label = "DÉBLOQUÉ (+5% shiny)" if sc["unlocked"] else f"Verrouillé ({seen_dex}/{sc['threshold_species']})"
    print(f"  Charme Chroma             : {charm_label}")
    recent = st.get("recent_shinies") or []
    if recent:
        print(f"  Derniers Shinies ({len(recent)}) :")
        for r in recent[:15]:
            ts_s = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"]))
            print(f"    [{ts_s}] ✨ {r['display_name']} ({r['source']})")
    return 0


def cmd_team(args: argparse.Namespace) -> int:
    db = PokepetDB()
    try:
        act = args.action
        if act == "list":
            teams = db.list_teams()
            if not teams:
                print("Aucune équipe sauvegardée.")
                return 0
            print(f"Équipes sauvegardées ({len(teams)}) :")
            for t in teams:
                print(f"  - {t['name']} ({len(t['entries'])} Pokémon) : {', '.join(t['entries'])}")
            return 0
        if not args.name:
            print("Précisez un nom d'équipe.", file=sys.stderr)
            return 1
        if act == "save":
            ids: list[str] = []
            if args.members:
                idx = PokemonIndex()
                for m in args.members:
                    e = idx.resolve(m)
                    if e:
                        ids.append(e["id"])
            else:
                st = send_ipc({"cmd": "status"}, timeout=0.6)
                if st and st.get("ok"):
                    ids = [p["id"] for p in st.get("pets", [])]
            if not ids:
                print("Aucun Pokémon à enregistrer (précisez des noms ou lancez pokepet).", file=sys.stderr)
                return 1
            db.save_team(args.name, ids[:6])
            print(f"Équipe « {args.name} » sauvegardée ({len(ids[:6])} Pokémon).")
            return 0
        if act == "delete":
            n = db.delete_team(args.name)
            print(f"Équipe « {args.name} » supprimée." if n else f"Équipe introuvable : {args.name}")
            return 0
        ids = db.load_team(args.name)
        if not ids:
            print(f"Équipe introuvable : {args.name}", file=sys.stderr)
            return 1
        if act == "load":
            if is_running():
                resp = send_ipc({"cmd": "replace", "targets": ids})
                if resp and resp.get("ok"):
                    print(f"Équipe « {args.name} » chargée : {', '.join(resp.get('active', []))}")
                    return 0
            return spawn_daemon(targets=ids)
        if act == "rotate":
            if not is_running():
                rc = spawn_daemon(targets=ids[: args.active], quiet=True)
                if rc != 0:
                    return rc
            resp = send_ipc({"cmd": "team_rotate", "ids": ids, "active": args.active, "interval": args.interval})
            if not resp or not resp.get("ok"):
                print(f"Erreur rotation : {(resp or {}).get('error', 'échec')}", file=sys.stderr)
                return 1
            print(f"Rotation équipe « {args.name} » : {args.active} actifs toutes les {args.interval:g} min.")
            return 0
        return 0
    finally:
        db.close()


def cmd_pc(args: argparse.Namespace) -> int:
    db = PokepetDB()
    try:
        act = args.action
        if act == "list":
            rows = db.list_pc_box()
            if not rows:
                print("Boîte PC vide. Capture un Pokémon avec 'pokepet catch' !")
                return 0
            print(f"Boîte PC ({len(rows)} Pokémon) :")
            for r in rows:
                sh = "❖ " if r["ultra_shiny"] else ("✨ " if r["is_shiny"] else "")
                nick = f" « {r['nickname']} »" if r["nickname"] else ""
                print(f"  [#{r['id']}] {sh}{r['display_name']}{nick} ({r['entry_id']})")
            return 0
        if not args.box_id:
            print("Précisez l'ID de la boîte PC (voir 'pokepet pc list').", file=sys.stderr)
            return 1
        box_id = int(args.box_id)
        if act == "release":
            n = db.release_pc_pokemon(box_id)
            print(f"Pokémon #{box_id} relâché." if n else f"ID #{box_id} introuvable.")
            return 0
        if act == "rename":
            if not args.nickname:
                print("Précisez le nouveau surnom.", file=sys.stderr)
                return 1
            n = db.rename_pc_pokemon(box_id, args.nickname)
            print(f"Pokémon #{box_id} renommé en « {args.nickname} »." if n else f"ID #{box_id} introuvable.")
            return 0
        if act == "summon":
            row = next((r for r in db.list_pc_box() if int(r["id"]) == box_id), None)
            if not row:
                print(f"ID #{box_id} introuvable dans la boîte PC.", file=sys.stderr)
                return 1
            if is_running():
                resp = send_ipc({"cmd": "add", "targets": [row["entry_id"]]})
                if resp and resp.get("ok"):
                    print(f"Invoqué depuis le PC : {row['display_name']}")
                    return 0
                print(f"Info : {(resp or {}).get('error', 'échec')}", file=sys.stderr)
                return 1
            return spawn_daemon(targets=[row["entry_id"]])
        return 0
    finally:
        db.close()


def cmd_mega(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "mega", "target": args.target})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Méga-Évolution activée : {resp['from']} → {resp['mega']} !")
    return 0


def cmd_berry(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "berry", "name": args.name})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Baie {resp['berry']} lâchée en ({resp['x']}, {resp['y']}) !")
    return 0


def cmd_egg(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "egg", "seconds": args.seconds})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Œuf Pokémon posé ! Éclosion prévue dans {resp['hatch_seconds']:g} s.")
    return 0


def cmd_wild(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "wild"})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    sh = "✨ " if resp.get("is_shiny") else ""
    print(f"Un {sh}{resp['wild']} sauvage apparaît ! Tape 'pokepet catch' pour le capturer.")
    return 0


def cmd_catch(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "catch"})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    sh = "✨ " if resp.get("is_shiny") else ""
    print(f"Poké Ball lancée sur {sh}{resp['target']} ! (enregistré dans la boîte PC)")
    return 0


def cmd_everstone(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "everstone", "target": args.target})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Pierre Stase mise à jour : {', '.join(resp.get('updated', []))}")
    return 0


def cmd_nickname(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "nickname", "target": args.target, "nickname": args.nickname})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    print(f"Surnom défini pour {resp['target']} : « {resp['nickname']} »")
    return 0


def cmd_celebrate(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "celebrate"})
    if not resp or not resp.get("ok"):
        return 0
    print("Célébration déclenchée !")
    return 0


def cmd_fail(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "fail"})
    if not resp or not resp.get("ok"):
        return 0
    print("Réaction d'échec déclenchée.")
    return 0


def cmd_pomo(args: argparse.Namespace) -> int:
    if args.work and str(args.work).lower() == "stop":
        resp = send_ipc({"cmd": "pomo", "action": "stop"})
        if not resp or not resp.get("ok"):
            print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
            return 1
        print("Pomodoro arrêté.")
        return 0
    work_min = float(args.work) if args.work else 25.0
    break_min = float(args.break_min) if args.break_min else 5.0
    resp = send_ipc({"cmd": "pomo", "action": "start", "work_min": work_min, "break_min": break_min})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print(f"Pomodoro démarré : {work_min:g} min travail / {break_min:g} min pause.")
    return 0


def cmd_bar_status(_args: argparse.Namespace) -> int:
    """JSON status output for Rumda Quickshell / Waybar widget (#53)."""
    st = send_ipc({"cmd": "status"}, timeout=0.35)
    if not st or not st.get("ok"):
        out = {
            "active": False,
            "count": 0,
            "has_shiny": False,
            "text": "○",
            "tooltip": "Pokepet arrêté (clic gauche pour démarrer)",
            "class": "inactive",
        }
        print(json.dumps(out, ensure_ascii=False))
        return 0

    pets = st.get("pets") or []
    has_shiny = any(p.get("is_shiny") for p in pets)
    shuf = st.get("shuffle") or {}
    rem_s = int(round(float(shuf.get("remaining_s") or 0)))
    pomo = st.get("pomodoro") or {}

    parts = [f"✨{len(pets)}" if has_shiny else f"🐾{len(pets)}"]
    if shuf.get("active") and rem_s > 0:
        parts.append(f"{rem_s // 60}:{rem_s % 60:02d}")
    if pomo.get("active"):
        pr = int(round(float(pomo.get("remaining_s") or 0)))
        parts.append(f"🍅{pr // 60}:{pr % 60:02d}")

    names = ", ".join((("✨ " if p.get("is_shiny") else "") + str(p.get("bilingual_name") or p["name"])) for p in pets)
    out = {
        "active": True,
        "count": len(pets),
        "has_shiny": has_shiny,
        "shuffle_remaining_s": rem_s,
        "pomodoro": pomo,
        "text": " ".join(parts),
        "tooltip": f"Pokepet actif ({st.get('mode', 'périmètre')}) : {names}",
        "class": "shiny" if has_shiny else "active",
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_userdata(_args: argparse.Namespace) -> int:
    ud = ensure_userdata_layout()
    print(f"Dossier données utilisateur synchronisables (hors SpriteCollab/) : {ud}")
    for p in sorted(ud.iterdir()):
        print(f"  - {p.name} -> {p.resolve() if p.is_symlink() else p}")
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "web", "action": args.action, "host": args.host, "port": args.port})
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    if args.action == "stop":
        print("Serveur web mobile arrêté.")
    else:
        print(f"Interface web mobile active : {resp.get('url')}")
    return 0


def cmd_link(args: argparse.Namespace) -> int:
    resp = send_ipc(
        {
            "cmd": "link",
            "action": args.action,
            "host": args.host,
            "port": args.port,
            "peer": args.peer,
            "secret": args.secret,
            "edge": args.edge,
        }
    )
    if not resp or not resp.get("ok"):
        print(f"Erreur : {(resp or {}).get('error', 'pokepet non lancé')}", file=sys.stderr)
        return 1
    if args.action == "start":
        print(f"Pokepet Link démarré sur {resp.get('host')}:{resp.get('port')} (peer={resp.get('peer') or 'aucun'}, bord={resp.get('edge')})")
    elif args.action == "stop":
        print("Pokepet Link arrêté.")
    elif args.action == "send":
        print(f"Pokémon envoyé vers {resp.get('peer')} : {resp.get('sent')}")
    else:
        print(f"Pokepet Link : {'actif' if resp.get('active') else 'inactif'} (port={resp.get('port')}, peer={resp.get('peer') or 'aucun'}, bord={resp.get('edge')})")
    return 0


def cmd_pause(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "pause"})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print("pokepet mis en pause (mode sticker).")
    return 0


def cmd_resume(_args: argparse.Namespace) -> int:
    resp = send_ipc({"cmd": "resume"})
    if not resp or not resp.get("ok"):
        print("pokepet n'est pas en cours d'exécution.", file=sys.stderr)
        return 1
    print("pokepet repris.")
    return 0


def cmd_fav(args: argparse.Namespace) -> int:
    db = PokepetDB()
    try:
        if args.action == "list":
            rows = db.list_favorites()
            if not rows:
                print("Aucun favori enregistré.")
                return 0
            print(f"Favoris ({len(rows)}) :")
            for r in rows:
                print(f"  ★ {r['display_name']} [{r['entry_id']}] (clé={r['dedup_key']})")
            return 0
        if not args.target:
            print("Précisez un nom ou numéro Pokédex.", file=sys.stderr)
            return 1
        idx = PokemonIndex()
        entry = idx.resolve(" ".join(args.target))
        if not entry:
            print(f"Pokémon introuvable : {' '.join(args.target)}", file=sys.stderr)
            return 1
        dk = dedup_key_str(entry)
        if args.action == "add":
            db.add_favorite(dk, entry["id"], format_bilingual_name(entry))
            print(f"Ajouté aux favoris : ★ {format_bilingual_name(entry)}")
        else:
            removed = db.remove_favorite(dk)
            print(f"Retiré des favoris : {format_bilingual_name(entry)}" if removed else "Non présent dans les favoris.")
        return 0
    finally:
        db.close()


def cmd_blacklist(args: argparse.Namespace) -> int:
    db = PokepetDB()
    try:
        if args.action == "list":
            rows = db.list_blacklist()
            if not rows:
                print("Blacklist vide.")
                return 0
            print(f"Blacklist ({len(rows)}) :")
            for r in rows:
                print(f"  ✗ {r['display_name']} [{r['entry_id']}] (clé={r['dedup_key']})")
            return 0
        if not args.target:
            print("Précisez un nom ou numéro Pokédex.", file=sys.stderr)
            return 1
        idx = PokemonIndex()
        entry = idx.resolve(" ".join(args.target))
        if not entry:
            print(f"Pokémon introuvable : {' '.join(args.target)}", file=sys.stderr)
            return 1
        dk = dedup_key_str(entry)
        if args.action == "add":
            db.add_blacklist(dk, entry["id"], format_bilingual_name(entry))
            print(f"Ajouté à la blacklist : ✗ {format_bilingual_name(entry)}")
        else:
            removed = db.remove_blacklist(dk)
            print(f"Retiré de la blacklist : {format_bilingual_name(entry)}" if removed else "Non présent dans la blacklist.")
        return 0
    finally:
        db.close()


def cmd_history(args: argparse.Namespace) -> int:
    db = PokepetDB()
    try:
        rows = db.get_history(limit=args.limit)
    finally:
        db.close()
    if not rows:
        print("Aucun historique enregistré pour le moment.")
        return 0
    print(f"Historique des {len(rows)} dernières apparitions :")
    for r in rows:
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"]))
        sh = "✨ " if r["is_shiny"] else ""
        print(f"  [{ts_str}] {sh}{r['display_name']} ({r['entry_id']}) — {r['source']}")
    return 0


def cmd_update_sprites(_args: argparse.Namespace) -> int:
    from .sprite_setup import sync_and_index_sprites

    try:
        res = sync_and_index_sprites(
            data_dir=SHARE_DIR,
            progress_cb=lambda pct, msg: print(f"[{pct:3d}%] {msg}"),
        )
        st = res.get("stats") or {}
        print(
            f"Sprites synchronisés ({res.get('method')}) : "
            f"{st.get('total_entries', 0)} entrées ({st.get('base_pokemon', 0)} Pokémon)."
        )
        return 0
    except Exception as exc:
        print(f"Erreur lors de la mise à jour des sprites : {exc}", file=sys.stderr)
        return 1


def cmd_gui(_args: argparse.Namespace) -> int:
    from .gui import is_gui_available, launch_desktop_app

    if not is_gui_available():
        print("PySide6 est requis pour le Centre de contrôle graphique (`pokepet gui`).", file=sys.stderr)
        return 1
    return launch_desktop_app(["--gui"])


def cmd_autostart(args: argparse.Namespace) -> int:
    sys_be = get_system_backend()
    action = str(args.action).lower()
    if action == "status":
        st = sys_be.autostart_status()
        state_lbl = "activé" if st.get("enabled") else "désactivé"
        print(f"Démarrage automatique : {state_lbl} ({st.get('method', 'os')})")
        if st.get("path"):
            print(f"  Fichier : {st['path']}")
        return 0
    if action == "disable":
        ok = sys_be.disable_autostart()
        if ok:
            print("Démarrage automatique désactivé.")
            return 0
        print("Erreur : impossible de désactiver le démarrage automatique.", file=sys.stderr)
        return 1
    # enable
    cmd_args: list[str] = []
    if args.count is not None and args.count > 0:
        cmd_args.extend(["--count", str(args.count)])
    if args.shuffle is not None and args.shuffle > 0.0:
        cmd_args.extend(["--shuffle", str(args.shuffle)])
    if args.shiny_sound is True:
        cmd_args.append("--sound")
    elif args.shiny_sound is False:
        cmd_args.append("--no-sound")
    if args.scale is not None:
        cmd_args.extend(["--scale", str(args.scale)])
    if args.shiny_rate is not None:
        cmd_args.extend(["--shiny-rate", str(args.shiny_rate)])
    if args.floor_only:
        cmd_args.append("--floor-only")
    if args.pokemon:
        cmd_args.extend(args.pokemon)
    ok = sys_be.enable_autostart(command=cmd_args or None)
    if ok:
        st = sys_be.autostart_status()
        print(f"Démarrage automatique activé ({st.get('method', 'os')}) : {st.get('path', '')}")
        if cmd_args:
            print(f"  Options : {' '.join(cmd_args)}")
        return 0
    print("Erreur : impossible d'activer le démarrage automatique.", file=sys.stderr)
    return 1


def cmd_menu(_args: argparse.Namespace) -> int:
    cli_bin = "pokepet" if sys.platform == "win32" else str(Path.home() / ".local" / "bin" / "pokepet")
    return run_menu(cli_bin)


def cmd_complete_names(_args: argparse.Namespace) -> int:
    """Internal fast helper printing EN and FR names for Zsh completion (#68)."""
    try:
        idx = PokemonIndex()
    except Exception:
        return 0
    seen: set[str] = set()
    for e in idx.entries:
        if e["is_base"]:
            for key in ("name", "name_fr"):
                val = str(e.get(key) or "").strip()
                if val and val not in seen:
                    seen.add(val)
                    print(val)
    return 0


def cmd_list(_args: argparse.Namespace) -> int:
    idx = PokemonIndex()
    st = idx.stats
    eligible_forms = len(idx.eligible_random_pool(complete_only=True, base_only=False))
    eligible_base = len(idx.eligible_random_pool(complete_only=True, base_only=True))
    print("=== Index Pokepet (PMD SpriteCollab) ===")
    print(f"Pokémon de base indexés    : {st['base_pokemon']}")
    print(f"  - avec vrai Walk (≥2f)   : {st.get('base_with_real_walk', st['base_with_walk'])} (éligibles aléatoire : {eligible_base})")
    print(f"  - avec Walk + Attaques   : {st['complete_base_pokemon']}")
    print(f"  - avec Attaques          : {st['base_with_attack']}")
    print(f"  - avec Sleep             : {st['base_with_sleep']}")
    print(f"Variantes / formes / shiny : {st['variants']}")
    print(f"Total entrées jouables     : {st['total_entries']} (vrai Walk : {st.get('with_real_walk', st['with_walk'])})")
    print(f"Pool aléatoire (vrai Walk) : {eligible_forms} formes distinctes (hors doublons/Shiny)")

    live = send_ipc({"cmd": "status"}, timeout=0.4)
    if live and live.get("ok"):
        names = ", ".join(p["name"] for p in live.get("pets", []))
        shuf_mins = extract_shuffle_minutes(live)
        shuf_txt = f", shuffle={format_shuffle(shuf_mins)}" if shuf_mins > 0.0 else ""
        print(f"\nOverlay actif (PID {live['pid']}, scale={live['scale']}{shuf_txt}) : {names}")
    else:
        print("\nOverlay actuellement arrêté.")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    duration = max(1.0, min(30.0, float(args.duration)))
    spawned_temp = False
    if not is_running():
        rc = spawn_daemon(targets=[], count=args.count, quiet=True)
        if rc != 0:
            return rc
        spawned_temp = True
    try:
        print(f"Benchmark pokepet sur {duration:g} s...")
        res = measure_running_instance(duration_s=duration)
    finally:
        if spawned_temp:
            stop_daemon(quiet=True)

    if not res:
        print("Erreur : impossible de récupérer les métriques IPC de pokepet.", file=sys.stderr)
        return 1

    print("=== Résultats pokepet bench ===")
    print(f"  PID / durée           : {res['pid']} ({res['duration_s']} s)")
    print(f"  Pokémon / fenêtres    : {res['active_pets']} Pokémon sur {res['windows']} écran(s)")
    print(f"  CPU moyen             : {res['cpu_pct']:.2f} %")
    print(f"  RAM (RSS moy / pic)   : {res['rss_mb']:.2f} Mo / {res['rss_peak_mb']:.2f} Mo")
    print(f"  queue_draw_area / s   : {res['redraw_areas_per_s']:.1f} / s")
    print(f"  Surfaces Cairo cache  : {res['cached_surfaces']} ({res['cached_packs']} pack(s))")
    return 0


def cmd_doc(args: argparse.Namespace) -> int:
    cfg = load_config(create_if_missing=True)
    info = open_docs(cfg=cfg, no_launch=args.sync_only)
    print(f"Documentation générée : {info['local_doc']}")
    if info.get("vault_doc"):
        print(f"Synchronisée dans Obsidian ({info['vault_name']}) : {info['vault_doc']}")
    if args.sync_only:
        return 0
    if info.get("launched"):
        print(f"Ouverte dans Obsidian ({info.get('uri') or info['local_doc']})")
    else:
        print(f"Obsidian indisponible — consulte directement : {info['local_doc']}")
    return 0


def build_parser(cfg: PokepetConfig | None = None) -> argparse.ArgumentParser:
    c = cfg or load_config(create_if_missing=False)
    parser = argparse.ArgumentParser(
        prog="pokepet",
        description="Desktop pets Pokémon natifs Wayland/Hyprland (PMD SpriteCollab)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Lancer l'overlay avec les Pokémon demandés ou aléatoires")
    p_start.add_argument("pokemon", nargs="*", help="Noms ou numéros Pokédex (ex: pikachu 448 'mega lucario')")
    p_start.add_argument("--count", "-n", type=int, default=0, help="Nombre total de Pokémon (complète aléatoirement)")
    p_start.add_argument("--scale", "-s", type=float, default=c.scale, help=f"Facteur d'échelle pixel-art (défaut: {c.scale:g})")
    p_start.add_argument("--layer", choices=["overlay", "top"], default=c.layer, help=f"Couche Wayland (défaut: {c.layer})")
    p_start.add_argument(
        "--shuffle",
        type=parse_non_negative_float,
        default=c.shuffle_minutes,
        metavar="MINUTES",
        help="Rotation automatique toutes les N minutes (décimaux acceptés, 0 = désactivé)",
    )
    p_start.add_argument(
        "--shiny-rate",
        type=parse_shiny_rate,
        default=c.shiny_rate,
        metavar="RATE",
        help=f"Probabilité de variante shiny sur les tirages aléatoires (0.0 à 1.0, défaut: {c.shiny_rate:g})",
    )
    p_start.add_argument(
        "--floor-only",
        action="store_true",
        default=c.floor_only,
        help="Limiter la marche au sol uniquement (désactive le tour complet du périmètre)",
    )
    p_start.add_argument(
        "--debug-overlay",
        action="store_true",
        default=c.debug_overlay,
        help="Afficher le périmètre, les zones sales, les fenêtres détectées et les vecteurs",
    )
    p_start.add_argument(
        "--favorites-only",
        action="store_true",
        default=False,
        help="Tirer uniquement parmi les Pokémon favoris",
    )
    p_start.add_argument(
        "--speed",
        type=parse_non_negative_float,
        default=c.speed_multiplier,
        help=f"Multiplicateur de vitesse (défaut: {c.speed_multiplier:g})",
    )
    p_start.add_argument(
        "--opacity",
        type=parse_shiny_rate,
        default=c.opacity,
        help=f"Opacité globale 0.1..1.0 (défaut: {c.opacity:g})",
    )
    p_start.add_argument(
        "--tint",
        type=str,
        default=c.tint,
        help="Teinte de couleur légère #rrggbb (ex: #89b4fa)",
    )
    for key, flag, aliases, help_text in TOGGLE_SPECS:
        p_start.add_argument(
            flag,
            *aliases,
            dest=key,
            action=argparse.BooleanOptionalAction,
            default=getattr(c, key),
            help=help_text,
        )
    p_start.add_argument(
        "--corners",
        action="store_true",
        default=False,
        help="Mode gardiens d'angles (Pokémon sédentaires dans les coins)",
    )
    p_start.add_argument("--gen", type=str, default="", help="Filtrer par générations (ex: 1,2,3)")
    p_start.add_argument("--type", dest="poke_type", type=str, default="", help="Filtrer par types FR/EN (ex: feu,eau)")
    p_start.add_argument("--megas", action="store_true", default=False, help="Tirer uniquement des Méga-Évolutions")
    p_start.add_argument("--starters", action="store_true", default=False, help="Tirer uniquement des starters")
    p_start.add_argument("--legendaries", action="store_true", default=False, help="Tirer uniquement des Légendaires/Fabuleux")
    p_start.add_argument("--rarity-weights", action="store_true", default=c.rarity_weights, help="Rendre Légendaires/Méga plus rares")
    p_start.add_argument("--weather", action="store_true", default=c.weather_enabled, help="Biaiser le tirage selon la météo locale (Open-Meteo)")
    p_start.add_argument(
        "--restore",
        action="store_true",
        default=False,
        help="Restaurer exactement la dernière session (positions, états, shinies)",
    )
    p_start.add_argument("--foreground", "-f", action="store_true", help="Rester au premier plan")
    p_start.add_argument("--debug", action="store_true", help="Logs détaillés")
    p_start.set_defaults(func=cmd_start)

    p_stop = sub.add_parser("stop", help="Arrêter proprement l'overlay")
    p_stop.set_defaults(func=cmd_stop)

    p_toggle = sub.add_parser("toggle", help="Basculer l'overlay (démarrer avec config/dernier état ou arrêter)")
    p_toggle.add_argument("--scale", "-s", type=float, default=None, help="Forcer l'échelle au démarrage")
    p_toggle.set_defaults(func=cmd_toggle)

    p_attack = sub.add_parser("attack", help="Forcer tous les Pokémon actifs à lancer une attaque")
    p_attack.set_defaults(func=cmd_attack)

    p_random = sub.add_parser("random", help="Remplacer les Pokémon actifs par N Pokémon aléatoires")
    p_random.add_argument("count", nargs="?", type=int, default=None, help="Nombre de Pokémon aléatoires")
    p_random.add_argument("--scale", "-s", type=float, default=None, help="Facteur d'échelle")
    p_random.add_argument(
        "--shuffle",
        type=parse_non_negative_float,
        default=None,
        metavar="MINUTES",
        help="Rotation automatique toutes les N minutes (décimaux acceptés, 0 = désactivé)",
    )
    p_random.add_argument(
        "--shiny-rate",
        type=parse_shiny_rate,
        default=None,
        metavar="RATE",
        help="Probabilité de variante shiny (0.0 à 1.0)",
    )
    p_random.add_argument("--favorites-only", action="store_true", default=False, help="Tirer uniquement parmi les favoris")
    p_random.add_argument("--gen", type=str, default="", help="Filtrer par générations (ex: 1,2)")
    p_random.add_argument("--type", dest="poke_type", type=str, default="", help="Filtrer par types FR/EN (ex: feu,eau)")
    p_random.add_argument("--megas", action="store_true", default=False, help="Uniquement Méga-Évolutions")
    p_random.add_argument("--starters", action="store_true", default=False, help="Uniquement starters")
    p_random.add_argument("--legendaries", action="store_true", default=False, help="Uniquement Légendaires/Fabuleux")
    p_random.add_argument("--rarity-weights", action="store_true", default=c.rarity_weights, help="Pondérer rareté")
    p_random.add_argument("--weather", action="store_true", default=c.weather_enabled, help="Biaiser selon la météo locale")
    for key, flag, aliases, help_text in TOGGLE_SPECS:
        p_random.add_argument(
            flag,
            *aliases,
            dest=key,
            action=argparse.BooleanOptionalAction,
            default=None,
            help=help_text,
        )
    p_random.set_defaults(func=cmd_random)

    p_shuffle = sub.add_parser("shuffle", help="Modifier ou désactiver la rotation automatique à chaud")
    p_shuffle.add_argument(
        "interval",
        type=parse_shuffle_arg,
        metavar="MINUTES|off",
        help="Intervalle en minutes (ex: 1, 0.5) ou 'off' / '0' pour désactiver",
    )
    p_shuffle.set_defaults(func=cmd_shuffle)

    p_add = sub.add_parser("add", help="Ajouter un ou plusieurs Pokémon à la volée")
    p_add.add_argument("pokemon", nargs="*", help="Noms ou numéros Pokédex")
    p_add.add_argument("--count", "-n", type=int, default=0, help="Nombre aléatoire à ajouter")
    p_add.set_defaults(func=cmd_add)

    p_rem = sub.add_parser("remove", help="Retirer un Pokémon actif à la volée")
    p_rem.add_argument("target", help="Nom, numéro Pokédex ou 'all'")
    p_rem.set_defaults(func=cmd_remove)

    p_status = sub.add_parser("status", help="Afficher l'état actuel de l'overlay")
    p_status.set_defaults(func=cmd_status)

    p_search = sub.add_parser("search", help="Chercher un Pokémon (FR/EN/fuzzy) et lister ses animations")
    p_search.add_argument("term", nargs="+", help="Nom FR/EN ou numéro Pokédex")
    p_search.add_argument("--base-only", "-b", action="store_true", help="Masquer les formes/variantes")
    p_search.add_argument("--limit", "-l", type=int, default=15, help="Nombre max de résultats (défaut: 15)")
    p_search.add_argument("--preview", action="store_true", help="Afficher l'aperçu pixel-art Kitty")
    p_search.add_argument("--no-preview", action="store_true", help="Désactiver l'aperçu Kitty")
    p_search.set_defaults(func=cmd_search)

    p_info = sub.add_parser("info", help="Afficher la fiche détaillée d'un Pokémon (FR/EN, types, évolutions, animations)")
    p_info.add_argument("term", nargs="+", help="Nom FR/EN ou numéro Pokédex")
    p_info.add_argument("--preview", action="store_true", help="Afficher l'aperçu pixel-art Kitty")
    p_info.add_argument("--no-preview", action="store_true", help="Désactiver l'aperçu Kitty")
    p_info.set_defaults(func=cmd_info)

    p_scale = sub.add_parser("scale", help="Changer l'échelle pixel-art à chaud (0.5 à 8.0)")
    p_scale.add_argument("scale", type=float, help="Facteur d'échelle (ex: 2.5)")
    p_scale.set_defaults(func=cmd_scale)

    p_speed = sub.add_parser("speed", help="Changer la vitesse de déplacement à chaud (0.1 à 5.0)")
    p_speed.add_argument("speed", type=float, help="Multiplicateur de vitesse (ex: 1.5)")
    p_speed.set_defaults(func=cmd_speed)

    p_op = sub.add_parser("opacity", help="Changer l'opacité globale à chaud (0.1 à 1.0)")
    p_op.add_argument("opacity", type=float, help="Opacité (0.1 à 1.0)")
    p_op.set_defaults(func=cmd_opacity)

    p_tint = sub.add_parser("tint", help="Appliquer ou retirer une teinte couleur (#rrggbb ou 'off')")
    p_tint.add_argument("tint", type=str, help="Couleur hex (#rrggbb) ou 'off'")
    p_tint.set_defaults(func=cmd_tint)

    p_lbl = sub.add_parser("labels", help="Afficher temporairement les étiquettes de noms au-dessus des Pokémon")
    p_lbl.add_argument("seconds", nargs="?", type=float, default=4.0, help="Durée en secondes (défaut: 4)")
    p_lbl.set_defaults(func=cmd_labels)

    p_duel = sub.add_parser("duel", help="Lancer un duel avec barres de PV, K.O. et relève")
    p_duel.add_argument("poke1", nargs="?", default=None, help="Premier combattant (optionnel)")
    p_duel.add_argument("poke2", nargs="?", default=None, help="Second combattant (optionnel)")
    p_duel.set_defaults(func=cmd_duel)

    p_fol = sub.add_parser("follow", help="Activer/désactiver le mode compagnon (suit le curseur sur les bords)")
    p_fol.add_argument("state", nargs="?", choices=["on", "off"], default=None, help="on ou off (vide = basculer)")
    p_fol.set_defaults(func=cmd_follow)

    p_pet = sub.add_parser("pet", help="Mode caresse temporaire 5 s (Joy + pluie de cœurs, retour click-through)")
    p_pet.add_argument("--duration", type=float, default=5.0, help="Durée de la fenêtre cliquable en secondes")
    p_pet.add_argument("--instant", action="store_true", help="Déclencher directement sans attendre de clic")
    p_pet.set_defaults(func=cmd_pet)

    p_grab = sub.add_parser("grab", help="Mode attraper/lancer temporaire 5 s (rebonds physiques, retour click-through)")
    p_grab.add_argument("--duration", type=float, default=5.0, help="Durée en secondes (défaut: 5)")
    p_grab.set_defaults(func=cmd_grab)

    p_act = sub.add_parser("activity", help="Signal d'activité neutre optionnel (sans keylogger)")
    p_act.add_argument("intensity", nargs="?", type=float, default=1.0, help="Intensité (défaut: 1.0)")
    p_act.set_defaults(func=cmd_activity)

    p_st = sub.add_parser("stealth", help="Mode partage d'écran / Stealth (on/off/auto)")
    p_st.add_argument("mode", nargs="?", choices=["on", "off", "auto"], default=None, help="on, off ou auto")
    p_st.set_defaults(func=cmd_stealth)

    p_zen = sub.add_parser("zen", help="Mode Zen / Focus (opacité 30%% + marche calme)")
    p_zen.add_argument("state", nargs="?", choices=["on", "off"], default=None, help="on ou off (vide = basculer)")
    p_zen.set_defaults(func=cmd_zen)

    p_dex = sub.add_parser("dex", help="Consulter le Pokédex local SQLite et le Charme Chroma")
    p_dex.add_argument("--shiny", action="store_true", help="Afficher uniquement les Shinies vus")
    p_dex.add_argument("--missing", action="store_true", help="Afficher les espèces manquantes")
    p_dex.add_argument("--limit", "-l", type=int, default=30, help="Nombre max de lignes")
    p_dex.set_defaults(func=cmd_dex)

    p_shst = sub.add_parser("shiny-stats", help="Afficher les statistiques de Shiny Hunting et le Charme Chroma")
    p_shst.set_defaults(func=cmd_shiny_stats)

    p_team = sub.add_parser("team", help="Gérer les équipes sauvegardées (save/load/list/delete/rotate)")
    p_team.add_argument("action", choices=["save", "load", "list", "delete", "rotate"], help="Action")
    p_team.add_argument("name", nargs="?", default=None, help="Nom de l'équipe")
    p_team.add_argument("members", nargs="*", help="Membres (pour save ; vide = Pokémon actifs)")
    p_team.add_argument("--active", type=int, default=2, help="Nombre actifs simultanés (pour rotate)")
    p_team.add_argument("--interval", type=float, default=3.0, help="Intervalle de rotation en min (pour rotate)")
    p_team.set_defaults(func=cmd_team)

    p_pc = sub.add_parser("pc", help="Gérer les Boîtes PC des Pokémon capturés (list/summon/release/rename)")
    p_pc.add_argument("action", choices=["list", "summon", "release", "rename"], help="Action")
    p_pc.add_argument("box_id", nargs="?", default=None, help="ID dans la boîte PC")
    p_pc.add_argument("nickname", nargs="?", default=None, help="Nouveau surnom (pour rename)")
    p_pc.set_defaults(func=cmd_pc)

    p_mega = sub.add_parser("mega", help="Déclencher une Méga-Évolution temporaire avec flash arc-en-ciel")
    p_mega.add_argument("target", nargs="?", default=None, help="Nom du Pokémon actif (optionnel)")
    p_mega.set_defaults(func=cmd_mega)

    p_berry = sub.add_parser("berry", help="Lâcher une baie pixel-art pour nourrir les Pokémon")
    p_berry.add_argument("name", nargs="?", default=None, help="Nom de baie (Oran/Sitrus/Pecha/Cheri/Lum)")
    p_berry.set_defaults(func=cmd_berry)

    p_egg = sub.add_parser("egg", help="Poser un Œuf Pokémon qui tremble puis éclot")
    p_egg.add_argument("seconds", nargs="?", type=float, default=15.0, help="Durée avant éclosion (défaut: 15 s)")
    p_egg.set_defaults(func=cmd_egg)

    p_wild = sub.add_parser("wild", help="Faire apparaître un Pokémon sauvage capturable")
    p_wild.set_defaults(func=cmd_wild)

    p_catch = sub.add_parser("catch", help="Lancer une Poké Ball pour capturer le Pokémon sauvage (Boîte PC)")
    p_catch.set_defaults(func=cmd_catch)

    p_ev = sub.add_parser("everstone", help="Activer/désactiver la Pierre Stase (bloque l'évolution)")
    p_ev.add_argument("target", nargs="?", default="", help="Nom du Pokémon actif (vide = tous)")
    p_ev.set_defaults(func=cmd_everstone)

    p_nick = sub.add_parser("nickname", help="Attribuer un surnom personnalisé à un Pokémon actif")
    p_nick.add_argument("target", help="Nom du Pokémon actif")
    p_nick.add_argument("nickname", help="Surnom personnalisé")
    p_nick.set_defaults(func=cmd_nickname)

    p_cel = sub.add_parser("celebrate", help="Faire célébrer les Pokémon (hook build/dev)")
    p_cel.set_defaults(func=cmd_celebrate)

    p_fail = sub.add_parser("fail", help="Faire grimacer les Pokémon (hook erreur build/dev)")
    p_fail.set_defaults(func=cmd_fail)

    p_pomo = sub.add_parser("pomo", help="Mode Pomodoro intégré (pokepet pomo [travail_min] [pause_min] | stop)")
    p_pomo.add_argument("work", nargs="?", default="25", help="Minutes de travail ou 'stop'")
    p_pomo.add_argument("break_min", nargs="?", type=float, default=5.0, help="Minutes de pause (défaut: 5)")
    p_pomo.set_defaults(func=cmd_pomo)

    p_bar = sub.add_parser("bar-status", help="Sortie JSON pour widget barre de statut (Rumda Quickshell / Waybar)")
    p_bar.set_defaults(func=cmd_bar_status)

    p_ud = sub.add_parser("userdata", help="Afficher/initialiser le dossier userdata/ synchronisable (Syncthing/Git)")
    p_ud.set_defaults(func=cmd_userdata)

    p_web = sub.add_parser("web", help="Mini-API HTTP + interface web mobile responsive (start/stop)")
    p_web.add_argument("action", choices=["start", "stop"], help="Action")
    p_web.add_argument("--host", default=c.web_host, help=f"Interface bind (défaut: {c.web_host})")
    p_web.add_argument("--port", type=int, default=c.web_port, help=f"Port HTTP (défaut: {c.web_port})")
    p_web.set_defaults(func=cmd_web)

    p_lnk = sub.add_parser("link", help="Traversée d'écran multi-PC via TCP/JSON (start/stop/send/status)")
    p_lnk.add_argument("action", choices=["start", "stop", "send", "status"], help="Action")
    p_lnk.add_argument("--host", default=c.link_host, help=f"Interface d'écoute (défaut: {c.link_host})")
    p_lnk.add_argument("--port", type=int, default=c.link_port, help=f"Port TCP (défaut: {c.link_port})")
    p_lnk.add_argument("--peer", default=c.link_peer, help="Adresse du PC pair (ex: <ip-pair>:8767)")
    p_lnk.add_argument("--secret", default=c.link_secret, help="Secret partagé HMAC-SHA256")
    p_lnk.add_argument("--edge", choices=["LEFT", "RIGHT", "TOP", "BOTTOM"], default=c.link_edge, help="Bord de traversée")
    p_lnk.set_defaults(func=cmd_link)

    p_pause = sub.add_parser("pause", help="Mettre en pause les Pokémon (mode sticker)")
    p_pause.set_defaults(func=cmd_pause)

    p_resume = sub.add_parser("resume", help="Reprendre l'animation des Pokémon")
    p_resume.set_defaults(func=cmd_resume)

    p_fav = sub.add_parser("fav", help="Gérer les Pokémon favoris (add/rm/list)")
    p_fav.add_argument("action", choices=["add", "rm", "list"], help="Action")
    p_fav.add_argument("target", nargs="*", help="Nom FR/EN ou numéro Pokédex")
    p_fav.set_defaults(func=cmd_fav)

    p_bl = sub.add_parser("blacklist", help="Gérer la blacklist des tirages aléatoires (add/rm/list)")
    p_bl.add_argument("action", choices=["add", "rm", "list"], help="Action")
    p_bl.add_argument("target", nargs="*", help="Nom FR/EN ou numéro Pokédex")
    p_bl.set_defaults(func=cmd_blacklist)

    p_hist = sub.add_parser("history", help="Afficher l'historique des apparitions (SQLite)")
    p_hist.add_argument("limit", nargs="?", type=int, default=20, help="Nombre d'entrées (défaut: 20)")
    p_hist.set_defaults(func=cmd_history)

    p_upd = sub.add_parser("update-sprites", help="Mettre à jour SpriteCollab (git pull) et réindexer")
    p_upd.set_defaults(func=cmd_update_sprites)

    p_auto = sub.add_parser("autostart", help="Gérer le démarrage automatique (Linux systemd / Windows Startup)")
    p_auto.add_argument("action", choices=["enable", "disable", "status"], help="Action (enable/disable/status)")
    p_auto.add_argument("pokemon", nargs="*", help="Pokémon spécifiques au démarrage (pour enable)")
    p_auto.add_argument("--count", "-n", type=int, default=None, help="Nombre de Pokémon au démarrage (ex: 10)")
    p_auto.add_argument("--shuffle", type=parse_non_negative_float, default=None, help="Rotation auto en minutes (ex: 2)")
    p_auto.add_argument(
        "--sound",
        dest="shiny_sound",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Activer/désactiver le son shiny 8-bit au démarrage",
    )
    p_auto.add_argument("--scale", "-s", type=float, default=None, help="Facteur d'échelle pixel-art")
    p_auto.add_argument("--shiny-rate", type=parse_shiny_rate, default=None, help="Taux shiny (0.0 à 1.0)")
    p_auto.add_argument("--floor-only", action="store_true", default=False, help="Limiter la marche au sol")
    p_auto.set_defaults(func=cmd_autostart)

    p_menu = sub.add_parser("menu", help="Ouvrir le sélecteur graphique (Linux rofi/fuzzel/wofi/walker, Windows PySide6)")
    p_menu.set_defaults(func=cmd_menu)

    p_gui = sub.add_parser("gui", help="Ouvrir le Centre de contrôle graphique de bureau (PySide6)")
    p_gui.set_defaults(func=cmd_gui)

    p_comp = sub.add_parser("_complete-names", help=argparse.SUPPRESS)
    p_comp.set_defaults(func=cmd_complete_names)

    p_list = sub.add_parser("list", help="Afficher les statistiques de l'index")
    p_list.set_defaults(func=cmd_list)

    p_bench = sub.add_parser("bench", help="Mesurer CPU %%, RAM, queue_draw_area/s et cache sur N secondes")
    p_bench.add_argument("duration", nargs="?", type=float, default=5.0, help="Durée de mesure en secondes (défaut: 5)")
    p_bench.add_argument("--count", "-n", type=int, default=2, help="Nombre de Pokémon si lancé pour le benchmark")
    p_bench.set_defaults(func=cmd_bench)

    p_doc = sub.add_parser("doc", aliases=["docs"], help="Synchroniser et ouvrir la documentation dans Obsidian")
    p_doc.add_argument("--sync-only", action="store_true", help="Régénérer/synchroniser sans ouvrir Obsidian")
    p_doc.set_defaults(func=cmd_doc)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            try:
                setattr(sys, stream_name, open(os.devnull, "w", encoding="utf-8"))
            except OSError:
                pass
        elif hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    cfg = load_config(create_if_missing=True)
    parser = build_parser(cfg=cfg)
    args = parser.parse_args(argv)
    return args.func(args)


def main_gui(argv: list[str] | None = None) -> int:
    """GUI script entry point (`pokepetw` / `Pokepet.exe`) opening Control Center or engine modes."""
    from .gui import is_gui_available, launch_desktop_app

    raw = list(sys.argv[1:] if argv is None else argv)
    if is_gui_available():
        return launch_desktop_app(raw)
    if not raw:
        return get_engine_backend().main([])
    first = raw[0].lower()
    if first == "start":
        return get_engine_backend().main(raw[1:])
    if first.startswith("-"):
        return get_engine_backend().main(raw)
    return main(raw)


if __name__ == "__main__":
    sys.exit(main())
