"""Multi-monitor Wayland overlay engine controller, IPC server, and main entry point."""

from __future__ import annotations

import argparse
import gc
import json
import logging
import math
import os
import random
import signal
import socket
import sys
import time
from typing import Any

from .render import (  # noqa: E402 (loads libgtk-layer-shell + Gtk 3.0 first)
    MonitorOverlayWindow,
    ScaledSurfaceCache,
    SpritePack,
    _CAIRO_AVAILABLE,
    _GTK_AVAILABLE,
    parse_hex_tint,
)

if sys.platform != "win32" and _GTK_AVAILABLE:
    try:
        from gi.repository import Gdk, GLib, Gtk  # type: ignore  # noqa: E402
    except (ImportError, ValueError):
        Gdk = GLib = Gtk = None  # type: ignore
    try:
        from gi.repository import GLibUnix  # type: ignore  # noqa: E402
    except (ImportError, ValueError):
        GLibUnix = None  # type: ignore
else:
    Gdk = GLib = Gtk = GLibUnix = None  # type: ignore

from ... import STATE_FILE, ensure_userdata_layout, pid_path, socket_path
from ...behaviors import (
    ActiveDuel,
    ChaseGame,
    MiniBattle,
    PokeballFX,
    snap_world_to_track_s,
    step_free_bodies,
)
from ...config import PokepetConfig, load_config
from .hypr import (
    HyprEventListener,
    WindowRect,
    filter_walkable_windows,
    match_gdk_and_hypr_monitors,
    query_hyprland_clients,
    query_hyprland_monitors,
    snapshot_gdk_monitors,
)
from ...index import (
    DEFAULT_SHINY_RATE,
    PokemonIndex,
    dedup_key_str,
    entry_has_real_walk,
    format_bilingual_name,
    get_dedup_key,
    parse_dedup_key_str,
)
from ...interactions import (
    CursorTracker,
    ThrowBody,
    away_facing_on_edge,
    compute_corner_positions,
    detect_screencast_active,
    step_throw_body,
)
from ...integrations import (
    CpuGpuMonitor,
    DBusNotificationWatcher,
    LogindSleepWatcher,
    OptionalMqttBridge,
    PomodoroTimer,
    WebhookServer,
    check_and_mark_daily_welcome,
    is_music_playing,
    night_tint_hex,
    read_battery_status,
    wallpaper_palette_types,
)
from ...ipc import find_layer_shell_lib
from ...network import (
    DiscordRichPresence,
    LinkPeerServer,
    WebControlServer,
    send_pet_to_peer,
)
from ...physics import (
    EDGE_LABELS_FR,
    PerimeterTrack,
    PokemonPet,
    compute_pet_global_bbox,
    reposition_pets_on_track,
)
from ...rpg import (
    BERRY_COLORS,
    CaptureAttempt,
    FallingBerry,
    PokemonEgg,
    fetch_weather_types,
    find_mega_form,
    find_next_evolution,
    notify_shiny_encounter,
    play_shiny_chime,
    shiny_charm_status,
)
from ...storage import PokepetDB
from ..base import OverlayEngineBackend

LOG = logging.getLogger("pokepet")
TICK_MS = 20


class PokepetOverlay:
    """Multi-monitor Wayland Layer Shell overlay controller with unified perimeter & shared loop."""

    def __init__(
        self,
        index: PokemonIndex,
        initial_entries: list[dict[str, Any]],
        scale: float = 2.0,
        layer_name: str = "overlay",
        shuffle_minutes: float = 0.0,
        shiny_rate: float = DEFAULT_SHINY_RATE,
        floor_only: bool = False,
        debug_overlay: bool = False,
        favorites_only: bool = False,
        speed_multiplier: float | None = None,
        opacity: float | None = None,
        tint: str | None = None,
        walk_on_windows: bool | None = None,
        windows_floating_only: bool | None = None,
        screen_jumps: bool | None = None,
        free_flight: bool | None = None,
        real_scale: bool | None = None,
        shiny_sound: bool | None = None,
        shiny_notify: bool | None = None,
        shadows: bool | None = None,
        pokeball_fx: bool | None = None,
        type_particles: bool | None = None,
        mega_legendary_aura: bool | None = None,
        music_dance: bool | None = None,
        corner_guardians: bool = False,
        cursor_reaction: bool | None = None,
        cursor_fade: bool | None = None,
        auto_pause_fullscreen: bool | None = None,
        night_tint: bool | None = None,
        day_night_cycle: bool | None = None,
        evolution_enabled: bool | None = None,
        wild_encounters: bool | None = None,
        falling_berries: bool | None = None,
        filter_gens: set[int] | None = None,
        filter_types: set[str] | None = None,
        megas_only: bool = False,
        starters_only: bool = False,
        legendaries_only: bool = False,
        rarity_weights: bool | None = None,
        weather_bias: bool | None = None,
        restore_session: dict[str, Any] | None = None,
        scale_explicit: bool = False,
        config: PokepetConfig | None = None,
        db: PokepetDB | None = None,
    ) -> None:
        self.index = index
        self.config = config or load_config(create_if_missing=False)
        self.db = db
        self.scale = max(0.5, min(8.0, float(scale)))
        self._scale_explicit = bool(scale_explicit)
        self.layer_name = layer_name
        self.shuffle_minutes: float = (
            float(shuffle_minutes)
            if math.isfinite(shuffle_minutes) and shuffle_minutes > 0.0
            else 0.0
        )
        self.shiny_rate: float = (
            max(0.0, min(1.0, float(shiny_rate)))
            if math.isfinite(shiny_rate)
            else DEFAULT_SHINY_RATE
        )
        self.floor_only: bool = bool(floor_only)
        self.debug_overlay: bool = bool(debug_overlay)
        self.favorites_only: bool = bool(favorites_only)
        self.paused: bool = False
        self.debug_windows: list[WindowRect] = []
        self._debug_win_refresh_at: float = 0.0
        self.speed_multiplier: float = max(
            0.1,
            min(5.0, float(self.config.speed_multiplier if speed_multiplier is None else speed_multiplier)),
        )
        raw_opacity = self.config.opacity if opacity is None else opacity
        self.opacity: float = max(0.1, min(1.0, float(raw_opacity)))
        self.tint_str: str = str(self.config.tint if tint is None else tint).strip()
        self.tint_rgb: tuple[float, float, float] | None = parse_hex_tint(self.tint_str)
        self.labels_until: float = 0.0
        self._labels_were_active: bool = False
        self.scaled_cache: ScaledSurfaceCache = ScaledSurfaceCache(self.config.lru_cache_size)

        # Vague 3: windows walking (#1-#3), free flight (#4), real scale (#10), Poké Ball FX (#11), mini-battles & Duel (#5/#13/#14)
        self.walk_on_windows: bool = bool(self.config.walk_on_windows if walk_on_windows is None else walk_on_windows)
        self.windows_floating_only: bool = bool(
            self.config.windows_floating_only if windows_floating_only is None else windows_floating_only
        )
        self.screen_jumps: bool = bool(self.config.screen_jumps if screen_jumps is None else screen_jumps)
        self.free_flight: bool = bool(self.config.free_flight if free_flight is None else free_flight)
        self.real_scale: bool = bool(self.config.real_scale if real_scale is None else real_scale)
        self.shiny_sound: bool = bool(self.config.shiny_sound if shiny_sound is None else shiny_sound)
        self.shiny_notify: bool = bool(self.config.shiny_notify if shiny_notify is None else shiny_notify)
        self.shadows: bool = bool(self.config.shadows if shadows is None else shadows)
        self.pokeball_fx: bool = bool(self.config.pokeball_fx if pokeball_fx is None else pokeball_fx)
        self.type_particles: bool = bool(self.config.type_particles if type_particles is None else type_particles)
        self.mega_legendary_aura: bool = bool(
            self.config.mega_legendary_aura if mega_legendary_aura is None else mega_legendary_aura
        )
        self.music_dance: bool = bool(self.config.music_dance if music_dance is None else music_dance)
        self.auto_pause_fullscreen: bool = bool(
            self.config.auto_pause_fullscreen if auto_pause_fullscreen is None else auto_pause_fullscreen
        )
        self.night_tint: bool = bool(self.config.night_tint if night_tint is None else night_tint)
        self.day_night_cycle: bool = bool(self.config.day_night_cycle if day_night_cycle is None else day_night_cycle)
        self.evolution_enabled: bool = bool(
            self.config.evolution_enabled if evolution_enabled is None else evolution_enabled
        )
        self.wild_encounters: bool = bool(self.config.wild_encounters if wild_encounters is None else wild_encounters)
        self.falling_berries: bool = bool(self.config.falling_berries if falling_berries is None else falling_berries)
        self.visible_windows: list[WindowRect] = []
        self._win_refresh_at: float = 0.0
        self._win_dirty: bool = True
        self.recall_fxs: list[PokeballFX] = []
        self.active_duel: ActiveDuel | None = None
        self.mini_battles: list[MiniBattle] = []
        self.chase_games: list[ChaseGame] = []
        self._hypr_listener: HyprEventListener | None = None

        # Vague 4: cursor (#16/#17/#22/#28), pet/grab (#18/#19), fullscreen (#23), stealth (#24), workspaces (#25/#26), corners (#27), zen (#59)
        self.cursor_reaction: bool = bool(self.config.cursor_reaction if cursor_reaction is None else cursor_reaction)
        self.cursor_fade: bool = bool(self.config.cursor_fade if cursor_fade is None else cursor_fade)
        self.follow_mode: bool = False
        self.corner_guardians: bool = bool(corner_guardians)
        self.cursor_tracker: CursorTracker = CursorTracker(poll_interval_s=0.10)
        self.interactive_mode: str | None = None  # None, "pet", "grab"
        self._interactive_until: float = 0.0
        self._grabbed_pet: PokemonPet | None = None
        self._grab_last_pos: tuple[float, float, float] | None = None
        self._fullscreen_hidden: bool = False
        self.stealth_mode: str = self.config.stealth_mode
        self._stealth_hidden: bool = False
        self._stealth_check_at: float = 0.0
        self._windows_hidden: bool = False
        self.zen_mode: bool = False
        self._pre_zen_state: tuple[float, float] | None = None
        self._current_workspace: str = ""

        # Vague 5: filters (#33/#39/#46), team rotation (#35), berries (#42), eggs (#43), wild catch (#37), friendship (#36)
        self.filter_gens: set[int] | None = set(filter_gens) if filter_gens else None
        self.filter_types: set[str] | None = set(filter_types) if filter_types else None
        self.megas_only: bool = bool(megas_only)
        self.starters_only: bool = bool(starters_only)
        self.legendaries_only: bool = bool(legendaries_only)
        self.rarity_weights: bool = bool(self.config.rarity_weights if rarity_weights is None else rarity_weights)
        self.weather_bias: bool = bool(self.config.weather_enabled if weather_bias is None else weather_bias)
        self.berries: list[FallingBerry] = []
        self.eggs: list[PokemonEgg] = []
        self.capture_attempt: CaptureAttempt | None = None
        self._team_rotation_ids: list[str] = []
        self._team_rotation_active: int = 2
        self._team_rotation_cursor: int = 0
        self._team_rotation_source_id: int | None = None
        self._friendship_flush_at: float = time.monotonic() + 30.0
        self._wild_spawn_at: float = time.monotonic() + random.uniform(90.0, 180.0)
        self._berry_spawn_at: float = time.monotonic() + random.uniform(120.0, 260.0)

        # Vague 6: system & dev integrations (#47-#58, #60-#63)
        ensure_userdata_layout()
        self.cpu_gpu_monitor = CpuGpuMonitor()
        self.pomodoro = PomodoroTimer()
        self._sys_poll_at: float = time.monotonic() + 3.0
        self._prev_on_ac: bool | None = None
        self._eco_mode_active: bool = False
        self._tick_ms: int = TICK_MS
        self._shuffle_next_at: float = 0.0
        self._suspend_paused: bool = False
        self._logind_watcher: LogindSleepWatcher | None = None
        self._dbus_notif_watcher: DBusNotificationWatcher | None = None
        self._webhook_server: WebhookServer | None = None
        self._mqtt_bridge: OptionalMqttBridge | None = None
        # Vague 7: optional Web UI (#99), multi-PC Link (#100), Discord RPC (#101)
        self._web_server: WebControlServer | None = None
        self._link_server: LinkPeerServer | None = None
        self._link_peer: str = self.config.link_peer
        self._link_secret: str = self.config.link_secret
        self._link_edge: str = self.config.link_edge
        self._link_cooldown_until: float = 0.0
        self._discord_rpc: DiscordRichPresence | None = None
        self._discord_next_at: float = 0.0
        if not self.tint_str and self.night_tint:
            nt = night_tint_hex()
            if nt:
                self.tint_str = nt
                self.tint_rgb = parse_hex_tint(nt)

        self.pack_cache: dict[str, SpritePack] = {}
        self.pets: list[PokemonPet] = []
        self.track: PerimeterTrack = PerimeterTrack([], floor_only=self.floor_only)
        self.windows: list[MonitorOverlayWindow] = []

        self._started: bool = False
        self._start_monotonic: float = time.monotonic()
        self._last_tick_time: float = self._start_monotonic
        self._server_sock: socket.socket | None = None
        self._sock_watch_id: int | None = None
        self._tick_source_id: int | None = None
        self._shuffle_source_id: int | None = None
        self._hotplug_source_id: int | None = None
        self._display: Gdk.Display | None = Gdk.Display.get_default()
        self._display_handler_ids: list[int] = []
        self._closing: bool = False

        if self._display is None:
            raise RuntimeError("Impossible d'ouvrir le display Wayland/GDK.")

        self._rebuild_monitors(initial=True)
        self._apply_monitor_profile()
        self._setup_hotplug_signals()
        self._setup_hypr_events()
        self._setup_system_integrations()
        self._setup_ipc_socket()
        self._setup_signals()

        if restore_session and isinstance(restore_session.get("pets"), list):
            self._restore_from_session(restore_session)
        else:
            self.set_pets_from_entries(initial_entries, spread=True, record_source="start")
        # First launch of the day welcome animation (#63)
        if check_and_mark_daily_welcome(self.db):
            for p in self.pets:
                p.trigger_joy()
        self._save_state()

    def _setup_system_integrations(self) -> None:
        """Start logind sleep watcher (#60), optional DBus notifications (#50), and optional Webhook/MQTT (#57)."""
        self._logind_watcher = LogindSleepWatcher(self._on_prepare_for_sleep)
        self._logind_watcher.start()
        if self.config.dbus_notifications:
            self._dbus_notif_watcher = DBusNotificationWatcher(self._on_dbus_notification)
            self._dbus_notif_watcher.start()
        if self.config.webhook_enabled:
            self._webhook_server = WebhookServer(
                "127.0.0.1",
                self.config.webhook_port,
                lambda data: GLib.idle_add(self._handle_webhook_event, data),
            )
            self._webhook_server.start()
        if self.config.mqtt_enabled:
            self._mqtt_bridge = OptionalMqttBridge(
                self.config.mqtt_host,
                self.config.mqtt_port,
                self.config.mqtt_topic,
                lambda data: GLib.idle_add(self._handle_webhook_event, data),
            )
            self._mqtt_bridge.start()
        if self.config.web_enabled:
            self.start_web_server(self.config.web_host, self.config.web_port)
        if self.config.link_enabled:
            self.start_link_server(self.config.link_host, self.config.link_port, self.config.link_secret, self.config.link_peer, self.config.link_edge)
        if self.config.discord_rpc:
            self._discord_rpc = DiscordRichPresence()
            self._discord_next_at = time.monotonic() + 2.0

    def start_web_server(self, host: str = "127.0.0.1", port: int = 8765) -> dict[str, Any]:
        """Start local HTTP API + mobile web UI (#99)."""
        if self._web_server is not None:
            return {"ok": True, "url": f"http://{self._web_server.host}:{self._web_server.bound_port}"}
        from .ipc import send_ipc
        srv = WebControlServer(host, port, lambda req: send_ipc(req, timeout=1.0) or {"ok": False, "error": "ipc"})
        if not srv.start():
            return {"ok": False, "error": f"Impossible d'écouter sur {host}:{port}"}
        self._web_server = srv
        LOG.info("Serveur web mobile actif sur http://%s:%d", host, srv.bound_port)
        return {"ok": True, "url": f"http://{host}:{srv.bound_port}"}

    def stop_web_server(self) -> dict[str, Any]:
        if self._web_server is not None:
            self._web_server.stop()
            self._web_server = None
        return {"ok": True}

    def start_link_server(
        self,
        host: str = "0.0.0.0",
        port: int = 8767,
        secret: str = "",
        peer: str = "",
        edge: str = "RIGHT",
    ) -> dict[str, Any]:
        """Start multi-PC screen crossing TCP/JSON link (#100)."""
        if self._link_server is not None:
            self._link_server.stop()
            self._link_server = None
        self._link_secret = secret
        self._link_peer = peer.strip()
        self._link_edge = edge.strip().upper() or "RIGHT"
        srv = LinkPeerServer(
            host,
            port,
            secret,
            lambda payload: GLib.idle_add(self._on_link_pet_arrival, payload),
        )
        if not srv.start():
            return {"ok": False, "error": f"Impossible d'écouter link sur {host}:{port}"}
        self._link_server = srv
        LOG.info("Pokepet Link actif sur %s:%d (peer=%s, bord=%s)", host, srv.bound_port, self._link_peer or "aucun", self._link_edge)
        return {"ok": True, "host": host, "port": srv.bound_port, "peer": self._link_peer, "edge": self._link_edge}

    def stop_link_server(self) -> dict[str, Any]:
        if self._link_server is not None:
            self._link_server.stop()
            self._link_server = None
        self._link_peer = ""
        return {"ok": True}

    def _on_link_pet_arrival(self, payload: dict[str, Any]) -> bool:
        eid = str(payload.get("entry_id") or "")
        entry = self.index.resolve(eid)
        if entry is None:
            return False
        if get_dedup_key(entry) in self.active_dedup_keys():
            return False
        pet = self._make_pet(entry, s=self._random_s_on_track(), spawn_fx=True)
        if payload.get("nickname"):
            pet.nickname = str(payload["nickname"])
        pet.facing = int(payload.get("facing", 1))
        pet.show_emotion("exclaim", duration=1.4)
        self.pets.append(pet)
        self._link_cooldown_until = time.monotonic() + 8.0
        self._record_encounters([entry], source="link")
        self._save_state()
        self._queue_draw_all(force_full=True)
        LOG.info("Pokémon reçu via pokepet link : %s", entry["display_name"])
        return False

    def _check_link_crossing(self, now: float) -> bool:
        """Send a pet to the paired PC when it hits the configured link_edge (#100)."""
        if not self._link_peer or now < self._link_cooldown_until or not self.pets:
            return False
        for pet in list(self.pets):
            if pet.free_body is not None:
                continue
            pose = self.track.pose_at(pet.s)
            if pose.edge == self._link_edge:
                payload = {
                    "entry_id": pet.pack.id,
                    "nickname": pet.nickname,
                    "is_shiny": pet.is_shiny,
                    "facing": pet.facing,
                    "from_edge": pose.edge,
                }
                if send_pet_to_peer(self._link_peer, self._link_secret, payload):
                    self._emit_recall_fx(pet)
                    self.pets.remove(pet)
                    self._prune_unused_packs()
                    self._link_cooldown_until = now + 8.0
                    self._save_state()
                    LOG.info("Pokémon envoyé via pokepet link (%s) : %s", self._link_peer, pet.pack.display_name)
                    return True
        return False

    def _on_prepare_for_sleep(self, going_to_sleep: bool) -> None:
        """Cleanly pause timers before system suspend and resume smoothly on wake (#60)."""
        self._suspend_paused = bool(going_to_sleep)
        if not going_to_sleep:
            self._last_tick_time = time.monotonic()
            self._queue_draw_all(force_full=True)
        LOG.info("logind PrepareForSleep=%s", going_to_sleep)

    def _on_dbus_notification(self) -> None:
        """Light '!' + hop on desktop notification (#50)."""
        for p in self.pets:
            p.show_emotion("exclaim", duration=1.1)
            p.trigger_hop_reaction()
        self._queue_draw_all(force_full=True)

    def _handle_webhook_event(self, data: dict[str, Any]) -> bool:
        """Handle local HTTP webhook / MQTT JSON events (#57)."""
        action = str(data.get("action") or "bubble").lower()
        if action == "celebrate":
            self.trigger_celebrate()
        elif action == "fail":
            self.trigger_fail()
        elif action == "attack":
            self.trigger_all_attacks()
        elif action == "summon" and data.get("pokemon"):
            e = self.index.resolve(str(data["pokemon"]))
            if e:
                self.add_pets_from_entries([e], record_source="webhook")
        else:
            kind = str(data.get("kind") or "exclaim")
            for p in self.pets:
                p.show_emotion(kind, duration=2.0)
            self._queue_draw_all(force_full=True)
        return False

    def trigger_celebrate(self) -> None:
        """Joy + heart/note celebration reaction (#51/#56)."""
        for p in self.pets:
            p.trigger_joy()
            p.trigger_hop_reaction()
        self._queue_draw_all(force_full=True)

    def trigger_fail(self) -> None:
        """Grimace / hurt + sweat reaction on build/test failure (#51/#56)."""
        for p in self.pets:
            p.trigger_hurt()
            p.show_emotion("sweat", duration=1.8)
        self._queue_draw_all(force_full=True)

    def _set_tick_interval_ms(self, new_ms: int) -> None:
        if new_ms == self._tick_ms or self._closing:
            return
        self._tick_ms = new_ms
        if self._tick_source_id is not None:
            GLib.source_remove(self._tick_source_id)
            self._tick_source_id = GLib.timeout_add(self._tick_ms, self._on_tick)

    def _poll_system_integrations(self, now: float) -> bool:
        """Periodically poll battery (#48/#55), CPU/GPU (#47), MPRIS music (#49), and night tint (#61)."""
        if now < self._sys_poll_at:
            return False
        self._sys_poll_at = now + 4.0
        dirty = False

        # Battery & eco mode (#48/#55)
        if self.config.battery_eco or self.config.battery_reaction:
            bat = read_battery_status()
            if bat.has_battery:
                if self.config.battery_eco:
                    want_eco = not bat.on_ac
                    if want_eco != self._eco_mode_active:
                        self._eco_mode_active = want_eco
                        self._set_tick_interval_ms(42 if want_eco else TICK_MS)
                        LOG.info("Mode éco batterie : %s (%d ms)", "ON (24 FPS)" if want_eco else "OFF (50 FPS)", self._tick_ms)
                if self.config.battery_reaction:
                    if self._prev_on_ac is False and bat.on_ac:
                        for p in self.pets:
                            p.show_emotion("exclaim", duration=1.4)
                            p.trigger_joy()
                        dirty = True
                    elif not bat.on_ac and bat.capacity < 20:
                        for p in self.pets:
                            if p.state == PokemonPet.STATE_WALK and p.sleep_anim_name:
                                p.enter_sleep()
                                dirty = True
                self._prev_on_ac = bat.on_ac

        # CPU/GPU load reaction without waking D3cold dGPU (#47)
        if self.config.cpu_reaction:
            cpu = self.cpu_gpu_monitor.read_cpu_pct()
            gpu = self.cpu_gpu_monitor.read_gpu_pct()
            if cpu >= 80.0 or (gpu is not None and gpu >= 85.0):
                for p in self.pets:
                    p.show_emotion("sweat", duration=1.6)
                    p.dash_boost_s = 1.5
                dirty = True

        # Music dance via playerctl (#49)
        if self.music_dance and is_music_playing():
            for p in self.pets:
                if p.state in (PokemonPet.STATE_WALK, PokemonPet.STATE_IDLE):
                    p.show_emotion("note", duration=1.8)
                    p.trigger_hop_reaction()
            dirty = True

        # Auto night tint after 23h (#61)
        if self.night_tint and not self.config.tint:
            nt = night_tint_hex()
            if nt != self.tint_str:
                self.tint_str = nt
                self.tint_rgb = parse_hex_tint(nt)
                dirty = True

        return dirty

    def _apply_monitor_profile(self) -> None:
        """Apply monitor-signature profile from config.toml (#97) when not overridden by CLI."""
        sig = self.track.signature()
        if not sig or not self.config.monitor_profiles:
            return
        prof = self.config.monitor_profiles.get(sig)
        if not isinstance(prof, dict):
            return
        if not self._scale_explicit and "scale" in prof:
            try:
                sc = float(prof["scale"])
                if math.isfinite(sc) and 0.5 <= sc <= 8.0:
                    self.scale = sc
            except (TypeError, ValueError):
                pass
        if "speed_multiplier" in prof:
            try:
                sp = float(prof["speed_multiplier"])
                if math.isfinite(sp) and 0.1 <= sp <= 5.0:
                    self.speed_multiplier = sp
            except (TypeError, ValueError):
                pass
        LOG.info("Profil multi-écrans appliqué (%s) : scale=%.2f, speed=%.2f", sig, self.scale, self.speed_multiplier)

    def _setup_hypr_events(self) -> None:
        """Connect to Hyprland .socket2.sock for instant window geometry refreshes (#1)."""
        self._hypr_listener = HyprEventListener(self._on_hypr_event)
        self._hypr_listener.start()

    def _on_hypr_event(self, event_name: str, payload: str) -> None:
        if event_name in (
            "openwindow",
            "closewindow",
            "movewindow",
            "movewindowv2",
            "changefloatingmode",
            "activewindow",
        ):
            self._win_dirty = True
        elif event_name == "fullscreen":
            self._win_dirty = True
            if self.auto_pause_fullscreen:
                # payload is "1" (enter fullscreen) or "0" (exit fullscreen)
                is_fs = payload.strip() == "1"
                if not is_fs:
                    # Double-check remaining fullscreen clients across monitors
                    clients = query_hyprland_clients(active_workspaces_only=True)
                    is_fs = any(c.fullscreen for c in clients)
                self._fullscreen_hidden = is_fs
                self._sync_overlay_visibility()
        elif event_name in ("workspace", "workspacev2"):
            self._win_dirty = True
            ws_id = payload.split(",", 1)[0].strip() if payload else ""
            if ws_id and ws_id != self._current_workspace:
                self._current_workspace = ws_id
                # Workspace switch hop reaction (#26)
                for p in self.pets:
                    p.trigger_hop_reaction()
                # Workspace preset switching (#25)
                preset = self.config.workspaces.get(ws_id)
                if preset:
                    resolved = []
                    seen: set[tuple[int, str]] = set()
                    for name in preset:
                        e = self.index.resolve(name)
                        if e and get_dedup_key(e) not in seen:
                            seen.add(get_dedup_key(e))
                            resolved.append(e)
                    if resolved:
                        self.set_pets_from_entries(resolved, spread=True, record_source=f"workspace:{ws_id}")
                if self.auto_pause_fullscreen:
                    clients = query_hyprland_clients(active_workspaces_only=True)
                    self._fullscreen_hidden = any(c.fullscreen for c in clients)
                    self._sync_overlay_visibility()

    def _sync_overlay_visibility(self) -> None:
        """Hide/show all monitor overlays cleanly for fullscreen auto-pause (#23) & stealth (#24)."""
        should_hide = self._fullscreen_hidden or self._stealth_hidden
        if should_hide == self._windows_hidden:
            return
        self._windows_hidden = should_hide
        if should_hide:
            self._end_interactive_mode()
            for win in self.windows:
                try:
                    win._last_pet_rects.clear()
                    win.hide()
                except Exception:
                    pass
            LOG.info("Overlay masqué automatiquement (fullscreen=%s, stealth=%s).", self._fullscreen_hidden, self._stealth_hidden)
        else:
            self._last_tick_time = time.monotonic()
            for win in self.windows:
                try:
                    win.show_all()
                    win.apply_click_through()
                except Exception:
                    pass
            self._queue_draw_all(force_full=True)
            LOG.info("Overlay réaffiché.")

    def set_stealth_mode(self, mode: str) -> str:
        m = mode.strip().lower()
        if m not in ("on", "off", "auto"):
            m = "off"
        self.stealth_mode = m
        if m == "on":
            self._stealth_hidden = True
        elif m == "off":
            self._stealth_hidden = False
        else:
            self._stealth_hidden = detect_screencast_active()
            self._stealth_check_at = time.monotonic() + 3.0
        self._sync_overlay_visibility()
        return self.stealth_mode

    def set_zen_mode(self, enabled: bool) -> bool:
        flag = bool(enabled)
        if flag and not self.zen_mode:
            self._pre_zen_state = (self.opacity, self.speed_multiplier)
            self.zen_mode = True
            self.set_opacity(0.30, save=False)
            self.set_speed_multiplier(0.45, save=False)
        elif not flag and self.zen_mode:
            self.zen_mode = False
            prev_op, prev_sp = self._pre_zen_state or (self.config.opacity, self.config.speed_multiplier)
            self._pre_zen_state = None
            self.set_opacity(prev_op, save=False)
            self.set_speed_multiplier(prev_sp, save=False)
        return self.zen_mode

    def enter_interactive_mode(self, mode: str, duration_s: float = 5.0) -> None:
        """Temporarily enable hitbox-only click input for 'pet' (#18) or 'grab' (#19), then auto-revert click-through."""
        self.interactive_mode = mode
        self._interactive_until = time.monotonic() + max(1.0, min(10.0, float(duration_s)))
        self._grabbed_pet = None
        self._grab_last_pos = None
        bboxes = [bbox for _k, bbox, _d in self._compute_all_pet_entries()]
        for win in self.windows:
            win.set_interactive_hitboxes(bboxes)
        LOG.info("Mode interactif temporaire activé (%s, %.1f s).", mode, duration_s)

    def _end_interactive_mode(self) -> None:
        if self.interactive_mode is None and self._grabbed_pet is None:
            return
        self.interactive_mode = None
        self._interactive_until = 0.0
        if self._grabbed_pet is not None:
            self._grabbed_pet.grabbed = False
            self._grabbed_pet = None
        self._grab_last_pos = None
        for win in self.windows:
            win.apply_click_through()

    def _find_pet_at(self, gx: float, gy: float) -> PokemonPet | None:
        best: PokemonPet | None = None
        best_dist = 96.0 * max(1.0, self.scale * 0.5)
        for p in reversed(self.pets):
            pose = p.world_pose(self.track)
            d = math.hypot(pose.x - gx, (pose.y - 20.0 * p.effective_scale()) - gy)
            if d < best_dist:
                best_dist = d
                best = p
        return best

    def on_interactive_press(self, gx: float, gy: float) -> None:
        pet = self._find_pet_at(gx, gy) or (self.pets[0] if self.pets else None)
        if pet is None:
            self._end_interactive_mode()
            return
        if self.interactive_mode == "pet":
            pet.trigger_joy()
            pet.friendship_points = min(255, pet.friendship_points + 3)
            if self.db is not None:
                try:
                    self.db.update_friendship(dedup_key_str(pet.pack.entry), add_points=3)
                except Exception:
                    pass
            self._end_interactive_mode()
            self._queue_draw_all(force_full=True)
        elif self.interactive_mode == "grab":
            pet.grabbed = True
            pet.free_body = None
            pet.throw_body = ThrowBody(gx=gx, gy=gy, vx=0.0, vy=0.0)
            pet.show_emotion("exclaim", duration=0.8)
            self._grabbed_pet = pet
            self._grab_last_pos = (gx, gy, time.monotonic())
            self._queue_draw_all(force_full=True)

    def on_interactive_motion(self, gx: float, gy: float) -> None:
        if self._grabbed_pet is None or self._grabbed_pet.throw_body is None:
            return
        now = time.monotonic()
        if self._grab_last_pos is not None:
            lx, ly, lt = self._grab_last_pos
            dt = max(0.01, now - lt)
            self._grabbed_pet.throw_body.vx = max(-1100.0, min(1100.0, (gx - lx) / dt))
            self._grabbed_pet.throw_body.vy = max(-1100.0, min(1100.0, (gy - ly) / dt))
        self._grabbed_pet.throw_body.gx = gx
        self._grabbed_pet.throw_body.gy = gy
        self._grab_last_pos = (gx, gy, now)

    def on_interactive_release(self, gx: float, gy: float) -> None:
        if self._grabbed_pet is not None and self._grabbed_pet.throw_body is not None:
            self._grabbed_pet.throw_body.gx = gx
            self._grabbed_pet.throw_body.gy = gy
            self._grabbed_pet.grabbed = False
            self._grabbed_pet = None
        self._end_interactive_mode()

    def trigger_caress_all(self) -> None:
        """Immediate caress feedback on all active pets + friendship bump (#18)."""
        for p in self.pets:
            p.trigger_joy()
            p.friendship_points = min(255, p.friendship_points + 2)
            if self.db is not None:
                try:
                    self.db.update_friendship(dedup_key_str(p.pack.entry), add_points=2)
                except Exception:
                    pass
        self._queue_draw_all(force_full=True)

    def trigger_activity_reaction(self, intensity: float = 1.0) -> None:
        """Opt-in neutral activity/typing rhythm pulse (zero keylogger #20)."""
        for p in self.pets:
            p.trigger_hop_reaction()
            if intensity >= 1.5:
                p.show_emotion("note", duration=1.0)
        self._queue_draw_all(force_full=True)

    def _update_cursor_and_throws(self, dt_s: float, now: float) -> list[bool]:
        flags = [False] * len(self.pets)

        # Expire temporary interactive mode & refresh hitboxes while active (#18/#19)
        if self.interactive_mode is not None:
            if now >= self._interactive_until and self._grabbed_pet is None:
                self._end_interactive_mode()
            elif self._grabbed_pet is None:
                bboxes = [bbox for _k, bbox, _d in self._compute_all_pet_entries()]
                for win in self.windows:
                    win.set_interactive_hitboxes(bboxes)

        # Step grab/throw bouncy physics (#19)
        min_x = float(min((m.x + 24 for m in self.track.monitors), default=24))
        max_x = float(max((m.x + m.width - 24 for m in self.track.monitors), default=1896))
        min_y = float(min((m.y + 48 for m in self.track.monitors), default=48))
        max_y = float(max((m.y + m.height for m in self.track.monitors), default=1080))
        for idx, p in enumerate(self.pets):
            if p.throw_body is not None and not p.grabbed:
                flags[idx] = True
                settled = step_throw_body(p.throw_body, dt_s, min_x, max_x, min_y, max_y)
                if settled:
                    p.s = snap_world_to_track_s(p.throw_body.gx, p.throw_body.gy, self.track)
                    p.throw_body = None
                    p.landing_bounce_s = 0.24
                    p.emit_dust(landing=True)
                    p.enter_walk(facing=p.facing)

        # Cursor reaction (#16), follow (#17), dodge (#22), cursor fade (#28)
        need_cursor = self.cursor_reaction or self.cursor_fade or self.follow_mode
        if not need_cursor or not self.pets:
            for p in self.pets:
                if p.cursor_fade_mult < 0.999:
                    p.cursor_fade_mult = 1.0
            return flags

        cs = self.cursor_tracker.poll(now)
        if not cs.valid:
            return flags

        for idx, p in enumerate(self.pets):
            pose = p.world_pose(self.track)
            cy_center = pose.y - 18.0 * p.effective_scale()
            dist = math.hypot(cs.x - pose.x, cs.y - cy_center)

            # Smart opacity fade within 60px of cursor (#28)
            if self.cursor_fade:
                new_mult = 0.25 if dist < 60.0 else 1.0
                if abs(new_mult - p.cursor_fade_mult) > 1e-3:
                    p.cursor_fade_mult = new_mult
                    flags[idx] = True
            elif p.cursor_fade_mult < 0.999:
                p.cursor_fade_mult = 1.0
                flags[idx] = True

            # Follow mode on primary pet (#17)
            if self.follow_mode and idx == 0 and p.free_body is None and p.throw_body is None:
                target_s = snap_world_to_track_s(cs.x, cs.y, self.track)
                delta = self.track.signed_distance(p.s, target_s)
                if abs(delta) > 28.0:
                    want_dir = 1 if delta > 0 else -1
                    if p.state != PokemonPet.STATE_WALK or p.facing != want_dir:
                        p.enter_walk(facing=want_dir, dash=abs(delta) > 220.0)
                    flags[idx] = True
                elif p.state == PokemonPet.STATE_WALK:
                    p.enter_idle()
                    flags[idx] = True

            # Click-through cursor dodge (#22) & reaction (#16)
            if self.cursor_reaction and now >= p.interact_cooldown_until:
                if self.cursor_tracker.is_approaching_fast(pose.x, cy_center):
                    p.interact_cooldown_until = now + 2.5
                    p.trigger_hop_reaction()
                    away = away_facing_on_edge(pose.edge, pose.x, pose.y, cs.x, cs.y)
                    p.enter_walk(facing=away, dash=True)
                    p.show_emotion("exclaim", duration=0.8)
                    flags[idx] = True
                elif dist < 52.0:
                    p.interact_cooldown_until = now + 4.0
                    p.facing = -away_facing_on_edge(pose.edge, pose.x, pose.y, cs.x, cs.y)
                    p.trigger_attack()
                    flags[idx] = True
        return flags

    def _refresh_windows_if_needed(self, now: float) -> None:
        if not (self.walk_on_windows or self.debug_overlay):
            self.visible_windows = []
            return
        if self._win_dirty or now >= self._win_refresh_at:
            raw_windows = query_hyprland_clients(active_workspaces_only=True)
            self.debug_windows = raw_windows
            if self.walk_on_windows:
                self.visible_windows = filter_walkable_windows(
                    raw_windows,
                    self.track.monitors,
                    floating_only=self.windows_floating_only,
                )
            else:
                self.visible_windows = []
            self._win_dirty = False
            self._win_refresh_at = now + 1.2

    def _effective_shiny_rate(self, base_rate: float | None = None) -> float:
        """Apply Shiny Charm bonus (+0.05) when unlocked in local Pokédex (#40)."""
        rate = self.shiny_rate if base_rate is None else base_rate
        if rate <= 0.0 or rate >= 1.0 or self.db is None:
            return rate
        try:
            dex_rows = self.db.get_pokedex()
            unique_dex = len({r["dex"] for r in dex_rows})
            sc = shiny_charm_status(unique_dex)
            if sc["unlocked"]:
                return min(1.0, rate + float(sc["bonus_rate"]))
        except Exception:
            pass
        return rate

    def _effective_random_types(self, override_types: set[str] | None = None) -> set[str] | None:
        if override_types:
            return override_types
        if self.filter_types:
            return self.filter_types
        if self.weather_bias:
            wtypes, _summary = fetch_weather_types(self.config.weather_lat, self.config.weather_lon)
            if wtypes:
                return wtypes
        if self.config.wallpaper_palette:
            wpt = wallpaper_palette_types()
            if wpt:
                return wpt
        return None

    def _make_pet(self, entry: dict[str, Any], s: float, spawn_fx: bool = True) -> PokemonPet:
        pack = self._acquire_pack(entry)
        pet = PokemonPet(
            pack,
            s=s,
            scale=self.scale,
            speed_multiplier=self.speed_multiplier,
            type_particles=self.type_particles,
            real_scale=self.real_scale,
            day_night_cycle=self.day_night_cycle,
            spawn_fx=bool(spawn_fx and self.pokeball_fx),
        )
        pet.corner_guardian = self.corner_guardians
        if self.db is not None:
            try:
                fr = self.db.get_friendship(dedup_key_str(entry))
                pet.friendship_points = int(fr.get("points") or 0)
                pet.everstone = bool(fr.get("everstone"))
                pet.nickname = str(fr.get("nickname") or "")
            except Exception:
                pass
        if not (spawn_fx and self.pokeball_fx) and random.random() < 0.25:
            pet.trigger_peek(1.1)
        if self.track.total_length > 1.0:
            pet.sync_edge(self.track.pose_at(pet.s).edge)
        if pet.is_shiny:
            _eng_mod = sys.modules.get("pokepet.engine")
            if self.shiny_sound:
                _play_fn = getattr(_eng_mod, "play_shiny_chime", play_shiny_chime) if _eng_mod is not None else play_shiny_chime
                _play_fn(self.config.shiny_sound_volume)
            if self.shiny_notify:
                _notify_fn = (
                    getattr(_eng_mod, "notify_shiny_encounter", notify_shiny_encounter)
                    if _eng_mod is not None
                    else notify_shiny_encounter
                )
                _notify_fn(entry, self.index.sprite_dir(entry), ultra_shiny=pet.is_ultra_shiny)
        return pet

    def _emit_recall_fx(self, pet: PokemonPet) -> None:
        if not self.pokeball_fx:
            return
        pose = pet.world_pose(self.track)
        self.recall_fxs.append(PokeballFX(kind="recall", age=0.0, duration=0.45, gx=pose.x, gy=pose.y, edge=pose.edge))
        if len(self.recall_fxs) > 12:
            self.recall_fxs = self.recall_fxs[-12:]

    def _restore_from_session(self, session: dict[str, Any]) -> None:
        """Restore exact pet positions, directions, states, and pause flag (#104)."""
        restored_pets: list[PokemonPet] = []
        seen_keys: set[tuple[int, str]] = set()
        for item in session.get("pets", []):
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id") or "")
            entry = self.index.resolve(eid)
            if not entry:
                continue
            dkey = get_dedup_key(entry)
            if dkey in seen_keys:
                continue
            seen_keys.add(dkey)
            s_val = float(item.get("s", self._random_s_on_track()))
            if self.track.total_length > 1.0:
                s_val = s_val % self.track.total_length if self.track.closed else max(0.0, min(self.track.total_length, s_val))
            pet = self._make_pet(entry, s=s_val, spawn_fx=False)
            facing = int(item.get("facing", 1))
            pet.facing = 1 if facing >= 0 else -1
            st = str(item.get("state") or PokemonPet.STATE_WALK)
            if st == PokemonPet.STATE_IDLE:
                pet.enter_idle()
            elif st == PokemonPet.STATE_SLEEP:
                pet.enter_sleep()
            else:
                pet.enter_walk(facing=pet.facing)
            restored_pets.append(pet)
        if restored_pets:
            self.pets = restored_pets
            self.paused = bool(session.get("paused", False))
            self._prune_unused_packs()
            self._queue_draw_all(force_full=True)
            LOG.info("Session restaurée (%d Pokémon, paused=%s).", len(self.pets), self.paused)

    def _db_filter_keys(self) -> tuple[set[tuple[int, str]], set[tuple[int, str]] | None]:
        """Return (blacklist_keys, favorites_keys_or_None) from SQLite (#70)."""
        black: set[tuple[int, str]] = set()
        favs: set[tuple[int, str]] | None = None
        if self.db is None:
            return black, favs
        try:
            for row in self.db.list_blacklist():
                parsed = parse_dedup_key_str(str(row["dedup_key"]))
                if parsed is not None:
                    black.add(parsed)
            if self.favorites_only:
                fav_set: set[tuple[int, str]] = set()
                for row in self.db.list_favorites():
                    parsed = parse_dedup_key_str(str(row["dedup_key"]))
                    if parsed is not None:
                        fav_set.add(parsed)
                if fav_set:
                    favs = fav_set
        except Exception:
            pass
        return black, favs

    def _record_encounters(self, entries: list[dict[str, Any]], source: str) -> None:
        if self.db is None:
            return
        for entry in entries:
            try:
                self.db.record_encounter(entry, source=source)
            except Exception as exc:
                LOG.debug("Erreur SQLite record_encounter: %s", exc)

    def _setup_hotplug_signals(self) -> None:
        if self._display is None:
            return
        self._display_handler_ids.append(
            self._display.connect("monitor-added", self._on_monitors_changed)
        )
        self._display_handler_ids.append(
            self._display.connect("monitor-removed", self._on_monitors_changed)
        )

    def _cancel_hotplug_timer(self) -> None:
        if self._hotplug_source_id is not None:
            GLib.source_remove(self._hotplug_source_id)
            self._hotplug_source_id = None

    def _on_monitors_changed(self, *_args: Any) -> None:
        if self._closing:
            return
        self._cancel_hotplug_timer()
        self._hotplug_source_id = GLib.timeout_add(250, self._on_hotplug_debounced)

    def _on_hotplug_debounced(self) -> bool:
        self._hotplug_source_id = None
        if not self._closing:
            LOG.info("Changement d'écrans détecté, recalcul du périmètre multi-écrans...")
            self._rebuild_monitors(initial=False)
        return False

    def _destroy_windows(self) -> None:
        for win in self.windows:
            try:
                win.destroy()
            except Exception:
                pass
        self.windows.clear()

    def _rebuild_monitors(self, initial: bool = False) -> None:
        old_poses = [self.track.pose_at(p.s) for p in self.pets] if not initial else []
        gdk_snaps = snapshot_gdk_monitors(self._display)
        hypr_mons = query_hyprland_monitors()
        new_track = match_gdk_and_hypr_monitors(
            gdk_snaps,
            hypr_mons,
            floor_only=self.floor_only,
        )

        for win in self.windows:
            try:
                win._last_pet_rects.clear()
            except Exception:
                pass
        self._destroy_windows()
        self.track = new_track

        for mon in self.track.monitors:
            win = MonitorOverlayWindow(
                engine=self,
                monitor=mon,
                layer_name=self.layer_name,
            )
            self.windows.append(win)
            if self._started:
                win.show_all()
                win.apply_click_through()

        if not initial:
            reposition_pets_on_track(self.pets, old_poses, self.track, self.scale)
            self._queue_draw_all(force_full=True)

        if self.track.monitors:
            desc = ", ".join(
                f"{m.name} ({m.width}x{m.height}@{m.x},{m.y})"
                for m in self.track.monitors
            )
            mode_label = "sol" if self.floor_only else "périmètre"
            LOG.info(
                "Écrans actifs (%d, mode=%s, longueur %d px, %d segments) : %s",
                len(self.track.monitors),
                mode_label,
                int(round(self.track.total_length)),
                len(self.track.segments),
                desc,
            )
        else:
            LOG.warning("Aucun écran GDK actif détecté pour le moment.")

    def _compute_all_pet_entries(
        self,
        per_pet_dirty: list[bool] | None = None,
    ) -> list[tuple[int, tuple[float, float, float, float], bool]]:
        entries: list[tuple[int, tuple[float, float, float, float], bool]] = []
        if self.track.total_length <= 0.0:
            return entries
        show_labels = time.monotonic() < self.labels_until
        for idx, pet in enumerate(self.pets):
            cur = pet.current_surface()
            if cur is None:
                fw, fh = 64, 64
            else:
                _surf, fw, fh = cur
            pose = pet.world_pose(self.track)
            bbox = compute_pet_global_bbox(
                pet=pet,
                pose=pose,
                fw=fw,
                fh=fh,
                show_labels=show_labels,
                monitors=self.track.monitors,
            )
            is_dirty = True if per_pet_dirty is None else (idx < len(per_pet_dirty) and per_pet_dirty[idx])
            entries.append((pet.z_order, bbox, is_dirty))
        for ridx, rfx in enumerate(self.recall_fxs):
            pad_r = 76.0 * self.scale
            entries.append((-(ridx + 1), (rfx.gx - pad_r, rfx.gy - pad_r, rfx.gx + pad_r, rfx.gy + pad_r), True))
        for bidx, b in enumerate(self.berries):
            pad_b = 26.0 * self.scale
            entries.append((-(100 + bidx), (b.gx - pad_b, b.gy - pad_b, b.gx + pad_b, b.gy + pad_b), True))
        for eidx, egg in enumerate(self.eggs):
            pad_e = 36.0 * self.scale
            entries.append((-(200 + eidx), (egg.gx - pad_e, egg.gy - pad_e, egg.gx + pad_e, egg.gy + pad_e), True))
        if self.capture_attempt is not None:
            pad_c = 42.0 * self.scale
            ca = self.capture_attempt
            entries.append((-300, (ca.gx - pad_c, ca.gy - pad_c, ca.gx + pad_c, ca.gy + pad_c), True))
        return entries

    def _queue_draw_all(
        self,
        per_pet_dirty: list[bool] | None = None,
        force_full: bool = False,
    ) -> None:
        pet_entries = self._compute_all_pet_entries(per_pet_dirty=per_pet_dirty)
        for win in self.windows:
            win.queue_dirty_redraw(pet_entries, force_full=force_full)

    def _acquire_pack(self, entry: dict[str, Any]) -> SpritePack:
        entry_id = entry["id"]
        if entry_id not in self.pack_cache:
            self.pack_cache[entry_id] = SpritePack(entry, self.index.sprite_dir(entry))
        return self.pack_cache[entry_id]

    def purge_caches(self) -> dict[str, int]:
        """Explicitly purge scaled Cairo LRU cache and stale sprite packs (#94)."""
        cleared_scaled = self.scaled_cache.purge()
        active_ids = {p.pack.id for p in self.pets}
        stale = [k for k in self.pack_cache if k not in active_ids]
        for k in stale:
            del self.pack_cache[k]
        gc.collect()
        return {"cleared_scaled": cleared_scaled, "cleared_packs": len(stale)}

    def _prune_unused_packs(self) -> None:
        active_ids = {p.pack.id for p in self.pets}
        stale = [k for k in self.pack_cache if k not in active_ids]
        if stale:
            for k in stale:
                del self.pack_cache[k]
            self.scaled_cache.purge()
            gc.collect()

    def _spread_pets_across_track(self) -> None:
        if not self.pets:
            return
        if self.corner_guardians and self.track.segments:
            corners = compute_corner_positions(self.track)
            for i, pet in enumerate(self.pets):
                pet.s = corners[i % len(corners)]
                pet.corner_guardian = True
            return
        total = self.track.total_length if self.track.total_length > 100.0 else 1920.0
        n = len(self.pets)
        if self.track.closed:
            for i, pet in enumerate(self.pets):
                slot = (i + 0.5) / n
                jitter = random.uniform(-total / (n * 4.0), total / (n * 4.0)) if n > 1 else random.uniform(-total * 0.25, total * 0.25)
                pet.s = (slot * total + jitter) % total
        else:
            margin = max(64.0, 32.0 * self.scale)
            left_bound = min(total * 0.5, margin)
            right_bound = max(left_bound + 10.0, total - margin)
            usable = max(100.0, right_bound - left_bound)
            for i, pet in enumerate(self.pets):
                slot = (i + 0.5) / n
                jitter = random.uniform(-usable / (n * 4.0), usable / (n * 4.0)) if n > 1 else random.uniform(-usable * 0.25, usable * 0.25)
                pet.s = max(left_bound, min(right_bound, left_bound + slot * usable + jitter))

    def _random_s_on_track(self) -> float:
        total = self.track.total_length if self.track.total_length > 100.0 else 1920.0
        if self.track.closed:
            return random.uniform(0.0, total)
        margin = max(64.0, 32.0 * self.scale)
        left_bound = min(total * 0.5, margin)
        right_bound = max(left_bound + 10.0, total - margin)
        return random.uniform(left_bound, right_bound)

    def active_dedup_keys(self) -> set[tuple[int, str]]:
        return {get_dedup_key(p.pack.entry) for p in self.pets}

    def set_pets_from_entries(
        self,
        entries: list[dict[str, Any]],
        spread: bool = True,
        record_source: str = "spawn",
    ) -> None:
        for old_pet in self.pets:
            self._emit_recall_fx(old_pet)
        self.active_duel = None
        self.mini_battles.clear()
        self.chase_games.clear()
        new_pets: list[PokemonPet] = []
        accepted: list[dict[str, Any]] = []
        seen_keys: set[tuple[int, str]] = set()
        for entry in entries:
            dkey = get_dedup_key(entry)
            if dkey in seen_keys:
                continue
            seen_keys.add(dkey)
            new_pets.append(self._make_pet(entry, s=self._random_s_on_track(), spawn_fx=True))
            accepted.append(entry)
        self.pets = new_pets
        self._prune_unused_packs()
        if spread:
            self._spread_pets_across_track()
        if self.track.total_length > 1.0:
            for pet in self.pets:
                pet.sync_edge(self.track.pose_at(pet.s).edge)
        self._record_encounters(accepted, source=record_source)
        self._queue_draw_all(force_full=True)

    def add_pets_from_entries(self, entries: list[dict[str, Any]], record_source: str = "add") -> None:
        seen_keys = self.active_dedup_keys()
        accepted: list[dict[str, Any]] = []
        for entry in entries:
            dkey = get_dedup_key(entry)
            if dkey in seen_keys:
                continue
            seen_keys.add(dkey)
            self.pets.append(self._make_pet(entry, s=self._random_s_on_track(), spawn_fx=True))
            accepted.append(entry)
        if accepted:
            self._record_encounters(accepted, source=record_source)
            self._save_state()
            self._queue_draw_all()

    def remove_pets_matching(self, query: str) -> int:
        q = query.strip().lower()
        before = len(self.pets)
        if q in ("all", "*"):
            for p in self.pets:
                self._emit_recall_fx(p)
            self.pets.clear()
        else:
            resolved = self.index.resolve(query)
            target_id = resolved["id"] if resolved else None
            kept: list[PokemonPet] = []
            for p in self.pets:
                match = (
                    (target_id and p.pack.id == target_id)
                    or q == p.pack.display_name.lower()
                    or q == p.pack.entry["name"].lower()
                )
                if match:
                    self._emit_recall_fx(p)
                else:
                    kept.append(p)
            self.pets = kept
        removed = before - len(self.pets)
        if removed:
            self._prune_unused_packs()
            self._save_state()
            self._queue_draw_all()
        return removed

    def trigger_all_attacks(self) -> None:
        for pet in self.pets:
            pet.trigger_attack()
        self._queue_draw_all()

    def set_floor_only(self, floor_only: bool, save: bool = True) -> None:
        flag = bool(floor_only)
        if flag != self.floor_only:
            old_poses = [self.track.pose_at(p.s) for p in self.pets]
            self.floor_only = flag
            self.track = PerimeterTrack(self.track.monitors, floor_only=self.floor_only)
            reposition_pets_on_track(self.pets, old_poses, self.track, self.scale)
            self._queue_draw_all(force_full=True)
            LOG.info("Mode de marche modifié : %s", "sol" if self.floor_only else "périmètre")
        if save:
            self._save_state()

    def _cancel_shuffle_timer(self) -> None:
        if self._shuffle_source_id is not None:
            GLib.source_remove(self._shuffle_source_id)
            self._shuffle_source_id = None

    def _schedule_shuffle_timer(self) -> None:
        self._cancel_shuffle_timer()
        if self._closing or self.shuffle_minutes <= 0.0:
            self._shuffle_next_at = 0.0
            return
        interval_ms = max(100, int(round(self.shuffle_minutes * 60_000.0)))
        self._shuffle_next_at = time.monotonic() + (interval_ms / 1000.0)
        self._shuffle_source_id = GLib.timeout_add(interval_ms, self._on_shuffle_tick)

    def set_shuffle(self, minutes: float, save: bool = True) -> None:
        self._cancel_shuffle_timer()
        if not math.isfinite(minutes) or minutes <= 0.0:
            self.shuffle_minutes = 0.0
            LOG.info("Shuffle automatique désactivé.")
        else:
            self.shuffle_minutes = float(minutes)
            LOG.info("Shuffle automatique défini sur %g min.", self.shuffle_minutes)
            self._schedule_shuffle_timer()
        if save:
            self._save_state()

    def set_scale(self, new_scale: float, save: bool = True) -> None:
        self.scale = max(0.5, min(8.0, float(new_scale)))
        self._scale_explicit = True
        self.scaled_cache.purge()
        for pet in self.pets:
            old_mult = pet.base_speed / max(0.8, pet.scale * 0.75)
            pet.scale = self.scale
            pet.base_speed = old_mult * max(0.8, self.scale * 0.75)
        self._queue_draw_all(force_full=True)
        LOG.info("Échelle modifiée à chaud : %.2f", self.scale)
        if save:
            self._save_state()

    def set_opacity(self, opacity: float, save: bool = True) -> None:
        self.opacity = max(0.1, min(1.0, float(opacity)))
        self._queue_draw_all(force_full=True)
        LOG.info("Opacité modifiée à chaud : %.2f", self.opacity)
        if save:
            self._save_state()

    def set_tint(self, tint_str: str, save: bool = True) -> None:
        self.tint_str = (tint_str or "").strip()
        self.tint_rgb = parse_hex_tint(self.tint_str)
        self._queue_draw_all(force_full=True)
        LOG.info("Teinte modifiée : %s", self.tint_str or "aucune")
        if save:
            self._save_state()

    def show_labels(self, seconds: float = 4.0) -> None:
        dur = max(0.5, min(60.0, float(seconds)))
        self.labels_until = time.monotonic() + dur
        self._labels_were_active = True
        self._queue_draw_all(force_full=True)
        LOG.info("Étiquettes de noms affichées pour %.1f s.", dur)

    def set_speed_multiplier(self, mult: float, save: bool = True) -> None:
        self.speed_multiplier = max(0.1, min(5.0, float(mult)))
        for pet in self.pets:
            pet.speed_multiplier = self.speed_multiplier
        LOG.info("Multiplicateur de vitesse modifié à chaud : %.2fx", self.speed_multiplier)
        if save:
            self._save_state()

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        self._last_tick_time = time.monotonic()
        LOG.info("Overlay %s.", "en pause" if self.paused else "repris")
        self._save_state()
        self._queue_draw_all(force_full=True)

    def _on_shuffle_tick(self) -> bool:
        if self._closing or self.shuffle_minutes <= 0.0:
            self._shuffle_source_id = None
            return False
        if self.paused:
            return True
        count = len(self.pets)
        if count <= 0:
            return True
        black_keys, fav_keys = self._db_filter_keys()
        current_keys = self.active_dedup_keys() | black_keys
        entries = self.index.pick_random(
            count,
            complete_only=True,
            base_only=False,
            exclude_keys=current_keys,
            include_keys=fav_keys,
            shiny_rate=self._effective_shiny_rate(),
            gens=self.filter_gens,
            types=self._effective_random_types(),
            megas_only=self.megas_only,
            starters_only=self.starters_only,
            legendaries_only=self.legendaries_only,
            rarity_weights=self.rarity_weights,
        )
        if entries:
            self.set_pets_from_entries(entries, spread=True, record_source="shuffle")
            self._save_state()
            self._shuffle_next_at = time.monotonic() + self.shuffle_minutes * 60.0
            LOG.info(
                "Shuffle automatique (%g min) : %s",
                self.shuffle_minutes,
                ", ".join(e["display_name"] for e in entries),
            )
        return True

    def _shuffle_status(self) -> dict[str, Any]:
        rem = max(0.0, self._shuffle_next_at - time.monotonic()) if self.shuffle_minutes > 0.0 and self._shuffle_next_at > 0.0 else 0.0
        return {
            "active": self.shuffle_minutes > 0.0,
            "minutes": self.shuffle_minutes,
            "remaining_s": round(rem, 1),
        }

    def _save_state(self) -> None:
        payload = {
            "scale": self.scale,
            "layer": self.layer_name,
            "shuffle": self.shuffle_minutes,
            "shiny_rate": self.shiny_rate,
            "floor_only": self.floor_only,
            "speed_multiplier": self.speed_multiplier,
            "opacity": self.opacity,
            "tint": self.tint_str,
            "favorites_only": self.favorites_only,
            "paused": self.paused,
            "free_flight": self.free_flight,
            "real_scale": self.real_scale,
            "shiny_sound": self.shiny_sound,
            "shiny_notify": self.shiny_notify,
            "shadows": self.shadows,
            "pokeball_fx": self.pokeball_fx,
            "type_particles": self.type_particles,
            "mega_legendary_aura": self.mega_legendary_aura,
            "music_dance": self.music_dance,
            "cursor_reaction": self.cursor_reaction,
            "cursor_fade": self.cursor_fade,
            "auto_pause_fullscreen": self.auto_pause_fullscreen,
            "night_tint": self.night_tint,
            "day_night_cycle": self.day_night_cycle,
            "evolution_enabled": self.evolution_enabled,
            "wild_encounters": self.wild_encounters,
            "falling_berries": self.falling_berries,
            "walk_on_windows": self.walk_on_windows,
            "screen_jumps": self.screen_jumps,
            "ids": [p.pack.id for p in self.pets],
        }
        full_session = {
            **payload,
            "pets": [
                {
                    "id": p.pack.id,
                    "s": round(p.s, 2),
                    "facing": p.facing,
                    "state": p.state,
                    "is_shiny": p.is_shiny,
                }
                for p in self.pets
            ],
        }
        try:
            tmp = STATE_FILE.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, STATE_FILE)
        except OSError:
            pass
        if self.db is not None:
            try:
                self.db.save_session("last_state", payload)
                self.db.save_session("full_session", full_session)
            except Exception:
                pass

    def start_duel(self, target_a: str | None = None, target_b: str | None = None) -> dict[str, Any]:
        """Start Duel mode between two specified or active/random Pokémon (#14)."""
        fighters: list[PokemonPet] = []
        if target_a or target_b:
            entries: list[dict[str, Any]] = []
            seen: set[tuple[int, str]] = set()
            for t in (target_a, target_b):
                if t:
                    e = self.index.resolve(t)
                    if e and get_dedup_key(e) not in seen:
                        seen.add(get_dedup_key(e))
                        entries.append(e)
            if len(entries) < 2:
                entries.extend(
                    self.index.pick_random(
                        2 - len(entries),
                        complete_only=True,
                        exclude_keys=seen,
                        shiny_rate=self.shiny_rate,
                    )
                )
            if len(entries) < 2:
                return {"ok": False, "error": "Impossible de trouver 2 combattants pour le duel"}
            self.set_pets_from_entries(entries, spread=False, record_source="duel")
            fighters = self.pets[:2]
        else:
            if len(self.pets) < 2:
                need = 2 - len(self.pets)
                extra = self.index.pick_random(
                    need,
                    complete_only=True,
                    exclude_keys=self.active_dedup_keys(),
                    shiny_rate=self.shiny_rate,
                )
                self.add_pets_from_entries(extra, record_source="duel")
            if len(self.pets) < 2:
                return {"ok": False, "error": "Il faut au moins 2 Pokémon pour un duel"}
            fighters = self.pets[:2]

        a, b = fighters[0], fighters[1]
        # Place both on bottom edge facing each other
        a.free_body = None
        b.free_body = None
        base_s = min(self.track.total_length * 0.25, 420.0)
        sep = max(68.0, 44.0 * self.scale)
        a.s = base_s % max(1.0, self.track.total_length)
        b.s = (base_s + sep) % max(1.0, self.track.total_length)
        a.facing = 1
        b.facing = -1
        a.enter_idle()
        b.enter_idle()
        a.show_emotion("exclaim", duration=1.0)
        b.show_emotion("exclaim", duration=1.0)
        a.hp_ratio = 1.0
        b.hp_ratio = 1.0
        self.active_duel = ActiveDuel(pet_a=a, pet_b=b)
        self._queue_draw_all(force_full=True)
        LOG.info("Duel lancé : %s vs %s", a.pack.display_name, b.pack.display_name)
        return {
            "ok": True,
            "fighters": [a.pack.display_name, b.pack.display_name],
        }

    def _update_free_bodies(self, dt_s: float) -> list[bool]:
        """Step window walking (#1), parabolic jumps (#2), gravity falls (#3), and free flight (#4)."""
        return step_free_bodies(
            self.pets,
            dt_s,
            self.track,
            self.visible_windows,
            walk_on_windows=self.walk_on_windows,
            windows_floating_only=self.windows_floating_only,
            screen_jumps=self.screen_jumps,
            free_flight=self.free_flight,
            duel_active=self.active_duel is not None,
        )

    def drop_berry(self, name: str | None = None) -> dict[str, Any]:
        """Drop a pixel-art berry onto a monitor floor (#42)."""
        mon = random.choice(self.track.monitors) if self.track.monitors else None
        bname = name if name in BERRY_COLORS else random.choice(list(BERRY_COLORS.keys()))
        gx = float(random.randint(mon.x + 80, max(mon.x + 90, mon.x + mon.width - 80))) if mon else 600.0
        start_y = float(mon.y + 40) if mon else 60.0
        target_y = float(mon.y + mon.height) if mon else 1080.0
        berry = FallingBerry(name=bname, gx=gx, gy=start_y, target_y=target_y, color=BERRY_COLORS[bname])
        self.berries.append(berry)
        self._queue_draw_all(force_full=True)
        return {"ok": True, "berry": bname, "x": round(gx), "y": round(target_y)}

    def spawn_egg(self, hatch_seconds: float = 15.0) -> dict[str, Any]:
        """Spawn a trembling Pokémon Egg on the perimeter floor (#43)."""
        s = min(self.track.total_length * 0.25, 360.0) if self.track.total_length > 10.0 else 200.0
        pose = self.track.pose_at(s)
        egg = PokemonEgg(s=s, gx=pose.x, gy=pose.y, hatch_seconds=max(3.0, min(600.0, float(hatch_seconds))))
        self.eggs.append(egg)
        self._queue_draw_all(force_full=True)
        return {"ok": True, "hatch_seconds": egg.hatch_seconds}

    def trigger_mega_evolution(self, target: str | None = None) -> dict[str, Any]:
        """Temporarily Mega-Evolve a matching active Pokémon with rainbow flash (#41)."""
        candidates = self.pets
        if target:
            q = target.strip().lower()
            candidates = [
                p for p in self.pets
                if q in p.pack.display_name.lower()
                or q in str(p.pack.entry.get("name_fr") or "").lower()
                or q == p.nickname.lower()
            ]
        for idx, pet in enumerate(self.pets):
            if pet not in candidates:
                continue
            mega_entry = find_mega_form(pet.pack.entry, self.index)
            if mega_entry is None:
                continue
            orig_entry = pet.pack.entry
            new_pet = self._make_pet(mega_entry, s=pet.s, spawn_fx=False)
            new_pet.facing = pet.facing
            new_pet.nickname = pet.nickname
            new_pet.friendship_points = pet.friendship_points
            new_pet.mega_flash_s = 1.0
            new_pet.mega_revert_entry = orig_entry
            new_pet.mega_timer_s = 45.0
            new_pet.show_emotion("exclaim", duration=1.4)
            self.pets[idx] = new_pet
            self._record_encounters([mega_entry], source="mega")
            self._queue_draw_all(force_full=True)
            return {"ok": True, "mega": mega_entry["display_name"], "from": orig_entry["display_name"]}
        return {"ok": False, "error": "Aucun Pokémon actif éligible à une Méga-Évolution"}

    def spawn_wild_encounter(self) -> dict[str, Any]:
        """Spawn a wild Pokémon marked [SAUVAGE] that can be caught with `pokepet catch` (#37)."""
        picked = self.index.pick_random(
            1,
            complete_only=True,
            exclude_keys=self.active_dedup_keys(),
            shiny_rate=self._effective_shiny_rate(),
            rarity_weights=self.rarity_weights,
        )
        if not picked:
            return {"ok": False, "error": "Aucun Pokémon disponible pour une rencontre sauvage"}
        pet = self._make_pet(picked[0], s=self._random_s_on_track(), spawn_fx=True)
        pet.is_wild = True
        pet.show_emotion("exclaim", duration=1.8)
        self.pets.append(pet)
        self._record_encounters(picked, source="wild")
        self._queue_draw_all(force_full=True)
        return {"ok": True, "wild": picked[0]["display_name"], "is_shiny": pet.is_shiny}

    def trigger_catch(self) -> dict[str, Any]:
        """Throw a Poké Ball at an active wild Pokémon (or last active pet) and store in PC Box (#37/#38)."""
        target = next((p for p in self.pets if p.is_wild), None)
        if target is None and self.pets:
            target = self.pets[-1]
        if target is None:
            return {"ok": False, "error": "Aucun Pokémon à capturer"}
        pose = target.world_pose(self.track)
        self.capture_attempt = CaptureAttempt(
            target_pet=target,
            gx=pose.x,
            gy=pose.y,
            age=0.0,
            duration=1.45,
            caught=True,
        )
        target.show_emotion("exclaim", duration=1.0)
        self._queue_draw_all(force_full=True)
        return {"ok": True, "target": target.pack.display_name, "is_shiny": target.is_shiny}

    def start_team_rotation(self, team_ids: list[str], active_count: int = 2, interval_min: float = 3.0) -> dict[str, Any]:
        """Rotate active subset from a saved team every interval_min minutes (#35)."""
        self._cancel_team_rotation()
        if not team_ids:
            return {"ok": False, "error": "Équipe vide"}
        self._team_rotation_ids = list(team_ids)
        self._team_rotation_active = max(1, min(len(team_ids), int(active_count)))
        self._team_rotation_cursor = 0
        self._apply_team_rotation_slice()
        ms = max(1000, int(round(max(0.05, float(interval_min)) * 60_000.0)))
        self._team_rotation_source_id = GLib.timeout_add(ms, self._on_team_rotation_tick)
        return {"ok": True, "team_size": len(team_ids), "active": self._team_rotation_active, "interval": interval_min}

    def _cancel_team_rotation(self) -> None:
        if self._team_rotation_source_id is not None:
            GLib.source_remove(self._team_rotation_source_id)
            self._team_rotation_source_id = None

    def _apply_team_rotation_slice(self) -> None:
        if not self._team_rotation_ids:
            return
        n = len(self._team_rotation_ids)
        chosen: list[dict[str, Any]] = []
        for i in range(self._team_rotation_active):
            eid = self._team_rotation_ids[(self._team_rotation_cursor + i) % n]
            e = self.index.resolve(eid)
            if e:
                chosen.append(e)
        self._team_rotation_cursor = (self._team_rotation_cursor + self._team_rotation_active) % n
        if chosen:
            self.set_pets_from_entries(chosen, spread=True, record_source="team_rotate")

    def _on_team_rotation_tick(self) -> bool:
        if self._closing or not self._team_rotation_ids:
            self._team_rotation_source_id = None
            return False
        if not self.paused:
            self._apply_team_rotation_slice()
        return True

    def _update_rpg_elements(self, dt_s: float, now: float) -> bool:
        dirty = False
        # 1. Falling berries (#42)
        if self.berries:
            alive_b: list[FallingBerry] = []
            for b in self.berries:
                b.age += dt_s
                dirty = True
                if not b.landed:
                    b.vy += 680.0 * dt_s
                    b.gy += b.vy * dt_s
                    if b.gy >= b.target_y:
                        b.gy = b.target_y
                        b.landed = True
                eaten = False
                if b.landed and self.pets:
                    bs = snap_world_to_track_s(b.gx, b.gy, self.track)
                    for p in self.pets:
                        pose = p.world_pose(self.track)
                        if math.hypot(pose.x - b.gx, pose.y - b.gy) < 34.0 * max(1.0, self.scale * 0.5):
                            p.trigger_joy()
                            p.friendship_points = min(255, p.friendship_points + 5)
                            if self.db is not None:
                                try:
                                    self.db.update_friendship(dedup_key_str(p.pack.entry), add_points=5)
                                except Exception:
                                    pass
                            eaten = True
                            break
                        # Guide walking pet toward berry
                        if p.free_body is None and p.state in (PokemonPet.STATE_WALK, PokemonPet.STATE_IDLE):
                            delta = self.track.signed_distance(p.s, bs)
                            if abs(delta) < 600.0:
                                p.facing = 1 if delta >= 0 else -1
                                if p.state != PokemonPet.STATE_WALK:
                                    p.enter_walk(facing=p.facing, dash=True)
                if not eaten and b.age < b.max_age:
                    alive_b.append(b)
            self.berries = alive_b

        # 2. Trembling Pokémon Eggs (#43)
        if self.eggs:
            alive_e: list[PokemonEgg] = []
            for egg in self.eggs:
                egg.age += dt_s
                egg.wobble_phase += dt_s * (4.0 + egg.progress * 14.0)
                dirty = True
                if egg.age >= egg.hatch_seconds:
                    hatched = self.index.pick_random(
                        1,
                        complete_only=True,
                        exclude_keys=self.active_dedup_keys(),
                        shiny_rate=self._effective_shiny_rate(),
                    )
                    if hatched:
                        new_pet = self._make_pet(hatched[0], s=egg.s, spawn_fx=False)
                        new_pet.evolution_flash_s = 0.85
                        new_pet.trigger_joy()
                        self.pets.append(new_pet)
                        self._record_encounters(hatched, source="egg")
                        self._save_state()
                else:
                    alive_e.append(egg)
            self.eggs = alive_e

        # 3. Active capture attempt (#37/#38)
        if self.capture_attempt is not None:
            ca = self.capture_attempt
            ca.age += dt_s
            dirty = True
            if ca.age >= ca.duration:
                pet = ca.target_pet
                if self.db is not None and pet is not None:
                    try:
                        self.db.add_pc_pokemon(
                            pet.pack.entry,
                            nickname=pet.nickname,
                            ultra_shiny=pet.is_ultra_shiny,
                        )
                    except Exception:
                        pass
                if pet is not None and pet.is_wild and pet in self.pets:
                    self.pets.remove(pet)
                    self._prune_unused_packs()
                    self._save_state()
                elif pet is not None:
                    pet.trigger_joy()
                self.capture_attempt = None

        # 4. Mega revert timer (#41) & Time-on-screen Evolution (#32)
        for idx, p in enumerate(list(self.pets)):
            if p.mega_revert_entry is not None and p.mega_timer_s <= 0.0:
                rev = self._make_pet(p.mega_revert_entry, s=p.s, spawn_fx=False)
                rev.facing = p.facing
                rev.nickname = p.nickname
                rev.friendship_points = p.friendship_points
                rev.evolution_flash_s = 0.65
                self.pets[idx] = rev
                dirty = True
            elif self.evolution_enabled and not p.everstone and p.screen_time_s >= 300.0:
                nxt = find_next_evolution(p.pack.entry, self.index)
                if nxt is not None and get_dedup_key(nxt) not in self.active_dedup_keys():
                    evolved = self._make_pet(nxt, s=p.s, spawn_fx=False)
                    evolved.facing = p.facing
                    evolved.nickname = p.nickname
                    evolved.friendship_points = p.friendship_points
                    evolved.evolution_flash_s = 0.85
                    evolved.trigger_joy()
                    self.pets[idx] = evolved
                    self._record_encounters([nxt], source="evolution")
                    self._save_state()
                    dirty = True

        # 5. Periodic friendship flush (#36), optional wild encounter (#37) & passive falling berries (#42)
        if now >= self._friendship_flush_at:
            self._friendship_flush_at = now + 30.0
            if self.db is not None:
                for p in self.pets:
                    p.friendship_points = min(255, p.friendship_points + 1)
                    try:
                        self.db.update_friendship(dedup_key_str(p.pack.entry), add_points=1, add_seconds=30.0)
                    except Exception:
                        pass
        if self.wild_encounters and now >= self._wild_spawn_at:
            self._wild_spawn_at = now + random.uniform(120.0, 240.0)
            if not any(p.is_wild for p in self.pets):
                self.spawn_wild_encounter()
                dirty = True
        if self.falling_berries and now >= self._berry_spawn_at:
            self._berry_spawn_at = now + random.uniform(150.0, 300.0)
            if self.pets and not self.berries:
                self.drop_berry()
                dirty = True

        return dirty

    def _update_duel_and_games(self, dt_s: float) -> bool:
        dirty = False
        # Step standalone recall beams (#11)
        if self.recall_fxs:
            alive_r = []
            for rfx in self.recall_fxs:
                rfx.age += dt_s
                if rfx.age < rfx.duration:
                    alive_r.append(rfx)
            self.recall_fxs = alive_r
            dirty = True

        # Step chase/tag mini-games (#5)
        if self.chase_games:
            alive_c: list[ChaseGame] = []
            for cg in self.chase_games:
                if cg.chaser not in self.pets or cg.runner not in self.pets:
                    continue
                cg.time_left_s -= dt_s
                cg.chaser.dash_boost_s = 0.25
                cg.runner.dash_boost_s = 0.30
                cg.chaser.facing = cg.direction
                cg.runner.facing = cg.direction
                if cg.chaser.state != PokemonPet.STATE_WALK:
                    cg.chaser.enter_walk(facing=cg.direction, dash=True)
                if cg.runner.state != PokemonPet.STATE_WALK:
                    cg.runner.enter_walk(facing=cg.direction, dash=True)
                dirty = True
                if cg.time_left_s > 0.0:
                    alive_c.append(cg)
                else:
                    cg.chaser.show_emotion("heart", duration=1.4)
                    cg.runner.show_emotion("note", duration=1.4)
            self.chase_games = alive_c

        # Step choreographed mini-battles (#13)
        if self.mini_battles:
            alive_b: list[MiniBattle] = []
            for mb in self.mini_battles:
                if mb.pet_a not in self.pets or mb.pet_b not in self.pets:
                    continue
                mb.step_timer_s -= dt_s
                dirty = True
                if mb.step_timer_s <= 0.0:
                    attacker, defender = (mb.pet_a, mb.pet_b) if mb.turn % 2 == 0 else (mb.pet_b, mb.pet_a)
                    attacker.trigger_attack()
                    defender.trigger_hurt()
                    mb.turn += 1
                    mb.hits_remaining -= 1
                    mb.step_timer_s = 0.65
                if mb.hits_remaining > 0:
                    alive_b.append(mb)
                else:
                    mb.pet_a.enter_walk(facing=-1)
                    mb.pet_b.enter_walk(facing=1)
            self.mini_battles = alive_b

        # Step Active Duel (#14)
        duel = self.active_duel
        if duel is not None:
            if duel.pet_a not in self.pets or duel.pet_b not in self.pets:
                self.active_duel = None
                return dirty
            dirty = True
            duel.step_timer_s -= dt_s
            if duel.phase == "intro":
                if duel.step_timer_s <= 0.0:
                    duel.phase = "fight"
                    duel.step_timer_s = 0.25
            elif duel.phase == "fight":
                if duel.step_timer_s <= 0.0:
                    attacker, defender = (duel.pet_a, duel.pet_b) if duel.turn % 2 == 0 else (duel.pet_b, duel.pet_a)
                    dmg = random.uniform(24.0, 42.0)
                    attacker.trigger_attack()
                    defender.trigger_hurt()
                    if defender is duel.pet_b:
                        duel.hp_b = max(0.0, duel.hp_b - dmg)
                        duel.pet_b.hp_ratio = duel.hp_b / duel.max_hp
                    else:
                        duel.hp_a = max(0.0, duel.hp_a - dmg)
                        duel.pet_a.hp_ratio = duel.hp_a / duel.max_hp
                    duel.turn += 1
                    duel.step_timer_s = 0.85
                    if duel.hp_a <= 0.0 or duel.hp_b <= 0.0:
                        duel.phase = "ko"
                        duel.winner = duel.pet_a if duel.hp_b <= 0.0 else duel.pet_b
                        duel.loser = duel.pet_b if duel.hp_b <= 0.0 else duel.pet_a
                        duel.loser.trigger_faint()
                        duel.winner.show_emotion("heart", duration=2.0)
                        duel.step_timer_s = 1.6
            elif duel.phase == "ko":
                if duel.step_timer_s <= 0.0:
                    loser = duel.loser
                    winner = duel.winner
                    if winner is not None:
                        winner.hp_ratio = None
                    if loser is not None and loser in self.pets:
                        self._emit_recall_fx(loser)
                        loser_s = loser.s
                        idx_l = self.pets.index(loser)
                        challenger_entries = self.index.pick_random(
                            1,
                            complete_only=True,
                            exclude_keys=self.active_dedup_keys(),
                            shiny_rate=self.shiny_rate,
                        )
                        if challenger_entries:
                            new_pet = self._make_pet(challenger_entries[0], s=loser_s, spawn_fx=True)
                            new_pet.show_emotion("exclaim", duration=1.2)
                            self.pets[idx_l] = new_pet
                            self._record_encounters(challenger_entries, source="duel_challenger")
                            self._prune_unused_packs()
                            self._save_state()
                    self.active_duel = None
        return dirty

    def _handle_interactions(self) -> bool:
        if self.active_duel is not None or len(self.pets) < 2 or self.track.total_length <= 0.0:
            return False
        now = time.monotonic()
        interact_dist = max(48.0, 34.0 * self.scale)
        poses = [p.world_pose(self.track) for p in self.pets]
        triggered = False
        n = len(self.pets)
        for i in range(n):
            a = self.pets[i]
            if a.free_body is not None or a.state not in (PokemonPet.STATE_WALK, PokemonPet.STATE_IDLE):
                continue
            if now < a.interact_cooldown_until:
                continue
            pa = poses[i]
            for j in range(i + 1, n):
                b = self.pets[j]
                if b.free_body is not None or b.state not in (PokemonPet.STATE_WALK, PokemonPet.STATE_IDLE):
                    continue
                if now < b.interact_cooldown_until:
                    continue
                pb = poses[j]
                if pa.edge != pb.edge:
                    continue
                delta_s = self.track.signed_distance(a.s, b.s)
                if abs(delta_s) > interact_dist:
                    continue
                if math.hypot(pb.x - pa.x, pb.y - pa.y) > interact_dist * 1.25:
                    continue
                approaching = (
                    (delta_s >= 0.0 and a.facing == 1 and b.facing == -1)
                    or (delta_s < 0.0 and a.facing == -1 and b.facing == 1)
                )
                if not approaching:
                    continue
                cooldown = now + random.uniform(14.0, 24.0)
                a.interact_cooldown_until = cooldown
                b.interact_cooldown_until = cooldown
                # Red exclamation bubble before encounter (#7)
                a.show_emotion("exclaim", duration=1.0)
                b.show_emotion("exclaim", duration=1.0)
                if random.random() < 0.42:
                    # Tag / chase mini-game (#5)
                    direction = 1 if delta_s >= 0.0 else -1
                    a.enter_walk(facing=direction, dash=True)
                    b.enter_walk(facing=direction, dash=True)
                    self.chase_games.append(ChaseGame(chaser=a, runner=b, time_left_s=random.uniform(3.2, 5.2), direction=direction))
                else:
                    # Choreographed 2-3 hit mini-battle (#13)
                    a.facing = 1 if delta_s >= 0.0 else -1
                    b.facing = -a.facing
                    self.mini_battles.append(MiniBattle(pet_a=a, pet_b=b, hits_remaining=random.choice((2, 3)), turn=0, step_timer_s=0.35))
                triggered = True
                break
        return triggered

    def _on_tick(self) -> bool:
        if self._closing:
            return False
        now = time.monotonic()
        dt_s = min(0.1, max(0.001, now - self._last_tick_time))
        self._last_tick_time = now

        # Periodic stealth auto-check (#24)
        if self.stealth_mode == "auto" and now >= self._stealth_check_at:
            self._stealth_check_at = now + 3.0
            self._stealth_hidden = detect_screencast_active()
            self._sync_overlay_visibility()

        # Zero CPU rendering/physics while suspended (#60), hidden in fullscreen (#23) or stealth (#24)
        if self._suspend_paused or self._windows_hidden:
            return True

        pomo_ev = self.pomodoro.tick(dt_s)
        if pomo_ev == "break_start":
            self.trigger_celebrate()
        elif pomo_ev == "work_start":
            for p in self.pets:
                p.show_emotion("exclaim", duration=1.6)
            self._queue_draw_all(force_full=True)

        if self._poll_system_integrations(now):
            self._queue_draw_all(force_full=True)

        if self._discord_rpc is not None and now >= self._discord_next_at:
            self._discord_next_at = now + 15.0
            names = ", ".join((("✨ " if p.is_shiny else "") + p.pack.display_name) for p in self.pets[:3])
            self._discord_rpc.update_activity(details=f"Compagnons : {names or 'aucun'}", state=f"Hyprland ({len(self.track.monitors)} écrans)")

        if self._check_link_crossing(now):
            self._queue_draw_all(force_full=True)

        if self.paused or self.track.total_length <= 1.0 or not self.windows:
            if self._labels_were_active and now >= self.labels_until:
                self._labels_were_active = False
                self._queue_draw_all(force_full=True)
            return True

        self._refresh_windows_if_needed(now)

        dirty_flags: list[bool] = []
        any_dirty = False
        for pet in self.pets:
            d = pet.update(dt_s, self.track.total_length, closed=self.track.closed)
            if pet.free_body is None:
                pose = self.track.pose_at(pet.s)
                if pet.sync_edge(pose.edge):
                    d = True
            dirty_flags.append(d)
            if d:
                any_dirty = True

        fb_flags = self._update_free_bodies(dt_s)
        for i, f in enumerate(fb_flags):
            if f and i < len(dirty_flags):
                dirty_flags[i] = True
                any_dirty = True

        cur_flags = self._update_cursor_and_throws(dt_s, now)
        for i, f in enumerate(cur_flags):
            if f and i < len(dirty_flags):
                dirty_flags[i] = True
                any_dirty = True

        if self._update_duel_and_games(dt_s):
            any_dirty = True
            dirty_flags = [True] * len(self.pets)

        if self._update_rpg_elements(dt_s, now):
            any_dirty = True
            dirty_flags = [True] * len(self.pets)

        if self._handle_interactions():
            any_dirty = True
            dirty_flags = [True] * len(self.pets)

        labels_expired = self._labels_were_active and now >= self.labels_until
        if labels_expired:
            self._labels_were_active = False
            self._queue_draw_all(force_full=True)
            return True

        if any_dirty or self.debug_overlay:
            self._queue_draw_all(per_pet_dirty=dirty_flags)
        return True

    # --- IPC Socket & Signals ---

    def _setup_ipc_socket(self) -> None:
        sp = socket_path()
        if sp.exists():
            try:
                sp.unlink()
            except OSError:
                pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.setblocking(False)
        srv.bind(str(sp))
        os.chmod(sp, 0o600)
        srv.listen(8)
        self._server_sock = srv
        self._sock_watch_id = GLib.io_add_watch(
            srv.fileno(),
            GLib.IOCondition.IN,
            self._on_socket_accept,
        )
        try:
            pid_path().write_text(str(os.getpid()), encoding="utf-8")
        except OSError:
            pass

    def _on_socket_accept(self, _fd: int, _cond: GLib.IOCondition) -> bool:
        if self._server_sock is None:
            return False
        try:
            conn, _ = self._server_sock.accept()
        except OSError:
            return True

        with conn:
            conn.settimeout(1.0)
            try:
                raw = conn.recv(65536).decode("utf-8", errors="replace").strip()
                req = json.loads(raw) if raw else {}
            except Exception as exc:
                resp = {"ok": False, "error": f"Requête invalide: {exc}"}
            else:
                resp = self._handle_ipc_command(req)
            try:
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass
        return True

    def _resolve_entries_for_ipc(
        self,
        req: dict[str, Any],
        existing_keys: set[tuple[int, str]] | None = None,
        extra_exclude_keys: set[tuple[int, str]] | None = None,
        shiny_rate: float | None = None,
    ) -> tuple[list[dict[str, Any]], list[str], list[str]]:
        targets: list[str] = req.get("targets") or []
        count = int(req.get("count") or 0)
        use_random = bool(req.get("random"))
        rate = self.shiny_rate if shiny_rate is None else shiny_rate
        entries: list[dict[str, Any]] = []
        not_found: list[str] = []
        duplicates: list[str] = []
        seen_keys: set[tuple[int, str]] = set(existing_keys or ())

        for q in targets:
            found = self.index.resolve(str(q))
            if not found:
                not_found.append(str(q))
                continue
            dkey = get_dedup_key(found)
            if dkey in seen_keys:
                duplicates.append(found["display_name"])
                continue
            seen_keys.add(dkey)
            entries.append(found)

        black_keys, fav_keys = self._db_filter_keys()
        exclude_for_random = set(seen_keys) | black_keys
        if extra_exclude_keys:
            exclude_for_random.update(extra_exclude_keys)
        if req.get("favorites_only") is not None:
            if req["favorites_only"]:
                _, fav_keys = self._db_filter_keys()
            else:
                fav_keys = None

        gens_raw = req.get("gens")
        f_gens = {int(x) for x in gens_raw} if gens_raw else self.filter_gens
        types_raw = req.get("types")
        f_types = self._effective_random_types({str(x) for x in types_raw} if types_raw else None)
        f_megas = bool(req.get("megas", self.megas_only))
        f_starters = bool(req.get("starters", self.starters_only))
        f_legendaries = bool(req.get("legendaries", self.legendaries_only))
        f_rarity = bool(req.get("rarity_weights", self.rarity_weights))
        eff_rate = self._effective_shiny_rate(rate)

        if use_random or (not targets and count > 0):
            n = max(1, count or 1)
            picked = self.index.pick_random(
                n,
                complete_only=True,
                base_only=False,
                exclude_keys=exclude_for_random,
                include_keys=fav_keys,
                shiny_rate=eff_rate,
                gens=f_gens,
                types=f_types,
                megas_only=f_megas,
                starters_only=f_starters,
                legendaries_only=f_legendaries,
                rarity_weights=f_rarity,
            )
            entries.extend(picked)
        elif count > len(entries):
            picked = self.index.pick_random(
                count - len(entries),
                complete_only=True,
                base_only=False,
                exclude_keys=exclude_for_random,
                include_keys=fav_keys,
                shiny_rate=eff_rate,
                gens=f_gens,
                types=f_types,
                megas_only=f_megas,
                starters_only=f_starters,
                legendaries_only=f_legendaries,
                rarity_weights=f_rarity,
            )
            entries.extend(picked)
        return entries, not_found, duplicates

    def _parse_ipc_non_negative_float(self, raw: Any) -> float | None:
        try:
            num = float(raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(num) or num < 0.0:
            return None
        return num

    def _parse_ipc_shiny_rate(self, raw: Any) -> float | None:
        num = self._parse_ipc_non_negative_float(raw)
        if num is None or num > 1.0:
            return None
        return num

    def _handle_ipc_command(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = str(req.get("cmd") or "").lower()
        if cmd == "attack":
            self.trigger_all_attacks()
            return {"ok": True, "count": len(self.pets)}

        if cmd == "shuffle":
            minutes = self._parse_ipc_non_negative_float(req.get("minutes", 0.0))
            if minutes is None:
                return {"ok": False, "error": "Intervalle de shuffle invalide (nombre >= 0 attendu)"}
            self.set_shuffle(minutes, save=True)
            return {"ok": True, "shuffle": self._shuffle_status()}

        if cmd == "scale":
            val = self._parse_ipc_non_negative_float(req.get("scale"))
            if val is None or val < 0.5 or val > 8.0:
                return {"ok": False, "error": "Échelle invalide (0.5 à 8.0 attendu)"}
            self.set_scale(val, save=True)
            return {"ok": True, "scale": self.scale}

        if cmd == "speed":
            val = self._parse_ipc_non_negative_float(req.get("speed"))
            if val is None or val < 0.1 or val > 5.0:
                return {"ok": False, "error": "Vitesse invalide (0.1 à 5.0 attendu)"}
            self.set_speed_multiplier(val, save=True)
            return {"ok": True, "speed_multiplier": self.speed_multiplier}

        if cmd == "opacity":
            val = self._parse_ipc_non_negative_float(req.get("opacity"))
            if val is None or val < 0.1 or val > 1.0:
                return {"ok": False, "error": "Opacité invalide (0.1 à 1.0 attendu)"}
            self.set_opacity(val, save=True)
            return {"ok": True, "opacity": self.opacity}

        if cmd == "tint":
            tint_raw = str(req.get("tint") or "").strip()
            if tint_raw.lower() in ("off", "none", "clear"):
                tint_raw = ""
            elif tint_raw and parse_hex_tint(tint_raw) is None:
                return {"ok": False, "error": "Teinte invalide (format #rrggbb ou 'off' attendu)"}
            self.set_tint(tint_raw, save=True)
            return {"ok": True, "tint": self.tint_str}

        if cmd == "labels":
            val = self._parse_ipc_non_negative_float(req.get("seconds", 4.0))
            if val is None or val <= 0.0:
                val = 4.0
            self.show_labels(val)
            return {"ok": True, "seconds": val}

        if cmd == "purge":
            stats = self.purge_caches()
            return {"ok": True, **stats}

        if cmd == "duel":
            return self.start_duel(req.get("poke1"), req.get("poke2"))

        if cmd == "windows":
            self.walk_on_windows = bool(req.get("enabled", not self.walk_on_windows))
            if "floating_only" in req and req["floating_only"] is not None:
                self.windows_floating_only = bool(req["floating_only"])
            self._win_dirty = True
            if not self.walk_on_windows:
                self.visible_windows = []
                for p in self.pets:
                    if p.free_body is not None and p.free_body.mode in ("window", "air"):
                        p.s = snap_world_to_track_s(p.free_body.gx, p.free_body.gy, self.track)
                        p.free_body = None
                        p.enter_walk(facing=p.facing)
                self._queue_draw_all(force_full=True)
            return {
                "ok": True,
                "walk_on_windows": self.walk_on_windows,
                "windows_floating_only": self.windows_floating_only,
            }

        if cmd == "free_flight":
            self.free_flight = bool(req.get("enabled", not self.free_flight))
            return {"ok": True, "free_flight": self.free_flight}

        if cmd == "real_scale":
            self.real_scale = bool(req.get("enabled", not self.real_scale))
            for p in self.pets:
                p.real_scale_enabled = self.real_scale
            self._queue_draw_all(force_full=True)
            return {"ok": True, "real_scale": self.real_scale}

        if cmd == "follow":
            mode = req.get("enabled")
            self.follow_mode = (not self.follow_mode) if mode is None else bool(mode)
            return {"ok": True, "follow_mode": self.follow_mode}

        if cmd == "pet":
            if req.get("instant"):
                self.trigger_caress_all()
                return {"ok": True, "mode": "instant"}
            dur = float(req.get("duration") or 5.0)
            self.enter_interactive_mode("pet", duration_s=dur)
            self.trigger_caress_all()
            return {"ok": True, "mode": "pet", "duration": dur}

        if cmd == "grab":
            dur = float(req.get("duration") or 5.0)
            self.enter_interactive_mode("grab", duration_s=dur)
            return {"ok": True, "mode": "grab", "duration": dur}

        if cmd == "activity":
            intensity = float(req.get("intensity") or 1.0)
            self.trigger_activity_reaction(intensity=intensity)
            return {"ok": True, "intensity": intensity}

        if cmd == "stealth":
            mode = str(req.get("mode") or ("off" if self.stealth_mode != "off" else "on"))
            res = self.set_stealth_mode(mode)
            return {"ok": True, "stealth_mode": res, "hidden": self._windows_hidden}

        if cmd == "zen":
            mode = req.get("enabled")
            res = self.set_zen_mode((not self.zen_mode) if mode is None else bool(mode))
            return {"ok": True, "zen_mode": res, "opacity": self.opacity, "speed_multiplier": self.speed_multiplier}

        if cmd == "corners":
            self.corner_guardians = bool(req.get("enabled", not self.corner_guardians))
            for p in self.pets:
                p.corner_guardian = self.corner_guardians
            if self.corner_guardians:
                self._spread_pets_across_track()
            self._queue_draw_all(force_full=True)
            return {"ok": True, "corner_guardians": self.corner_guardians}

        if cmd == "berry":
            return self.drop_berry(req.get("name"))

        if cmd == "egg":
            return self.spawn_egg(float(req.get("seconds") or 15.0))

        if cmd == "mega":
            return self.trigger_mega_evolution(req.get("target"))

        if cmd == "wild":
            return self.spawn_wild_encounter()

        if cmd == "catch":
            return self.trigger_catch()

        if cmd == "team_rotate":
            return self.start_team_rotation(
                req.get("ids") or [],
                active_count=int(req.get("active") or 2),
                interval_min=float(req.get("interval") or 3.0),
            )

        if cmd == "everstone":
            target = str(req.get("target") or "").strip().lower()
            toggled: list[str] = []
            for p in self.pets:
                if not target or target in p.pack.display_name.lower() or target in str(p.pack.entry.get("name_fr") or "").lower():
                    p.everstone = not p.everstone if req.get("enabled") is None else bool(req.get("enabled"))
                    if self.db is not None:
                        self.db.update_friendship(dedup_key_str(p.pack.entry), everstone=p.everstone)
                    toggled.append(f"{p.pack.display_name} ({'ON' if p.everstone else 'OFF'})")
            return {"ok": bool(toggled), "updated": toggled, "error": "Aucun Pokémon correspondant"}

        if cmd == "nickname":
            target = str(req.get("target") or "").strip().lower()
            nick = str(req.get("nickname") or "").strip()
            for p in self.pets:
                if (
                    target in p.pack.display_name.lower()
                    or target in str(p.pack.entry.get("name_fr") or "").lower()
                    or target == p.pack.id.lower()
                ):
                    p.nickname = nick
                    if self.db is not None:
                        self.db.update_friendship(dedup_key_str(p.pack.entry), nickname=nick)
                    self._queue_draw_all(force_full=True)
                    return {"ok": True, "target": p.pack.display_name, "nickname": nick}
            return {"ok": False, "error": f"Pokémon actif introuvable : {target}"}

        if cmd == "celebrate":
            self.trigger_celebrate()
            return {"ok": True}

        if cmd == "fail":
            self.trigger_fail()
            return {"ok": True}

        if cmd == "pomo":
            action = str(req.get("action") or "start").lower()
            if action == "stop":
                self.pomodoro.stop()
                return {"ok": True, "pomodoro": self.pomodoro.to_dict()}
            work_m = float(req.get("work_min") or 25.0)
            break_m = float(req.get("break_min") or 5.0)
            self.pomodoro.start(work_min=work_m, break_min=break_m)
            for p in self.pets:
                p.show_emotion("exclaim", duration=1.2)
            self._queue_draw_all(force_full=True)
            return {"ok": True, "pomodoro": self.pomodoro.to_dict()}

        if cmd == "web":
            action = str(req.get("action") or "start").lower()
            if action == "stop":
                return self.stop_web_server()
            host = str(req.get("host") or self.config.web_host)
            port = int(req.get("port") or self.config.web_port)
            return self.start_web_server(host=host, port=port)

        if cmd == "link":
            action = str(req.get("action") or "status").lower()
            if action == "stop":
                return self.stop_link_server()
            if action == "start":
                return self.start_link_server(
                    host=str(req.get("host") or self.config.link_host),
                    port=int(req.get("port") or self.config.link_port),
                    secret=str(req.get("secret") if req.get("secret") is not None else self.config.link_secret),
                    peer=str(req.get("peer") if req.get("peer") is not None else self.config.link_peer),
                    edge=str(req.get("edge") or self.config.link_edge),
                )
            if action == "send":
                peer = str(req.get("peer") or self._link_peer)
                if not peer or not self.pets:
                    return {"ok": False, "error": "Pair non configuré ou aucun Pokémon actif"}
                pet = self.pets[0]
                ok = send_pet_to_peer(
                    peer,
                    str(req.get("secret") if req.get("secret") is not None else self._link_secret),
                    {"entry_id": pet.pack.id, "nickname": pet.nickname, "is_shiny": pet.is_shiny, "facing": pet.facing},
                )
                if ok:
                    self._emit_recall_fx(pet)
                    self.pets.remove(pet)
                    self._prune_unused_packs()
                    self._save_state()
                    self._queue_draw_all(force_full=True)
                return {"ok": ok, "sent": pet.pack.display_name, "peer": peer}
            return {
                "ok": True,
                "active": self._link_server is not None,
                "port": self._link_server.bound_port if self._link_server else 0,
                "peer": self._link_peer,
                "edge": self._link_edge,
            }

        if cmd == "pause":
            self.set_paused(True)
            return {"ok": True, "paused": True}

        if cmd == "resume":
            self.set_paused(False)
            return {"ok": True, "paused": False}

        if cmd == "debug_overlay":
            enabled = bool(req.get("enabled", not self.debug_overlay))
            self.debug_overlay = enabled
            if enabled:
                self.debug_windows = query_hyprland_clients(active_workspaces_only=True)
                self._debug_win_refresh_at = time.monotonic() + 1.0
            self._queue_draw_all(force_full=True)
            return {"ok": True, "debug_overlay": self.debug_overlay}

        if cmd == "metrics":
            cached_surfaces = sum(pack.total_cached_surfaces() for pack in self.pack_cache.values())
            redraw_calls = sum(w.redraw_area_calls for w in self.windows)
            return {
                "ok": True,
                "pid": os.getpid(),
                "uptime_s": round(time.monotonic() - self._start_monotonic, 3),
                "redraw_area_calls": redraw_calls,
                "cached_surfaces": cached_surfaces + len(self.scaled_cache),
                "scaled_cache_size": len(self.scaled_cache),
                "cached_packs": len(self.pack_cache),
                "active_pets": len(self.pets),
                "windows": len(self.windows),
            }

        if cmd == "add":
            entries, not_found, duplicates = self._resolve_entries_for_ipc(
                req,
                existing_keys=self.active_dedup_keys(),
            )
            if not entries:
                if duplicates:
                    err = f"Refusé (doublon de forme déjà affiché) : {', '.join(duplicates)}"
                else:
                    err = "Aucun Pokémon trouvé"
                return {
                    "ok": False,
                    "error": err,
                    "not_found": not_found,
                    "duplicates": duplicates,
                }
            self.add_pets_from_entries(entries, record_source="add")
            return {
                "ok": True,
                "added": [e["display_name"] for e in entries],
                "procedural_walk": [
                    e["display_name"] for e in entries if not entry_has_real_walk(e)
                ],
                "not_found": not_found,
                "duplicates": duplicates,
                "active": [p.pack.display_name for p in self.pets],
            }

        if cmd == "remove":
            target = str(req.get("target") or "")
            removed = self.remove_pets_matching(target)
            return {"ok": True, "removed": removed, "active": [p.pack.display_name for p in self.pets]}

        if cmd == "replace":
            if "scale" in req and req["scale"] is not None:
                self.scale = max(1.0, min(8.0, float(req["scale"])))
            shuffle_minutes: float | None = None
            if "shuffle" in req and req["shuffle"] is not None:
                shuffle_minutes = self._parse_ipc_non_negative_float(req["shuffle"])
                if shuffle_minutes is None:
                    return {"ok": False, "error": "Intervalle de shuffle invalide (nombre >= 0 attendu)"}
            new_shiny_rate: float | None = None
            if "shiny_rate" in req and req["shiny_rate"] is not None:
                new_shiny_rate = self._parse_ipc_shiny_rate(req["shiny_rate"])
                if new_shiny_rate is None:
                    return {"ok": False, "error": "Taux shiny invalide (nombre entre 0.0 et 1.0 attendu)"}
            if "floor_only" in req and req["floor_only"] is not None:
                self.set_floor_only(bool(req["floor_only"]), save=False)
            if "debug_overlay" in req and req["debug_overlay"] is not None:
                self.debug_overlay = bool(req["debug_overlay"])
            if "opacity" in req and req["opacity"] is not None:
                op = self._parse_ipc_non_negative_float(req["opacity"])
                if op is not None and 0.1 <= op <= 1.0:
                    self.opacity = op
            if "tint" in req and req["tint"] is not None:
                t_raw = str(req["tint"]).strip()
                self.tint_str = "" if t_raw.lower() in ("off", "none") else t_raw
                self.tint_rgb = parse_hex_tint(self.tint_str)
            for toggle_key in (
                "free_flight",
                "real_scale",
                "shiny_sound",
                "shiny_notify",
                "shadows",
                "pokeball_fx",
                "type_particles",
                "mega_legendary_aura",
                "music_dance",
                "cursor_reaction",
                "cursor_fade",
                "auto_pause_fullscreen",
                "night_tint",
                "day_night_cycle",
                "evolution_enabled",
                "wild_encounters",
                "falling_berries",
                "walk_on_windows",
                "screen_jumps",
            ):
                if toggle_key in req and req[toggle_key] is not None:
                    setattr(self, toggle_key, bool(req[toggle_key]))
            if "walk_on_windows" in req and req["walk_on_windows"] is not None:
                self._win_dirty = True
                if not self.walk_on_windows:
                    self.visible_windows = []

            effective_rate = self.shiny_rate if new_shiny_rate is None else new_shiny_rate
            extra_exclude_keys = self.active_dedup_keys() if req.get("random") and not req.get("targets") else None
            entries, not_found, duplicates = self._resolve_entries_for_ipc(
                req,
                extra_exclude_keys=extra_exclude_keys,
                shiny_rate=effective_rate,
            )
            if not entries:
                return {
                    "ok": False,
                    "error": "Aucun Pokémon trouvé",
                    "not_found": not_found,
                    "duplicates": duplicates,
                }
            if new_shiny_rate is not None:
                self.shiny_rate = new_shiny_rate
            self.set_pets_from_entries(entries, spread=True, record_source="replace")
            if shuffle_minutes is not None:
                self.set_shuffle(shuffle_minutes, save=False)
            self._save_state()
            return {
                "ok": True,
                "active": [p.pack.display_name for p in self.pets],
                "procedural_walk": [
                    e["display_name"] for e in entries if not entry_has_real_walk(e)
                ],
                "not_found": not_found,
                "duplicates": duplicates,
                "shuffle": self._shuffle_status(),
                "shiny_rate": self.shiny_rate,
                "floor_only": self.floor_only,
                "debug_overlay": self.debug_overlay,
            }

        if cmd == "status":
            pets_status: list[dict[str, Any]] = []
            for p in self.pets:
                pose = p.world_pose(self.track)
                mon = self.track.monitor_for_pose(pose)
                pets_status.append(
                    {
                        "id": p.pack.id,
                        "name": p.pack.display_name,
                        "name_fr": p.pack.entry.get("display_name_fr", p.pack.display_name),
                        "bilingual_name": format_bilingual_name(p.pack.entry),
                        "nickname": p.nickname,
                        "is_shiny": p.is_shiny,
                        "is_ultra_shiny": p.is_ultra_shiny,
                        "is_wild": p.is_wild,
                        "friendship": p.friendship_points,
                        "everstone": p.everstone,
                        "sparkles": len(p.sparkles),
                        "state": p.state,
                        "anim": p.current_anim_name,
                        "x": round(pose.x, 1),
                        "y": round(pose.y, 1),
                        "edge": pose.edge,
                        "edge_fr": (p.free_body.mode if p.free_body is not None else EDGE_LABELS_FR.get(pose.edge, pose.edge.lower())),
                        "free_body": p.free_body.mode if p.free_body is not None else None,
                        "monitor": mon.name if mon is not None else None,
                    }
                )
            return {
                "ok": True,
                "pid": os.getpid(),
                "scale": self.scale,
                "speed_multiplier": self.speed_multiplier,
                "opacity": self.opacity,
                "tint": self.tint_str,
                "scaled_cache_size": len(self.scaled_cache),
                "walk_on_windows": self.walk_on_windows,
                "windows_floating_only": self.windows_floating_only,
                "screen_jumps": self.screen_jumps,
                "free_flight": self.free_flight,
                "real_scale": self.real_scale,
                "shiny_sound": self.shiny_sound,
                "shiny_notify": self.shiny_notify,
                "shadows": self.shadows,
                "pokeball_fx": self.pokeball_fx,
                "type_particles": self.type_particles,
                "mega_legendary_aura": self.mega_legendary_aura,
                "music_dance": self.music_dance,
                "cursor_reaction": self.cursor_reaction,
                "cursor_fade": self.cursor_fade,
                "auto_pause_fullscreen": self.auto_pause_fullscreen,
                "night_tint": self.night_tint,
                "day_night_cycle": self.day_night_cycle,
                "evolution_enabled": self.evolution_enabled,
                "wild_encounters": self.wild_encounters,
                "falling_berries": self.falling_berries,
                "duel_active": self.active_duel is not None,
                "follow_mode": self.follow_mode,
                "stealth_mode": self.stealth_mode,
                "zen_mode": self.zen_mode,
                "corner_guardians": self.corner_guardians,
                "fullscreen_paused": self._fullscreen_hidden,
                "eco_mode": self._eco_mode_active,
                "pomodoro": self.pomodoro.to_dict(),
                "paused": self.paused,
                "layer": self.layer_name,
                "mode": "sol" if self.floor_only else "périmètre",
                "floor_only": self.floor_only,
                "debug_overlay": self.debug_overlay,
                "favorites_only": self.favorites_only,
                "shiny_rate": self.shiny_rate,
                "shuffle": self._shuffle_status(),
                "monitor_count": len(self.track.monitors),
                "monitor_signature": self.track.signature(),
                "perimeter_length": int(round(self.track.total_length)),
                "total_width": int(round(sum(m.width for m in self.track.monitors))),
                "monitors": [
                    {
                        "name": m.name,
                        "x": m.x,
                        "y": m.y,
                        "width": m.width,
                        "height": m.height,
                    }
                    for m in self.track.monitors
                ],
                "pets": pets_status,
            }

        if cmd == "stop":
            GLib.idle_add(self.shutdown)
            return {"ok": True}

        return {"ok": False, "error": f"Commande inconnue: {cmd}"}

    def _setup_signals(self) -> None:
        add_sig = GLibUnix.signal_add if GLibUnix is not None else GLib.unix_signal_add
        add_sig(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._on_sigusr1)
        add_sig(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_terminate)
        add_sig(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._on_terminate)

    def _on_sigusr1(self) -> bool:
        self.trigger_all_attacks()
        return True

    def _on_terminate(self) -> bool:
        self.shutdown()
        return False

    def start(self) -> None:
        self._started = True
        for win in self.windows:
            win.show_all()
            win.apply_click_through()
        self._queue_draw_all(force_full=True)
        self._last_tick_time = time.monotonic()
        self._tick_source_id = GLib.timeout_add(TICK_MS, self._on_tick)
        self._schedule_shuffle_timer()
        Gtk.main()

    def shutdown(self) -> bool:
        if self._closing:
            return False
        self._closing = True
        self._save_state()
        self._cancel_hotplug_timer()
        self._cancel_shuffle_timer()
        self._cancel_team_rotation()
        if self._hypr_listener is not None:
            self._hypr_listener.stop()
            self._hypr_listener = None
        if self._logind_watcher is not None:
            self._logind_watcher.stop()
            self._logind_watcher = None
        if self._dbus_notif_watcher is not None:
            self._dbus_notif_watcher.stop()
            self._dbus_notif_watcher = None
        if self._webhook_server is not None:
            self._webhook_server.stop()
            self._webhook_server = None
        if self._mqtt_bridge is not None:
            self._mqtt_bridge.stop()
            self._mqtt_bridge = None
        if self._web_server is not None:
            self._web_server.stop()
            self._web_server = None
        if self._link_server is not None:
            self._link_server.stop()
            self._link_server = None
        if self._discord_rpc is not None:
            self._discord_rpc.close()
            self._discord_rpc = None
        if self._tick_source_id is not None:
            GLib.source_remove(self._tick_source_id)
            self._tick_source_id = None
        if self._sock_watch_id is not None:
            GLib.source_remove(self._sock_watch_id)
            self._sock_watch_id = None
        if self._display is not None:
            for hid in self._display_handler_ids:
                try:
                    self._display.disconnect(hid)
                except Exception:
                    pass
            self._display_handler_ids.clear()
        for win in self.windows:
            try:
                win._last_pet_rects.clear()
            except Exception:
                pass
        self._destroy_windows()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self.db is not None:
            self.db.close()
            self.db = None
        for p in (socket_path(), pid_path()):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        Gtk.main_quit()
        return False


def _non_negative_float(value: str) -> float:
    try:
        num = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Nombre invalide : {value}") from exc
    if not math.isfinite(num) or num < 0.0:
        raise argparse.ArgumentTypeError("L'intervalle doit être un nombre >= 0")
    return num


def _shiny_rate_float(value: str) -> float:
    try:
        num = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Nombre invalide : {value}") from exc
    if not math.isfinite(num) or num < 0.0 or num > 1.0:
        raise argparse.ArgumentTypeError("Le taux shiny doit être compris entre 0.0 et 1.0")
    return num


def parse_args(argv: list[str], cfg: PokepetConfig | None = None) -> argparse.Namespace:
    c = cfg or load_config(create_if_missing=False)
    parser = argparse.ArgumentParser(description="Pokepet Wayland overlay engine")
    parser.add_argument("pokemon", nargs="*", help="Noms ou numéros Pokédex des Pokémon à afficher")
    parser.add_argument("--count", "-n", type=int, default=0, help="Nombre de Pokémon à afficher (complète aléatoirement)")
    parser.add_argument("--scale", "-s", type=float, default=c.scale, help="Facteur d'échelle pixel-art")
    parser.add_argument("--layer", choices=["overlay", "top"], default=c.layer, help="Couche Layer Shell")
    parser.add_argument(
        "--shuffle",
        type=_non_negative_float,
        default=c.shuffle_minutes,
        metavar="MINUTES",
        help="Intervalle de rotation automatique en minutes (décimaux acceptés, 0 = désactivé)",
    )
    parser.add_argument(
        "--shiny-rate",
        type=_shiny_rate_float,
        default=c.shiny_rate,
        metavar="RATE",
        help="Probabilité de variante shiny sur les tirages aléatoires (0.0 à 1.0)",
    )
    parser.add_argument(
        "--floor-only",
        action="store_true",
        default=c.floor_only,
        help="Limiter la marche au sol uniquement (désactive le tour complet du périmètre)",
    )
    parser.add_argument(
        "--debug-overlay",
        action="store_true",
        default=c.debug_overlay,
        help="Afficher le tracé du périmètre, les zones sales et les vecteurs de direction",
    )
    parser.add_argument(
        "--favorites-only",
        action="store_true",
        default=False,
        help="Restreindre les tirages aléatoires aux favoris",
    )
    parser.add_argument(
        "--speed",
        type=_non_negative_float,
        default=c.speed_multiplier,
        help="Multiplicateur de vitesse (défaut: 1.0)",
    )
    parser.add_argument(
        "--opacity",
        type=_non_negative_float,
        default=c.opacity,
        help="Opacité globale (0.1 à 1.0)",
    )
    parser.add_argument(
        "--tint",
        type=str,
        default=c.tint,
        help="Teinte couleur hex (#rrggbb) optionnelle",
    )
    parser.add_argument(
        "--windows",
        action=argparse.BooleanOptionalAction,
        default=c.walk_on_windows,
        help="Autoriser la marche/les sauts sur les fenêtres flottantes visibles (ignore le tiling par défaut)",
    )
    parser.add_argument(
        "--screen-jumps",
        action=argparse.BooleanOptionalAction,
        default=c.screen_jumps,
        help="Autoriser les sauts/chutes traversant le milieu de l'écran (ex. lâcher le plafond)",
    )
    parser.add_argument(
        "--free-flight",
        action=argparse.BooleanOptionalAction,
        default=c.free_flight,
        help="Autoriser le vol libre sinusoïdal pour les Pokémon Vol/lévitants",
    )
    parser.add_argument(
        "--real-scale",
        action=argparse.BooleanOptionalAction,
        default=c.real_scale,
        help="Moduler la taille de chaque Pokémon selon sa taille Pokédex",
    )
    parser.add_argument(
        "--sound",
        dest="shiny_sound",
        action=argparse.BooleanOptionalAction,
        default=c.shiny_sound,
        help="Activer le son rétro 8-bit à l'apparition d'un shiny",
    )
    parser.add_argument(
        "--shiny-notify",
        action=argparse.BooleanOptionalAction,
        default=c.shiny_notify,
        help="Notification bureau à l'apparition d'un shiny",
    )
    parser.add_argument(
        "--shadows",
        action=argparse.BooleanOptionalAction,
        default=c.shadows,
        help="Afficher les ombres portées natives *-Shadow.png",
    )
    parser.add_argument(
        "--pokeball",
        dest="pokeball_fx",
        action=argparse.BooleanOptionalAction,
        default=c.pokeball_fx,
        help="Animations d'apparition/rappel en Poké Ball",
    )
    parser.add_argument(
        "--particles",
        dest="type_particles",
        action=argparse.BooleanOptionalAction,
        default=c.type_particles,
        help="Micro-particules élémentaires d'ambiance",
    )
    parser.add_argument(
        "--aura",
        dest="mega_legendary_aura",
        action=argparse.BooleanOptionalAction,
        default=c.mega_legendary_aura,
        help="Aura subtile sur les Méga-Évolutions et Légendaires",
    )
    parser.add_argument(
        "--music",
        dest="music_dance",
        action=argparse.BooleanOptionalAction,
        default=c.music_dance,
        help="Danse sur la musique via playerctl/MPRIS",
    )
    parser.add_argument(
        "--corners",
        action="store_true",
        default=False,
        help="Mode gardiens d'angles (Pokémon sédentaires dans les coins)",
    )
    parser.add_argument(
        "--cursor-react",
        "--cursor-reaction",
        dest="cursor_reaction",
        action=argparse.BooleanOptionalAction,
        default=c.cursor_reaction,
        help="Activer la réaction et l'esquive du curseur (100%% click-through)",
    )
    parser.add_argument(
        "--cursor-fade",
        action=argparse.BooleanOptionalAction,
        default=c.cursor_fade,
        help="Réduire l'opacité à ~25%% quand la souris est à moins de 60 px",
    )
    parser.add_argument(
        "--fullscreen-pause",
        dest="auto_pause_fullscreen",
        action=argparse.BooleanOptionalAction,
        default=c.auto_pause_fullscreen,
        help="Pause automatique 0%% CPU lorsqu'une fenêtre est plein écran",
    )
    parser.add_argument(
        "--night-tint",
        action=argparse.BooleanOptionalAction,
        default=c.night_tint,
        help="Teinte nocturne douce automatique après 23h",
    )
    parser.add_argument(
        "--day-night",
        dest="day_night_cycle",
        action=argparse.BooleanOptionalAction,
        default=c.day_night_cycle,
        help="Rythme jour/nuit (bonus de sommeil modéré la nuit)",
    )
    parser.add_argument(
        "--evolutions",
        dest="evolution_enabled",
        action=argparse.BooleanOptionalAction,
        default=c.evolution_enabled,
        help="Évolutions progressives dans le temps passé à l'écran",
    )
    parser.add_argument(
        "--wild",
        dest="wild_encounters",
        action=argparse.BooleanOptionalAction,
        default=c.wild_encounters,
        help="Rencontres sauvages capturables",
    )
    parser.add_argument(
        "--berries",
        dest="falling_berries",
        action=argparse.BooleanOptionalAction,
        default=c.falling_berries,
        help="Baies pixel-art qui tombent périodiquement",
    )
    parser.add_argument("--gen", type=str, default="", help="Filtrer par générations (ex: 1,2,3)")
    parser.add_argument("--type", dest="poke_type", type=str, default="", help="Filtrer par types (ex: feu,eau)")
    parser.add_argument("--megas", action="store_true", default=False, help="Uniquement les Méga-Évolutions")
    parser.add_argument("--starters", action="store_true", default=False, help="Uniquement les starters")
    parser.add_argument("--legendaries", action="store_true", default=False, help="Uniquement Légendaires/Fabuleux")
    parser.add_argument("--rarity-weights", action="store_true", default=c.rarity_weights, help="Pondérer rareté Légendaires/Méga")
    parser.add_argument("--weather", action="store_true", default=c.weather_enabled, help="Biaiser le tirage selon la météo locale")
    parser.add_argument(
        "--restore",
        action="store_true",
        default=False,
        help="Restaurer exactement la dernière session sauvegardée",
    )
    parser.add_argument("--debug", action="store_true", help="Activer les logs détaillés")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    cfg = load_config(create_if_missing=True)
    raw_argv = sys.argv[1:] if argv is None else argv
    scale_explicit = any(a in ("--scale", "-s") or a.startswith("--scale=") for a in raw_argv)
    args = parse_args(raw_argv, cfg=cfg)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        index = PokemonIndex()
    except FileNotFoundError as exc:
        LOG.error("%s", exc)
        return 1

    db: PokepetDB | None = None
    try:
        db = PokepetDB()
    except Exception as exc:
        LOG.warning("Impossible d'initialiser SQLite (%s), poursuite sans DB.", exc)

    restore_session: dict[str, Any] | None = None
    if args.restore and db is not None:
        restore_session = db.load_session("full_session")
        if restore_session:
            if not scale_explicit and "scale" in restore_session:
                args.scale = float(restore_session["scale"])
            if "shuffle" in restore_session and args.shuffle == cfg.shuffle_minutes:
                args.shuffle = float(restore_session["shuffle"])
            if "shiny_rate" in restore_session and args.shiny_rate == cfg.shiny_rate:
                args.shiny_rate = float(restore_session["shiny_rate"])
            if "floor_only" in restore_session and not args.floor_only:
                args.floor_only = bool(restore_session["floor_only"])
            if "speed_multiplier" in restore_session and args.speed == cfg.speed_multiplier:
                args.speed = float(restore_session["speed_multiplier"])

    entries: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, str]] = set()
    if not restore_session:
        for query in args.pokemon:
            found = index.resolve(query)
            if not found:
                LOG.warning("Pokémon introuvable dans l'index : %s", query)
                continue
            dkey = get_dedup_key(found)
            if dkey in seen_keys:
                LOG.info("Doublon de forme ignoré au démarrage : %s", found["display_name"])
                continue
            seen_keys.add(dkey)
            entries.append(found)

        target_count = args.count if args.count > 0 else (len(entries) if entries else max(1, cfg.count))
        if len(entries) < target_count:
            black: set[tuple[int, str]] = set()
            favs: set[tuple[int, str]] | None = None
            if db is not None:
                for row in db.list_blacklist():
                    p = parse_dedup_key_str(str(row["dedup_key"]))
                    if p:
                        black.add(p)
                if args.favorites_only:
                    fset = {
                        p
                        for row in db.list_favorites()
                        if (p := parse_dedup_key_str(str(row["dedup_key"]))) is not None
                    }
                    if fset:
                        favs = fset
            filter_gens = {int(x) for x in args.gen.split(",") if x.strip().isdigit()} if args.gen else None
            filter_types = {x.strip() for x in args.poke_type.split(",") if x.strip()} if args.poke_type else None
            if not filter_types and args.weather:
                wt, _ = fetch_weather_types(cfg.weather_lat, cfg.weather_lon)
                if wt:
                    filter_types = wt
            entries.extend(
                index.pick_random(
                    target_count - len(entries),
                    complete_only=True,
                    base_only=False,
                    exclude_keys=seen_keys | black,
                    include_keys=favs,
                    shiny_rate=args.shiny_rate,
                    gens=filter_gens,
                    types=filter_types,
                    megas_only=args.megas,
                    starters_only=args.starters,
                    legendaries_only=args.legendaries,
                    rarity_weights=args.rarity_weights,
                )
            )

        if not entries:
            LOG.error("Aucun Pokémon disponible à lancer.")
            if db is not None:
                db.close()
            return 1

    LOG.info(
        "Démarrage pokepet (scale=%.2f, speed=%.2fx, layer=%s, mode=%s, shiny_rate=%g, shuffle=%g min, debug_overlay=%s, restore=%s): %s",
        args.scale,
        args.speed,
        args.layer,
        "sol" if args.floor_only else "périmètre",
        args.shiny_rate,
        args.shuffle,
        args.debug_overlay,
        bool(restore_session),
        ", ".join(e["display_name"] for e in entries) if entries else "(session restaurée)",
    )

    overlay = PokepetOverlay(
        index=index,
        initial_entries=entries,
        scale=args.scale,
        layer_name=args.layer,
        shuffle_minutes=args.shuffle,
        shiny_rate=args.shiny_rate,
        floor_only=args.floor_only,
        debug_overlay=args.debug_overlay,
        favorites_only=args.favorites_only,
        speed_multiplier=args.speed,
        opacity=args.opacity,
        tint=args.tint,
        walk_on_windows=args.windows,
        screen_jumps=args.screen_jumps,
        free_flight=args.free_flight,
        real_scale=args.real_scale,
        shiny_sound=args.shiny_sound,
        shiny_notify=args.shiny_notify,
        shadows=args.shadows,
        pokeball_fx=args.pokeball_fx,
        type_particles=args.type_particles,
        mega_legendary_aura=args.mega_legendary_aura,
        music_dance=args.music_dance,
        corner_guardians=args.corners,
        cursor_reaction=args.cursor_reaction,
        cursor_fade=args.cursor_fade,
        auto_pause_fullscreen=args.auto_pause_fullscreen,
        night_tint=args.night_tint,
        day_night_cycle=args.day_night_cycle,
        evolution_enabled=args.evolution_enabled,
        wild_encounters=args.wild_encounters,
        falling_berries=args.falling_berries,
        filter_gens={int(x) for x in args.gen.split(",") if x.strip().isdigit()} if args.gen else None,
        filter_types={x.strip() for x in args.poke_type.split(",") if x.strip()} if args.poke_type else None,
        megas_only=args.megas,
        starters_only=args.starters,
        legendaries_only=args.legendaries,
        rarity_weights=args.rarity_weights,
        weather_bias=args.weather,
        restore_session=restore_session,
        scale_explicit=scale_explicit,
        config=cfg,
        db=db,
    )
    try:
        overlay.start()
    finally:
        overlay.shutdown()
    return 0


class LinuxEngineBackend(OverlayEngineBackend):
    """Linux/Wayland GTK3 + gtk-layer-shell overlay engine backend."""

    @property
    def name(self) -> str:
        return "linux-wayland-gtk3"

    def is_available(self) -> bool:
        return bool(_GTK_AVAILABLE and _CAIRO_AVAILABLE and Gtk is not None and GLib is not None)

    def prepare_spawn_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ if base_env is None else base_env)
        lib = find_layer_shell_lib()
        if lib:
            existing = env.get("LD_PRELOAD", "")
            if lib not in existing.split(":"):
                env["LD_PRELOAD"] = f"{lib}:{existing}" if existing else lib
        return env

    def parse_args(self, argv: list[str] | None = None, cfg: Any = None) -> Any:
        return parse_args(sys.argv[1:] if argv is None else argv, cfg=cfg)

    def main(self, argv: list[str] | None = None) -> int:
        if not self.is_available():
            raise RuntimeError("GTK3, pycairo et gtk-layer-shell sont requis pour le backend overlay Linux.")
        return main(argv)
