# Pokepet

Native **Wayland / Hyprland** Pokémon desktop pets overlay built with **GTK3 + gtk-layer-shell + Cairo**, powered by [PMD SpriteCollab](https://sprites.pmdcollab.org/).

## Highlights

- **Unified multi-monitor outer perimeter**: Pokémon walk seamlessly across connected monitors along the floor, outer walls, and ceiling (`exclusive_zone = -1`, 100% click-through, hotplug support, mixed fractional scaling).
- **Crisp pixel-art rendering**: `cairo.FILTER_NEAREST`, native `*-Shadow.png` drop shadows, LRU scaled surface cache, event-driven per-monitor `queue_draw_area`, smooth 150 ms corner pivoting, and optional `--debug-overlay`.
- **Shiny Hunting & RPG**: 1/10 default `--shiny-rate`, continuous pixel-art stars (+ 1/16 Ultra-Shiny squares), form-based deduplication (`dedup_key`), SQLite WAL Pokédex (`pokepet dex`, `shiny-stats`, Shiny Charm), teams, PC Boxes, wild capture, Mega Evolution, berries, eggs, Duel mode, and French/English fuzzy search.
- **Hyprland & Arch Linux native**: window-top walking & parabolic jumps (`--windows`), fullscreen 0% CPU auto-pause via `.socket2.sock`, stealth/screencast auto-hide, Zen mode, Pomodoro, Quickshell/Waybar `bar-status` JSON, systemd user service, mobile Web UI (`pokepet web`), multi-PC screen crossing (`pokepet link`), and Obsidian docs (`pokepet doc`).

## Quickstart

```bash
# Start 3 random Pokémon rotating every 5 minutes
pokepet start --count 3 --shuffle 5

# French, English & fuzzy search + Kitty pixel-art preview
pokepet search dracofeu
pokepet info Dracaufeu

# Duel, berries, eggs, Mega Evolution, Zen mode & benchmark
pokepet duel Dracaufeu Pikachu
pokepet mega Dracaufeu
pokepet zen on
pokepet bench
pokepet doc
# Start with CLI overrides (persisted in last_state.json for `pokepet toggle`)
pokepet start "Dracaufeu" --no-free-flight --no-real-scale
pokepet start "Pikachu" --sound --windows
```

## Defaults & CLI Toggles (`--[no-]*`)

Pokepet ships with rich passive visuals, ambience, and RPG features **enabled by default** in `~/.config/pokepet/config.toml`, while keeping tiling-intrusive, audio, and network/privacy features **disabled by default**:

- **Enabled by default**: `free_flight` (sinusoidal flight for Flying/levitating Pokémon), `real_scale` (bounded Pokédex height scaling), `shadows`, `mega_legendary_aura`, `type_particles`, `pokeball_fx`, `night_tint`, `day_night_cycle` (moderate night sleep rhythm), `cursor_reaction`, `cursor_fade`, `auto_pause_fullscreen`, `stealth_auto` (`"auto"`), `battery_eco`, `music_dance`, `evolution_enabled`, `wild_encounters`, `falling_berries`, and `windows_floating_only`.
- **Disabled by default**: `walk_on_windows`, `screen_jumps`, `shiny_sound` (enable via `--sound`), `shiny_notify` (enable via `--shiny-notify`), `wallpaper_palette`, `weather_enabled`, `typing_reaction`, `web_enabled`, `webhook_enabled`, `mqtt_enabled`, `link_enabled`, and `discord_rpc`.
- **Reversible CLI flags** (`pokepet start` & `pokepet random`, always overriding `config.toml` and persisted for `pokepet toggle`):
  `--[no-]free-flight`, `--[no-]real-scale`, `--[no-]sound`, `--[no-]shiny-notify`, `--[no-]shadows`, `--[no-]pokeball`, `--[no-]particles`, `--[no-]aura`, `--[no-]music`, `--[no-]cursor-react`, `--[no-]cursor-fade`, `--[no-]fullscreen-pause`, `--[no-]night-tint`, `--[no-]day-night`, `--[no-]evolutions`, `--[no-]wild`, `--[no-]berries`, `--[no-]windows`, `--[no-]screen-jumps`.

## Architecture

- `pokepet/` — Modular Python package (`engine`, `physics`, `render`, `behaviors`, `interactions`, `rpg`, `integrations`, `network`, `index`, `config`, `storage`, `hypr`, `docs`, `cli`).
- `tests/` — Permanent `pytest` test suite.
- `integrations/` — Optional Zsh build hook, Rumda Quickshell widget, Waybar snippet.
- `packaging/arch/PKGBUILD` — Arch Linux package recipe.
- `native/` — Lightweight C (`gtk-layer-shell`) benchmark prototype.

## Credits & License

Repository: [https://github.com/Miouxxx/pokepet](https://github.com/Miouxxx/pokepet)

Code released under the [MIT License](LICENSE). Pokémon sprites are sourced separately from the community **PMD SpriteCollab** repository and are excluded from this repository.
