"""Vague 3 behaviors: window walking (#1), parabolic jumps & gravity fall (#2/#3),
free flight (#4), tag/chase (#5), day/night rhythm (#6), emotion bubbles (#7/#8),
Pokédex speed (#9) & real scale (#10), Poké Ball FX (#11), type attack particles (#12),
choreographed mini-battles (#13), Duel mode (#14), and dust puffs (#15)."""

from __future__ import annotations

import datetime
import math
import random
from dataclasses import dataclass, field
from typing import Any

from .hypr import filter_walkable_windows
from .physics import EDGE_BOTTOM, EDGE_TOP, PerimeterPose, PerimeterTrack, PokemonPet

# Species that famously levitate even without Flying type (#4)
LEVITATING_DEX = {
    63, 64, 65, 81, 82, 92, 93, 94, 109, 110, 120, 121, 137, 150, 151,
    200, 201, 233, 251, 282, 292, 337, 338, 343, 344, 355, 358, 374, 375,
    380, 381, 385, 386, 429, 436, 437, 455, 462, 474, 479, 480, 481, 482,
    487, 488, 491, 517, 518, 562, 563, 577, 578, 579, 599, 600, 601, 602,
    603, 604, 605, 606, 607, 608, 609, 615, 635, 646, 648, 679, 680, 681,
    703, 707, 710, 711, 719, 720, 738, 774, 781, 785, 786, 787, 788, 789,
    790, 792, 793, 796, 797, 798, 800, 804, 805, 806, 854, 855, 885, 886,
    887, 890, 894, 898, 935, 936, 937, 946, 947, 987, 991, 993, 1000, 1004,
}


def pokedex_speed_factor(speed_stat: Any) -> float:
    """Map Pokédex base Speed stat (typically 15..180) to a bounded walk speed multiplier (#9)."""
    try:
        sp = float(speed_stat)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(sp) or sp <= 0.0:
        return 1.0
    # 70 is average base speed -> 1.0x; slow (20) -> ~0.72x; fast (150+) -> ~1.45x
    factor = 0.62 + (sp / 185.0)
    return max(0.68, min(1.50, factor))


def pokedex_real_scale_factor(height_m: Any) -> float:
    """Map Pokédex height_m (0.1..20.0m) via compressed log curve so small & giant stay readable (#10)."""
    try:
        h = float(height_m)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(h) or h <= 0.0:
        return 1.0
    # Reference ~1.0m -> 1.0x; 0.3m -> ~0.76x; 5.0m -> ~1.34x; capped [0.70, 1.50]
    factor = 1.0 + 0.22 * math.log(max(0.15, min(15.0, h)))
    return max(0.70, min(1.50, factor))


def is_night_time(hour: int | None = None) -> bool:
    """True between 21:00 and 06:59 local time (#6)."""
    h = datetime.datetime.now().hour if hour is None else int(hour) % 24
    return h >= 21 or h < 7


def day_night_sleep_weight(hour: int | None = None) -> float:
    """Moderate multiplier for sleep probability at night (~1.4x vs 1.0x daytime) so pets stay lively (#6)."""
    return 1.4 if is_night_time(hour) else 1.0


def is_flying_or_levitating(entry: dict[str, Any]) -> bool:
    """Check if entry has Flying type or is a known levitating species (#4)."""
    types = {str(t).lower() for t in (entry.get("types") or [])}
    if "flying" in types:
        return True
    try:
        dex = int(entry.get("dex") or 0)
    except (TypeError, ValueError):
        dex = 0
    return dex in LEVITATING_DEX


@dataclass
class EmotionBubble:
    """Contextual pixel-art emotion bubble drawn above a Pokémon (#6/#7/#8)."""
    kind: str  # "exclaim", "zzz", "heart", "note", "question", "anger", "sweat"
    age: float = 0.0
    duration: float = 1.6


@dataclass
class DustParticle:
    """Pixel-art dust cloud at feet during fast starts, landings, and dashes (#15)."""
    lx: float
    ly: float
    vx: float
    vy: float
    age: float = 0.0
    lifetime: float = 0.45
    size: int = 2


@dataclass
class AttackParticle:
    """Type-adapted Cairo pixel-art attack particle (#12)."""
    lx: float
    ly: float
    vx: float
    vy: float
    age: float = 0.0
    lifetime: float = 0.55
    size: int = 2
    color: tuple[float, float, float] = (1.0, 0.85, 0.25)
    shape: str = "orb"  # "flame", "bolt", "drop", "leaf", "ring", "orb", "shard", "star"


@dataclass
class PokeballFX:
    """Poké Ball spawn throw + white flash, or red recall beam (#11)."""
    kind: str  # "spawn" or "recall"
    age: float = 0.0
    duration: float = 0.72
    gx: float = 0.0
    gy: float = 0.0
    edge: str = EDGE_BOTTOM


ATTACK_TYPE_STYLE: dict[str, tuple[tuple[float, float, float], str]] = {
    "fire": ((1.0, 0.38, 0.12), "flame"),
    "electric": ((1.0, 0.92, 0.18), "bolt"),
    "water": ((0.25, 0.72, 1.0), "drop"),
    "grass": ((0.28, 0.86, 0.34), "leaf"),
    "ice": ((0.65, 0.94, 1.0), "shard"),
    "psychic": ((0.96, 0.42, 0.84), "ring"),
    "ghost": ((0.62, 0.38, 0.96), "orb"),
    "dark": ((0.34, 0.24, 0.48), "orb"),
    "dragon": ((0.44, 0.36, 1.0), "flame"),
    "fairy": ((1.0, 0.68, 0.88), "star"),
    "poison": ((0.76, 0.32, 0.88), "drop"),
    "steel": ((0.82, 0.86, 0.92), "shard"),
    "rock": ((0.76, 0.62, 0.40), "shard"),
    "ground": ((0.84, 0.68, 0.38), "shard"),
    "flying": ((0.78, 0.90, 1.0), "ring"),
    "fighting": ((0.95, 0.34, 0.26), "star"),
    "bug": ((0.68, 0.86, 0.22), "leaf"),
    "normal": ((0.98, 0.96, 0.86), "star"),
}


def emit_attack_particles(types: list[str], facing: int, count: int = 7) -> list[AttackParticle]:
    """Emit type-adapted pixel-art attack particles moving forward in local coords (#12)."""
    style = ((1.0, 0.88, 0.35), "star")
    for t in types:
        tl = str(t).lower()
        if tl in ATTACK_TYPE_STYLE:
            style = ATTACK_TYPE_STYLE[tl]
            break
    color, shape = style
    d = 1.0 if facing >= 0 else -1.0
    out: list[AttackParticle] = []
    for i in range(count):
        spread = (i / max(1, count - 1) - 0.5) * 28.0
        out.append(
            AttackParticle(
                lx=d * random.uniform(8.0, 16.0),
                ly=-random.uniform(10.0, 26.0),
                vx=d * random.uniform(45.0, 95.0),
                vy=spread + random.uniform(-14.0, 14.0),
                age=0.0,
                lifetime=random.uniform(0.32, 0.58),
                size=random.choice((1, 2, 2)),
                color=color,
                shape=shape,
            )
        )
    return out


def emit_dust_burst(facing: int, count: int = 4, landing: bool = False) -> list[DustParticle]:
    """Emit pixel-art dust clouds behind feet on fast start/dash or to both sides on landing (#15)."""
    out: list[DustParticle] = []
    for i in range(count):
        if landing:
            side = -1.0 if i % 2 == 0 else 1.0
            vx = side * random.uniform(16.0, 38.0)
            lx = side * random.uniform(2.0, 8.0)
        else:
            back = -1.0 if facing >= 0 else 1.0
            vx = back * random.uniform(14.0, 32.0)
            lx = back * random.uniform(4.0, 12.0)
        out.append(
            DustParticle(
                lx=lx,
                ly=-random.uniform(1.0, 5.0),
                vx=vx,
                vy=-random.uniform(8.0, 22.0),
                age=0.0,
                lifetime=random.uniform(0.28, 0.48),
                size=random.choice((1, 2)),
            )
        )
    return out


@dataclass
class FreeBodyState:
    """Detached 2D world physics for window walking (#1), jumps (#2), gravity falls (#3), and free flight (#4)."""
    mode: str  # "window", "air", "flight"
    gx: float
    gy: float
    vx: float = 0.0
    vy: float = 0.0
    window_addr: str = ""
    ledge_x0: float = 0.0
    ledge_x1: float = 0.0
    flight_base_y: float = 0.0
    flight_phase: float = 0.0
    flight_time_left: float = 8.0
    bounce_timer_s: float = 0.0
    window_time_left: float = 12.0


GRAVITY_PX_S2 = 980.0


def find_landing_surface(
    gx: float,
    prev_gy: float,
    new_gy: float,
    windows: list[Any],
    track: PerimeterTrack,
    *,
    floating_only: bool = True,
) -> tuple[str, float, Any]:
    """Check if a falling body crossed a valid walkable window top edge or a monitor floor."""
    # Check valid walkable window top ledges first (only when moving downward)
    if new_gy >= prev_gy and windows:
        walkable = filter_walkable_windows(windows, track.monitors, floating_only=floating_only)
        for w in walkable:
            wy = float(w.y)
            if prev_gy - 6.0 <= wy <= new_gy + 6.0 and w.x + 16.0 <= gx <= w.x + w.width - 16.0:
                return ("window", wy, w)

    # Check monitor floor beneath gx
    best_floor_y: float | None = None
    for m in track.monitors:
        if m.x <= gx <= m.x + m.width:
            fy = float(m.y + m.height)
            if new_gy >= fy - 2.0:
                if best_floor_y is None or fy > best_floor_y:
                    best_floor_y = fy
    if best_floor_y is not None:
        return ("floor", best_floor_y, None)

    # Safety clamp if outside all monitors horizontally
    if track.monitors:
        max_y = max(float(m.y + m.height) for m in track.monitors)
        if new_gy >= max_y:
            return ("floor", max_y, None)
    return ("none", new_gy, None)


def launch_parabolic_jump(
    gx: float,
    gy: float,
    target_x: float,
    target_y: float,
    flight_time: float = 0.58,
) -> FreeBodyState:
    """Compute exact initial (vx, vy) for a smooth gravity parabola from (gx, gy) to (target_x, target_y) (#2)."""
    t = max(0.32, min(1.1, flight_time))
    vx = (target_x - gx) / t
    vy = (target_y - gy - 0.5 * GRAVITY_PX_S2 * t * t) / t
    # Ensure a clear upward arc
    vy = min(vy, -190.0)
    return FreeBodyState(mode="air", gx=gx, gy=gy, vx=vx, vy=vy)


def start_gravity_fall(gx: float, gy: float, vx: float = 0.0) -> FreeBodyState:
    """Start a gravity fall from a disappearing window or the ceiling (#3)."""
    return FreeBodyState(mode="air", gx=gx, gy=gy, vx=vx, vy=30.0)


def start_free_flight(
    gx: float,
    gy: float,
    facing: int,
    monitors: list[Any],
    duration_s: float = 9.0,
) -> FreeBodyState:
    """Start gentle sinusoidal free flight across screen space for Flying/levitating Pokémon (#4)."""
    min_y = min((m.y + 90 for m in monitors), default=120)
    max_y = max((m.y + m.height - 140 for m in monitors), default=600)
    if max_y <= min_y:
        base_y = max(80.0, gy - 120.0)
    else:
        base_y = random.uniform(float(min_y), float(max_y))
    return FreeBodyState(
        mode="flight",
        gx=gx,
        gy=gy,
        vx=(1.0 if facing >= 0 else -1.0) * random.uniform(62.0, 92.0),
        vy=0.0,
        flight_base_y=base_y,
        flight_phase=random.uniform(0.0, math.tau),
        flight_time_left=duration_s,
    )


def snap_world_to_track_s(gx: float, gy: float, track: PerimeterTrack) -> float:
    """Project a global (gx, gy) point onto the closest perimeter curvilinear distance s."""
    if not track.segments:
        return 0.0
    best_s = 0.0
    best_dist2 = float("inf")
    for seg in track.segments:
        dx = seg.x1 - seg.x0
        dy = seg.y1 - seg.y0
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 <= 1e-6 else max(0.0, min(1.0, ((gx - seg.x0) * dx + (gy - seg.y0) * dy) / l2))
        px = seg.x0 + t * dx
        py = seg.y0 + t * dy
        d2 = (px - gx) ** 2 + (py - gy) ** 2
        if d2 < best_dist2:
            best_dist2 = d2
            best_s = seg.start_s + t * seg.length
    return best_s


def step_free_bodies(
    pets: list[PokemonPet],
    dt_s: float,
    track: PerimeterTrack,
    windows: list[Any],
    *,
    walk_on_windows: bool = False,
    windows_floating_only: bool = True,
    screen_jumps: bool = False,
    free_flight: bool = False,
    duel_active: bool = False,
) -> list[bool]:
    """Step detached window walking (#1), parabolic jumps (#2), gravity falls (#3), and free flight (#4).

    When `walk_on_windows`, `screen_jumps`, and `free_flight` are all disabled (the default),
    pets stay strictly anchored on the unified outer screen perimeter with zero mid-screen jumps/falls.
    """
    flags = [False] * len(pets)
    usable_wins = (
        filter_walkable_windows(windows, track.monitors, floating_only=windows_floating_only)
        if walk_on_windows
        else []
    )
    win_by_addr = {w.address: w for w in usable_wins}

    for idx, pet in enumerate(pets):
        fb: FreeBodyState | None = pet.free_body
        if fb is not None:
            # If the mode that produced this detached body was disabled, snap cleanly back to perimeter
            if (
                (fb.mode == "window" and not walk_on_windows)
                or (fb.mode == "flight" and not free_flight)
                or (fb.mode == "air" and not (walk_on_windows or screen_jumps or free_flight))
            ):
                pet.s = snap_world_to_track_s(fb.gx, fb.gy, track)
                pet.free_body = None
                pet.enter_walk(facing=pet.facing)
                flags[idx] = True
                continue

            flags[idx] = True
            if fb.mode == "window":
                w = win_by_addr.get(fb.window_addr)
                if w is None or abs(w.y - fb.gy) > 12:
                    # Window closed, tiled, resized to quasi-fullscreen, or moved -> fall back to floor (#3)
                    pet.free_body = start_gravity_fall(fb.gx, fb.gy, vx=pet.facing * 24.0)
                    pet.show_emotion("exclaim", duration=0.8)
                    continue
                fb.ledge_x0 = float(w.x + 18)
                fb.ledge_x1 = float(w.x + w.width - 18)
                fb.gy = float(w.y)
                fb.window_time_left -= dt_s
                if pet.state == PokemonPet.STATE_WALK:
                    fb.gx += pet.facing * pet.speed * dt_s
                    if fb.gx <= fb.ledge_x0:
                        fb.gx = fb.ledge_x0
                        pet.facing = 1
                    elif fb.gx >= fb.ledge_x1:
                        fb.gx = fb.ledge_x1
                        pet.facing = -1
                if fb.window_time_left <= 0.0:
                    # Jump parabolically to another valid floating window nearby or down to floor (#2)
                    other = [ow for ow in usable_wins if ow.address != fb.window_addr and abs(ow.x - fb.gx) < 600]
                    if other and random.random() < 0.55:
                        target_w = random.choice(other)
                        tx = max(
                            target_w.x + 24.0,
                            min(target_w.x + target_w.width - 24.0, fb.gx + random.uniform(-220.0, 220.0)),
                        )
                        pet.facing = 1 if tx >= fb.gx else -1
                        pet.free_body = launch_parabolic_jump(fb.gx, fb.gy, tx, float(target_w.y))
                    else:
                        floor_y = max((m.y + m.height for m in track.monitors), default=fb.gy + 200.0)
                        tx = fb.gx + pet.facing * random.uniform(60.0, 140.0)
                        pet.free_body = launch_parabolic_jump(fb.gx, fb.gy, tx, float(floor_y), flight_time=0.62)
                    pet.emit_dust(landing=False)

            elif fb.mode == "air":
                prev_y = fb.gy
                fb.vy += GRAVITY_PX_S2 * dt_s
                fb.gx += fb.vx * dt_s
                fb.gy += fb.vy * dt_s
                if fb.vx > 1.0:
                    pet.facing = 1
                elif fb.vx < -1.0:
                    pet.facing = -1
                surface, land_y, win_obj = find_landing_surface(
                    fb.gx,
                    prev_y,
                    fb.gy,
                    usable_wins,
                    track,
                    floating_only=windows_floating_only,
                )
                if surface == "window" and win_obj is not None:
                    pet.free_body = FreeBodyState(
                        mode="window",
                        gx=max(win_obj.x + 18.0, min(win_obj.x + win_obj.width - 18.0, fb.gx)),
                        gy=land_y,
                        window_addr=win_obj.address,
                        ledge_x0=float(win_obj.x + 18),
                        ledge_x1=float(win_obj.x + win_obj.width - 18),
                        window_time_left=random.uniform(7.0, 14.0),
                    )
                    pet.landing_bounce_s = 0.24
                    pet.emit_dust(landing=True)
                elif surface == "floor":
                    pet.s = snap_world_to_track_s(fb.gx, land_y, track)
                    pet.free_body = None
                    pet.landing_bounce_s = 0.24
                    pet.emit_dust(landing=True)
                    pet.enter_walk(facing=pet.facing)

            elif fb.mode == "flight":
                fb.flight_time_left -= dt_s
                fb.flight_phase = (fb.flight_phase + dt_s * 3.2) % math.tau
                fb.gx += fb.vx * dt_s
                target_y = fb.flight_base_y + math.sin(fb.flight_phase) * 26.0
                # Smooth vertical clamping to the active monitor during inter-monitor flight (#4)
                for mon in track.monitors:
                    if mon.x <= fb.gx <= mon.x + mon.width:
                        lo_y = float(mon.y + 80)
                        hi_y = float(max(mon.y + 96, mon.y + mon.height - 100))
                        target_y = max(lo_y, min(hi_y, target_y))
                        break
                fb.gy += (target_y - fb.gy) * min(1.0, dt_s * 4.5)
                min_x = min((m.x + 40 for m in track.monitors), default=40)
                max_x = max((m.x + m.width - 40 for m in track.monitors), default=1880)
                if fb.gx <= min_x:
                    fb.gx = float(min_x)
                    fb.vx = abs(fb.vx)
                elif fb.gx >= max_x:
                    fb.gx = float(max_x)
                    fb.vx = -abs(fb.vx)
                pet.facing = 1 if fb.vx >= 0 else -1
                if fb.flight_time_left <= 0.0:
                    pet.free_body = start_gravity_fall(fb.gx, fb.gy, vx=fb.vx * 0.4)
            continue

        # Opportunity to detach from perimeter onto a floating window (#1), drop from ceiling (#3), or take flight (#4)
        if duel_active or pet.state != PokemonPet.STATE_WALK:
            continue
        if not (free_flight or walk_on_windows or screen_jumps):
            continue
        pose = track.pose_at(pet.s)
        if free_flight and pet.is_flying and random.random() < dt_s * 0.06:
            pet.free_body = start_free_flight(
                pose.x,
                pose.y,
                pet.facing,
                track.monitors,
                duration_s=random.uniform(6.0, 12.0),
            )
            pet.show_emotion("note", duration=1.2)
            flags[idx] = True
        elif walk_on_windows and usable_wins and pose.edge == EDGE_BOTTOM and random.random() < dt_s * 0.08:
            cand = [w for w in usable_wins if abs((w.x + w.width * 0.5) - pose.x) < 420]
            if cand:
                w = random.choice(cand)
                tx = max(w.x + 24.0, min(w.x + w.width - 24.0, pose.x))
                pet.free_body = launch_parabolic_jump(pose.x, pose.y, tx, float(w.y), flight_time=0.65)
                pet.emit_dust(landing=False)
                flags[idx] = True
        elif screen_jumps and pose.edge == EDGE_TOP and random.random() < dt_s * 0.03:
            # Opt-in ceiling drop with gravity fall across the screen (#3, disabled by default)
            pet.free_body = start_gravity_fall(pose.x, pose.y + 8.0, vx=pet.facing * 20.0)
            flags[idx] = True
    return flags


@dataclass
class ActiveDuel:
    """Active Duel mode controller between two pets with HP bars, KO & challenger (#14)."""
    pet_a: PokemonPet
    pet_b: PokemonPet
    hp_a: float = 100.0
    hp_b: float = 100.0
    max_hp: float = 100.0
    turn: int = 0
    step_timer_s: float = 0.55
    phase: str = "intro"  # "intro", "fight", "ko", "done"
    winner: PokemonPet | None = None
    loser: PokemonPet | None = None


@dataclass
class MiniBattle:
    """Short choreographed 2-3 hit encounter between two crossing pets (#13)."""
    pet_a: PokemonPet
    pet_b: PokemonPet
    hits_remaining: int = 3
    turn: int = 0
    step_timer_s: float = 0.45


@dataclass
class ChaseGame:
    """Tag / chase mini-game between two pets (#5)."""
    chaser: PokemonPet
    runner: PokemonPet
    time_left_s: float = 4.5
    direction: int = 1
