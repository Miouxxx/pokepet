"""Graphical launcher menu `pokepet menu` auto-detecting fuzzel/rofi/wofi/walker (#67)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from ...index import PokemonIndex, format_bilingual_name
from ...ipc import is_running, send_ipc
from ...storage import PokepetDB
from ..base import MenuBackend


def detect_launcher() -> tuple[str, list[str]] | None:
    """Detect installed Wayland/X11 dmenu-compatible launcher."""
    if shutil.which("fuzzel"):
        return ("fuzzel", ["fuzzel", "--dmenu", "--prompt", "Pokepet ❯ "])
    if shutil.which("rofi"):
        cmd = ["rofi", "-dmenu", "-i", "-p", "Pokepet"]
        rofi_cfg = Path.home() / ".config" / "rofi" / "config.rasi"
        if rofi_cfg.is_file():
            cmd.extend(["-config", str(rofi_cfg)])
        return ("rofi", cmd)
    if shutil.which("wofi"):
        return ("wofi", ["wofi", "--dmenu", "-i", "--prompt", "Pokepet"])
    if shutil.which("walker"):
        return ("walker", ["walker", "--dmenu"])
    return None


def _run_dmenu(items: list[str], prompt: str = "Pokepet") -> str | None:
    detected = detect_launcher()
    if detected is None:
        print("Aucun launcher graphique détecté (fuzzel, rofi, wofi ou walker).", file=sys.stderr)
        return None
    name, base_cmd = detected
    cmd = list(base_cmd)
    if name == "rofi":
        for i, tok in enumerate(cmd):
            if tok == "-p" and i + 1 < len(cmd):
                cmd[i + 1] = prompt
    elif name == "fuzzel":
        for i, tok in enumerate(cmd):
            if tok == "--prompt" and i + 1 < len(cmd):
                cmd[i + 1] = f"{prompt} ❯ "
    elif name == "wofi":
        for i, tok in enumerate(cmd):
            if tok == "--prompt" and i + 1 < len(cmd):
                cmd[i + 1] = prompt

    try:
        proc = subprocess.run(
            cmd,
            input="\n".join(items) + "\n",
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    choice = proc.stdout.strip()
    return choice or None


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
    chosen = _run_dmenu(labels, prompt=prompt)
    return by_label.get(chosen) if chosen else None


def run_menu(cli_bin: str) -> int:
    """Interactive graphical menu for invoking, adding, removing, attacking, shiny, teams."""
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
    choice = _run_dmenu(actions, prompt="Pokepet")
    if not choice:
        return 0

    idx = PokemonIndex()
    if choice.startswith("⚡"):
        entry = _pick_pokemon_from_menu(idx, prompt="Invoquer Pokémon")
        if entry:
            return subprocess.call([cli_bin, "start", entry["id"]])
    elif choice.startswith("➕"):
        entry = _pick_pokemon_from_menu(idx, prompt="Ajouter Pokémon")
        if entry:
            return subprocess.call([cli_bin, "add", entry["id"]])
    elif choice.startswith("✨"):
        entry = _pick_pokemon_from_menu(idx, prompt="Invoquer Shiny ✨", shiny_only=True)
        if entry:
            return subprocess.call([cli_bin, "start", entry["id"]])
    elif choice.startswith("🎲"):
        return subprocess.call([cli_bin, "random"])
    elif choice.startswith("⚔️"):
        return subprocess.call([cli_bin, "attack"])
    elif choice.startswith("▶️"):
        return subprocess.call([cli_bin, "resume"])
    elif choice.startswith("⏸️"):
        return subprocess.call([cli_bin, "pause"])
    elif choice.startswith("➖"):
        if st and st.get("pets"):
            items = [f"{p['name']} [{p['id']}]" for p in st["pets"]] + ["Tout retirer (all)"]
            picked = _run_dmenu(items, prompt="Retirer Pokémon")
            if picked:
                target = "all" if picked.startswith("Tout retirer") else picked.rsplit("[", 1)[-1].rstrip("]")
                return subprocess.call([cli_bin, "remove", target])
    elif choice.startswith("👥"):
        db = PokepetDB()
        teams = db.list_teams()
        db.close()
        if not teams:
            _run_dmenu(["(Aucune équipe sauvegardée)"], prompt="Équipes")
            return 0
        picked = _run_dmenu([t["name"] for t in teams], prompt="Charger équipe")
        if picked:
            for t in teams:
                if t["name"] == picked and t["entries"]:
                    return subprocess.call([cli_bin, "start", *t["entries"]])
    elif choice.startswith("🛑") or choice.startswith("🚀"):
        return subprocess.call([cli_bin, "toggle"])
    elif choice.startswith("📖"):
        return subprocess.call([cli_bin, "doc"])
    return 0


class LinuxMenuBackend(MenuBackend):
    """Wayland/X11 dmenu-compatible launcher menu backend (fuzzel/rofi/wofi/walker)."""

    def detect_launcher(self) -> tuple[str, list[str]] | None:
        return detect_launcher()

    def choose_item(self, items: list[str], prompt: str = "Pokepet") -> str | None:
        return _run_dmenu(items, prompt=prompt)

    def run_menu(self, cli_bin: str) -> int:
        return run_menu(cli_bin)
