"""TOML configuration management (~/.config/pokepet/config.toml on Linux, %APPDATA%\\pokepet\\config.toml on Windows) via stdlib tomllib (#69)."""

from __future__ import annotations

import json
import math
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import CONFIG_FILE, get_config_file

_INITIAL_CONFIG_FILE = CONFIG_FILE


def default_config_path() -> Path:
    """Resolve the active config.toml path dynamically for Linux/Windows while honoring test patches."""
    if CONFIG_FILE != _INITIAL_CONFIG_FILE:
        return CONFIG_FILE
    return get_config_file()

DEFAULT_CONFIG_TOML = """# Pokepet — Configuration utilisateur (~/.config/pokepet/config.toml)
# Les effets visuels, d'ambiance et RPG passifs sont activés par défaut ;
# les fonctions réseau, audio, météo, clavier et sauts sur fenêtres tiling restent désactivées.

[general]
count = 1                  # nombre de Pokémon aléatoires par défaut (si aucun nom ni --count)
scale = 2.0
layer = "overlay"          # "overlay" ou "top"
floor_only = false         # false = contour extérieur complet, true = sol uniquement
shuffle_minutes = 0.0      # 0 = désactivé, ex: 5 ou 0.5
shiny_rate = 0.1           # 0.1 = 1 chance sur 10 par défaut
speed_multiplier = 1.0     # multiplicateur global de vitesse
opacity = 1.0              # opacité globale (0.1 .. 1.0)
real_scale = true          # échelle proportionnelle bornée selon la taille Pokédex (#10)
debug_overlay = false      # afficher périmètre, zones sales et vecteurs

[visuals]
shadows = true             # ombres portées natives *-Shadow.png (#79)
mega_legendary_aura = true # aura subtile sur Méga-Évolutions et Légendaires (#80)
type_particles = true      # micro-particules élémentaires discrètes (#81)
pokeball_fx = true         # animations d'apparition et de rappel en Poké Ball (#11)
tint = ""                  # teinte hex légère optionnelle (ex: "#aabbff")
night_tint = true          # assombrissement nocturne doux automatique après 23h (#61)
wallpaper_palette = false  # biaiser le tirage selon la palette du wallpaper (#62, off par défaut)
lru_cache_size = 256       # nombre max de surfaces Cairo pré-scalées en cache

[behavior]
walk_on_windows = false       # marcher/sauter sur le bord supérieur des fenêtres (off par défaut pour tiling Hyprland)
windows_floating_only = true  # en mode --windows, ignorer les fenêtres en tiling et quasi plein écran
screen_jumps = false          # sauts paraboliques et chutes libres traversant le milieu de l'écran (ex. lâcher le plafond)
free_flight = true            # vol libre sinusoïdal pour Pokémon Vol/lévitants (#4)
day_night_cycle = true        # rythme jour/nuit avec bonus de sommeil modéré la nuit (#6)
cursor_reaction = true        # réaction légère au curseur 100 % click-through (#16)
cursor_fade = true            # opacité intelligente ~25 % sous le curseur (#28)
auto_pause_fullscreen = true  # pause automatique 0 % CPU sur fenêtre plein écran (#23)
stealth_auto = true           # mode stealth "auto" : masquer lors d'un partage d'écran / OBS (#24)
battery_eco = true            # 24 FPS sur batterie, 50/60 FPS sur secteur (#55)
typing_reaction = false       # désactivé par défaut (sans keylogger #20)

[rpg]
evolution_enabled = true   # évolutions dans le temps passé à l'écran (#32)
rarity_weights = false     # rendre Légendaires/Méga plus rares en aléatoire
wild_encounters = true     # rencontres sauvages capturables via `pokepet catch` (#37)
falling_berries = true     # baies pixel-art qui tombent occasionnellement (#42)
shiny_sound = false        # son rétro 8-bit à l'apparition d'un shiny (#31, off par défaut, --sound)
shiny_sound_volume = 0.35  # 0.0 .. 1.0
shiny_notify = false       # notification bureau à l'apparition d'un shiny (#76, off par défaut, --shiny-notify)

[integrations]
music_dance = true         # danse sur la musique via playerctl/MPRIS (#49)
cpu_reaction = false       # réaction à la charge CPU/GPU
battery_reaction = false   # réaction batterie/chargeur
dbus_notifications = false # réaction aux notifications bureau
weather_enabled = false    # biais météo Open-Meteo (#46, off par défaut)
weather_lat = 48.8566
weather_lon = 2.3522

[network]
web_enabled = false        # mini-API HTTP + interface mobile (#99, off par défaut)
web_host = "127.0.0.1"
web_port = 8765
webhook_enabled = false    # endpoint webhook homelab (#57, off par défaut)
webhook_port = 8766
mqtt_enabled = false       # bridge MQTT (#57, off par défaut)
mqtt_host = "127.0.0.1"
mqtt_port = 1883
mqtt_topic = "pokepet/events"
link_enabled = false       # traversée multi-PC (pokepet link #100, off par défaut)
link_host = "0.0.0.0"
link_port = 8767
link_secret = ""
link_peer = ""
link_edge = "RIGHT"
discord_rpc = false        # Discord Rich Presence local (#101, off par défaut)

[docs]
obsidian_vault = ""        # vide = détection auto via ~/.config/obsidian/obsidian.json
obsidian_folder = "Pokepet"

[workspaces]
# Presets par workspace Hyprland, ex:
# 1 = ["pikachu", "eevee"]

[monitor_profiles]
# Profils automatiques par signature d'écrans (ex: "eDP-1" ou "eDP-1+HDMI-A-2")
# [monitor_profiles."eDP-1"]
# scale = 1.5
# count = 2
"""


@dataclass
class PokepetConfig:
    # general
    count: int = 1
    scale: float = 2.0
    layer: str = "overlay"
    floor_only: bool = False
    shuffle_minutes: float = 0.0
    shiny_rate: float = 0.1
    speed_multiplier: float = 1.0
    opacity: float = 1.0
    real_scale: bool = True
    debug_overlay: bool = False
    # visuals
    shadows: bool = True
    mega_legendary_aura: bool = True
    type_particles: bool = True
    pokeball_fx: bool = True
    tint: str = ""
    night_tint: bool = True
    wallpaper_palette: bool = False
    lru_cache_size: int = 256
    # behavior
    walk_on_windows: bool = False
    windows_floating_only: bool = True
    screen_jumps: bool = False
    free_flight: bool = True
    day_night_cycle: bool = True
    cursor_reaction: bool = True
    cursor_fade: bool = True
    auto_pause_fullscreen: bool = True
    stealth_auto: bool = True
    stealth_mode: str = "auto"
    battery_eco: bool = True
    typing_reaction: bool = False
    # rpg
    evolution_enabled: bool = True
    rarity_weights: bool = False
    wild_encounters: bool = True
    falling_berries: bool = True
    shiny_sound: bool = False
    shiny_sound_volume: float = 0.35
    shiny_notify: bool = False
    # integrations
    music_dance: bool = True
    cpu_reaction: bool = False
    battery_reaction: bool = False
    dbus_notifications: bool = False
    weather_enabled: bool = False
    weather_lat: float = 48.8566
    weather_lon: float = 2.3522
    # network
    web_enabled: bool = False
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    webhook_enabled: bool = False
    webhook_port: int = 8766
    mqtt_enabled: bool = False
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1883
    mqtt_topic: str = "pokepet/events"
    link_enabled: bool = False
    link_host: str = "0.0.0.0"
    link_port: int = 8767
    link_secret: str = ""
    link_peer: str = ""
    link_edge: str = "RIGHT"
    discord_rpc: bool = False
    # docs
    obsidian_vault: str = ""
    obsidian_folder: str = "Pokepet"
    # dynamic sections
    workspaces: dict[str, list[str]] = field(default_factory=dict)
    monitor_profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(lo, min(hi, num))


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def ensure_default_config(path: Path | None = None) -> Path:
    """Create config.toml with commented defaults if missing."""
    target = default_config_path() if path is None else Path(path)
    try:
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(DEFAULT_CONFIG_TOML, encoding="utf-8")
    except OSError:
        pass
    return target


def load_config(path: Path | None = None, create_if_missing: bool = True) -> PokepetConfig:
    """Load TOML configuration into PokepetConfig with safe clamping and defaults."""
    target = default_config_path() if path is None else Path(path)
    if create_if_missing:
        ensure_default_config(target)

    data: dict[str, Any] = {}
    if target.is_file():
        try:
            with target.open("rb") as f:
                loaded = tomllib.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    gen = data.get("general") if isinstance(data.get("general"), dict) else {}
    vis = data.get("visuals") if isinstance(data.get("visuals"), dict) else {}
    beh = data.get("behavior") if isinstance(data.get("behavior"), dict) else {}
    rpg = data.get("rpg") if isinstance(data.get("rpg"), dict) else {}
    integ = data.get("integrations") if isinstance(data.get("integrations"), dict) else {}
    net = data.get("network") if isinstance(data.get("network"), dict) else {}
    docs = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    ws_raw = data.get("workspaces") if isinstance(data.get("workspaces"), dict) else {}
    mp_raw = data.get("monitor_profiles") if isinstance(data.get("monitor_profiles"), dict) else {}

    layer = str(gen.get("layer", "overlay")).lower()
    if layer not in ("overlay", "top"):
        layer = "overlay"

    workspaces: dict[str, list[str]] = {}
    for k, v in ws_raw.items():
        if isinstance(v, list):
            workspaces[str(k)] = [str(x) for x in v]

    monitor_profiles: dict[str, dict[str, Any]] = {}
    for k, v in mp_raw.items():
        if isinstance(v, dict):
            monitor_profiles[str(k)] = dict(v)

    raw_walk_windows = beh.get("walk_on_windows")
    if raw_walk_windows is None:
        raw_walk_windows = beh.get("windows", False)

    if "stealth" in beh:
        raw_st = str(beh.get("stealth", "auto")).strip().lower()
        stealth_mode = raw_st if raw_st in ("auto", "on", "off") else "auto"
        stealth_auto = stealth_mode == "auto"
    elif "stealth_auto" in beh:
        stealth_auto = bool(beh.get("stealth_auto", True))
        stealth_mode = "auto" if stealth_auto else "off"
    else:
        stealth_auto = True
        stealth_mode = "auto"

    return PokepetConfig(
        count=_clamp_int(gen.get("count", 1), 1, 50, 1),
        scale=_clamp_float(gen.get("scale", 2.0), 0.5, 8.0, 2.0),
        layer=layer,
        floor_only=bool(gen.get("floor_only", False)),
        shuffle_minutes=_clamp_float(gen.get("shuffle_minutes", 0.0), 0.0, 1440.0, 0.0),
        shiny_rate=_clamp_float(gen.get("shiny_rate", 0.1), 0.0, 1.0, 0.1),
        speed_multiplier=_clamp_float(gen.get("speed_multiplier", 1.0), 0.1, 5.0, 1.0),
        opacity=_clamp_float(gen.get("opacity", 1.0), 0.1, 1.0, 1.0),
        real_scale=bool(gen.get("real_scale", True)),
        debug_overlay=bool(gen.get("debug_overlay", False)),
        shadows=bool(vis.get("shadows", True)),
        mega_legendary_aura=bool(vis.get("mega_legendary_aura", True)),
        type_particles=bool(vis.get("type_particles", True)),
        pokeball_fx=bool(vis.get("pokeball_fx", True)),
        tint=str(vis.get("tint", "")).strip(),
        night_tint=bool(vis.get("night_tint", True)),
        wallpaper_palette=bool(vis.get("wallpaper_palette", False)),
        lru_cache_size=max(32, min(4096, int(vis.get("lru_cache_size", 256) or 256))),
        walk_on_windows=bool(raw_walk_windows),
        windows_floating_only=bool(beh.get("windows_floating_only", True)),
        screen_jumps=bool(beh.get("screen_jumps", False)),
        free_flight=bool(beh.get("free_flight", True)),
        day_night_cycle=bool(beh.get("day_night_cycle", True)),
        cursor_reaction=bool(beh.get("cursor_reaction", True)),
        cursor_fade=bool(beh.get("cursor_fade", True)),
        auto_pause_fullscreen=bool(beh.get("auto_pause_fullscreen", True)),
        stealth_auto=stealth_auto,
        stealth_mode=stealth_mode,
        battery_eco=bool(beh.get("battery_eco", True)),
        typing_reaction=bool(beh.get("typing_reaction", False)),
        evolution_enabled=bool(rpg.get("evolution_enabled", True)),
        rarity_weights=bool(rpg.get("rarity_weights", False)),
        wild_encounters=bool(rpg.get("wild_encounters", True)),
        falling_berries=bool(rpg.get("falling_berries", True)),
        shiny_sound=bool(rpg.get("shiny_sound", False)),
        shiny_sound_volume=_clamp_float(rpg.get("shiny_sound_volume", 0.35), 0.0, 1.0, 0.35),
        shiny_notify=bool(rpg.get("shiny_notify", False)),
        music_dance=bool(integ.get("music_dance", True)),
        cpu_reaction=bool(integ.get("cpu_reaction", False)),
        battery_reaction=bool(integ.get("battery_reaction", False)),
        dbus_notifications=bool(integ.get("dbus_notifications", False)),
        weather_enabled=bool(integ.get("weather_enabled", False)),
        weather_lat=_clamp_float(integ.get("weather_lat", 48.8566), -90.0, 90.0, 48.8566),
        weather_lon=_clamp_float(integ.get("weather_lon", 2.3522), -180.0, 180.0, 2.3522),
        web_enabled=bool(net.get("web_enabled", False)),
        web_host=str(net.get("web_host", "127.0.0.1")),
        web_port=int(net.get("web_port", 8765) or 8765),
        webhook_enabled=bool(net.get("webhook_enabled", False)),
        webhook_port=int(net.get("webhook_port", 8766) or 8766),
        mqtt_enabled=bool(net.get("mqtt_enabled", False)),
        mqtt_host=str(net.get("mqtt_host", "127.0.0.1")),
        mqtt_port=int(net.get("mqtt_port", 1883) or 1883),
        mqtt_topic=str(net.get("mqtt_topic", "pokepet/events")),
        link_enabled=bool(net.get("link_enabled", False)),
        link_host=str(net.get("link_host", "0.0.0.0")),
        link_port=int(net.get("link_port", 8767) or 8767),
        link_secret=str(net.get("link_secret", "")),
        link_peer=str(net.get("link_peer", "")),
        link_edge=str(net.get("link_edge", "RIGHT")).upper(),
        discord_rpc=bool(net.get("discord_rpc", False)),
        obsidian_vault=str(docs.get("obsidian_vault", "")).strip(),
        obsidian_folder=str(docs.get("obsidian_folder", "Pokepet")).strip() or "Pokepet",
        workspaces=workspaces,
        monitor_profiles=monitor_profiles,
        raw=data,
    )


def _toml_bool(val: bool) -> str:
    return "true" if bool(val) else "false"


def _toml_str(val: str) -> str:
    return json.dumps(str(val), ensure_ascii=False)


def _toml_num(val: float | int) -> str:
    if isinstance(val, bool):
        return _toml_bool(val)
    if isinstance(val, int):
        return str(val)
    f = float(val)
    if not math.isfinite(f):
        return "0.0"
    return f"{f:g}" if "." in f"{f:g}" or "e" in f"{f:g}" else f"{f:.1f}"


def serialize_config_toml(cfg: PokepetConfig) -> str:
    """Serialize a PokepetConfig instance into a clean, readable TOML document."""
    lines = [
        "# Pokepet — Configuration utilisateur (enregistrée automatiquement)",
        "",
        "[general]",
        f"count = {max(1, min(50, int(cfg.count)))}",
        f"scale = {_toml_num(cfg.scale)}",
        f"layer = {_toml_str(cfg.layer)}",
        f"floor_only = {_toml_bool(cfg.floor_only)}",
        f"shuffle_minutes = {_toml_num(cfg.shuffle_minutes)}",
        f"shiny_rate = {_toml_num(cfg.shiny_rate)}",
        f"speed_multiplier = {_toml_num(cfg.speed_multiplier)}",
        f"opacity = {_toml_num(cfg.opacity)}",
        f"real_scale = {_toml_bool(cfg.real_scale)}",
        f"debug_overlay = {_toml_bool(cfg.debug_overlay)}",
        "",
        "[visuals]",
        f"shadows = {_toml_bool(cfg.shadows)}",
        f"mega_legendary_aura = {_toml_bool(cfg.mega_legendary_aura)}",
        f"type_particles = {_toml_bool(cfg.type_particles)}",
        f"pokeball_fx = {_toml_bool(cfg.pokeball_fx)}",
        f"tint = {_toml_str(cfg.tint)}",
        f"night_tint = {_toml_bool(cfg.night_tint)}",
        f"wallpaper_palette = {_toml_bool(cfg.wallpaper_palette)}",
        f"lru_cache_size = {max(32, min(4096, int(cfg.lru_cache_size)))}",
        "",
        "[behavior]",
        f"walk_on_windows = {_toml_bool(cfg.walk_on_windows)}",
        f"windows_floating_only = {_toml_bool(cfg.windows_floating_only)}",
        f"screen_jumps = {_toml_bool(cfg.screen_jumps)}",
        f"free_flight = {_toml_bool(cfg.free_flight)}",
        f"day_night_cycle = {_toml_bool(cfg.day_night_cycle)}",
        f"cursor_reaction = {_toml_bool(cfg.cursor_reaction)}",
        f"cursor_fade = {_toml_bool(cfg.cursor_fade)}",
        f"auto_pause_fullscreen = {_toml_bool(cfg.auto_pause_fullscreen)}",
        f"stealth = {_toml_str(cfg.stealth_mode)}",
        f"stealth_auto = {_toml_bool(cfg.stealth_mode == 'auto')}",
        f"battery_eco = {_toml_bool(cfg.battery_eco)}",
        f"typing_reaction = {_toml_bool(cfg.typing_reaction)}",
        "",
        "[rpg]",
        f"evolution_enabled = {_toml_bool(cfg.evolution_enabled)}",
        f"rarity_weights = {_toml_bool(cfg.rarity_weights)}",
        f"wild_encounters = {_toml_bool(cfg.wild_encounters)}",
        f"falling_berries = {_toml_bool(cfg.falling_berries)}",
        f"shiny_sound = {_toml_bool(cfg.shiny_sound)}",
        f"shiny_sound_volume = {_toml_num(cfg.shiny_sound_volume)}",
        f"shiny_notify = {_toml_bool(cfg.shiny_notify)}",
        "",
        "[integrations]",
        f"music_dance = {_toml_bool(cfg.music_dance)}",
        f"cpu_reaction = {_toml_bool(cfg.cpu_reaction)}",
        f"battery_reaction = {_toml_bool(cfg.battery_reaction)}",
        f"dbus_notifications = {_toml_bool(cfg.dbus_notifications)}",
        f"weather_enabled = {_toml_bool(cfg.weather_enabled)}",
        f"weather_lat = {_toml_num(cfg.weather_lat)}",
        f"weather_lon = {_toml_num(cfg.weather_lon)}",
        "",
        "[network]",
        f"web_enabled = {_toml_bool(cfg.web_enabled)}",
        f"web_host = {_toml_str(cfg.web_host)}",
        f"web_port = {int(cfg.web_port)}",
        f"webhook_enabled = {_toml_bool(cfg.webhook_enabled)}",
        f"webhook_port = {int(cfg.webhook_port)}",
        f"mqtt_enabled = {_toml_bool(cfg.mqtt_enabled)}",
        f"mqtt_host = {_toml_str(cfg.mqtt_host)}",
        f"mqtt_port = {int(cfg.mqtt_port)}",
        f"mqtt_topic = {_toml_str(cfg.mqtt_topic)}",
        f"link_enabled = {_toml_bool(cfg.link_enabled)}",
        f"link_host = {_toml_str(cfg.link_host)}",
        f"link_port = {int(cfg.link_port)}",
        f"link_secret = {_toml_str(cfg.link_secret)}",
        f"link_peer = {_toml_str(cfg.link_peer)}",
        f"link_edge = {_toml_str(cfg.link_edge)}",
        f"discord_rpc = {_toml_bool(cfg.discord_rpc)}",
        "",
        "[docs]",
        f"obsidian_vault = {_toml_str(cfg.obsidian_vault)}",
        f"obsidian_folder = {_toml_str(cfg.obsidian_folder)}",
    ]

    if cfg.workspaces:
        lines.append("")
        lines.append("[workspaces]")
        for k, v in cfg.workspaces.items():
            items = ", ".join(_toml_str(str(x)) for x in v)
            lines.append(f"{_toml_str(str(k))} = [{items}]")

    if cfg.monitor_profiles:
        lines.append("")
        for sig, prof in cfg.monitor_profiles.items():
            if not isinstance(prof, dict):
                continue
            lines.append(f"[monitor_profiles.{_toml_str(str(sig))}]")
            for pk, pv in prof.items():
                if isinstance(pv, bool):
                    lines.append(f"{pk} = {_toml_bool(pv)}")
                elif isinstance(pv, (int, float)):
                    lines.append(f"{pk} = {_toml_num(pv)}")
                elif isinstance(pv, str):
                    lines.append(f"{pk} = {_toml_str(pv)}")

    lines.append("")
    return "\n".join(lines)


def save_config(cfg: PokepetConfig, path: Path | None = None) -> Path:
    """Atomically write PokepetConfig to config.toml."""
    target = default_config_path() if path is None else Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = serialize_config_toml(cfg)
    tmp = target.with_suffix(".toml.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, target)
    return target
