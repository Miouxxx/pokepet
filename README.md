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
```

## Architecture

- `pokepet/` — Modular Python package (`engine`, `physics`, `render`, `behaviors`, `interactions`, `rpg`, `integrations`, `network`, `index`, `config`, `storage`, `hypr`, `docs`, `cli`).
- `tests/` — Permanent `pytest` test suite.
- `integrations/` — Optional Zsh build hook, Rumda Quickshell widget, Waybar snippet.
- `packaging/arch/PKGBUILD` — Arch Linux package recipe.
- `native/` — Lightweight C (`gtk-layer-shell`) benchmark prototype.

## Credits & License

Code released under the [MIT License](LICENSE). Pokémon sprites are sourced separately from the community **PMD SpriteCollab** repository and are excluded from this repository.
