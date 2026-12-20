"""Windows native PySide6 System Tray (#53) and FR/EN quick-search graphical menu (#67)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any, Callable

from ...index import PokemonIndex, format_bilingual_name, strip_accents
from ...ipc import is_running, send_ipc
from ...storage import PokepetDB
from ..base import MenuBackend
from .render import ensure_pyside6_loaded


def filter_menu_items(items: list[str], query: str) -> list[str]:
    """Accent-insensitive substring/token filter for FR/EN quick search in the Windows popup menu."""
    q = strip_accents(query or "").lower().strip()
    if not q:
        return list(items)
    tokens = [tok for tok in q.split() if tok]
    matched: list[str] = []
    for item in items:
        norm = strip_accents(item).lower()
        if all(tok in norm for tok in tokens):
            matched.append(item)
    return matched


def create_pokeball_qicon() -> Any:
    """Create a crisp 32x32 pixel-art Poké Ball QIcon procedurally (zero external assets)."""
    if not ensure_pyside6_loaded():
        return None
    from PySide6.QtCore import QPointF, QRectF, Qt  # type: ignore[import-not-found]
    from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap  # type: ignore[import-not-found]

    pm = QPixmap(32, 32)
    transparent = getattr(Qt.GlobalColor, "transparent", None) if hasattr(Qt, "GlobalColor") else getattr(Qt, "transparent")
    pm.fill(transparent)
    p = QPainter(pm)
    try:
        no_pen = getattr(Qt.PenStyle, "NoPen", None) if hasattr(Qt, "PenStyle") else getattr(Qt, "NoPen")
        p.setPen(no_pen)
        rect = QRectF(2, 2, 28, 28)
        p.setBrush(QBrush(QColor(235, 42, 46)))
        p.drawPie(rect, 0, 180 * 16)
        p.setBrush(QBrush(QColor(248, 248, 250)))
        p.drawPie(rect, 180 * 16, 180 * 16)
        p.fillRect(QRectF(2, 14, 28, 4), QColor(24, 24, 30))
        p.setBrush(QBrush(QColor(24, 24, 30)))
        p.drawEllipse(QPointF(16, 16), 5.5, 5.5)
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawEllipse(QPointF(16, 16), 3.0, 3.0)
        no_brush = getattr(Qt.BrushStyle, "NoBrush", None) if hasattr(Qt, "BrushStyle") else getattr(Qt, "NoBrush")
        p.setBrush(no_brush)
        p.setPen(QPen(QColor(24, 24, 30), 2.0))
        p.drawEllipse(rect)
    finally:
        p.end()
    return QIcon(pm)


def _choose_item_qt(items: list[str], prompt: str = "Pokepet") -> str | None:
    """Display a clean dark PySide6 quick-search popup dialog and return the chosen item."""
    if not ensure_pyside6_loaded():
        return None
    from PySide6.QtCore import Qt  # type: ignore[import-not-found]
    from PySide6.QtWidgets import (  # type: ignore[import-not-found]
        QApplication,
        QDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QPushButton,
        QVBoxLayout,
    )

    app = QApplication.instance()
    owns_app = app is None
    if app is None:
        app = QApplication(sys.argv[:1])

    dlg = QDialog()
    dlg.setWindowTitle(prompt)
    wt = getattr(Qt, "WindowType", Qt)
    dlg.setWindowFlags(
        getattr(wt, "Dialog") | getattr(wt, "WindowStaysOnTopHint")
    )
    dlg.resize(520, 440)
    dlg.setStyleSheet(
        """
        QDialog { background-color: #181825; color: #cdd6f4; }
        QLabel { color: #f5e0dc; font-weight: bold; font-size: 13px; }
        QLineEdit {
            background-color: #1e1e2e; color: #cdd6f4;
            border: 1px solid #45475a; border-radius: 6px; padding: 8px; font-size: 13px;
        }
        QListWidget {
            background-color: #1e1e2e; color: #cdd6f4;
            border: 1px solid #313244; border-radius: 6px; font-size: 12px;
        }
        QListWidget::item:selected { background-color: #45475a; color: #ffffff; }
        QPushButton {
            background-color: #313244; color: #cdd6f4; border: none;
            border-radius: 6px; padding: 6px 14px; font-weight: bold;
        }
        QPushButton:hover { background-color: #45475a; }
        """
    )

    layout = QVBoxLayout(dlg)
    header = QLabel(prompt)
    search_box = QLineEdit()
    search_box.setPlaceholderText("Rechercher (FR/EN, ex: dracaufeu, pikachu, #025)...")
    list_widget = QListWidget()

    def _populate(text: str = "") -> None:
        list_widget.clear()
        for it in filter_menu_items(items, text):
            list_widget.addItem(it)
        if list_widget.count() > 0:
            list_widget.setCurrentRow(0)

    _populate("")
    search_box.textChanged.connect(_populate)

    chosen: list[str | None] = [None]

    def _accept_current() -> None:
        cur = list_widget.currentItem()
        if cur is not None:
            chosen[0] = cur.text()
            dlg.accept()

    search_box.returnPressed.connect(_accept_current)
    list_widget.itemDoubleClicked.connect(lambda _it: _accept_current())

    btn_row = QHBoxLayout()
    ok_btn = QPushButton("Valider")
    cancel_btn = QPushButton("Annuler")
    ok_btn.clicked.connect(_accept_current)
    cancel_btn.clicked.connect(dlg.reject)
    btn_row.addStretch(1)
    btn_row.addWidget(cancel_btn)
    btn_row.addWidget(ok_btn)

    layout.addWidget(header)
    layout.addWidget(search_box)
    layout.addWidget(list_widget)
    layout.addLayout(btn_row)

    search_box.setFocus()
    dlg.activateWindow()
    dlg.raise_()
    dlg.exec()

    if owns_app:
        app.quit()
    return chosen[0]


def _pick_pokemon_from_menu(idx: PokemonIndex, prompt: str, shiny_only: bool = False) -> dict[str, Any] | None:
    pool = idx.eligible_random_pool(complete_only=True, base_only=False)
    pool.sort(key=lambda e: (e["dex"], 0 if e["is_base"] else 1, e["id"]))
    labels: list[str] = []
    by_label: dict[str, dict[str, Any]] = {}
    for e in pool:
        target = idx.get_shiny_variant(e, complete_only=True) if shiny_only else e
        if target is None:
            continue
        prefix = "✨ " if shiny_only else ""
        types_str = "/".join(target.get("types_fr") or target.get("types") or [])
        label = f"{prefix}#{target['dex_str']} {format_bilingual_name(target)} [{types_str}]"
        labels.append(label)
        by_label[label] = target
    chosen = _choose_item_qt(labels, prompt=prompt)
    return by_label.get(chosen) if chosen else None


def run_windows_menu(cli_bin: str) -> int:
    """Interactive PySide6 graphical Pokepet launcher menu on Windows (#67)."""
    if not ensure_pyside6_loaded():
        print("PySide6 est requis pour `pokepet menu` sous Windows.", file=sys.stderr)
        return 1

    running = is_running()
    st = send_ipc({"cmd": "status"}, timeout=0.5) if running else None
    paused = bool(st.get("paused")) if st else False

    actions = [
        "⚡ Invoquer un Pokémon (remplacer)",
        "➕ Ajouter un Pokémon",
        "✨ Invoquer un Shiny garanti",
        "🎲 Aléatoire (changer les Pokémon)",
        "⚔️ Attaquer !",
        ("▶️ Reprendre (resume)" if paused else "⏸️ Pause (mode sticker)"),
        "➖ Retirer un Pokémon",
        "👥 Charger une équipe sauvegardée",
        ("🛑 Arrêter pokepet" if running else "🚀 Démarrer (toggle)"),
        "📖 Ouvrir la documentation Obsidian",
    ]
    choice = _choose_item_qt(actions, prompt="Pokepet — Menu rapide")
    if not choice:
        return 0

    def _run_cli(args: list[str]) -> int:
        if cli_bin == "pokepet":
            cmd = [sys.executable, "-m", "pokepet.cli", *args]
        else:
            cmd = [cli_bin, *args]
        return subprocess.call(cmd)

    idx = PokemonIndex()
    if choice.startswith("⚡"):
        entry = _pick_pokemon_from_menu(idx, prompt="Invoquer Pokémon (FR/EN)")
        if entry:
            return _run_cli(["start", entry["id"]])
    elif choice.startswith("➕"):
        entry = _pick_pokemon_from_menu(idx, prompt="Ajouter Pokémon (FR/EN)")
        if entry:
            return _run_cli(["add", entry["id"]])
    elif choice.startswith("✨"):
        entry = _pick_pokemon_from_menu(idx, prompt="Invoquer Shiny ✨", shiny_only=True)
        if entry:
            return _run_cli(["start", entry["id"]])
    elif choice.startswith("🎲"):
        return _run_cli(["random"])
    elif choice.startswith("⚔️"):
        return _run_cli(["attack"])
    elif choice.startswith("▶️"):
        return _run_cli(["resume"])
    elif choice.startswith("⏸️"):
        return _run_cli(["pause"])
    elif choice.startswith("➖"):
        if st and st.get("pets"):
            items = [f"{p['name']} [{p['id']}]" for p in st["pets"]] + ["Tout retirer (all)"]
            picked = _choose_item_qt(items, prompt="Retirer Pokémon")
            if picked:
                target = "all" if picked.startswith("Tout retirer") else picked.rsplit("[", 1)[-1].rstrip("]")
                return _run_cli(["remove", target])
    elif choice.startswith("👥"):
        db = PokepetDB()
        teams = db.list_teams()
        db.close()
        if not teams:
            _choose_item_qt(["(Aucune équipe sauvegardée)"], prompt="Équipes")
            return 0
        picked = _choose_item_qt([t["name"] for t in teams], prompt="Charger équipe")
        if picked:
            for t in teams:
                if t["name"] == picked and t["entries"]:
                    return _run_cli(["start", *t["entries"]])
    elif choice.startswith("🛑") or choice.startswith("🚀"):
        return _run_cli(["toggle"])
    elif choice.startswith("📖"):
        return _run_cli(["doc"])
    return 0


class PokepetTrayController:
    """Discreet Windows QSystemTrayIcon for controlling a running overlay (#53)."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.tray: Any = None
        self.menu: Any = None
        self._status_action: Any = None
        self._pause_action: Any = None
        self._toggle_vis_action: Any = None
        self._manual_hidden: bool = False

    def start(self) -> bool:
        if not ensure_pyside6_loaded():
            return False
        from PySide6.QtGui import QAction  # type: ignore[import-not-found]
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon  # type: ignore[import-not-found]

        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False

        icon = create_pokeball_qicon()
        tray = QSystemTrayIcon(icon)
        tray.setToolTip("Pokepet — Compagnons Pokémon")

        menu = QMenu()
        menu.aboutToShow.connect(self._refresh_menu_labels)

        self._status_action = QAction("Pokepet : actif", menu)
        self._status_action.setEnabled(False)
        menu.addAction(self._status_action)
        menu.addSeparator()

        act_gui = QAction("🖥️ Ouvrir le Centre de contrôle", menu)
        act_gui.triggered.connect(self._on_open_control_center)
        menu.addAction(act_gui)

        act_search = QAction("🔍 Invoquer / Menu rapide (FR/EN)...", menu)
        act_search.triggered.connect(self._on_quick_search)
        menu.addAction(act_search)

        act_random = QAction("🎲 Aléatoire (Random)", menu)
        act_random.triggered.connect(self._on_random)
        menu.addAction(act_random)

        act_attack = QAction("⚔️ Attaquer !", menu)
        act_attack.triggered.connect(lambda: self.engine.trigger_all_attacks())
        menu.addAction(act_attack)

        self._pause_action = QAction("⏸️ Pause", menu)
        self._pause_action.triggered.connect(self._on_toggle_pause)
        menu.addAction(self._pause_action)

        shuf_menu = QMenu("🔄 Shuffle auto", menu)
        for label, mins in (("Toutes les 2 min", 2.0), ("Toutes les 5 min", 5.0), ("Toutes les 10 min", 10.0), ("Désactiver (off)", 0.0)):
            a = QAction(label, shuf_menu)
            a.triggered.connect(self._make_shuffle_cb(mins))
            shuf_menu.addAction(a)
        menu.addMenu(shuf_menu)

        self._toggle_vis_action = QAction("👁️ Masquer / Afficher (Toggle)", menu)
        self._toggle_vis_action.triggered.connect(self._on_toggle_visibility)
        menu.addAction(self._toggle_vis_action)

        menu.addSeparator()
        act_quit = QAction("🛑 Quitter Pokepet", menu)
        act_quit.triggered.connect(lambda: self.engine.shutdown())
        menu.addAction(act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()

        self.tray = tray
        self.menu = menu
        return True

    def _make_shuffle_cb(self, mins: float) -> Callable[[], None]:
        return lambda: self.engine.set_shuffle(mins, save=True)

    def _refresh_menu_labels(self) -> None:
        pets = getattr(self.engine, "pets", [])
        shuf = getattr(self.engine, "shuffle_minutes", 0.0)
        shuf_txt = f" · shuffle {shuf:g}m" if shuf > 0 else ""
        if self._status_action is not None:
            self._status_action.setText(f"Pokepet : {len(pets)} Pokémon{shuf_txt}")
        if self._pause_action is not None:
            self._pause_action.setText("▶️ Reprendre" if self.engine.paused else "⏸️ Pause")
        if self._toggle_vis_action is not None:
            self._toggle_vis_action.setText("👁️ Afficher" if self._manual_hidden else "👁️ Masquer")
        if self.tray is not None:
            names = ", ".join(p.pack.display_name for p in pets[:3])
            if len(pets) > 3:
                names += f" (+{len(pets) - 3})"
            self.tray.setToolTip(f"Pokepet ({len(pets)}) : {names or 'aucun'}")

    def _on_tray_activated(self, reason: Any) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon  # type: ignore[import-not-found]

        trig = getattr(QSystemTrayIcon.ActivationReason, "Trigger", None) if hasattr(QSystemTrayIcon, "ActivationReason") else getattr(QSystemTrayIcon, "Trigger", 3)
        dbl = getattr(QSystemTrayIcon.ActivationReason, "DoubleClick", None) if hasattr(QSystemTrayIcon, "ActivationReason") else getattr(QSystemTrayIcon, "DoubleClick", 2)
        if reason in (trig, dbl):
            self._on_open_control_center()

    def _on_open_control_center(self) -> None:
        if hasattr(self.engine, "open_control_center"):
            self.engine.open_control_center()

    def _on_random(self) -> None:
        count = max(1, len(self.engine.pets))
        self.engine._handle_ipc_command({"cmd": "replace", "random": True, "count": count})

    def _on_toggle_pause(self) -> None:
        self.engine.set_paused(not self.engine.paused)

    def _on_toggle_visibility(self) -> None:
        self._manual_hidden = not self._manual_hidden
        self.engine.set_manual_hidden(self._manual_hidden)

    def _on_quick_search(self) -> None:
        entry = _pick_pokemon_from_menu(self.engine.index, prompt="Invoquer un Pokémon (FR/EN)")
        if entry is not None:
            self.engine.set_pets_from_entries([entry], spread=True, record_source="tray")
            self.engine._save_state()

    def stop(self) -> None:
        if self.tray is not None:
            try:
                self.tray.hide()
            except Exception:
                pass
            self.tray = None
        self.menu = None


class WindowsMenuBackend(MenuBackend):
    """Native PySide6 quick-search launcher menu backend on Windows (#67)."""

    def detect_launcher(self) -> tuple[str, list[str]] | None:
        if ensure_pyside6_loaded():
            return ("pyside6", ["pyside6"])
        return None

    def choose_item(self, items: list[str], prompt: str = "Pokepet") -> str | None:
        return _choose_item_qt(items, prompt=prompt)

    def run_menu(self, cli_bin: str) -> int:
        return run_windows_menu(cli_bin)


__all__ = [
    "PokepetTrayController",
    "WindowsMenuBackend",
    "create_pokeball_qicon",
    "filter_menu_items",
    "run_windows_menu",
]
