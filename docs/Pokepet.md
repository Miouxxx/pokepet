---
title: Pokepet — Documentation complète
tags:
  - pokepet
  - hyprland
  - wayland
  - pokemon
version: "2.0.0"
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
.\install.ps1 -Autostart
```

- Crée `.venv` et installe `pip install -e ".[windows]"` (`PySide6`, `Pillow`, `psutil`) + les scripts `pokepet` et `pokepetw` (sans console).
- Clone PMD SpriteCollab en sparse-checkout dans `%LOCALAPPDATA%\pokepet\SpriteCollab` et génère `%LOCALAPPDATA%\pokepet\index.json`.
- Ajoute `.venv\Scripts` au `PATH` utilisateur Windows.
- Avec `-Autostart` : règle `%APPDATA%\pokepet\config.toml` (`count = 10`, `shuffle_minutes = 2.0`, `shiny_sound = true`) et crée le lanceur silencieux `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\pokepet.vbs` (`pythonw.exe`).
- Désinstallation propre : `.\uninstall.ps1` (ou `.\uninstall.ps1 -PurgeData`).

---

## Matrice Linux (Arch/Hyprland) vs Windows 10/11

| Fonctionnalité | Linux (Arch / Hyprland) | Windows 10 / 11 |
| :--- | :--- | :--- |
| **Moteur & Rendu** | GTK3 + `gtk-layer-shell` + Cairo (`FILTER_NEAREST`) | PySide6 `QWidget` + `QPainter` pixel-art net |
| **Click-through** | `cairo.Region()` vide, `exclusive_zone = -1` | `WS_EX_LAYERED \| TRANSPARENT \| TOPMOST \| TOOLWINDOW \| NOACTIVATE` |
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
| **Démarrage auto (`autostart`)** | `systemd --user` (`pokepet.service`) | Lanceur silencieux `Startup\pokepet.vbs` (`pythonw.exe`) |
| **Logique RPG / Physique / Réseau** | 100 % partagée | 100 % partagée |

---

## Commandes CLI

| Commande | Description | Exemple |
| :--- | :--- | :--- |
| `pokepet start [noms...]` | Lance ou met à jour l'overlay | `pokepet start --count 3 --shuffle 5` |
| `pokepet stop` | Arrête proprement l'overlay | `pokepet stop` |
| `pokepet toggle` | Bascule démarrage / arrêt (restaure le dernier état) | `pokepet toggle` |
| `pokepet random [N]` | Remplace les Pokémon actifs par N formes aléatoires | `pokepet random 3 --shiny-rate 0.25` |
| `pokepet shuffle <min\|off>` | Modifie ou coupe la rotation automatique à chaud | `pokepet shuffle 1` / `pokepet shuffle off` |
| `pokepet attack` | Déclenche une attaque sur tous les Pokémon actifs | `pokepet attack` |
| `pokepet duel [p1] [p2]` | Lance un duel avec barres de PV, K.O. et relève | `pokepet duel Dracaufeu Pikachu` |
| `pokepet follow [on\|off]` | Mode compagnon (le Pokémon suit le curseur sur les bords) | `pokepet follow on` |
| `pokepet pet` / `grab` | Mode caresse (Joy + cœurs) ou attraper/lancer temporaire (5 s) | `pokepet pet` |
| `pokepet stealth [on\|off\|auto]` | Masquage automatique en partage d'écran / OBS | `pokepet stealth auto` |
| `pokepet zen [on\|off]` | Mode Zen / Focus (opacité 30 %, marche calme) | `pokepet zen on` |
| `pokepet dex [--shiny\|--missing]` | Consulte le Pokédex local SQLite et le Charme Chroma | `pokepet dex --shiny` |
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
| `pokepet web start\|stop` | Mini-API HTTP + interface web mobile responsive | `pokepet web start --port 8765` |
| `pokepet link <action>` | Traversée multi-PC via TCP/JSON HMAC (LAN/Tailscale) | `pokepet link start --peer <ip-pair>:8767` |
| `pokepet add [noms...]` | Ajoute un ou plusieurs Pokémon à la volée | `pokepet add "Charizard (Mega X)"` |
| `pokepet remove <cible\|all>` | Retire un Pokémon actif à la volée | `pokepet remove pikachu` |
| `pokepet status` | Affiche l'état, le mode, le périmètre, les écrans et chaque Pokémon | `pokepet status` |
| `pokepet search <terme>` | Cherche un Pokémon/forme (FR/EN/fuzzy + aperçu Kitty) | `pokepet search dracofeu` |
| `pokepet info <nom>` | Fiche détaillée (FR/EN, types, gen, vitesse, évolutions, animations) | `pokepet info Dracaufeu` |
| `pokepet scale <facteur>` | Modifie l'échelle pixel-art à chaud (0.5 à 8.0) | `pokepet scale 2.5` |
| `pokepet speed <mult>` | Modifie la vitesse à chaud (0.1 à 5.0) | `pokepet speed 1.5` |
| `pokepet opacity <0.1..1>` | Modifie l'opacité globale à chaud | `pokepet opacity 0.7` |
| `pokepet tint <#hex\|off>` | Applique ou retire une teinte couleur légère | `pokepet tint "#89b4fa"` |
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
> **107 / 107** étapes cochées dans `~/.local/share/pokepet/ROADMAP_105.md`.

### Fonctionnalités actives / validées
- [x] V0.1 Documentation Obsidian complète (`~/.local/share/pokepet/docs/Pokepet.md` + sync vault actif) & commande `pokepet doc` / `pokepet docs`
- [x] V0.2 Refactorisation en package modulaire `~/.local/share/pokepet/pokepet/` (compatibilité complète avec `pokepet_engine.py`, `pokepet_index.py`, `~/.local/bin/pokepet`)
- [x] #105 Suite de tests permanente `tests/` exécutable via `pytest` (et `unittest` fallback)
- [x] #69 Fichier de configuration `~/.config/pokepet/config.toml` (`tomllib`, génération automatique commentée)
- [x] #93 Base SQLite légère `~/.local/share/pokepet/pokepet.db` (mode WAL)
- [x] #98 Mode `--debug-overlay` (périmètre extérieur, zones sales `queue_draw_area`, fenêtres détectées, vecteurs de direction)
- [x] #64 Commande `pokepet bench` (mesure 5 s : CPU %, RAM RSS, `queue_draw_area`/s, surfaces en cache)
- [x] #65 Enrichissement `index.json` : noms FR officiels, génération, types, taille, stat Vitesse, couleur Pokédex, chaîne d'évolution (FR et EN acceptés partout)
- [x] #66 Recherche tolérante aux fautes (fuzzy search + suppression d'accents) dans `search`, `start`, `add`
- [x] #67 Sélecteur graphique `pokepet menu` (détection auto fuzzel/rofi/wofi/walker/quickshell) + raccourci Hyprland/Rumda sans conflit
- [x] #68 Autocomplétion Zsh complète (`_pokepet`) installée dans `$fpath` utilisateur
- [x] #70 Favoris & blacklist (`pokepet fav add/rm/list`, `pokepet blacklist add/rm/list`, `--favorites-only`)
- [x] #71 Aperçu pixel-art Kitty (`$TERM == xterm-kitty` ou `--preview`) dans `pokepet search` et `pokepet info`
- [x] #72 Fiche détaillée `pokepet info <nom>` (FR/EN, types, gen, vitesse, taille, formes, shiny, animations & nb frames)
- [x] #73 Changement d'échelle à chaud (`pokepet scale <facteur>`)
- [x] #74 Réglage de vitesse à chaud (`pokepet speed <multiplicateur>`)
- [x] #75 Commandes `pokepet pause` et `pokepet resume`
- [x] #77 Historique des apparitions (`pokepet history [N]`, SQLite)
- [x] #78 Commande `pokepet update-sprites` (`git pull` sparse-checkout + réindexation)
- [x] #89 Dossier `~/.local/share/pokepet/custom/` pour spritesheets personnalisés
- [x] #97 Profils automatiques selon la signature des écrans connectés dans `config.toml`
- [x] #104 Sauvegarde complète de session et restauration au redémarrage (`--restore`)
- [x] #79 Ombres portées natives via `*-Shadow.png` de SpriteCollab (configurable)
- [x] #80 Aura pixel-art subtile pour Méga-Évolutions et Légendaires
- [x] #81 Micro-particules élémentaires d'ambiance selon le type (optionnelles)
- [x] #82 Opacité globale configurable (`--opacity 0.1..1.0` et `pokepet opacity`)
- [x] #83 Offsets et ancrages fins de `AnimData.xml` (`ShadowOffset`, centre de frame)
- [x] #84 Virages lissés dans les coins (~150 ms d'interpolation d'angle)
- [x] #85 Transitions de sommeil (`EventSleep`, `Wake`, `Sleep`)
- [x] #86 Z-order déterministe entre Pokémon qui se croisent
- [x] #87 Teinte/balance de couleur légère optionnelle (`--tint` / `config.toml`)
- [x] #88 Mini-étiquette de nom pixel-art temporaire (`pokepet labels [secondes]`) avec `✨`
- [x] #90 Effet translucide temporaire pour les Pokémon Spectre (attaque / changement de bord)
- [x] #91 Cache LRU borné des surfaces Cairo pré-scalées
- [x] #92 Redessin strictement événementiel par écran (ne redessine un écran que si un Pokémon visible change)
- [x] #94 Purge explicite des caches et audit mémoire (test automatisé stabilité RAM sur cycles shuffle)
- [x] #102 Contraste adaptatif des étoiles shiny (contour sombre 1 px)
- [x] #103 Support complet du scaling fractionnaire mixte entre écrans Hyprland
- [x] #1 Marcher sur le bord supérieur des fenêtres visibles (`hyprctl clients -j` + socket2, `--windows`)
- [x] #2 Sauter en parabole de gravité entre deux fenêtres proches ou d'une fenêtre vers le sol
- [x] #3 Chute avec gravité + léger rebond à l'atterrissage (fermeture/déplacement de fenêtre ou lâcher du plafond)
- [x] #4 Vol libre en trajectoire sinusoïdale douce pour type Vol / lévitants (option activable)
- [x] #5 Mini parties de chat et de la souris entre deux Pokémon
- [x] #6 Rythme jour/nuit (bâillements et siestes le soir + bulles `Zzz` pixel-art)
- [x] #7 Bulle d'exclamation `!` rouge avant une interaction ou un duel
- [x] #8 Bulles d'émotions pixel-art contextuelles (cœur, note, `?`, colère, sueur)
- [x] #9 Vitesse de marche modulée par la vraie stat Vitesse du Pokédex
- [x] #10 Échelle proportionnelle optionnelle (`--real-scale`, bornée)
- [x] #11 Animation d'apparition et de rappel en Poké Ball
- [x] #12 Particules d'attaque pixel-art Cairo adaptées au type du Pokémon
- [x] #13 Mini-combats chorégraphiés lors des croisements (2–3 coups + `Hurt`)
- [x] #14 Mode Duel (`pokepet duel [poke1] [poke2]`) avec barres de PV pixel-art, `Faint`/K.O. et relève
- [x] #15 Petits nuages de poussière pixel-art aux démarrages rapides, atterrissages et dashs
- [x] #16 Réaction au curseur en restant 100 % click-through (`hyprctl cursorpos`)
- [x] #17 Mode compagnon (`pokepet follow [on|off]`)
- [x] #18 Mode caresse temporaire (`pokepet pet`, hitbox 5 s → `Joy` + pluie de cœurs, retour click-through)
- [x] #19 Mode attraper/lancer temporaire (saisie souris + lancer avec rebonds physiques, retour click-through)
- [x] #20 Réaction optionnelle au rythme de frappe (sans keylogger : signal/hook volontaire ou compteur neutre)
- [x] #21 Comportement cache-cache aux bords de l'écran
- [x] #22 Esquive du curseur (petit saut `Hop` quand la souris arrive rapidement)
- [x] #23 Auto-pause intelligente en plein écran (écoute `.socket2.sock` Hyprland, 0 % CPU en fullscreen)
- [x] #24 Mode Partage d'écran / Stealth (`pokepet stealth [on|off|auto]`, détection screencast/OBS/PipeWire)
- [x] #25 Presets / ambiances de Pokémon par workspace Hyprland dans `config.toml`
- [x] #26 Petite réaction (saut ou glissade) lors du changement de workspace Hyprland
- [x] #27 Mode gardiens d'angles (`--corners`)
- [x] #28 Opacité intelligente sous le curseur (~25 % à moins de 60 px d'un Pokémon)
- [x] #59 Mode Zen / Focus (`pokepet zen [on|off]`, opacité 30 % + marche lente/calme)
- [x] #29 Pokédex local automatique en SQLite (`pokepet dex [--shiny] [--missing]`)
- [x] #30 Statistiques de Shiny Hunting (`pokepet shiny-stats`)
- [x] #31 Son rétro discret optionnel (`pw-play`, WAV 8-bit synthétisé en Python, mute par défaut)
- [x] #32 Évolution dans le temps passé à l'écran (flash blanc + Pierre Stase `pokepet everstone`)
- [x] #33 Filtres avancés (`--gen 1..9`, `--type feu,eau`, `--megas`, `--starters`, `--legendaries`)
- [x] #34 Équipes sauvegardées (`pokepet team save/load/list/delete <nom>`)
- [x] #35 Mode rotation sur équipe de 6 (`pokepet team rotate <nom> --active 2 --interval 3`)
- [x] #36 Niveau d'amitié persistant par Pokémon (débloque plus souvent `Dance`, `Pose`, `Joy`, cœurs)
- [x] #37 Rencontres sauvages à capturer (`pokepet catch` + Poké Ball + secousses + capture)
- [x] #38 Boîtes PC (`pokepet pc list/summon/release/rename`)
- [x] #39 Option `--rarity-weights` (Légendaires, Fabuleux, Méga plus rares)
- [x] #40 Charme Chroma déblocable selon la complétion du Pokédex local
- [x] #41 Méga-Évolution à la demande (`pokepet mega [nom]`, flash arc-en-ciel + forme Méga temporaire)
- [x] #42 Baies pixel-art (`pokepet berry` + chute occasionnelle, course et repas)
- [x] #43 Mode Œuf Pokémon (`pokepet egg`, tremblements progressifs + éclosion + chance shiny)
- [x] #44 Ultra-Shiny « carrés » (1 shiny sur 16 avec carrés brillants)
- [x] #45 Surnoms personnalisés (`pokepet nickname <cible> <surnom>`)
- [x] #46 Mode météo réelle optionnel (`--weather`, Open-Meteo sans clé API, cache 30 min)
- [x] #76 Notification bureau discrète (`notify-send` + miniature PNG du sprite) à l'apparition d'un Shiny
- [x] #47 Réaction à la charge CPU/GPU (`/proc/stat` + sysfs sans réveiller dGPU en D3cold)
- [x] #48 Réaction batterie & chargeur (`/sys/class/power_supply`)
- [x] #49 Danse sur la musique via `playerctl` / MPRIS
- [x] #50 Réaction légère aux notifications bureau (`Gio.DBus` `org.freedesktop.Notifications`, optionnelle)
- [x] #51 Commandes `pokepet celebrate` / `pokepet fail` + hook Zsh optionnel (`pokepet-hook`)
- [x] #52 Mode Pomodoro intégré (`pokepet pomo [travail_min] [pause_min]` / `pokepet pomo stop`)
- [x] #53 Widget barre de statut (Rumda/Quickshell/Waybar) + `pokepet bar-status` JSON
- [x] #54 Service utilisateur `~/.config/systemd/user/pokepet.service`
- [x] #55 Mode éco batterie automatique (24 FPS sur batterie, 60 FPS sur secteur)
- [x] #56 Plugin/snippet Lua optionnel pour Neovim (`~/.config/nvim`)
- [x] #57 Endpoint Webhook HTTP local léger (+ option MQTT si `paho-mqtt` présent)
- [x] #58 Séparation données utilisateur (`~/.local/share/pokepet/userdata/`) vs cache lourd `SpriteCollab/`
- [x] #60 Gestion mise en veille `logind` via DBus `PrepareForSleep`
- [x] #61 Teinte nocturne automatique (après 23h, configurable)
- [x] #62 Mode palette accordée au wallpaper actuel (Hyprland/Rumda + Pillow)
- [x] #63 Animation d'accueil (`Wave`/`Joy`) au premier lancement de la journée
- [x] #95 Structure GitHub (`README.md`, `LICENSE`, `pyproject.toml`, `.gitignore`) + `PKGBUILD` Arch Linux validé
- [x] #96 Prototype natif léger en C (`~/.local/share/pokepet/native/`) avec `gtk-layer-shell` pour benchmark RAM/CPU
- [x] #99 Mini-API HTTP locale + interface web mobile responsive (`pokepet web start`, désactivée par défaut)
- [x] #100 Traversée d'écran entre deux PC (`pokepet link`, TCP/JSON avec secret partagé, LAN/Tailscale)
- [x] #101 Intégration Discord Rich Presence optionnelle (socket IPC local pur Python, désactivée par défaut)

### Prochaines étapes prévues
- 🎉 Toutes les fonctionnalités de la feuille de route sont terminées !
