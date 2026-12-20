# Pokepet

Cross-platform Pokémon desktop pets overlay for **Linux (Arch / Wayland / Hyprland)** (`GTK3 + gtk-layer-shell + Cairo`) and **Windows 10/11** (`PySide6 + Win32 ctypes`), powered by [PMD SpriteCollab](https://sprites.pmdcollab.org/).

## Highlights

- **Unified multi-monitor outer perimeter**: Pokémon walk seamlessly across connected monitors along the floor, outer walls, and ceiling (100% click-through over panels & taskbar, hotplug support, mixed DPI / fractional scaling).
- **Crisp pixel-art rendering**: nearest-neighbor blitting (`cairo.FILTER_NEAREST` on Linux, `QPainter` without smoothing on Windows), native `*-Shadow.png` drop shadows, LRU scaled surface/pixmap cache, event-driven dirty-rect redraws (`queue_draw_area` / `update(QRect)`), smooth 150 ms corner pivoting, and `--debug-overlay`.
- **Shiny Hunting & RPG**: 1/10 default `--shiny-rate`, continuous pixel-art stars (+ 1/16 Ultra-Shiny squares), form-based deduplication (`dedup_key`), SQLite WAL Pokédex (`pokepet dex`, `shiny-stats`, Shiny Charm), teams, PC Boxes, wild capture (`[SAUVAGE]`), Mega Evolution, berries, eggs, Duel mode, and French/English fuzzy search.
- **Native OS integrations**: floating window walking (`--windows`), fullscreen 0% CPU auto-pause, Stealth capture protection (OBS/Discord), Zen mode, Pomodoro, battery 24/60 FPS eco mode, 8-bit shiny chime (`--sound`), tray icon & quick-search menu (`pokepet menu`), `pokepet autostart`, Web UI (`pokepet web`), multi-PC screen crossing (`pokepet link`), and Obsidian docs (`pokepet doc`).

## Windows 10/11 Installation

### Option A — Standalone Installer / Portable `.exe` (no Python or Git required)

1. Download `Pokepet-Setup.exe` (per-user Inno Setup installer, no admin rights) or the portable `Pokepet` zip from GitHub Releases, or build locally with `.\packaging\windows\build_exe.ps1`.
2. Launch **Pokepet** (`Pokepet.exe`): on first run, the **Setup Wizard** automatically offers to download **PMD SpriteCollab** and build the local index (`%LOCALAPPDATA%\pokepet`), then opens the **PySide6 Desktop Control Center** (Pokémon selector, live controls, shiny/RPG stats, settings, and Windows startup toggle).

### Option B — From Source (PowerShell, no admin rights)

Prerequisites: **Python 3.11+** and **Git for Windows**.

```powershell
git clone https://github.com/Miouxxx/pokepet.git
cd pokepet
.\install.ps1 -Autostart
```

What `.\install.ps1 -Autostart` does (idempotent, user-scoped, zero admin required):
1. Verifies Python 3.11+ and Git, creates `.venv`, and installs `pip install -e ".[windows]"` (`PySide6`, `Pillow`, `psutil`).
2. Performs a sparse-checkout of **PMD SpriteCollab** into `%LOCALAPPDATA%\pokepet\SpriteCollab` and generates `%LOCALAPPDATA%\pokepet\index.json`.
3. Adds `.venv\Scripts` to your Windows User `PATH` (`pokepet` CLI and console-free `pokepetw` GUI launcher).
4. With `-Autostart`: writes `%APPDATA%\pokepet\config.toml` (`count = 10`, `shuffle_minutes = 2.0`, `shiny_sound = true`) and installs a silent `pythonw.exe` launcher in `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\pokepet.vbs`.

To uninstall on Windows:
```powershell
.\uninstall.ps1            # keeps sprites/Pokédex/config
.\uninstall.ps1 -PurgeData # also deletes %LOCALAPPDATA%\pokepet and %APPDATA%\pokepet
```

## Quickstart (Linux & Windows)

```bash
# Open the PySide6 Desktop Control Center (or `pokepetw` / `Pokepet.exe`)
pokepet gui

# Start 3 random Pokémon rotating every 5 minutes
pokepet start --count 3 --shuffle 5

# French, English & fuzzy search
pokepet search dracofeu
pokepet info Dracaufeu

# Duel, berries, eggs, Mega Evolution, Zen mode & autostart
pokepet duel Dracaufeu Pikachu
pokepet mega Dracaufeu
pokepet zen on
pokepet autostart enable --count 10 --shuffle 2 --sound
pokepet autostart status
pokepet menu
pokepet doc

# Start with CLI overrides (persisted in last_state.json for `pokepet toggle`)
pokepet start "Dracaufeu" --no-free-flight --no-real-scale
pokepet start "Pikachu" --sound --windows
```

## Linux (Arch / Hyprland) vs Windows 10/11 Matrix

| Feature | Linux (Arch / Hyprland) | Windows 10 / 11 |
| :--- | :--- | :--- |
| **Overlay & Rendering** | GTK3 + `gtk-layer-shell` + Cairo (`FILTER_NEAREST`) | PySide6 `QWidget` + `QPainter` (no smoothing) |
| **Click-through & Taskbar** | Empty `cairo.Region`, `exclusive_zone = -1` | `WS_EX_LAYERED \| TRANSPARENT \| TOPMOST \| TOOLWINDOW \| NOACTIVATE` |
| **Multi-monitor & Hotplug** | `hyprctl monitors` + `Gdk.Display` signals + fractional scale | `QGuiApplication.screens()` / `EnumDisplayMonitors` + mixed DPI signals |
| **Dirty-rect Zero-Ghosting** | Shared `compute_pet_global_bbox` + `queue_draw_area` | Shared `compute_pet_global_bbox` + `update(QRect)` |
| **IPC Transport** | Unix domain socket (`$XDG_RUNTIME_DIR/pokepet.sock`) | Authenticated TCP loopback `127.0.0.1` (`%LOCALAPPDATA%\pokepet\ipc.json`) |
| **Floating Windows (`--windows`)** | `hyprctl clients -j` (floating only, ignores tiling) | Win32 `EnumWindows` + `GetWindowRect` (ignores maximized/fullscreen/shell) |
| **Cursor (`#16/#17/#22/#28`)** | `hyprctl cursorpos -j` (100% click-through) | Win32 `GetCursorPos` (100% click-through) |
| **Interactive `pet` / `grab` (5s)** | Temporary hitbox-only `input_shape_combine_region` | Temporary removal/restoration of `WS_EX_TRANSPARENT` |
| **Fullscreen Auto-Pause (`#23`)** | Hyprland `.socket2.sock` `fullscreen` event | `SHQueryUserNotificationState` (`QUNS_BUSY`/`D3D`) + foreground check |
| **Stealth Mode (`#24`)** | OBS/wf-recorder/PipeWire detection + auto-hide | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (invisible to OBS/Discord) |
| **8-bit Shiny Sound (`#31`)** | `pw-play` / `paplay` / `aplay` | `winsound.PlaySound(..., SND_FILENAME \| SND_ASYNC)` |
| **Shiny Notifications (`#76`, OFF default)** | `notify-send` with PNG thumbnail | `winotify` or non-blocking PowerShell WinRT toast |
| **Battery / Eco FPS (`#48/#55`)** | `/sys/class/power_supply` (24 / 50 FPS) | Win32 `GetSystemPowerStatus` (24 / 60 FPS) |
| **CPU & Suspend (`#47/#60`)** | `/proc/stat`, sysfs GPU (D3cold-safe), `logind` DBus | `psutil` / `GetSystemTimes` (no dGPU wake), `WM_POWERBROADCAST` + `dt` jump |
| **Launcher Menu & Tray (`#53/#67`)** | `fuzzel`/`rofi`/`wofi`/`walker` + Quickshell/Waybar | `QSystemTrayIcon` + PySide6 FR/EN quick-search dialog (`pokepet menu`) |
| **Desktop Control Center & Installer** | CLI / `pokepet menu` | `pokepet gui` / `pokepetw` / `Pokepet.exe` (PySide6 Control Center + Setup Wizard, Inno Setup `Pokepet-Setup.exe`) |
| **Autostart (`pokepet autostart`)** | `systemd --user` (`~/.config/systemd/user/pokepet.service`) | Silent `pythonw.exe` launcher in `Startup\pokepet.vbs` |
| **Paths (Config / Data)** | `~/.config/pokepet` & `~/.local/share/pokepet` | `%APPDATA%\pokepet` & `%LOCALAPPDATA%\pokepet` |
| **RPG, Shiny, Web, Link, Docs** | 100% shared (`physics`, `behaviors`, `rpg`, `storage`, `network`) | 100% shared (`physics`, `behaviors`, `rpg`, `storage`, `network`) |

## Defaults & CLI Toggles (`--[no-]*`)

Pokepet ships with rich passive visuals, ambience, and RPG features **enabled by default** in `config.toml`, while keeping tiling-intrusive, audio, and network/privacy features **disabled by default**:

- **Enabled by default**: `free_flight`, `real_scale`, `shadows`, `mega_legendary_aura`, `type_particles`, `pokeball_fx`, `night_tint`, `day_night_cycle`, `cursor_reaction`, `cursor_fade`, `auto_pause_fullscreen`, `stealth_auto` (`"auto"`), `battery_eco`, `music_dance`, `evolution_enabled`, `wild_encounters`, `falling_berries`, and `windows_floating_only`.
- **Disabled by default**: `walk_on_windows`, `screen_jumps`, `shiny_sound` (`--sound`), `shiny_notify` (`--shiny-notify`), `wallpaper_palette`, `weather_enabled`, `typing_reaction`, `web_enabled`, `webhook_enabled`, `mqtt_enabled`, `link_enabled`, and `discord_rpc`.
- **Reversible CLI flags** (`pokepet start` & `pokepet random`, persisted for `pokepet toggle`):
  `--[no-]free-flight`, `--[no-]real-scale`, `--[no-]sound`, `--[no-]shiny-notify`, `--[no-]shadows`, `--[no-]pokeball`, `--[no-]particles`, `--[no-]aura`, `--[no-]music`, `--[no-]cursor-react`, `--[no-]cursor-fade`, `--[no-]fullscreen-pause`, `--[no-]night-tint`, `--[no-]day-night`, `--[no-]evolutions`, `--[no-]wild`, `--[no-]berries`, `--[no-]windows`, `--[no-]screen-jumps`.

## Architecture

- `pokepet/` — Modular cross-platform Python package (`physics`, `behaviors`, `interactions`, `rpg`, `integrations`, `network`, `index`, `config`, `storage`, `ipc`, `docs`, `cli`, `sprite_setup`).
- `pokepet/gui/` — PySide6 Desktop Control Center (`app.py`, `launcher.py`, `wizard.py`) with First-Run Setup Wizard.
- `pokepet/platform/linux/` — Linux Wayland/Hyprland GTK3 + `gtk-layer-shell` backend (`engine`, `render`, `system`, `menu`, `hypr`).
- `pokepet/platform/windows/` — Windows 10/11 PySide6 + Win32 ctypes backend (`engine`, `render`, `system`, `menu`).
- `packaging/windows/` — PyInstaller (`pokepet.spec`, `build_exe.ps1`, `make_icon.py`, `pokepet_entry.py`) & Inno Setup (`pokepet.iss`).
- `.github/workflows/build-windows.yml` — Automated Windows `.exe` & `Pokepet-Setup.exe` CI build.
- `install.ps1` / `uninstall.ps1` — User-level Windows PowerShell installer & uninstaller.
- `tests/` — Permanent `pytest` test suite (including Linux-runnable Windows backend tests).
- `integrations/` — Optional Zsh build hook, Rumda Quickshell widget, Waybar snippet.
- `packaging/arch/PKGBUILD` — Arch Linux package recipe.
- `native/` — Lightweight C (`gtk-layer-shell`) benchmark prototype.

## Credits & License

Repository: [https://github.com/Miouxxx/pokepet](https://github.com/Miouxxx/pokepet)

Code released under the [MIT License](LICENSE). Pokémon sprites are sourced separately from the community **PMD SpriteCollab** repository and are excluded from this repository.
