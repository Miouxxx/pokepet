"""Obsidian documentation generator, vault auto-detection, and `pokepet doc` launcher."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

from . import CONFIG_DIR, DOCS_DIR, SHARE_DIR, __version__, get_docs_dir, get_obsidian_json_path
from .config import PokepetConfig, load_config

OBSIDIAN_JSON_PATH = get_obsidian_json_path()
_INITIAL_OBSIDIAN_JSON_PATH = OBSIDIAN_JSON_PATH
_INITIAL_DOCS_DIR = DOCS_DIR
ROADMAP_PATH = SHARE_DIR / "ROADMAP_105.md"


def default_obsidian_json_path() -> Path:
    """Resolve obsidian.json path dynamically (%APPDATA%\\obsidian\\obsidian.json on Windows, ~/.config/obsidian/obsidian.json on Linux)."""
    if OBSIDIAN_JSON_PATH != _INITIAL_OBSIDIAN_JSON_PATH:
        return OBSIDIAN_JSON_PATH
    return get_obsidian_json_path()


def default_docs_dir() -> Path:
    """Resolve local docs directory dynamically for Linux/Windows while honoring test patches."""
    if DOCS_DIR != _INITIAL_DOCS_DIR:
        return DOCS_DIR
    return get_docs_dir()


def detect_obsidian_vault(
    cfg: PokepetConfig | None = None,
    obsidian_json_path: Path | None = None,
) -> tuple[Path | None, str | None]:
    """Detect active Obsidian vault path and name from config or obsidian.json."""
    c = cfg or load_config(create_if_missing=False)
    if c.obsidian_vault:
        p = Path(c.obsidian_vault).expanduser()
        if p.is_dir():
            return p, p.name

    obs_json = default_obsidian_json_path() if obsidian_json_path is None else Path(obsidian_json_path)
    if obs_json.is_file():
        try:
            data = json.loads(obs_json.read_text(encoding="utf-8"))
            vaults = data.get("vaults") if isinstance(data, dict) else {}
            if isinstance(vaults, dict):
                candidates: list[tuple[int, int, Path]] = []
                for info in vaults.values():
                    if not isinstance(info, dict):
                        continue
                    vpath = Path(str(info.get("path") or "")).expanduser()
                    if not vpath.is_dir():
                        continue
                    is_open = 1 if info.get("open") else 0
                    ts = int(info.get("ts") or 0)
                    candidates.append((is_open, ts, vpath))
                if candidates:
                    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
                    chosen = candidates[0][2]
                    return chosen, chosen.name
        except Exception:
            pass

    fallback_notes = Path.home() / "Notes"
    if (fallback_notes / ".obsidian").is_dir():
        return fallback_notes, fallback_notes.name

    return None, None


def _roadmap_summary() -> tuple[list[str], list[str]]:
    done: list[str] = []
    todo: list[str] = []
    if not ROADMAP_PATH.is_file():
        return done, todo
    for line in ROADMAP_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("- [x] "):
            done.append(s[6:])
        elif s.startswith("- [ ] "):
            todo.append(s[6:])
    return done, todo


def render_obsidian_markdown(cfg: PokepetConfig | None = None) -> str:
    """Render the complete Obsidian-compatible Markdown documentation for Pokepet."""
    done_items, todo_items = _roadmap_summary()
    total = len(done_items) + len(todo_items)
    done_section = "\n".join(f"- [x] {item}" for item in done_items) or "- (En cours de démarrage)"
    todo_section = "\n".join(f"- [ ] {item}" for item in todo_items[:30])
    if len(todo_items) > 30:
        todo_section += f"\n- *… et {len(todo_items) - 30} autres fonctionnalités dans `ROADMAP_105.md`*"
    if not todo_items:
        todo_section = "- 🎉 Toutes les fonctionnalités de la feuille de route sont terminées !"

    return f"""---
title: Pokepet — Documentation complète
tags:
  - pokepet
  - hyprland
  - wayland
  - pokemon
version: "{__version__}"
---

# Pokepet — Desktop Pets Pokémon multi-plateformes (Linux Wayland/Hyprland & Windows 10/11)

> [!tip] Accès rapide
> Ouvre cette note à tout moment depuis n'importe quel terminal avec `pokepet doc` (ou `pokepet docs`).

## Table des matières
- [[#Présentation & Fonctionnalités clés]]
- [[#Installation Windows 10/11 (`install.ps1`)]]
- [[#Matrice Linux (Arch/Hyprland) vs Windows 10/11]]
- [[#Commandes CLI]]
- [[#Raccourcis Hyprland]]
- [[#Configuration (`config.toml`)]]
- [[#Architecture technique]]
- [[#Avancement de la feuille de route (105 fonctionnalités)]]

---

## Présentation & Fonctionnalités clés

**Pokepet** est un overlay cross-platform natif (**Linux Wayland/Hyprland** en `GTK3 + gtk-layer-shell + Cairo` et **Windows 10/11** en `PySide6 + Win32 ctypes`) basé sur les sprites de **PMD SpriteCollab** :
- **Multi-écrans natif sur le contour extérieur unifié** : une surface transparente plein écran (100 % click-through par-dessus les barres/taskbar) par écran connecté avec hotplug automatique, scaling DPI mixte, traversées sans coupure au sol et au plafond, et mode `--floor-only` optionnel.
- **Rendu pixel-art net & faible CPU** : zéro lissage (`cairo.FILTER_NEAREST` / `QPainter` sans antialiasing), ombres natives `*-Shadow.png`, cache LRU, redessin événementiel par zones sales (`queue_draw_area` / `update(QRect)`) sans ghosting.
- **Taux de Shiny (1/10 par défaut)** : `--shiny-rate` (0.0 à 1.0), étoiles pixel-art scintillantes en continu (+ 1/16 Ultra-Shiny carrés), marqueur `✨` dans `status`.
- **Règle anti-doublon par forme (`dedup_key`)** : interdit les doublons normal/shiny/altcolor/genre d'une même forme, tout en permettant la coexistence de formes distinctes (`Charizard`, `Charizard (Mega X)`, `Charizard (Gigantamax)`).
- **Filtre qualité & animations procédurales** : le pool aléatoire n'inclut que les formes avec vrai `Walk` multi-frames (≥ 2 frames, 1 487 formes distinctes) ; les formes sans `Walk` natif invoquées manuellement bénéficient d'animations procédurales.
- **Démarrage automatique cross-platform** (`pokepet autostart enable|disable|status`), **configuration TOML**, **base SQLite WAL**, **mode `--debug-overlay`** et **benchmark intégré (`pokepet bench`)**.

---

## Installation Windows 10/11 (`install.ps1`)

Prérequis : **Python 3.11+** et **Git pour Windows** (aucun droit administrateur requis).

```powershell
git clone https://github.com/Miouxxx/pokepet.git
cd pokepet
.\\install.ps1 -Autostart
```

- Crée `.venv` et installe `pip install -e ".[windows]"` (`PySide6`, `Pillow`, `psutil`) + les scripts `pokepet` et `pokepetw` (sans console).
- Clone PMD SpriteCollab en sparse-checkout dans `%LOCALAPPDATA%\\pokepet\\SpriteCollab` et génère `%LOCALAPPDATA%\\pokepet\\index.json`.
- Ajoute `.venv\\Scripts` au `PATH` utilisateur Windows.
- Avec `-Autostart` : règle `%APPDATA%\\pokepet\\config.toml` (`count = 10`, `shuffle_minutes = 2.0`, `shiny_sound = true`) et crée le lanceur silencieux `%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\pokepet.vbs` (`pythonw.exe`).
- Désinstallation propre : `.\\uninstall.ps1` (ou `.\\uninstall.ps1 -PurgeData`).

---

## Matrice Linux (Arch/Hyprland) vs Windows 10/11

| Fonctionnalité | Linux (Arch / Hyprland) | Windows 10 / 11 |
| :--- | :--- | :--- |
| **Moteur & Rendu** | GTK3 + `gtk-layer-shell` + Cairo (`FILTER_NEAREST`) | PySide6 `QWidget` + `QPainter` pixel-art net |
| **Click-through** | `cairo.Region()` vide, `exclusive_zone = -1` | `WS_EX_LAYERED \\| TRANSPARENT \\| TOPMOST \\| TOOLWINDOW \\| NOACTIVATE` |
| **IPC** | Socket Unix `$XDG_RUNTIME_DIR/pokepet.sock` | TCP loopback authentifié `127.0.0.1` (`ipc.json`) |
| **Écrans & Hotplug** | `hyprctl monitors` + `Gdk.Display` | `QGuiApplication.screens()` / `EnumDisplayMonitors` + DPI mixte |
| **Fenêtres (`--windows`)** | `hyprctl clients -j` (flottantes uniquement) | `EnumWindows` + `GetWindowRect` (hors maximisées/plein écran) |
| **Curseur (`#16/#17/#22/#28`)** | `hyprctl cursorpos -j` | Win32 `GetCursorPos` (100 % click-through) |
| **Auto-pause plein écran (`#23`)** | `.socket2.sock` `fullscreen` | `SHQueryUserNotificationState` + fenêtre au premier plan |
| **Mode Stealth (`#24`)** | Détection OBS/PipeWire + masquage | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` |
| **Son Shiny 8-bit (`#31`)** | `pw-play` / `paplay` / `aplay` | `winsound.PlaySound(..., SND_ASYNC)` |
| **Notifications (`#76`, OFF défaut)** | `notify-send` | `winotify` ou toast PowerShell non bloquant |
| **Batterie & CPU (`#47/#48/#55`)** | `/sys/class/power_supply` (24/50 FPS), `/proc/stat` | `GetSystemPowerStatus` (24/60 FPS), `psutil`/`GetSystemTimes` |
| **Veille / Reprise (`#60`)** | DBus `logind` `PrepareForSleep` | `WM_POWERBROADCAST` + détection saut `dt` |
| **System Tray & Menu (`#53/#67`)** | `fuzzel`/`rofi`/`wofi`/`walker` + Quickshell/Waybar | `QSystemTrayIcon` + popup recherche FR/EN PySide6 |
| **Démarrage auto (`autostart`)** | `systemd --user` (`pokepet.service`) | Lanceur silencieux `Startup\\pokepet.vbs` (`pythonw.exe`) |
| **Logique RPG / Physique / Réseau** | 100 % partagée | 100 % partagée |

---

## Commandes CLI

| Commande | Description | Exemple |
| :--- | :--- | :--- |
| `pokepet start [noms...]` | Lance ou met à jour l'overlay | `pokepet start --count 3 --shuffle 5` |
| `pokepet stop` | Arrête proprement l'overlay | `pokepet stop` |
| `pokepet toggle` | Bascule démarrage / arrêt (restaure le dernier état) | `pokepet toggle` |
| `pokepet random [N]` | Remplace les Pokémon actifs par N formes aléatoires | `pokepet random 3 --shiny-rate 0.25` |
| `pokepet shuffle <min\\|off>` | Modifie ou coupe la rotation automatique à chaud | `pokepet shuffle 1` / `pokepet shuffle off` |
| `pokepet attack` | Déclenche une attaque sur tous les Pokémon actifs | `pokepet attack` |
| `pokepet duel [p1] [p2]` | Lance un duel avec barres de PV, K.O. et relève | `pokepet duel Dracaufeu Pikachu` |
| `pokepet follow [on\\|off]` | Mode compagnon (le Pokémon suit le curseur sur les bords) | `pokepet follow on` |
| `pokepet pet` / `grab` | Mode caresse (Joy + cœurs) ou attraper/lancer temporaire (5 s) | `pokepet pet` |
| `pokepet stealth [on\\|off\\|auto]` | Masquage automatique en partage d'écran / OBS | `pokepet stealth auto` |
| `pokepet zen [on\\|off]` | Mode Zen / Focus (opacité 30 %, marche calme) | `pokepet zen on` |
| `pokepet dex [--shiny\\|--missing]` | Consulte le Pokédex local SQLite et le Charme Chroma | `pokepet dex --shiny` |
| `pokepet shiny-stats` | Statistiques de Shiny Hunting (phases, taux, historique) | `pokepet shiny-stats` |
| `pokepet team <action>` | Gère les équipes (`save`/`load`/`list`/`delete`/`rotate`) | `pokepet team rotate alpha --active 2` |
| `pokepet pc <action>` | Boîtes PC (`list`/`summon`/`release`/`rename`) | `pokepet pc list` |
| `pokepet mega [nom]` | Méga-Évolution temporaire avec flash arc-en-ciel | `pokepet mega Dracaufeu` |
| `pokepet berry [nom]` / `egg [s]` | Lâche une baie pixel-art ou pose un Œuf Pokémon | `pokepet berry Oran` |
| `pokepet wild` / `catch` | Fait apparaître / capture un Pokémon sauvage (PC) | `pokepet catch` |
| `pokepet everstone` / `nickname` | Bloque l'évolution (Pierre Stase) ou donne un surnom | `pokepet nickname Dracaufeu Ignis` |
| `pokepet celebrate` / `fail` | Déclenche joie ou grimace (hooks Zsh/Neovim/build) | `pokepet celebrate` |
| `pokepet pomo [trav] [pause]` | Mode Pomodoro intégré (ou `pokepet pomo stop`) | `pokepet pomo 25 5` |
| `pokepet bar-status` | Sortie JSON pour module Quickshell Rumda / Waybar | `pokepet bar-status` |
| `pokepet userdata` | Affiche le dossier `userdata/` synchronisable (Syncthing) | `pokepet userdata` |
| `pokepet web start\\|stop` | Mini-API HTTP + interface web mobile responsive | `pokepet web start --port 8765` |
| `pokepet link <action>` | Traversée multi-PC via TCP/JSON HMAC (LAN/Tailscale) | `pokepet link start --peer <ip-pair>:8767` |
| `pokepet add [noms...]` | Ajoute un ou plusieurs Pokémon à la volée | `pokepet add "Charizard (Mega X)"` |
| `pokepet remove <cible\\|all>` | Retire un Pokémon actif à la volée | `pokepet remove pikachu` |
| `pokepet status` | Affiche l'état, le mode, le périmètre, les écrans et chaque Pokémon | `pokepet status` |
| `pokepet search <terme>` | Cherche un Pokémon/forme (FR/EN/fuzzy + aperçu Kitty) | `pokepet search dracofeu` |
| `pokepet info <nom>` | Fiche détaillée (FR/EN, types, gen, vitesse, évolutions, animations) | `pokepet info Dracaufeu` |
| `pokepet scale <facteur>` | Modifie l'échelle pixel-art à chaud (0.5 à 8.0) | `pokepet scale 2.5` |
| `pokepet speed <mult>` | Modifie la vitesse à chaud (0.1 à 5.0) | `pokepet speed 1.5` |
| `pokepet opacity <0.1..1>` | Modifie l'opacité globale à chaud | `pokepet opacity 0.7` |
| `pokepet tint <#hex\\|off>` | Applique ou retire une teinte couleur légère | `pokepet tint "#89b4fa"` |
| `pokepet labels [sec]` | Affiche les étiquettes de noms pixel-art temporaires | `pokepet labels 4` |
| `pokepet pause` / `resume` | Fige les Pokémon en place (mode sticker) ou reprend | `pokepet pause` |
| `pokepet fav` / `blacklist` | Gère favoris et blacklist (`add`/`rm`/`list`) | `pokepet fav add Pikachu` |
| `pokepet history [N]` | Affiche l'historique SQLite des apparitions | `pokepet history 20` |
| `pokepet menu` | Ouvre le sélecteur graphique (Linux `rofi`/`fuzzel`/`wofi`/`walker`, Windows PySide6) | `pokepet menu` |
| `pokepet autostart <action>` | Active/désactive/vérifie le démarrage auto (Linux `systemd --user` / Windows Startup) | `pokepet autostart enable --count 10 --shuffle 2 --sound` |
| `pokepet update-sprites` | Met à jour `SpriteCollab` (`git pull`) et réindexe `index.json` | `pokepet update-sprites` |
| `pokepet list` | Affiche les statistiques de l'index et du pool aléatoire | `pokepet list` |
| `pokepet bench [secondes]` | Mesure CPU %, RAM RSS, `queue_draw_area`/s et surfaces en cache | `pokepet bench` |
| `pokepet doc` / `docs` | Synchronise cette documentation et l'ouvre dans Obsidian | `pokepet doc` |

### Options utiles de `pokepet start` (et surcharges `--[no-]*`)
```bash
pokepet start Dracaufeu Pikachu                                   # défauts riches : free-flight, real-scale, effets visuels & RPG passifs
pokepet start Dracaufeu --no-free-flight --no-real-scale          # surcharger n'importe quel défaut à la volée (persisté pour toggle)
pokepet start Dracaufeu --sound --windows                         # activer le son shiny 8-bit et les fenêtres flottantes
pokepet start Pikachu Évoli --corners --no-cursor-react           # gardiens d'angles sans réaction au curseur
pokepet start --count 3 --gen 1,2 --type feu,eau --rarity-weights # filtres avancés + rareté pondérée
pokepet start Dracaufeu --speed 1.5 --opacity 0.85                # noms FR/EN/fuzzy, vitesse, opacité
pokepet start Ectoplasma --tint "#89b4fa" --no-night-tint         # teinte fixe personnalisée
pokepet start --count 3 --favorites-only                          # tirer uniquement parmi les favoris
pokepet start --restore                                           # restaurer exactement la dernière session
pokepet start --count 2 --shuffle 5 --scale 3                     # rotation toutes les 5 min, échelle x3
pokepet start --count 2 --shiny-rate 1.0                          # 100 % shiny garanti
pokepet start --count 2 --floor-only                              # marche limitée au sol uniquement
pokepet start --count 2 --debug-overlay                           # affiche périmètre, zones sales, fenêtres et vecteurs
```
Flags booléens réversibles (`--flag` / `--no-flag`) disponibles sur `start` et `random` :
`--[no-]free-flight`, `--[no-]real-scale`, `--[no-]sound`, `--[no-]shiny-notify`, `--[no-]shadows`, `--[no-]pokeball`, `--[no-]particles`, `--[no-]aura`, `--[no-]music`, `--[no-]cursor-react`, `--[no-]cursor-fade`, `--[no-]fullscreen-pause`, `--[no-]night-tint`, `--[no-]day-night`, `--[no-]evolutions`, `--[no-]wild`, `--[no-]berries`, `--[no-]windows`, `--[no-]screen-jumps`.

---

## Raccourcis Hyprland

Exemple à ajouter dans `~/.config/hypr/hyprland.conf` (ou ton gestionnaire de raccourcis) :

| Raccourci | Action |
| :--- | :--- |
| `SUPER + SHIFT + P` | `pokepet toggle` (allumer / éteindre) |
| `SUPER + ALT + P` | `pokepet attack` (déclencher une attaque) |
| `SUPER + SHIFT + ALT + P` | `pokepet random` (nouveaux Pokémon aléatoires) |
| `SUPER + CTRL + P` | `pokepet menu` (sélecteur graphique rofi/fuzzel) |

---

## Configuration (`config.toml`)

> [!note] Emplacement
> Fichier généré automatiquement : `~/.config/pokepet/config.toml` (respecte `$XDG_CONFIG_HOME`)
> Base SQLite (mode WAL) : `~/.local/share/pokepet/pokepet.db` (respecte `$XDG_DATA_HOME`)

Les effets visuels, d'ambiance, système (auto-pause plein écran, stealth `auto`, mode éco batterie), vol libre (`free_flight`), taille proportionnelle (`real_scale`) et RPG passifs sont **activés par défaut**. Les options réseau, audio (`shiny_sound`), notifications bureau shiny (`shiny_notify`), palette wallpaper, météo, clavier et sauts sur fenêtres tiling (`walk_on_windows`, `screen_jumps`) restent **désactivées par défaut**. Sections principales :
- `[general]` : `count` (`1`), `scale`, `layer`, `floor_only`, `shuffle_minutes`, `shiny_rate`, `speed_multiplier`, `opacity`, `real_scale` (`true`), `debug_overlay`.
- `[visuals]` : `shadows` (`true`), `mega_legendary_aura` (`true`), `type_particles` (`true`), `pokeball_fx` (`true`), `tint`, `night_tint` (`true`), `wallpaper_palette` (`false`), `lru_cache_size`.
- `[behavior]` : `walk_on_windows` (`false`), `windows_floating_only` (`true`), `screen_jumps` (`false`), `free_flight` (`true`), `day_night_cycle` (`true`), `cursor_reaction` (`true`), `cursor_fade` (`true`), `auto_pause_fullscreen` (`true`), `stealth_auto` (`true` → mode `"auto"`), `battery_eco` (`true`), `typing_reaction` (`false`).
- `[rpg]` : `evolution_enabled` (`true`), `rarity_weights` (`false`), `wild_encounters` (`true`), `falling_berries` (`true`), `shiny_sound` (`false`), `shiny_notify` (`false`).
- `[integrations]` : `music_dance` (`true`), `cpu_reaction`, `battery_reaction`, `dbus_notifications`, `weather_enabled` (`false`).
- `[network]` : `web_enabled`, `webhook_enabled`, `mqtt_enabled`, `link_enabled`, `discord_rpc` (tous `false` par défaut).
- `[docs]` : `obsidian_vault` (vide = auto-détection via `~/.config/obsidian/obsidian.json`), `obsidian_folder`.

---

## Architecture technique

Package modulaire dans `~/.local/share/pokepet/pokepet/` (avec shims de compatibilité `pokepet_engine.py`, `pokepet_index.py` et `~/.local/bin/pokepet`) :
- `pokepet/index.py` — Indexation rapide FR/EN/fuzzy, `dedup_key`, `get_shiny_variant`, `pick_random` (`has_real_walk`, filtres avancés).
- `pokepet/physics.py` — Périmètre extérieur unifié (`build_union_outer_perimeter`), physique curviligne, particules shiny/Ultra-Shiny, virages lissés 150 ms, animations procédurales.
- `pokepet/behaviors.py` — Marche sur fenêtres flottantes (`--windows`), sauts paraboliques, gravité/rebonds, vol libre, bulles d'émotions, particules d'attaque par type, mini-combats & Mode Duel (ancrage strict au périmètre par défaut pour Hyprland tiling).
- `pokepet/interactions.py` — Suivi/esquive/fade curseur click-through, modes temporaires `pet`/`grab`, détection stealth/screencast, gardiens d'angles.
- `pokepet/rpg.py` — Charme Chroma, son rétro 8-bit (`pw-play`), évolutions, Méga-Évolutions, baies, Œufs, captures sauvages, météo Open-Meteo, notifications `notify-send`.
- `pokepet/integrations.py` — CPU/GPU sans réveil D3cold, batterie & mode éco, MPRIS/playerctl, Pomodoro, Webhook/MQTT, `logind` `PrepareForSleep`, teinte nocturne, palette wallpaper, accueil quotidien.
- `pokepet/network.py` — Mini-API HTTP & Web UI mobile (`pokepet web`), traversée multi-PC HMAC (`pokepet link`), Discord Rich Presence IPC pur Python.
- `pokepet/platform/linux/` — Backend Wayland/Hyprland GTK3 + `gtk-layer-shell` + Cairo (`engine.py`, `render.py`, `system.py`, `menu.py`, `hypr.py`).
- `pokepet/platform/windows/` — Backend Windows 10/11 PySide6 + Win32 ctypes (`engine.py`, `render.py`, `system.py`, `menu.py`).
- `pokepet/ipc.py` — Transport IPC cross-platform (socket Unix Linux / TCP loopback authentifié Windows).
- `pokepet/config.py` / `storage.py` / `bench.py` / `menu.py` / `preview.py` / `docs.py` / `cli.py` — Config TOML, SQLite WAL, benchmark, menu graphique, aperçu Kitty, doc Obsidian, `autostart` et CLI (`pokepet` / `pokepetw`).
- `install.ps1` & `uninstall.ps1` — Installeur et désinstalleur PowerShell utilisateur Windows 10/11 (sans droits admin).
- `integrations/` & `native/` & `packaging/arch/PKGBUILD` — Hook Zsh, widget Quickshell Rumda, Waybar, Neovim, service systemd user, prototype C natif et packaging Arch.
- `tests/` — Suite de tests permanente (`pytest`), incluant `tests/test_platform_cross.py` et `tests/test_windows_backend.py`.

---

## Avancement de la feuille de route (105 fonctionnalités)

> [!info] Progression
> **{len(done_items)} / {total}** étapes cochées dans `~/.local/share/pokepet/ROADMAP_105.md`.

### Fonctionnalités actives / validées
{done_section}

### Prochaines étapes prévues
{todo_section}
"""


def sync_docs(cfg: PokepetConfig | None = None) -> dict[str, Any]:
    """Generate Pokepet.md in the local docs dir and sync to active Obsidian vault if found."""
    c = cfg or load_config(create_if_missing=False)
    content = render_obsidian_markdown(c)

    docs_dir = default_docs_dir()
    docs_dir.mkdir(parents=True, exist_ok=True)
    local_doc = docs_dir / "Pokepet.md"
    local_doc.write_text(content, encoding="utf-8")

    vault_path, vault_name = detect_obsidian_vault(c)
    vault_doc: Path | None = None
    rel_note = f"{c.obsidian_folder}/Pokepet"
    if vault_path is not None:
        try:
            target_dir = vault_path / c.obsidian_folder
            target_dir.mkdir(parents=True, exist_ok=True)
            vault_doc = target_dir / "Pokepet.md"
            vault_doc.write_text(content, encoding="utf-8")
        except OSError:
            vault_doc = None

    uri: str | None = None
    if vault_name and vault_doc is not None:
        q_vault = urllib.parse.quote(vault_name, safe="")
        q_file = urllib.parse.quote(rel_note, safe="")
        uri = f"obsidian://open?vault={q_vault}&file={q_file}"

    return {
        "local_doc": local_doc,
        "vault_path": vault_path,
        "vault_name": vault_name,
        "vault_doc": vault_doc,
        "uri": uri,
    }


def open_docs(cfg: PokepetConfig | None = None, no_launch: bool = False) -> dict[str, Any]:
    """Sync documentation and open it cleanly in Obsidian (detached) with graceful fallback."""
    info = sync_docs(cfg)
    if no_launch:
        info["launched"] = False
        return info

    from .platform import get_system_backend

    uri = info.get("uri")
    local_doc: Path = info["local_doc"]
    launched, method = get_system_backend().open_obsidian_uri(uri, local_doc)

    info["launched"] = launched
    info["method"] = method
    return info
