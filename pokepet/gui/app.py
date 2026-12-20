"""PySide6 Desktop Control Center for Pokepet: Dashboard, Visual Pokédex, Settings, and Diagnostics."""

from __future__ import annotations

import datetime
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from .. import __version__, get_share_dir, ipc_info_path, log_path
from ..config import PokepetConfig, load_config, save_config
from ..index import PokemonIndex, format_bilingual_name, strip_accents
from ..ipc import send_ipc
from ..metadata import TYPE_EN_TO_FR
from ..platform import get_system_backend
from ..rpg import shiny_charm_status
from ..sprite_setup import sync_and_index_sprites
from ..storage import PokepetDB

APP_STYLESHEET = """
QMainWindow, QWidget#central {
    background-color: #181825;
    color: #cdd6f4;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #313244;
    border-radius: 10px;
    background-color: #1e1e2e;
    margin-top: -1px;
}
QTabBar::tab {
    background-color: #181825;
    color: #a6adc8;
    border: 1px solid #313244;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 9px 18px;
    margin-right: 4px;
    font-weight: bold;
}
QTabBar::tab:selected {
    background-color: #1e1e2e;
    color: #89b4fa;
    border-color: #45475a;
}
QTabBar::tab:hover:!selected {
    background-color: #242538;
    color: #cdd6f4;
}
QFrame#card, QGroupBox {
    background-color: #181825;
    border: 1px solid #313244;
    border-radius: 10px;
}
QGroupBox {
    font-weight: bold;
    color: #f5e0dc;
    margin-top: 14px;
    padding-top: 12px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QLabel#appTitle {
    color: #f5e0dc;
    font-size: 18px;
    font-weight: bold;
}
QLabel#statusPill {
    padding: 4px 12px;
    border-radius: 12px;
    font-weight: bold;
    font-size: 12px;
}
QLabel#metricTitle {
    color: #a6adc8;
    font-size: 11px;
}
QLabel#metricValue {
    color: #cdd6f4;
    font-size: 17px;
    font-weight: bold;
}
QPushButton {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #45475a;
}
QPushButton:pressed {
    background-color: #585b70;
}
QPushButton#primary {
    background-color: #89b4fa;
    color: #11111b;
    border: none;
}
QPushButton#primary:hover {
    background-color: #b4befe;
}
QPushButton#success {
    background-color: #a6e3a1;
    color: #11111b;
    border: none;
}
QPushButton#success:hover {
    background-color: #b9f0b5;
}
QPushButton#danger {
    background-color: #f38ba8;
    color: #11111b;
    border: none;
}
QPushButton#danger:hover {
    background-color: #f5a6bc;
}
QPushButton#accent {
    background-color: #f9e2af;
    color: #11111b;
    border: none;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #11111b;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 6px;
    padding: 6px 10px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #89b4fa;
}
QListWidget, QTableWidget, QPlainTextEdit {
    background-color: #11111b;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 8px;
}
QListWidget::item {
    border-radius: 6px;
    padding: 4px;
}
QListWidget::item:selected {
    background-color: #313244;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #181825;
    color: #a6adc8;
    border: none;
    border-bottom: 1px solid #313244;
    padding: 6px;
    font-weight: bold;
}
QCheckBox {
    spacing: 8px;
    color: #cdd6f4;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #585b70;
    background-color: #11111b;
}
QCheckBox::indicator:checked {
    background-color: #89b4fa;
    border-color: #89b4fa;
}
QScrollArea {
    border: none;
    background: transparent;
}
QProgressBar {
    background-color: #11111b;
    border: 1px solid #313244;
    border-radius: 6px;
    height: 18px;
    text-align: center;
    color: #cdd6f4;
}
QProgressBar::chunk {
    background-color: #89b4fa;
    border-radius: 5px;
}
"""


def extract_sprite_preview_image(sprite_dir: Path, target_size: int = 48) -> Image.Image | None:
    """Extract the crisp first front/right frame of a PMD sprite pack as a square RGBA Pillow image."""
    xml_path = sprite_dir / "AnimData.xml"
    fw = fh = 0
    chosen_png: Path | None = None

    if xml_path.is_file():
        try:
            root = ET.parse(xml_path).getroot()
            metas: dict[str, tuple[int, int, Path]] = {}
            for anim_el in root.findall(".//Anim"):
                name = (anim_el.findtext("Name") or "").strip()
                if not name or (anim_el.findtext("CopyOf") or "").strip():
                    continue
                try:
                    w = int((anim_el.findtext("FrameWidth") or "0").strip())
                    h = int((anim_el.findtext("FrameHeight") or "0").strip())
                except ValueError:
                    continue
                p = sprite_dir / f"{name}-Anim.png"
                if w > 0 and h > 0 and p.is_file():
                    metas[name] = (w, h, p)
            for pref in ("Idle", "Walk", "Hover", "Float", "Hop", "Attack"):
                if pref in metas:
                    fw, fh, chosen_png = metas[pref]
                    break
            if chosen_png is None and metas:
                fw, fh, chosen_png = next(iter(metas.values()))
        except Exception:
            chosen_png = None

    if chosen_png is None:
        for pref in ("Idle-Anim.png", "Walk-Anim.png"):
            p = sprite_dir / pref
            if p.is_file():
                chosen_png = p
                break
    if chosen_png is None:
        return None

    try:
        with Image.open(chosen_png) as raw:
            rgba = raw.convert("RGBA")
            if fw > 0 and fh > 0 and rgba.width >= fw and rgba.height >= fh:
                rows = max(1, rgba.height // fh)
                # Row 0 faces camera/down; row 2 faces right on 8-dir sheets -> row 0 looks best in Pokédex
                crop = rgba.crop((0, 0, fw, fh))
                if crop.getbbox() is None and rows >= 3:
                    crop = rgba.crop((0, 2 * fh, fw, 3 * fh))
            else:
                side = min(rgba.width, rgba.height)
                crop = rgba.crop((0, 0, side, side))
            bbox = crop.getbbox()
            if bbox:
                crop = crop.crop(bbox)
            cw, ch = crop.size
            if cw <= 0 or ch <= 0:
                return None
            # Integer nearest-neighbor scaling when possible to keep pixel-art ultra-crisp
            scale = min(target_size / cw, target_size / ch)
            if scale >= 1.0:
                int_scale = max(1, int(scale))
                nw, nh = cw * int_scale, ch * int_scale
            else:
                nw = max(1, int(round(cw * scale)))
                nh = max(1, int(round(ch * scale)))
            resized = crop.resize((nw, nh), Image.Resampling.NEAREST)
            canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
            canvas.paste(resized, ((target_size - nw) // 2, (target_size - nh) // 2), resized)
            return canvas
    except Exception:
        return None


def build_hot_apply_ipc_commands(cfg: PokepetConfig) -> list[dict[str, Any]]:
    """Build ordered IPC commands to hot-apply PokepetConfig settings to a running overlay."""
    return [
        {"cmd": "scale", "scale": cfg.scale},
        {"cmd": "speed", "speed": cfg.speed_multiplier},
        {"cmd": "opacity", "opacity": cfg.opacity},
        {"cmd": "tint", "tint": cfg.tint if cfg.tint else "off"},
        {"cmd": "shuffle", "minutes": cfg.shuffle_minutes},
        {"cmd": "stealth", "mode": cfg.stealth_mode},
        {"cmd": "windows", "enabled": cfg.walk_on_windows, "floating_only": cfg.windows_floating_only},
        {"cmd": "free_flight", "enabled": cfg.free_flight},
        {"cmd": "real_scale", "enabled": cfg.real_scale},
        {"cmd": "debug_overlay", "enabled": cfg.debug_overlay},
    ]


def apply_config_hot(
    cfg: PokepetConfig,
    send_fn: Callable[[dict[str, Any]], dict[str, Any] | None] = send_ipc,
    engine: Any = None,
) -> bool:
    """Apply saved PokepetConfig live to an active overlay (directly on engine or via IPC)."""
    if engine is not None:
        engine.set_scale(cfg.scale, save=False)
        engine.set_speed_multiplier(cfg.speed_multiplier, save=False)
        engine.set_opacity(cfg.opacity, save=False)
        engine.set_tint(cfg.tint, save=False)
        engine.set_shuffle(cfg.shuffle_minutes, save=False)
        engine.set_floor_only(cfg.floor_only, save=False)
        engine.set_stealth_mode(cfg.stealth_mode)
        engine.shiny_rate = cfg.shiny_rate
        engine.debug_overlay = cfg.debug_overlay
        engine.shadows = cfg.shadows
        engine.mega_legendary_aura = cfg.mega_legendary_aura
        engine.type_particles = cfg.type_particles
        engine.pokeball_fx = cfg.pokeball_fx
        engine.night_tint = cfg.night_tint
        engine.day_night_cycle = cfg.day_night_cycle
        engine.walk_on_windows = cfg.walk_on_windows
        engine.windows_floating_only = cfg.windows_floating_only
        engine.screen_jumps = cfg.screen_jumps
        engine.free_flight = cfg.free_flight
        engine.real_scale = cfg.real_scale
        engine.cursor_reaction = cfg.cursor_reaction
        engine.cursor_fade = cfg.cursor_fade
        engine.auto_pause_fullscreen = cfg.auto_pause_fullscreen
        engine.evolution_enabled = cfg.evolution_enabled
        engine.wild_encounters = cfg.wild_encounters
        engine.falling_berries = cfg.falling_berries
        engine.shiny_sound = cfg.shiny_sound
        engine.shiny_notify = cfg.shiny_notify
        engine.music_dance = cfg.music_dance
        engine.config = cfg
        for p in engine.pets:
            p.real_scale_enabled = cfg.real_scale
            p.type_particles_enabled = cfg.type_particles
            p.day_night_cycle = cfg.day_night_cycle
        engine._save_state()
        engine._queue_draw_all(force_full=True)
        return True

    st = send_fn({"cmd": "status"})
    if not st or not st.get("ok"):
        return False

    for cmd in build_hot_apply_ipc_commands(cfg):
        send_fn(cmd)

    # Apply remaining toggles + floor_only + shiny_rate via non-disruptive replace keeping active pets
    active_ids = [str(p["id"]) for p in (st.get("pets") or []) if p.get("id")]
    if active_ids:
        send_fn(
            {
                "cmd": "replace",
                "targets": active_ids,
                "scale": cfg.scale,
                "shuffle": cfg.shuffle_minutes,
                "shiny_rate": cfg.shiny_rate,
                "floor_only": cfg.floor_only,
                "debug_overlay": cfg.debug_overlay,
                "opacity": cfg.opacity,
                "tint": cfg.tint if cfg.tint else "off",
                "free_flight": cfg.free_flight,
                "real_scale": cfg.real_scale,
                "shiny_sound": cfg.shiny_sound,
                "shiny_notify": cfg.shiny_notify,
                "shadows": cfg.shadows,
                "pokeball_fx": cfg.pokeball_fx,
                "type_particles": cfg.type_particles,
                "mega_legendary_aura": cfg.mega_legendary_aura,
                "music_dance": cfg.music_dance,
                "cursor_reaction": cfg.cursor_reaction,
                "cursor_fade": cfg.cursor_fade,
                "auto_pause_fullscreen": cfg.auto_pause_fullscreen,
                "night_tint": cfg.night_tint,
                "day_night_cycle": cfg.day_night_cycle,
                "evolution_enabled": cfg.evolution_enabled,
                "wild_encounters": cfg.wild_encounters,
                "falling_berries": cfg.falling_berries,
                "walk_on_windows": cfg.walk_on_windows,
                "screen_jumps": cfg.screen_jumps,
            }
        )
    return True


def _build_control_center_class() -> type[Any]:
    from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal  # type: ignore[import-not-found]
    from PySide6.QtGui import QAction, QIcon, QPixmap  # type: ignore[import-not-found]
    from PySide6.QtWidgets import (  # type: ignore[import-not-found]
        QAbstractItemView,
        QApplication,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMenu,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSpinBox,
        QSystemTrayIcon,
        QTableWidget,
        QTableWidgetItem,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

    from ..platform.windows.menu import create_pokeball_qicon
    from ..platform.windows.render import pil_to_qpixmap

    class _ReindexWorker(QThread):
        progress = Signal(int, str)
        done = Signal(dict)
        failed = Signal(str)

        def __init__(self, data_dir: Path) -> None:
            super().__init__()
            self.data_dir = data_dir

        def run(self) -> None:
            try:
                res = sync_and_index_sprites(
                    data_dir=self.data_dir,
                    progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                )
                self.done.emit(res)
            except Exception as exc:
                self.failed.emit(str(exc))

    class PokepetControlCenterWindow(QMainWindow):
        """Full PySide6 desktop control center for Pokepet (Dashboard, Pokédex, Settings, Diagnostics)."""

        def __init__(
            self,
            engine: Any = None,
            on_quit_all: Callable[[], None] | None = None,
            standalone_tray: bool = False,
        ) -> None:
            super().__init__(None)
            self.engine = engine
            self._on_quit_all = on_quit_all
            self._force_quit: bool = False
            self._tray: Any = None
            self._tray_menu: Any = None

            self._index: PokemonIndex | None = None
            self._filtered_entries: list[dict[str, Any]] = []
            self._icon_cache: dict[str, QIcon] = {}
            self._preview_cache: dict[str, QPixmap] = {}
            self._rendered_grid_count: int = 0
            self._prev_metrics: tuple[float, int] | None = None
            self._last_status: dict[str, Any] | None = None
            self._reindex_worker: _ReindexWorker | None = None

            self.setWindowTitle(f"Pokepet v{__version__} — Centre de contrôle")
            icon = create_pokeball_qicon()
            if icon is not None:
                self.setWindowIcon(icon)
            self.resize(1040, 740)
            self.setMinimumSize(860, 600)
            self.setStyleSheet(APP_STYLESHEET)

            central = QWidget()
            central.setObjectName("central")
            self.setCentralWidget(central)
            main_lay = QVBoxLayout(central)
            main_lay.setContentsMargins(16, 14, 16, 14)
            main_lay.setSpacing(12)

            # Header bar
            hdr = QHBoxLayout()
            logo_lbl = QLabel()
            if icon is not None:
                logo_lbl.setPixmap(icon.pixmap(28, 28))
            title_lbl = QLabel("Pokepet — Centre de contrôle")
            title_lbl.setObjectName("appTitle")
            self.header_pill = QLabel("● Vérification...")
            self.header_pill.setObjectName("statusPill")
            hdr.addWidget(logo_lbl)
            hdr.addWidget(title_lbl)
            hdr.addStretch(1)
            hdr.addWidget(self.header_pill)
            main_lay.addLayout(hdr)

            # Main tabs
            self.tabs = QTabWidget()
            main_lay.addWidget(self.tabs, 1)

            self._build_dashboard_tab()
            self._build_pokedex_tab()
            self._build_settings_tab()
            self._build_diagnostics_tab()

            if standalone_tray:
                self._setup_standalone_tray(icon)

            self._poll_timer = QTimer(self)
            self._poll_timer.timeout.connect(self._refresh_live_status)

            self._batch_timer = QTimer(self)
            self._batch_timer.setSingleShot(True)
            self._batch_timer.timeout.connect(self._load_next_pokedex_batch)

            self._load_index_safe()
            self._load_settings_into_ui()
            self._refresh_pokedex_stats()
            self._apply_pokedex_filters()
            self._refresh_log_viewer()
            self._refresh_live_status()

            self._poll_timer.start(1000)

        # --- IPC / Action bridge ---

        def _ipc(self, req: dict[str, Any], timeout: float = 0.7) -> dict[str, Any] | None:
            if self.engine is not None:
                try:
                    return self.engine._handle_ipc_command(req)
                except Exception:
                    return None
            return send_ipc(req, timeout=timeout)

        def _load_index_safe(self) -> None:
            if self.engine is not None and getattr(self.engine, "index", None) is not None:
                self._index = self.engine.index
                return
            try:
                self._index = PokemonIndex()
            except Exception:
                self._index = None

        def _sprite_pixmap(self, entry: dict[str, Any], size: int = 48) -> QPixmap | None:
            key = f"{entry.get('id')}:{size}"
            if key in self._preview_cache:
                return self._preview_cache[key]
            if self._index is None:
                return None
            img = extract_sprite_preview_image(self._index.sprite_dir(entry), target_size=size)
            if img is None:
                return None
            pm = pil_to_qpixmap(img)
            if len(self._preview_cache) > 600:
                self._preview_cache.clear()
            self._preview_cache[key] = pm
            return pm

        def _sprite_icon(self, entry: dict[str, Any], size: int = 48) -> QIcon:
            key = f"{entry.get('id')}:{size}"
            if key in self._icon_cache:
                return self._icon_cache[key]
            pm = self._sprite_pixmap(entry, size=size)
            ic = QIcon(pm) if pm is not None else QIcon()
            if len(self._icon_cache) > 600:
                self._icon_cache.clear()
            self._icon_cache[key] = ic
            return ic

        # --- Standalone System Tray (when GUI is launched without embedded engine tray) ---

        def _setup_standalone_tray(self, icon: Any) -> None:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            tray = QSystemTrayIcon(icon, self)
            tray.setToolTip("Pokepet — Centre de contrôle")
            menu = QMenu()

            act_open = QAction("🖥️ Ouvrir le Centre de contrôle", menu)
            act_open.triggered.connect(self.bring_to_front)
            menu.addAction(act_open)

            act_rand = QAction("🎲 Shuffle maintenant", menu)
            act_rand.triggered.connect(self._on_shuffle_now)
            menu.addAction(act_rand)

            act_atk = QAction("⚔️ Attaquer !", menu)
            act_atk.triggered.connect(lambda: self._ipc({"cmd": "attack"}))
            menu.addAction(act_atk)

            menu.addSeparator()
            act_quit = QAction("🛑 Quitter Pokepet", menu)
            act_quit.triggered.connect(self.quit_everything)
            menu.addAction(act_quit)

            tray.setContextMenu(menu)
            tray.activated.connect(self._on_tray_activated)
            tray.show()
            self._tray = tray
            self._tray_menu = menu

        def _on_tray_activated(self, reason: Any) -> None:
            trig = getattr(QSystemTrayIcon.ActivationReason, "Trigger", 3)
            dbl = getattr(QSystemTrayIcon.ActivationReason, "DoubleClick", 2)
            if reason in (trig, dbl):
                self.bring_to_front()

        def bring_to_front(self) -> None:
            self.showNormal()
            self.raise_()
            self.activateWindow()
            self._refresh_live_status()

        def quit_everything(self) -> None:
            self._force_quit = True
            self._poll_timer.stop()
            if self._tray is not None:
                self._tray.hide()
            if self._on_quit_all is not None:
                self._on_quit_all()
            elif self.engine is not None:
                self.engine.shutdown()
            else:
                send_ipc({"cmd": "stop"}, timeout=0.6)
                QApplication.quit()
            self.close()

        def closeEvent(self, event: Any) -> None:
            if self._force_quit:
                self._poll_timer.stop()
                event.accept()
                return
            # Discreetly minimize/hide to System Tray without stopping Pokémon
            event.ignore()
            self.hide()

        # =====================================================================
        # TAB 1: TABLEAU DE BORD (CONTRÔLE LIVE)
        # =====================================================================

        def _make_metric_card(self, title: str, initial: str = "—") -> tuple[QFrame, QLabel]:
            card = QFrame()
            card.setObjectName("card")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(14, 10, 14, 10)
            lay.setSpacing(3)
            t = QLabel(title)
            t.setObjectName("metricTitle")
            v = QLabel(initial)
            v.setObjectName("metricValue")
            v.setWordWrap(True)
            lay.addWidget(t)
            lay.addWidget(v)
            return card, v

        def _build_dashboard_tab(self) -> None:
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(16, 16, 16, 16)
            lay.setSpacing(14)

            # Live metrics cards
            cards_row = QHBoxLayout()
            cards_row.setSpacing(10)
            c_state, self.m_state = self._make_metric_card("Statut", "—")
            c_count, self.m_count = self._make_metric_card("Pokémon actifs", "0")
            c_shuf, self.m_shuffle = self._make_metric_card("Prochain shuffle", "Désactivé")
            c_fps, self.m_fps = self._make_metric_card("Rafraîchissement (FPS)", "—")
            c_mon, self.m_monitors = self._make_metric_card("Écrans & DPI", "—")
            for c in (c_state, c_count, c_shuf, c_fps, c_mon):
                cards_row.addWidget(c, 1)
            lay.addLayout(cards_row)

            # Quick actions grid
            act_box = QGroupBox("Actions immédiates")
            grid = QGridLayout(act_box)
            grid.setContentsMargins(12, 16, 12, 12)
            grid.setSpacing(8)

            self.btn_start_stop = QPushButton("🚀 Démarrer")
            self.btn_start_stop.setObjectName("success")
            self.btn_start_stop.clicked.connect(self._on_start_stop)

            self.btn_pause = QPushButton("⏸️ Pause")
            self.btn_pause.clicked.connect(self._on_pause_resume)

            self.btn_shuffle_now = QPushButton("🎲 Shuffle maintenant")
            self.btn_shuffle_now.setObjectName("primary")
            self.btn_shuffle_now.clicked.connect(self._on_shuffle_now)

            self.btn_attack = QPushButton("⚔️ Attaque !")
            self.btn_attack.clicked.connect(lambda: self._run_quick_cmd({"cmd": "attack"}))

            self.btn_wild = QPushButton("🌿 Apparition Sauvage")
            self.btn_wild.clicked.connect(lambda: self._run_quick_cmd({"cmd": "wild"}))

            self.btn_catch = QPushButton("🔴 Capturer")
            self.btn_catch.setObjectName("danger")
            self.btn_catch.clicked.connect(lambda: self._run_quick_cmd({"cmd": "catch"}))

            self.btn_berry = QPushButton("🫐 Lâcher Baie")
            self.btn_berry.clicked.connect(lambda: self._run_quick_cmd({"cmd": "berry"}))

            self.btn_pet = QPushButton("💖 Caresser (5 s)")
            self.btn_pet.clicked.connect(lambda: self._run_quick_cmd({"cmd": "pet", "duration": 5.0}))

            self.btn_grab = QPushButton("✋ Attraper (5 s)")
            self.btn_grab.clicked.connect(lambda: self._run_quick_cmd({"cmd": "grab", "duration": 5.0}))

            self.btn_labels = QPushButton("🏷️ Noms (4 s)")
            self.btn_labels.clicked.connect(lambda: self._run_quick_cmd({"cmd": "labels", "seconds": 4.0}))

            buttons = [
                self.btn_start_stop, self.btn_pause, self.btn_shuffle_now, self.btn_attack, self.btn_labels,
                self.btn_wild, self.btn_catch, self.btn_berry, self.btn_pet, self.btn_grab,
            ]
            for idx, b in enumerate(buttons):
                grid.addWidget(b, idx // 5, idx % 5)
            lay.addWidget(act_box)

            # Active Pokémon list
            active_box = QGroupBox("Pokémon actuellement à l'écran")
            active_lay = QVBoxLayout(active_box)
            active_lay.setContentsMargins(12, 16, 12, 12)
            active_lay.setSpacing(8)

            self.active_list = QListWidget()
            self.active_list.setIconSize(QSize(40, 40))
            self.active_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            active_lay.addWidget(self.active_list, 1)

            row_btns = QHBoxLayout()
            self.btn_remove_selected = QPushButton("➖ Retirer la sélection")
            self.btn_remove_selected.clicked.connect(self._on_remove_selected_pet)
            self.btn_replace_selected = QPushButton("🔄 Remplacer par un aléatoire")
            self.btn_replace_selected.clicked.connect(self._on_replace_selected_pet)
            self.dash_feedback = QLabel("")
            self.dash_feedback.setStyleSheet("color: #a6e3a1; font-weight: bold;")
            row_btns.addWidget(self.btn_remove_selected)
            row_btns.addWidget(self.btn_replace_selected)
            row_btns.addStretch(1)
            row_btns.addWidget(self.dash_feedback)
            active_lay.addLayout(row_btns)
            lay.addWidget(active_box, 1)

            self.tabs.addTab(tab, "📊 Tableau de bord")

        def _set_dash_feedback(self, msg: str, error: bool = False) -> None:
            color = "#f38ba8" if error else "#a6e3a1"
            self.dash_feedback.setStyleSheet(f"color: {color}; font-weight: bold;")
            self.dash_feedback.setText(msg)

        def _run_quick_cmd(self, req: dict[str, Any]) -> None:
            resp = self._ipc(req)
            if resp and resp.get("ok"):
                self._set_dash_feedback(f"Action « {req.get('cmd')} » exécutée.")
            else:
                err = (resp or {}).get("error") or "Pokepet n'est pas démarré."
                self._set_dash_feedback(str(err), error=True)
            self._refresh_live_status()

        def _on_start_stop(self) -> None:
            st = self._ipc({"cmd": "status"})
            if st and st.get("ok"):
                if self.engine is not None:
                    self.engine.set_paused(True)
                    self._set_dash_feedback("Overlay mis en pause (utilise Quitter dans le Tray pour arrêter).")
                else:
                    self._ipc({"cmd": "stop"})
                    self._set_dash_feedback("Overlay arrêté.")
            else:
                from ..cli import spawn_daemon

                cfg = load_config(create_if_missing=True)
                rc = spawn_daemon(
                    targets=[],
                    count=cfg.count,
                    scale=cfg.scale,
                    layer=cfg.layer,
                    shuffle=cfg.shuffle_minutes,
                    shiny_rate=cfg.shiny_rate,
                    floor_only=cfg.floor_only,
                    debug_overlay=cfg.debug_overlay,
                    speed=cfg.speed_multiplier,
                    opacity=cfg.opacity,
                    tint=cfg.tint or None,
                    quiet=True,
                )
                if rc == 0:
                    self._set_dash_feedback("Overlay démarré !")
                else:
                    self._set_dash_feedback("Impossible de démarrer l'overlay (voir logs).", error=True)
            QTimer.singleShot(350, self._refresh_live_status)

        def _on_pause_resume(self) -> None:
            st = self._last_status or self._ipc({"cmd": "status"})
            if not st or not st.get("ok"):
                self._set_dash_feedback("Overlay arrêté.", error=True)
                return
            cmd = "resume" if st.get("paused") else "pause"
            self._run_quick_cmd({"cmd": cmd})

        def _on_shuffle_now(self) -> None:
            st = self._last_status or self._ipc({"cmd": "status"})
            cnt = max(1, len((st or {}).get("pets") or [])) if st and st.get("ok") else max(1, load_config(create_if_missing=False).count)
            self._run_quick_cmd({"cmd": "replace", "random": True, "count": cnt})

        def _on_remove_selected_pet(self) -> None:
            item = self.active_list.currentItem()
            if item is None:
                return
            pid = item.data(Qt.ItemDataRole.UserRole)
            if pid:
                self._run_quick_cmd({"cmd": "remove", "target": str(pid)})

        def _on_replace_selected_pet(self) -> None:
            item = self.active_list.currentItem()
            if item is None:
                return
            pid = item.data(Qt.ItemDataRole.UserRole)
            if pid:
                self._ipc({"cmd": "remove", "target": str(pid)})
                self._run_quick_cmd({"cmd": "add", "random": True, "count": 1})

        def _refresh_live_status(self) -> None:
            st = self._ipc({"cmd": "status"}, timeout=0.35)
            mt = self._ipc({"cmd": "metrics"}, timeout=0.35) if (st and st.get("ok")) else None
            self._last_status = st if (st and st.get("ok")) else None

            if not st or not st.get("ok"):
                self.header_pill.setText("○ Arrêté")
                self.header_pill.setStyleSheet("background-color: #313244; color: #f38ba8; padding: 4px 12px; border-radius: 12px; font-weight: bold;")
                self.m_state.setText("Arrêté")
                self.m_count.setText("0")
                self.m_shuffle.setText("—")
                self.m_fps.setText("0 FPS")
                self.m_monitors.setText("—")
                self.btn_start_stop.setText("🚀 Démarrer")
                self.btn_start_stop.setObjectName("success")
                self.btn_start_stop.style().polish(self.btn_start_stop)
                self.btn_pause.setText("⏸️ Pause")
                self.active_list.clear()
                self._prev_metrics = None
                self._update_diagnostics(None, None)
                return

            paused = bool(st.get("paused"))
            fs_paused = bool(st.get("fullscreen_paused"))
            if paused:
                self.header_pill.setText("⏸ En pause")
                self.header_pill.setStyleSheet("background-color: #3b3324; color: #f9e2af; padding: 4px 12px; border-radius: 12px; font-weight: bold;")
                self.m_state.setText("Pause (sticker)")
                self.btn_pause.setText("▶️ Reprendre")
            elif fs_paused:
                self.header_pill.setText("🎮 Pause plein écran")
                self.header_pill.setStyleSheet("background-color: #3b3324; color: #f9e2af; padding: 4px 12px; border-radius: 12px; font-weight: bold;")
                self.m_state.setText("Plein écran (0% CPU)")
                self.btn_pause.setText("⏸️ Pause")
            else:
                self.header_pill.setText(f"● Actif (PID {st.get('pid')})")
                self.header_pill.setStyleSheet("background-color: #1f3628; color: #a6e3a1; padding: 4px 12px; border-radius: 12px; font-weight: bold;")
                self.m_state.setText("Actif" + (" (Éco)" if st.get("eco_mode") else ""))
                self.btn_pause.setText("⏸️ Pause")

            if self.engine is None:
                self.btn_start_stop.setText("🛑 Arrêter")
                self.btn_start_stop.setObjectName("danger")
                self.btn_start_stop.style().polish(self.btn_start_stop)
            else:
                self.btn_start_stop.setText("⏸️ Pause overlay")

            pets = st.get("pets") or []
            self.m_count.setText(str(len(pets)))

            shuf = st.get("shuffle") or {}
            if shuf.get("active"):
                rem = int(round(float(shuf.get("remaining_s", 0.0))))
                self.m_shuffle.setText(f"{rem // 60}:{rem % 60:02d} ({shuf.get('minutes'):g}m)")
            else:
                self.m_shuffle.setText("Désactivé")

            # Live redraw FPS from metrics delta
            fps_txt = "—"
            if mt and mt.get("ok"):
                now_t = time.monotonic()
                calls = int(mt.get("redraw_area_calls") or 0)
                if self._prev_metrics is not None:
                    dt = max(0.2, now_t - self._prev_metrics[0])
                    rate = max(0.0, (calls - self._prev_metrics[1]) / dt)
                    n_wins = max(1, int(mt.get("windows") or 1))
                    fps_txt = f"{rate / n_wins:.0f} FPS ({rate:.0f} upd/s)"
                self._prev_metrics = (now_t, calls)
            self.m_fps.setText(fps_txt)

            mons = st.get("monitors") or []
            mon_parts = []
            for m in mons:
                sc = float(m.get("scale", 1.0))
                mon_parts.append(f"{m.get('name')} {int(round(sc * 100))}%")
            self.m_monitors.setText(f"{len(mons)} ({st.get('perimeter_length', 0)} px)\n" + " · ".join(mon_parts))

            # Update active pets list preserving selection
            cur_id = self.active_list.currentItem().data(Qt.ItemDataRole.UserRole) if self.active_list.currentItem() else None
            self.active_list.clear()
            for p in pets:
                pid = str(p.get("id") or "")
                prefix = "❖ " if p.get("is_ultra_shiny") else ("✨ " if p.get("is_shiny") else "")
                wild = " [SAUVAGE]" if p.get("is_wild") else ""
                bname = p.get("bilingual_name") or p.get("name") or pid
                nick = f"« {p['nickname']} » — " if p.get("nickname") else ""
                text = (
                    f"{prefix}{nick}{bname}{wild}  |  {p.get('state')} ({p.get('anim')})  "
                    f"· bord: {p.get('edge_fr')} · écran: {p.get('monitor') or '?'}"
                )
                it = QListWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, pid)
                if self._index is not None:
                    entry = self._index.resolve(pid)
                    if entry is not None:
                        it.setIcon(self._sprite_icon(entry, size=40))
                self.active_list.addItem(it)
                if cur_id and pid == cur_id:
                    self.active_list.setCurrentItem(it)

            self._update_diagnostics(st, mt)

        # =====================================================================
        # TAB 2: POKÉDEX & SÉLECTEUR VISUEL
        # =====================================================================

        def _build_pokedex_tab(self) -> None:
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(16, 14, 16, 14)
            lay.setSpacing(10)

            # SQLite Pokédex & Shiny Stats banner
            stats_bar = QHBoxLayout()
            stats_bar.setSpacing(10)
            c_dex, self.lbl_dex_stats = self._make_metric_card("Pokédex découvert", "—")
            c_sh, self.lbl_shiny_stats = self._make_metric_card("Chasse Shiny", "—")
            c_pc, self.lbl_pc_stats = self._make_metric_card("Boîte PC (Capturés)", "—")
            for c in (c_dex, c_sh, c_pc):
                stats_bar.addWidget(c, 1)
            lay.addLayout(stats_bar)

            # Filter row
            flt_row = QHBoxLayout()
            flt_row.setSpacing(8)
            self.poke_search = QLineEdit()
            self.poke_search.setPlaceholderText("Rechercher (FR/EN, ex: dracaufeu, pikachu, #025)...")
            self.poke_search.textChanged.connect(self._apply_pokedex_filters)

            self.poke_type_combo = QComboBox()
            self.poke_type_combo.addItem("Tous les types", "")
            for en, fr in sorted(TYPE_EN_TO_FR.items(), key=lambda kv: kv[1]):
                self.poke_type_combo.addItem(fr, en)
            self.poke_type_combo.currentIndexChanged.connect(self._apply_pokedex_filters)

            self.chk_filter_shiny = QCheckBox("✨ Shiny")
            self.chk_filter_shiny.toggled.connect(self._apply_pokedex_filters)

            self.chk_filter_variants = QCheckBox("Méga / Variantes")
            self.chk_filter_variants.toggled.connect(self._apply_pokedex_filters)

            self.chk_filter_caught = QCheckBox("Capturés / Vus")
            self.chk_filter_caught.toggled.connect(self._apply_pokedex_filters)

            flt_row.addWidget(self.poke_search, 2)
            flt_row.addWidget(self.poke_type_combo, 1)
            flt_row.addWidget(self.chk_filter_shiny)
            flt_row.addWidget(self.chk_filter_variants)
            flt_row.addWidget(self.chk_filter_caught)
            lay.addLayout(flt_row)

            # Main split: Visual sprite grid + right detail & history panel
            split = QHBoxLayout()
            split.setSpacing(12)

            self.poke_grid = QListWidget()
            self.poke_grid.setViewMode(QListWidget.ViewMode.IconMode)
            self.poke_grid.setResizeMode(QListWidget.ResizeMode.Adjust)
            self.poke_grid.setMovement(QListWidget.Movement.Static)
            self.poke_grid.setIconSize(QSize(56, 56))
            self.poke_grid.setGridSize(QSize(134, 102))
            self.poke_grid.setSpacing(6)
            self.poke_grid.setWordWrap(True)
            self.poke_grid.currentItemChanged.connect(self._on_pokedex_selected)
            self.poke_grid.itemDoubleClicked.connect(lambda _it: self._on_add_selected_pokedex())
            split.addWidget(self.poke_grid, 3)

            right_col = QVBoxLayout()
            right_col.setSpacing(10)

            detail_card = QFrame()
            detail_card.setObjectName("card")
            dlay = QVBoxLayout(detail_card)
            dlay.setContentsMargins(14, 12, 14, 12)
            dlay.setSpacing(8)
            self.detail_sprite = QLabel("Sélectionne un Pokémon")
            self.detail_sprite.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.detail_sprite.setMinimumHeight(96)
            self.detail_title = QLabel("—")
            self.detail_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #f5e0dc;")
            self.detail_title.setWordWrap(True)
            self.detail_meta = QLabel("")
            self.detail_meta.setStyleSheet("color: #a6adc8; font-size: 12px;")
            self.detail_meta.setWordWrap(True)

            self.btn_dex_add = QPushButton("➕ Ajouter à l'écran")
            self.btn_dex_add.setObjectName("primary")
            self.btn_dex_add.clicked.connect(self._on_add_selected_pokedex)

            self.btn_dex_replace = QPushButton("⚡ Remplacer l'équipe")
            self.btn_dex_replace.clicked.connect(self._on_replace_selected_pokedex)

            self.dex_feedback = QLabel("")
            self.dex_feedback.setStyleSheet("color: #a6e3a1; font-size: 12px;")
            self.dex_feedback.setWordWrap(True)

            dlay.addWidget(self.detail_sprite)
            dlay.addWidget(self.detail_title)
            dlay.addWidget(self.detail_meta)
            dlay.addWidget(self.btn_dex_add)
            dlay.addWidget(self.btn_dex_replace)
            dlay.addWidget(self.dex_feedback)
            right_col.addWidget(detail_card)

            hist_box = QGroupBox("Historique récent (SQLite)")
            hlay = QVBoxLayout(hist_box)
            hlay.setContentsMargins(8, 14, 8, 8)
            self.history_list = QListWidget()
            hlay.addWidget(self.history_list)
            btn_ref_hist = QPushButton("↺ Rafraîchir stats")
            btn_ref_hist.clicked.connect(self._refresh_pokedex_stats)
            hlay.addWidget(btn_ref_hist)
            right_col.addWidget(hist_box, 1)

            split.addLayout(right_col, 1)
            lay.addLayout(split, 1)

            self.tabs.addTab(tab, "📖 Pokédex & Sélecteur")

        def _refresh_pokedex_stats(self) -> None:
            self._seen_ids: set[str] = set()
            self._caught_ids: set[str] = set()
            try:
                db = PokepetDB()
                try:
                    dex_rows = db.get_pokedex()
                    self._seen_ids = {str(r["entry_id"]) for r in dex_rows}
                    unique_dex = len({int(r["dex"]) for r in dex_rows})
                    sc = shiny_charm_status(unique_dex)
                    charm = " 🌟 Charme Chroma" if sc["unlocked"] else ""
                    self.lbl_dex_stats.setText(f"{unique_dex} / {sc['total_species']} ({sc['completion_pct']:.1f}%){charm}")

                    sh = db.get_shiny_stats()
                    self.lbl_shiny_stats.setText(
                        f"{sh['total_shinies']} shiny · phase {sh['encounters_since_shiny']} (max {sh['longest_phase']})"
                    )

                    pc = db.list_pc_box()
                    self._caught_ids = {str(r["entry_id"]) for r in pc}
                    self.lbl_pc_stats.setText(f"{len(pc)} capturé(s)")

                    self.history_list.clear()
                    for row in db.get_history(limit=25):
                        ts_str = datetime.datetime.fromtimestamp(float(row["ts"])).strftime("%d/%m %H:%M")
                        star = "✨ " if row["is_shiny"] else ""
                        self.history_list.addItem(f"[{ts_str}] {star}{row['display_name']} ({row['source']})")
                finally:
                    db.close()
            except Exception:
                self.lbl_dex_stats.setText("DB indisponible")
                self.lbl_shiny_stats.setText("—")
                self.lbl_pc_stats.setText("—")

        def _apply_pokedex_filters(self) -> None:
            self._batch_timer.stop()
            self.poke_grid.clear()
            self._filtered_entries = []
            self._rendered_grid_count = 0
            if self._index is None:
                return

            query = strip_accents(self.poke_search.text() or "").lower().strip()
            tokens = [t for t in query.split() if t]
            want_type = str(self.poke_type_combo.currentData() or "").lower()
            want_shiny = self.chk_filter_shiny.isChecked()
            want_variants = self.chk_filter_variants.isChecked()
            want_caught = self.chk_filter_caught.isChecked()

            seen_or_caught = getattr(self, "_seen_ids", set()) | getattr(self, "_caught_ids", set())

            entries = list(self._index.entries)
            entries.sort(key=lambda e: (int(e.get("dex") or 0), 0 if e.get("is_base") else 1, str(e.get("id"))))

            for e in entries:
                is_sh = bool(e.get("is_shiny"))
                is_base = bool(e.get("is_base"))
                form = str(e.get("form") or "")

                if want_shiny and not is_sh:
                    continue
                if not want_shiny and is_sh:
                    continue
                if want_variants:
                    # Keep megas / regional / alternate non-base forms
                    if is_base:
                        continue
                else:
                    # When searching without variant filter, show base forms (or shiny base forms if Shiny checked)
                    if not is_base and not (want_shiny and form.lower() == "shiny"):
                        continue

                if want_type:
                    types_low = {str(t).lower() for t in (e.get("types") or [])}
                    if want_type not in types_low:
                        continue

                if want_caught and str(e.get("id")) not in seen_or_caught:
                    continue

                if tokens:
                    hay = strip_accents(
                        f"#{e.get('dex_str', '')} {e.get('name', '')} {e.get('name_fr', '')} "
                        f"{e.get('display_name', '')} {e.get('display_name_fr', '')} "
                        f"{' '.join(e.get('types_fr') or [])} {' '.join(e.get('types') or [])}"
                    ).lower()
                    if not all(tok in hay for tok in tokens):
                        continue

                self._filtered_entries.append(e)

            # Cap initial icon load to smooth batches so UI stays 100% responsive
            self._load_next_pokedex_batch()

        def _load_next_pokedex_batch(self) -> None:
            batch_size = 48
            max_items = min(len(self._filtered_entries), 360)
            end = min(max_items, self._rendered_grid_count + batch_size)
            for idx in range(self._rendered_grid_count, end):
                e = self._filtered_entries[idx]
                prefix = "✨ " if e.get("is_shiny") else ""
                name_fr = str(e.get("name_fr") or e.get("name") or "")
                form = str(e.get("form") or "")
                lbl = f"{prefix}#{e.get('dex_str', '')} {name_fr}"
                if form and form.lower() != "shiny":
                    lbl += f"\n({form})"
                it = QListWidgetItem(self._sprite_icon(e, size=56), lbl)
                it.setData(Qt.ItemDataRole.UserRole, e)
                self.poke_grid.addItem(it)
            self._rendered_grid_count = end
            if self._rendered_grid_count < max_items:
                self._batch_timer.start(15)

        def _on_pokedex_selected(self, current: Any, _previous: Any) -> None:
            if current is None:
                return
            e = current.data(Qt.ItemDataRole.UserRole)
            if not isinstance(e, dict):
                return
            pm = self._sprite_pixmap(e, size=96)
            if pm is not None:
                self.detail_sprite.setPixmap(pm)
            else:
                self.detail_sprite.setText("Pas d'aperçu")
            prefix = "✨ " if e.get("is_shiny") else ""
            self.detail_title.setText(f"{prefix}#{e.get('dex_str', '')} {format_bilingual_name(e)}")
            types_str = " / ".join(e.get("types_fr") or e.get("types") or ["—"])
            self.detail_meta.setText(
                f"Types : {types_str}\n"
                f"Gen {e.get('generation', '?')} · Taille : {e.get('height_m', 1.0)} m · Vitesse : {e.get('speed', 60)}\n"
                f"ID : {e.get('id')}"
            )

        def _selected_pokedex_entry(self) -> dict[str, Any] | None:
            it = self.poke_grid.currentItem()
            if it is None:
                return None
            e = it.data(Qt.ItemDataRole.UserRole)
            return e if isinstance(e, dict) else None

        def _on_add_selected_pokedex(self) -> None:
            e = self._selected_pokedex_entry()
            if e is None:
                return
            resp = self._ipc({"cmd": "add", "targets": [str(e["id"])]})
            if resp and resp.get("ok"):
                self.dex_feedback.setStyleSheet("color: #a6e3a1;")
                self.dex_feedback.setText(f"Ajouté : {e['display_name_fr']}")
                self._refresh_live_status()
            else:
                self.dex_feedback.setStyleSheet("color: #f38ba8;")
                self.dex_feedback.setText(str((resp or {}).get("error") or "Overlay arrêté."))

        def _on_replace_selected_pokedex(self) -> None:
            e = self._selected_pokedex_entry()
            if e is None:
                return
            resp = self._ipc({"cmd": "replace", "targets": [str(e["id"])]})
            if resp and resp.get("ok"):
                self.dex_feedback.setStyleSheet("color: #a6e3a1;")
                self.dex_feedback.setText(f"Équipe remplacée par : {e['display_name_fr']}")
                self._refresh_live_status()
            else:
                self.dex_feedback.setStyleSheet("color: #f38ba8;")
                self.dex_feedback.setText(str((resp or {}).get("error") or "Overlay arrêté."))

        # =====================================================================
        # TAB 3: PARAMÈTRES (config.toml)
        # =====================================================================

        def _build_settings_tab(self) -> None:
            tab = QWidget()
            outer = QVBoxLayout(tab)
            outer.setContentsMargins(14, 14, 14, 14)
            outer.setSpacing(10)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            content = QWidget()
            clay = QVBoxLayout(content)
            clay.setSpacing(12)

            # Group 1: Général
            g_gen = QGroupBox("Général")
            gl = QGridLayout(g_gen)
            gl.setContentsMargins(14, 18, 14, 12)
            gl.setSpacing(8)

            self.sp_count = QSpinBox()
            self.sp_count.setRange(1, 50)
            self.sp_shuffle = QDoubleSpinBox()
            self.sp_shuffle.setRange(0.0, 1440.0)
            self.sp_shuffle.setDecimals(1)
            self.sp_shuffle.setSuffix(" min")
            self.sp_shiny_rate = QDoubleSpinBox()
            self.sp_shiny_rate.setRange(0.0, 100.0)
            self.sp_shiny_rate.setDecimals(1)
            self.sp_shiny_rate.setSuffix(" %")
            self.sp_scale = QDoubleSpinBox()
            self.sp_scale.setRange(0.5, 8.0)
            self.sp_scale.setSingleStep(0.25)
            self.sp_scale.setSuffix(" x")
            self.sp_speed = QDoubleSpinBox()
            self.sp_speed.setRange(0.1, 5.0)
            self.sp_speed.setSingleStep(0.1)
            self.sp_speed.setSuffix(" x")
            self.sp_opacity = QDoubleSpinBox()
            self.sp_opacity.setRange(10.0, 100.0)
            self.sp_opacity.setSingleStep(5.0)
            self.sp_opacity.setDecimals(0)
            self.sp_opacity.setSuffix(" %")
            self.ed_tint = QLineEdit()
            self.ed_tint.setPlaceholderText("#rrggbb ou vide")
            self.cb_stealth = QComboBox()
            self.cb_stealth.addItems(["auto", "on", "off"])

            self.chk_floor_only = QCheckBox("Sol uniquement (--floor-only)")
            self.chk_debug = QCheckBox("Overlay de débogage (--debug-overlay)")

            gl.addWidget(QLabel("Nombre par défaut :"), 0, 0)
            gl.addWidget(self.sp_count, 0, 1)
            gl.addWidget(QLabel("Intervalle shuffle (0=off) :"), 0, 2)
            gl.addWidget(self.sp_shuffle, 0, 3)

            gl.addWidget(QLabel("Taux shiny :"), 1, 0)
            gl.addWidget(self.sp_shiny_rate, 1, 1)
            gl.addWidget(QLabel("Taille / Échelle :"), 1, 2)
            gl.addWidget(self.sp_scale, 1, 3)

            gl.addWidget(QLabel("Vitesse :"), 2, 0)
            gl.addWidget(self.sp_speed, 2, 1)
            gl.addWidget(QLabel("Opacité :"), 2, 2)
            gl.addWidget(self.sp_opacity, 2, 3)

            gl.addWidget(QLabel("Teinte hex :"), 3, 0)
            gl.addWidget(self.ed_tint, 3, 1)
            gl.addWidget(QLabel("Mode Stealth (OBS/Discord) :"), 3, 2)
            gl.addWidget(self.cb_stealth, 3, 3)

            gl.addWidget(self.chk_floor_only, 4, 0, 1, 2)
            gl.addWidget(self.chk_debug, 4, 2, 1, 2)
            clay.addWidget(g_gen)

            # Group 2: Visuels & Audio
            g_vis = QGroupBox("Visuels, Audio & Ambiance")
            vl = QGridLayout(g_vis)
            vl.setContentsMargins(14, 18, 14, 12)
            vl.setSpacing(8)

            self.chk_sound = QCheckBox("Son 8-bit à l'apparition d'un Shiny")
            self.sp_sound_vol = QDoubleSpinBox()
            self.sp_sound_vol.setRange(5.0, 100.0)
            self.sp_sound_vol.setDecimals(0)
            self.sp_sound_vol.setSuffix(" %")
            self.chk_shiny_notify = QCheckBox("Notifications bureau Shiny")
            self.chk_real_scale = QCheckBox("Taille réelle Pokédex (real-scale)")
            self.chk_shadows = QCheckBox("Ombres portées natives (*-Shadow.png)")
            self.chk_particles = QCheckBox("Micro-particules élémentaires")
            self.chk_aura = QCheckBox("Aura Méga-Évolution & Légendaire")
            self.chk_pokeball = QCheckBox("Animations Poké Ball (spawn / rappel)")
            self.chk_night_tint = QCheckBox("Teinte nocturne douce après 23h")
            self.chk_day_night = QCheckBox("Cycle jour / nuit (sommeil modéré la nuit)")
            self.chk_music = QCheckBox("Danse sur la musique")

            vl.addWidget(self.chk_sound, 0, 0)
            vol_row = QHBoxLayout()
            vol_row.addWidget(QLabel("Volume :"))
            vol_row.addWidget(self.sp_sound_vol)
            vl.addLayout(vol_row, 0, 1)
            vl.addWidget(self.chk_shiny_notify, 1, 0)
            vl.addWidget(self.chk_real_scale, 1, 1)
            vl.addWidget(self.chk_shadows, 2, 0)
            vl.addWidget(self.chk_particles, 2, 1)
            vl.addWidget(self.chk_aura, 3, 0)
            vl.addWidget(self.chk_pokeball, 3, 1)
            vl.addWidget(self.chk_night_tint, 4, 0)
            vl.addWidget(self.chk_day_night, 4, 1)
            vl.addWidget(self.chk_music, 5, 0)
            clay.addWidget(g_vis)

            # Group 3: Comportements, RPG & Système Windows
            g_beh = QGroupBox("Comportements, RPG & Système")
            bl = QGridLayout(g_beh)
            bl.setContentsMargins(14, 18, 14, 12)
            bl.setSpacing(8)

            self.chk_free_flight = QCheckBox("Vol libre sinusoïdal (Pokémon Vol/lévitants)")
            self.chk_cursor_react = QCheckBox("Réaction au curseur (100% click-through)")
            self.chk_cursor_fade = QCheckBox("Fondu d'opacité sous le curseur (~25%)")
            self.chk_auto_fs = QCheckBox("Auto-pause plein écran (jeux / vidéos)")
            self.chk_battery_eco = QCheckBox("Mode éco batterie (24 FPS sur batterie)")
            self.chk_evolutions = QCheckBox("Évolutions progressives dans le temps")
            self.chk_wild = QCheckBox("Rencontres sauvages capturables")
            self.chk_berries = QCheckBox("Baies pixel-art qui tombent")
            self.chk_windows = QCheckBox("Marcher sur les fenêtres flottantes")
            self.chk_win_float_only = QCheckBox("Ignorer les fenêtres maximisées / tiling")
            self.chk_screen_jumps = QCheckBox("Sauts / chutes depuis le plafond")
            self.chk_autostart = QCheckBox("Démarrer Pokepet automatiquement avec Windows")

            checks = [
                self.chk_free_flight, self.chk_cursor_react,
                self.chk_cursor_fade, self.chk_auto_fs,
                self.chk_battery_eco, self.chk_evolutions,
                self.chk_wild, self.chk_berries,
                self.chk_windows, self.chk_win_float_only,
                self.chk_screen_jumps, self.chk_autostart,
            ]
            for i, chk in enumerate(checks):
                bl.addWidget(chk, i // 2, i % 2)
            clay.addWidget(g_beh)
            clay.addStretch(1)

            scroll.setWidget(content)
            outer.addWidget(scroll, 1)

            # Save bar
            save_row = QHBoxLayout()
            self.settings_feedback = QLabel("")
            self.settings_feedback.setStyleSheet("color: #a6e3a1; font-weight: bold;")
            btn_reload = QPushButton("↺ Recharger")
            btn_reload.clicked.connect(self._load_settings_into_ui)
            btn_save = QPushButton("💾 Enregistrer et appliquer à chaud")
            btn_save.setObjectName("primary")
            btn_save.clicked.connect(self._on_save_and_apply_settings)
            save_row.addWidget(self.settings_feedback, 1)
            save_row.addWidget(btn_reload)
            save_row.addWidget(btn_save)
            outer.addLayout(save_row)

            self.tabs.addTab(tab, "⚙️ Paramètres")

        def _load_settings_into_ui(self) -> None:
            cfg = load_config(create_if_missing=True)
            self.sp_count.setValue(int(cfg.count))
            self.sp_shuffle.setValue(float(cfg.shuffle_minutes))
            self.sp_shiny_rate.setValue(round(float(cfg.shiny_rate) * 100.0, 1))
            self.sp_scale.setValue(float(cfg.scale))
            self.sp_speed.setValue(float(cfg.speed_multiplier))
            self.sp_opacity.setValue(round(float(cfg.opacity) * 100.0))
            self.ed_tint.setText(cfg.tint)
            idx_st = self.cb_stealth.findText(cfg.stealth_mode)
            if idx_st >= 0:
                self.cb_stealth.setCurrentIndex(idx_st)
            self.chk_floor_only.setChecked(cfg.floor_only)
            self.chk_debug.setChecked(cfg.debug_overlay)

            self.chk_sound.setChecked(cfg.shiny_sound)
            self.sp_sound_vol.setValue(round(float(cfg.shiny_sound_volume) * 100.0))
            self.chk_shiny_notify.setChecked(cfg.shiny_notify)
            self.chk_real_scale.setChecked(cfg.real_scale)
            self.chk_shadows.setChecked(cfg.shadows)
            self.chk_particles.setChecked(cfg.type_particles)
            self.chk_aura.setChecked(cfg.mega_legendary_aura)
            self.chk_pokeball.setChecked(cfg.pokeball_fx)
            self.chk_night_tint.setChecked(cfg.night_tint)
            self.chk_day_night.setChecked(cfg.day_night_cycle)
            self.chk_music.setChecked(cfg.music_dance)

            self.chk_free_flight.setChecked(cfg.free_flight)
            self.chk_cursor_react.setChecked(cfg.cursor_reaction)
            self.chk_cursor_fade.setChecked(cfg.cursor_fade)
            self.chk_auto_fs.setChecked(cfg.auto_pause_fullscreen)
            self.chk_battery_eco.setChecked(cfg.battery_eco)
            self.chk_evolutions.setChecked(cfg.evolution_enabled)
            self.chk_wild.setChecked(cfg.wild_encounters)
            self.chk_berries.setChecked(cfg.falling_berries)
            self.chk_windows.setChecked(cfg.walk_on_windows)
            self.chk_win_float_only.setChecked(cfg.windows_floating_only)
            self.chk_screen_jumps.setChecked(cfg.screen_jumps)

            try:
                auto_st = get_system_backend().autostart_status()
                self.chk_autostart.setChecked(bool(auto_st.get("enabled")))
            except Exception:
                self.chk_autostart.setChecked(False)

        def _collect_config_from_ui(self) -> PokepetConfig:
            cfg = load_config(create_if_missing=True)
            cfg.count = int(self.sp_count.value())
            cfg.shuffle_minutes = float(self.sp_shuffle.value())
            cfg.shiny_rate = round(float(self.sp_shiny_rate.value()) / 100.0, 4)
            cfg.scale = float(self.sp_scale.value())
            cfg.speed_multiplier = float(self.sp_speed.value())
            cfg.opacity = round(float(self.sp_opacity.value()) / 100.0, 2)
            cfg.tint = self.ed_tint.text().strip()
            cfg.stealth_mode = self.cb_stealth.currentText().strip().lower()
            cfg.stealth_auto = cfg.stealth_mode == "auto"
            cfg.floor_only = self.chk_floor_only.isChecked()
            cfg.debug_overlay = self.chk_debug.isChecked()

            cfg.shiny_sound = self.chk_sound.isChecked()
            cfg.shiny_sound_volume = round(float(self.sp_sound_vol.value()) / 100.0, 2)
            cfg.shiny_notify = self.chk_shiny_notify.isChecked()
            cfg.real_scale = self.chk_real_scale.isChecked()
            cfg.shadows = self.chk_shadows.isChecked()
            cfg.type_particles = self.chk_particles.isChecked()
            cfg.mega_legendary_aura = self.chk_aura.isChecked()
            cfg.pokeball_fx = self.chk_pokeball.isChecked()
            cfg.night_tint = self.chk_night_tint.isChecked()
            cfg.day_night_cycle = self.chk_day_night.isChecked()
            cfg.music_dance = self.chk_music.isChecked()

            cfg.free_flight = self.chk_free_flight.isChecked()
            cfg.cursor_reaction = self.chk_cursor_react.isChecked()
            cfg.cursor_fade = self.chk_cursor_fade.isChecked()
            cfg.auto_pause_fullscreen = self.chk_auto_fs.isChecked()
            cfg.battery_eco = self.chk_battery_eco.isChecked()
            cfg.evolution_enabled = self.chk_evolutions.isChecked()
            cfg.wild_encounters = self.chk_wild.isChecked()
            cfg.falling_berries = self.chk_berries.isChecked()
            cfg.walk_on_windows = self.chk_windows.isChecked()
            cfg.windows_floating_only = self.chk_win_float_only.isChecked()
            cfg.screen_jumps = self.chk_screen_jumps.isChecked()
            return cfg

        def _on_save_and_apply_settings(self) -> None:
            cfg = self._collect_config_from_ui()
            try:
                saved_path = save_config(cfg)
            except Exception as exc:
                self.settings_feedback.setStyleSheet("color: #f38ba8; font-weight: bold;")
                self.settings_feedback.setText(f"Erreur d'enregistrement : {exc}")
                return

            # Sync Windows autostart
            try:
                sys_be = get_system_backend()
                if self.chk_autostart.isChecked():
                    auto_args = ["--count", str(cfg.count), "--shuffle", str(cfg.shuffle_minutes)]
                    auto_args.append("--sound" if cfg.shiny_sound else "--no-sound")
                    sys_be.enable_autostart(auto_args)
                else:
                    sys_be.disable_autostart()
            except Exception:
                pass

            applied = apply_config_hot(cfg, send_fn=send_ipc, engine=self.engine)
            self.settings_feedback.setStyleSheet("color: #a6e3a1; font-weight: bold;")
            suffix = " et appliqué à chaud !" if applied else " (sera appliqué au prochain démarrage)."
            self.settings_feedback.setText(f"Enregistré dans {saved_path.name}{suffix}")
            self._refresh_live_status()

        # =====================================================================
        # TAB 4: SYSTÈME & DIAGNOSTICS
        # =====================================================================

        def _build_diagnostics_tab(self) -> None:
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(16, 14, 16, 14)
            lay.setSpacing(12)

            # IPC & runtime info
            ipc_box = QGroupBox("État IPC & Moteur")
            ilay = QVBoxLayout(ipc_box)
            ilay.setContentsMargins(12, 16, 12, 10)
            self.diag_ipc_lbl = QLabel("—")
            self.diag_ipc_lbl.setWordWrap(True)
            ilay.addWidget(self.diag_ipc_lbl)
            lay.addWidget(ipc_box)

            # Monitors table
            mon_box = QGroupBox("Moniteurs & Scaling DPI détectés")
            mlay = QVBoxLayout(mon_box)
            mlay.setContentsMargins(12, 16, 12, 10)
            self.mon_table = QTableWidget(0, 5)
            self.mon_table.setHorizontalHeaderLabels(["Moniteur", "Résolution physique", "Origine (X, Y)", "DPI", "Mode"])
            self.mon_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.mon_table.setMaximumHeight(130)
            self.mon_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            mlay.addWidget(self.mon_table)
            lay.addWidget(mon_box)

            # SpriteCollab sync / reindex
            sync_box = QGroupBox("Sprites PMD SpriteCollab & Métadonnées PokéAPI")
            slay = QVBoxLayout(sync_box)
            slay.setContentsMargins(12, 16, 12, 10)
            srow = QHBoxLayout()
            self.btn_reindex = QPushButton("🔄 Mettre à jour / Réindexer SpriteCollab")
            self.btn_reindex.setObjectName("primary")
            self.btn_reindex.clicked.connect(self._on_reindex_sprites)
            self.reindex_status = QLabel(f"Dossier données : {get_share_dir()}")
            self.reindex_status.setStyleSheet("color: #a6adc8;")
            srow.addWidget(self.btn_reindex)
            srow.addWidget(self.reindex_status, 1)
            slay.addLayout(srow)
            self.reindex_progress = QProgressBar()
            self.reindex_progress.setRange(0, 100)
            self.reindex_progress.setVisible(False)
            slay.addWidget(self.reindex_progress)
            lay.addWidget(sync_box)

            # Log viewer
            log_box = QGroupBox(f"Journal ({log_path()})")
            llay = QVBoxLayout(log_box)
            llay.setContentsMargins(12, 16, 12, 10)
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setStyleSheet("font-family: 'Consolas', monospace; font-size: 11px;")
            llay.addWidget(self.log_view, 1)

            lbtns = QHBoxLayout()
            btn_ref_log = QPushButton("↺ Rafraîchir")
            btn_ref_log.clicked.connect(self._refresh_log_viewer)
            btn_copy_log = QPushButton("📋 Copier le log")
            btn_copy_log.clicked.connect(self._copy_log_to_clipboard)
            self.log_copy_lbl = QLabel("")
            self.log_copy_lbl.setStyleSheet("color: #a6e3a1;")
            lbtns.addWidget(btn_ref_log)
            lbtns.addWidget(btn_copy_log)
            lbtns.addWidget(self.log_copy_lbl)
            lbtns.addStretch(1)
            llay.addLayout(lbtns)
            lay.addWidget(log_box, 1)

            self.tabs.addTab(tab, "🩺 Système & Diagnostics")

        def _update_diagnostics(self, st: dict[str, Any] | None, mt: dict[str, Any] | None) -> None:
            info_file = ipc_info_path()
            if st and st.get("ok"):
                up = mt.get("uptime_s", 0) if mt else 0
                cache_sz = mt.get("scaled_cache_size", 0) if mt else 0
                packs = mt.get("cached_packs", 0) if mt else 0
                self.diag_ipc_lbl.setText(
                    f"IPC TCP Loopback actif ({info_file}) · Backend : {st.get('backend', 'windows-win32')} · "
                    f"PID : {st.get('pid')} · Uptime : {up}s · Packs : {packs} · Cache QPixmap : {cache_sz} · "
                    f"Périmètre : {st.get('perimeter_length', 0)} px"
                )
                mons = st.get("monitors") or []
                self.mon_table.setRowCount(len(mons))
                for r, m in enumerate(mons):
                    sc = float(m.get("scale", 1.0))
                    self.mon_table.setItem(r, 0, QTableWidgetItem(str(m.get("name", ""))))
                    self.mon_table.setItem(r, 1, QTableWidgetItem(f"{m.get('width')} × {m.get('height')}"))
                    self.mon_table.setItem(r, 2, QTableWidgetItem(f"({m.get('x')}, {m.get('y')})"))
                    self.mon_table.setItem(r, 3, QTableWidgetItem(f"{int(round(sc * 100))}%"))
                    self.mon_table.setItem(r, 4, QTableWidgetItem(str(st.get("mode", "périmètre"))))
            else:
                self.diag_ipc_lbl.setText(f"Overlay arrêté (fichier IPC : {info_file})")
                self.mon_table.setRowCount(0)

        def _refresh_log_viewer(self) -> None:
            lp = log_path()
            if not lp.is_file():
                self.log_view.setPlainText(f"(Aucun fichier journal trouvé dans {lp})")
                return
            try:
                text = lp.read_text(encoding="utf-8", errors="replace")
                self.log_view.setPlainText(text[-40000:])
                sb = self.log_view.verticalScrollBar()
                sb.setValue(sb.maximum())
            except OSError as exc:
                self.log_view.setPlainText(f"Erreur de lecture : {exc}")

        def _copy_log_to_clipboard(self) -> None:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self.log_view.toPlainText())
                self.log_copy_lbl.setText("Copié dans le presse-papiers !")

        def _on_reindex_sprites(self) -> None:
            if self._reindex_worker is not None and self._reindex_worker.isRunning():
                return
            self.btn_reindex.setEnabled(False)
            self.reindex_progress.setVisible(True)
            self.reindex_progress.setValue(5)
            self.reindex_status.setText("Synchronisation de SpriteCollab en cours...")

            w = _ReindexWorker(get_share_dir())
            w.progress.connect(self._on_reindex_progress)
            w.done.connect(self._on_reindex_done)
            w.failed.connect(self._on_reindex_failed)
            self._reindex_worker = w
            w.start()

        def _on_reindex_progress(self, pct: int, msg: str) -> None:
            self.reindex_progress.setValue(pct)
            self.reindex_status.setText(msg)

        def _on_reindex_done(self, res: dict[str, Any]) -> None:
            stats = res.get("stats") or {}
            self.btn_reindex.setEnabled(True)
            self.reindex_progress.setValue(100)
            self.reindex_status.setText(
                f"Réindexation terminée : {stats.get('total_entries', 0)} sprites ({stats.get('base_pokemon', 0)} Pokémon)."
            )
            self._icon_cache.clear()
            self._preview_cache.clear()
            try:
                self._index = PokemonIndex()
            except Exception:
                pass
            self._apply_pokedex_filters()

        def _on_reindex_failed(self, err: str) -> None:
            self.btn_reindex.setEnabled(True)
            self.reindex_progress.setVisible(False)
            self.reindex_status.setText(f"Erreur : {err}")

    return PokepetControlCenterWindow


_CONTROL_CENTER_CLS: type[Any] | None = None


def PokepetControlCenterWindow(*args: Any, **kwargs: Any) -> Any:
    """Lazy factory returning a PokepetControlCenterWindow instance."""
    global _CONTROL_CENTER_CLS
    if _CONTROL_CENTER_CLS is None:
        _CONTROL_CENTER_CLS = _build_control_center_class()
    return _CONTROL_CENTER_CLS(*args, **kwargs)
