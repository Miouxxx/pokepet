"""Synthetic PokemonIndex and sprite fixture generator for self-contained tests.

Generates a minimal but realistic ``index.json`` alongside valid ``AnimData.xml``
and sprite/shadow PNG sheets inside a temporary directory so that no test depends
on a local PMD SpriteCollab clone or ``%LOCALAPPDATA%/pokepet/index.json``.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from PIL import Image

from pokepet.index import PokemonIndex

_COMPLETE_ANIMS = [
    "Attack",
    "EventSleep",
    "Faint",
    "Hurt",
    "Idle",
    "Sleep",
    "Strike",
    "Wake",
    "Walk",
]

_COMPLETE_ANIM_FRAMES = {
    "Attack": 3,
    "EventSleep": 2,
    "Faint": 2,
    "Hurt": 2,
    "Idle": 2,
    "Sleep": 2,
    "Strike": 3,
    "Wake": 2,
    "Walk": 4,
}

_STATIC_ANIMS = ["Idle", "Rotate"]
_STATIC_ANIM_FRAMES = {"Idle": 1, "Rotate": 1}

_TYPE_FR: dict[str, str] = {
    "normal": "Normal",
    "fire": "Feu",
    "water": "Eau",
    "grass": "Plante",
    "electric": "Électrik",
    "ice": "Glace",
    "fighting": "Combat",
    "poison": "Poison",
    "ground": "Sol",
    "flying": "Vol",
    "psychic": "Psy",
    "bug": "Insecte",
    "rock": "Roche",
    "ghost": "Spectre",
    "dragon": "Dragon",
    "dark": "Ténèbres",
    "steel": "Acier",
    "fairy": "Fée",
}


def _save_sprite_sheet(
    path: Path,
    cols: int,
    rows: int,
    fw: int = 24,
    fh: int = 24,
    color: tuple[int, int, int, int] = (248, 208, 48, 255),
) -> None:
    """Write a tiny RGBA sprite sheet with a visible pixel body in every frame."""
    img = Image.new("RGBA", (cols * fw, rows * fh), (0, 0, 0, 0))
    px = img.load()
    for r in range(rows):
        for c in range(cols):
            ox = c * fw
            oy = r * fh
            # Draw a simple 10x12 sprite centered horizontally near feet
            for y in range(7, 19):
                for x in range(7, 17):
                    px[ox + x, oy + y] = color
            # Dark pixel eyes for visual contrast
            px[ox + 9, oy + 10] = (24, 24, 32, 255)
            px[ox + 14, oy + 10] = (24, 24, 32, 255)
    img.save(path, format="PNG")


def _save_shadow_sheet(
    path: Path,
    cols: int,
    rows: int,
    fw: int = 24,
    fh: int = 24,
) -> None:
    """Write a valid PMD *-Shadow.png sheet with white center + green/blue halo pixels."""
    img = Image.new("RGBA", (cols * fw, rows * fh), (0, 0, 0, 0))
    px = img.load()
    for r in range(rows):
        for c in range(cols):
            ox = c * fw
            oy = r * fh
            # White shadow anchor + green/blue shadow body around bottom center
            px[ox + 12, oy + 18] = (255, 255, 255, 255)
            for dx in (-2, -1, 1, 2):
                px[ox + 12 + dx, oy + 18] = (0, 255, 0, 255)
            for dx in (-1, 0, 1):
                px[ox + 12 + dx, oy + 17] = (0, 0, 255, 255)
                px[ox + 12 + dx, oy + 19] = (0, 0, 255, 255)
    img.save(path, format="PNG")


def _write_complete_sprite_dir(sprite_dir: Path) -> None:
    sprite_dir.mkdir(parents=True, exist_ok=True)
    xml = """<?xml version="1.0" ?>
<AnimData>
  <ShadowSize>1</ShadowSize>
  <Anims>
    <Anim>
      <Name>Walk</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>6</Duration>
        <Duration>6</Duration>
        <Duration>6</Duration>
        <Duration>6</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Idle</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>12</Duration>
        <Duration>12</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Sleep</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>20</Duration>
        <Duration>20</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>EventSleep</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>6</Duration>
        <Duration>6</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Wake</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>6</Duration>
        <Duration>6</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Attack</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>4</Duration>
        <Duration>4</Duration>
        <Duration>4</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Strike</Name>
      <CopyOf>Attack</CopyOf>
    </Anim>
    <Anim>
      <Name>Hurt</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>6</Duration>
        <Duration>6</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Faint</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>10</Duration>
        <Duration>10</Duration>
      </Durations>
    </Anim>
  </Anims>
</AnimData>
"""
    (sprite_dir / "AnimData.xml").write_text(xml, encoding="utf-8")
    _save_sprite_sheet(sprite_dir / "Walk-Anim.png", cols=4, rows=8)
    _save_shadow_sheet(sprite_dir / "Walk-Shadow.png", cols=4, rows=8)
    _save_sprite_sheet(sprite_dir / "Idle-Anim.png", cols=2, rows=8)
    _save_shadow_sheet(sprite_dir / "Idle-Shadow.png", cols=2, rows=8)
    _save_sprite_sheet(sprite_dir / "Sleep-Anim.png", cols=2, rows=1)
    _save_sprite_sheet(sprite_dir / "EventSleep-Anim.png", cols=2, rows=1)
    _save_sprite_sheet(sprite_dir / "Wake-Anim.png", cols=2, rows=1)
    _save_sprite_sheet(sprite_dir / "Attack-Anim.png", cols=3, rows=8)
    _save_sprite_sheet(sprite_dir / "Hurt-Anim.png", cols=2, rows=8)
    _save_sprite_sheet(sprite_dir / "Faint-Anim.png", cols=2, rows=1)


def _write_static_sprite_dir(sprite_dir: Path) -> None:
    """Create a static/incomplete sprite directory (no Walk, Rotate-only attack)."""
    sprite_dir.mkdir(parents=True, exist_ok=True)
    xml = """<?xml version="1.0" ?>
<AnimData>
  <ShadowSize>1</ShadowSize>
  <Anims>
    <Anim>
      <Name>Idle</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>20</Duration>
      </Durations>
    </Anim>
    <Anim>
      <Name>Rotate</Name>
      <FrameWidth>24</FrameWidth>
      <FrameHeight>24</FrameHeight>
      <Durations>
        <Duration>8</Duration>
      </Durations>
    </Anim>
  </Anims>
</AnimData>
"""
    (sprite_dir / "AnimData.xml").write_text(xml, encoding="utf-8")
    _save_sprite_sheet(sprite_dir / "Idle-Anim.png", cols=1, rows=1, color=(232, 92, 64, 255))
    _save_sprite_sheet(sprite_dir / "Rotate-Anim.png", cols=1, rows=1, color=(232, 92, 64, 255))


def _make_entry(
    *,
    entry_id: str,
    dex: int,
    name: str,
    name_fr: str,
    generation: int,
    types: list[str],
    height_m: float = 1.0,
    speed: int = 75,
    form: str = "",
    is_base: bool = True,
    is_shiny: bool = False,
    is_female: bool = False,
    is_legendary: bool = False,
    is_mythical: bool = False,
    is_starter: bool = False,
    evolution_chain: list[int] | None = None,
    complete: bool = True,
) -> dict[str, Any]:
    dex_str = f"{dex:04d}"
    display_name = f"{name} ({form})" if form else name
    display_name_fr = f"{name_fr} ({form})" if form else name_fr
    types_fr = [_TYPE_FR.get(t.lower(), t.title()) for t in types]
    chain = list(evolution_chain) if evolution_chain is not None else [dex]

    if complete:
        anims = list(_COMPLETE_ANIMS)
        anim_frames = dict(_COMPLETE_ANIM_FRAMES)
        rel_path = "_complete"
        walk_anims = ["Walk"]
        idle_anims = ["Idle"]
        sleep_anims = ["Sleep", "EventSleep"]
        attack_anims = ["Attack", "Strike"]
        real_attack_anims = ["Attack", "Strike"]
        walk_frames = 4
        idle_frames = 2
        has_walk = True
        has_real_walk = True
        has_sleep = True
        has_real_attack = True
    else:
        anims = list(_STATIC_ANIMS)
        anim_frames = dict(_STATIC_ANIM_FRAMES)
        rel_path = "_static"
        walk_anims = []
        idle_anims = ["Idle"]
        sleep_anims = []
        attack_anims = ["Rotate"]
        real_attack_anims = []
        walk_frames = 0
        idle_frames = 1
        has_walk = False
        has_real_walk = False
        has_sleep = False
        has_real_attack = False

    return {
        "id": entry_id,
        "dex": dex,
        "dex_str": dex_str,
        "name": name,
        "name_fr": name_fr,
        "form": form,
        "display_name": display_name,
        "display_name_fr": display_name_fr,
        "rel_path": rel_path,
        "is_base": is_base,
        "is_shiny": is_shiny,
        "is_female": is_female,
        "generation": generation,
        "types": list(types),
        "types_fr": types_fr,
        "height_m": float(height_m),
        "speed": int(speed),
        "color": "yellow",
        "color_fr": "jaune",
        "is_legendary": is_legendary,
        "is_mythical": is_mythical,
        "is_starter": is_starter,
        "evolves_from": None,
        "evolves_to": [],
        "evolution_chain": chain,
        "animations": anims,
        "anim_frames": anim_frames,
        "walk_anims": walk_anims,
        "idle_anims": idle_anims,
        "sleep_anims": sleep_anims,
        "attack_anims": attack_anims,
        "real_attack_anims": real_attack_anims,
        "walk_frames": walk_frames,
        "idle_frames": idle_frames,
        "has_walk": has_walk,
        "has_real_walk": has_real_walk,
        "has_idle": True,
        "has_sleep": has_sleep,
        "has_attack": bool(attack_anims),
        "has_real_attack": has_real_attack,
        "complete": has_real_walk and has_real_attack,
    }


def _add_species_pair(
    out: list[dict[str, Any]],
    *,
    dex: int,
    name: str,
    name_fr: str,
    generation: int,
    types: list[str],
    height_m: float = 1.0,
    speed: int = 75,
    is_legendary: bool = False,
    is_mythical: bool = False,
    is_starter: bool = False,
    evolution_chain: list[int] | None = None,
    complete: bool = True,
) -> None:
    dex_str = f"{dex:04d}"
    common = dict(
        dex=dex,
        name=name,
        name_fr=name_fr,
        generation=generation,
        types=types,
        height_m=height_m,
        speed=speed,
        is_legendary=is_legendary,
        is_mythical=is_mythical,
        is_starter=is_starter,
        evolution_chain=evolution_chain,
        complete=complete,
    )
    out.append(_make_entry(entry_id=dex_str, form="", is_base=True, is_shiny=False, **common))
    out.append(
        _make_entry(
            entry_id=f"{dex_str}/0000/0001",
            form="Shiny",
            is_base=False,
            is_shiny=True,
            **common,
        )
    )


def _add_form_pair(
    out: list[dict[str, Any]],
    *,
    dex: int,
    sub_id: str,
    name: str,
    name_fr: str,
    form: str,
    generation: int,
    types: list[str],
    height_m: float = 1.5,
    speed: int = 105,
    is_legendary: bool = False,
    is_mythical: bool = False,
    evolution_chain: list[int] | None = None,
    complete: bool = True,
    with_shiny: bool = True,
) -> None:
    dex_str = f"{dex:04d}"
    base_id = f"{dex_str}/{sub_id}"
    common = dict(
        dex=dex,
        name=name,
        name_fr=name_fr,
        generation=generation,
        types=types,
        height_m=height_m,
        speed=speed,
        is_legendary=is_legendary,
        is_mythical=is_mythical,
        is_starter=False,
        evolution_chain=evolution_chain,
        complete=complete,
    )
    out.append(_make_entry(entry_id=base_id, form=form, is_base=False, is_shiny=False, **common))
    if with_shiny:
        out.append(
            _make_entry(
                entry_id=f"{base_id}/0001",
                form=f"{form} Shiny",
                is_base=False,
                is_shiny=True,
                **common,
            )
        )


def _build_synthetic_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    # Core species referenced across unit tests (exact FR/EN names, types, stats, chains)
    core_species: list[dict[str, Any]] = [
        dict(dex=1, name="Bulbasaur", name_fr="Bulbizarre", generation=1, types=["grass", "poison"], height_m=0.7, speed=45, is_starter=True, evolution_chain=[1, 2, 3]),
        dict(dex=2, name="Ivysaur", name_fr="Herbizarre", generation=1, types=["grass", "poison"], height_m=1.0, speed=60, evolution_chain=[1, 2, 3]),
        dict(dex=3, name="Venusaur", name_fr="Florizarre", generation=1, types=["grass", "poison"], height_m=2.0, speed=80, evolution_chain=[1, 2, 3]),
        dict(dex=4, name="Charmander", name_fr="Salamèche", generation=1, types=["fire"], height_m=0.6, speed=65, is_starter=True, evolution_chain=[4, 5, 6]),
        dict(dex=5, name="Charmeleon", name_fr="Reptincel", generation=1, types=["fire"], height_m=1.1, speed=80, evolution_chain=[4, 5, 6]),
        dict(dex=6, name="Charizard", name_fr="Dracaufeu", generation=1, types=["fire", "flying"], height_m=1.7, speed=100, evolution_chain=[4, 5, 6]),
        dict(dex=7, name="Squirtle", name_fr="Carapuce", generation=1, types=["water"], height_m=0.5, speed=43, is_starter=True, evolution_chain=[7, 8, 9]),
        dict(dex=8, name="Wartortle", name_fr="Carabaffe", generation=1, types=["water"], height_m=1.0, speed=58, evolution_chain=[7, 8, 9]),
        dict(dex=9, name="Blastoise", name_fr="Tortank", generation=1, types=["water"], height_m=1.6, speed=78, evolution_chain=[7, 8, 9]),
        dict(dex=10, name="Caterpie", name_fr="Chenipan", generation=1, types=["bug"], height_m=0.3, speed=45, evolution_chain=[10, 11, 12]),
        dict(dex=12, name="Butterfree", name_fr="Papilusion", generation=1, types=["bug", "flying"], height_m=1.1, speed=70, evolution_chain=[10, 11, 12]),
        dict(dex=16, name="Pidgey", name_fr="Roucool", generation=1, types=["normal", "flying"], height_m=0.3, speed=56, evolution_chain=[16, 17, 18]),
        dict(dex=25, name="Pikachu", name_fr="Pikachu", generation=1, types=["electric"], height_m=0.4, speed=90, is_starter=True, evolution_chain=[172, 25, 26]),
        dict(dex=26, name="Raichu", name_fr="Raichu", generation=1, types=["electric"], height_m=0.8, speed=110, evolution_chain=[172, 25, 26]),
        dict(dex=37, name="Vulpix", name_fr="Goupix", generation=1, types=["fire"], height_m=0.6, speed=65, evolution_chain=[37, 38]),
        dict(dex=38, name="Ninetales", name_fr="Feunard", generation=1, types=["fire"], height_m=1.1, speed=100, evolution_chain=[37, 38]),
        dict(dex=39, name="Jigglypuff", name_fr="Rondoudou", generation=1, types=["normal", "fairy"], height_m=0.5, speed=20, evolution_chain=[174, 39, 40]),
        dict(dex=52, name="Meowth", name_fr="Miaouss", generation=1, types=["normal"], height_m=0.4, speed=90, evolution_chain=[52, 53]),
        dict(dex=54, name="Psyduck", name_fr="Psykokwak", generation=1, types=["water"], height_m=0.8, speed=55, evolution_chain=[54, 55]),
        dict(dex=58, name="Growlithe", name_fr="Caninos", generation=1, types=["fire"], height_m=0.7, speed=60, evolution_chain=[58, 59]),
        dict(dex=59, name="Arcanine", name_fr="Arcanin", generation=1, types=["fire"], height_m=1.9, speed=95, evolution_chain=[58, 59]),
        dict(dex=65, name="Alakazam", name_fr="Alakazam", generation=1, types=["psychic"], height_m=1.5, speed=120, evolution_chain=[63, 64, 65]),
        dict(dex=68, name="Machamp", name_fr="Mackogneur", generation=1, types=["fighting"], height_m=1.6, speed=55, evolution_chain=[66, 67, 68]),
        dict(dex=77, name="Ponyta", name_fr="Ponyta", generation=1, types=["fire"], height_m=1.0, speed=90, evolution_chain=[77, 78]),
        dict(dex=79, name="Slowpoke", name_fr="Ramoloss", generation=1, types=["water", "psychic"], height_m=1.2, speed=15, evolution_chain=[79, 80]),
        dict(dex=81, name="Magnemite", name_fr="Magnéti", generation=1, types=["electric", "steel"], height_m=0.3, speed=45, evolution_chain=[81, 82, 462]),
        dict(dex=93, name="Haunter", name_fr="Spectrum", generation=1, types=["ghost", "poison"], height_m=1.6, speed=95, evolution_chain=[92, 93, 94]),
        dict(dex=94, name="Gengar", name_fr="Ectoplasma", generation=1, types=["ghost", "poison"], height_m=1.5, speed=110, evolution_chain=[92, 93, 94]),
        dict(dex=95, name="Onix", name_fr="Onix", generation=1, types=["rock", "ground"], height_m=8.8, speed=70, evolution_chain=[95, 208]),
        dict(dex=129, name="Magikarp", name_fr="Magicarpe", generation=1, types=["water"], height_m=0.9, speed=80, evolution_chain=[129, 130]),
        dict(dex=130, name="Gyarados", name_fr="Léviator", generation=1, types=["water", "flying"], height_m=6.5, speed=81, evolution_chain=[129, 130]),
        dict(dex=131, name="Lapras", name_fr="Lokhlass", generation=1, types=["water", "ice"], height_m=2.5, speed=60),
        dict(dex=132, name="Ditto", name_fr="Métamorph", generation=1, types=["normal"], height_m=0.3, speed=48),
        dict(dex=133, name="Eevee", name_fr="Évoli", generation=1, types=["normal"], height_m=0.3, speed=55, evolution_chain=[133, 134]),
        dict(dex=134, name="Vaporeon", name_fr="Aquali", generation=1, types=["water"], height_m=1.0, speed=65, evolution_chain=[133, 134]),
        dict(dex=135, name="Jolteon", name_fr="Voltali", generation=1, types=["electric"], height_m=0.8, speed=130, evolution_chain=[133, 135]),
        dict(dex=136, name="Flareon", name_fr="Pyroli", generation=1, types=["fire"], height_m=0.9, speed=65, evolution_chain=[133, 136]),
        dict(dex=143, name="Snorlax", name_fr="Ronflex", generation=1, types=["normal"], height_m=2.1, speed=30, evolution_chain=[446, 143]),
        dict(dex=144, name="Articuno", name_fr="Artikodin", generation=1, types=["ice", "flying"], height_m=1.7, speed=85, is_legendary=True),
        dict(dex=145, name="Zapdos", name_fr="Électhor", generation=1, types=["electric", "flying"], height_m=1.6, speed=100, is_legendary=True),
        dict(dex=146, name="Moltres", name_fr="Sulfura", generation=1, types=["fire", "flying"], height_m=2.0, speed=90, is_legendary=True),
        dict(dex=149, name="Dragonite", name_fr="Dracolosse", generation=1, types=["dragon", "flying"], height_m=2.2, speed=80, evolution_chain=[147, 148, 149]),
        dict(dex=150, name="Mewtwo", name_fr="Mewtwo", generation=1, types=["psychic"], height_m=2.0, speed=130, is_legendary=True),
        dict(dex=151, name="Mew", name_fr="Mew", generation=1, types=["psychic"], height_m=0.4, speed=100, is_mythical=True),
        # Gen 2-8 species for starters, legendaries, Megas, Copperajah, and >=50 random pool
        dict(dex=152, name="Chikorita", name_fr="Germignon", generation=2, types=["grass"], height_m=0.9, speed=45, is_starter=True, evolution_chain=[152, 153, 154]),
        dict(dex=155, name="Cyndaquil", name_fr="Héricendre", generation=2, types=["fire"], height_m=0.5, speed=65, is_starter=True, evolution_chain=[155, 156, 157]),
        dict(dex=158, name="Totodile", name_fr="Kaiminus", generation=2, types=["water"], height_m=0.6, speed=43, is_starter=True, evolution_chain=[158, 159, 160]),
        dict(dex=172, name="Pichu", name_fr="Pichu", generation=2, types=["electric"], height_m=0.3, speed=60, evolution_chain=[172, 25, 26]),
        dict(dex=175, name="Togepi", name_fr="Togepi", generation=2, types=["fairy"], height_m=0.3, speed=20),
        dict(dex=196, name="Espeon", name_fr="Mentali", generation=2, types=["psychic"], height_m=0.9, speed=110),
        dict(dex=197, name="Umbreon", name_fr="Noctali", generation=2, types=["dark"], height_m=1.0, speed=65),
        dict(dex=212, name="Scizor", name_fr="Cizayox", generation=2, types=["bug", "steel"], height_m=1.8, speed=65),
        dict(dex=248, name="Tyranitar", name_fr="Tyranocif", generation=2, types=["rock", "dark"], height_m=2.0, speed=61),
        dict(dex=249, name="Lugia", name_fr="Lugia", generation=2, types=["psychic", "flying"], height_m=5.2, speed=110, is_legendary=True),
        dict(dex=252, name="Treecko", name_fr="Arcko", generation=3, types=["grass"], height_m=0.5, speed=70, is_starter=True, evolution_chain=[252, 253, 254]),
        dict(dex=254, name="Sceptile", name_fr="Jungko", generation=3, types=["grass"], height_m=1.7, speed=120, evolution_chain=[252, 253, 254]),
        dict(dex=255, name="Torchic", name_fr="Poussifeu", generation=3, types=["fire"], height_m=0.4, speed=45, is_starter=True),
        dict(dex=258, name="Mudkip", name_fr="Gobou", generation=3, types=["water"], height_m=0.4, speed=40, is_starter=True),
        dict(dex=282, name="Gardevoir", name_fr="Gardevoir", generation=3, types=["psychic", "fairy"], height_m=1.6, speed=80),
        dict(dex=373, name="Salamence", name_fr="Drattak", generation=3, types=["dragon", "flying"], height_m=1.5, speed=100),
        dict(dex=376, name="Metagross", name_fr="Métalosse", generation=3, types=["steel", "psychic"], height_m=1.6, speed=70),
        dict(dex=384, name="Rayquaza", name_fr="Rayquaza", generation=3, types=["dragon", "flying"], height_m=7.0, speed=95, is_legendary=True),
        dict(dex=445, name="Garchomp", name_fr="Carchacrok", generation=4, types=["dragon", "ground"], height_m=1.9, speed=102),
        dict(dex=448, name="Lucario", name_fr="Lucario", generation=4, types=["fighting", "steel"], height_m=1.2, speed=90),
        dict(dex=658, name="Greninja", name_fr="Amphinobi", generation=6, types=["water", "dark"], height_m=1.5, speed=122),
        dict(dex=778, name="Mimikyu", name_fr="Mimiqui", generation=7, types=["ghost", "fairy"], height_m=0.2, speed=96),
        dict(dex=879, name="Copperajah", name_fr="Pachyradjah", generation=8, types=["steel"], height_m=3.0, speed=30),
        dict(dex=890, name="Eternatus", name_fr="Éthernatos", generation=8, types=["poison", "dragon"], height_m=20.0, speed=130, is_legendary=True),
    ]

    for sp in core_species:
        _add_species_pair(entries, **sp)

    # Cosmetic Altcolor variant of Charizard (shares dedup key with base Charizard)
    entries.append(
        _make_entry(
            entry_id="0006/0000/0002",
            dex=6,
            name="Charizard",
            name_fr="Dracaufeu",
            form="Altcolor",
            generation=1,
            types=["fire", "flying"],
            height_m=1.7,
            speed=100,
            is_base=False,
            is_shiny=False,
            evolution_chain=[4, 5, 6],
            complete=True,
        )
    )

    # Complete Mega forms (each with a complete shiny variant)
    _add_form_pair(
        entries,
        dex=6,
        sub_id="0001",
        name="Charizard",
        name_fr="Dracaufeu",
        form="Mega X",
        generation=1,
        types=["fire", "dragon"],
        height_m=1.7,
        speed=100,
        evolution_chain=[4, 5, 6],
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=6,
        sub_id="0002",
        name="Charizard",
        name_fr="Dracaufeu",
        form="Mega Y",
        generation=1,
        types=["fire", "flying"],
        height_m=1.7,
        speed=100,
        evolution_chain=[4, 5, 6],
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=94,
        sub_id="0001",
        name="Gengar",
        name_fr="Ectoplasma",
        form="Mega",
        generation=1,
        types=["ghost", "poison"],
        height_m=1.4,
        speed=130,
        evolution_chain=[92, 93, 94],
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=150,
        sub_id="0001",
        name="Mewtwo",
        name_fr="Mewtwo",
        form="Mega X",
        generation=1,
        types=["psychic", "fighting"],
        height_m=2.3,
        speed=130,
        is_legendary=True,
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=254,
        sub_id="0001",
        name="Sceptile",
        name_fr="Jungko",
        form="Mega",
        generation=3,
        types=["grass", "dragon"],
        height_m=1.9,
        speed=145,
        evolution_chain=[252, 253, 254],
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=384,
        sub_id="0001",
        name="Rayquaza",
        name_fr="Rayquaza",
        form="Mega",
        generation=3,
        types=["dragon", "flying"],
        height_m=10.8,
        speed=115,
        is_legendary=True,
        complete=True,
    )
    _add_form_pair(
        entries,
        dex=448,
        sub_id="0001",
        name="Lucario",
        name_fr="Lucario",
        form="Mega",
        generation=4,
        types=["fighting", "steel"],
        height_m=1.3,
        speed=112,
        complete=True,
    )

    # Incomplete / static forms (excluded from complete_only random pool; test procedural fallback)
    _add_form_pair(
        entries,
        dex=6,
        sub_id="0003",
        name="Charizard",
        name_fr="Dracaufeu",
        form="Gigantamax",
        generation=1,
        types=["fire", "flying"],
        height_m=28.0,
        speed=100,
        evolution_chain=[4, 5, 6],
        complete=False,
        with_shiny=False,
    )
    _add_form_pair(
        entries,
        dex=890,
        sub_id="0001",
        name="Eternatus",
        name_fr="Éthernatos",
        form="Eternamax",
        generation=8,
        types=["poison", "dragon"],
        height_m=100.0,
        speed=130,
        is_legendary=True,
        complete=False,
        with_shiny=False,
    )
    entries.append(
        _make_entry(
            entry_id="0618",
            dex=618,
            name="Stunfisk",
            name_fr="Limonde",
            form="",
            generation=5,
            types=["ground", "electric"],
            height_m=0.7,
            speed=32,
            is_base=True,
            is_shiny=False,
            complete=False,
        )
    )

    return entries


def build_synthetic_index(root_dir: Path) -> Path:
    """Create synthetic SpriteCollab-like sprite sheets and ``index.json`` under ``root_dir``."""
    base = Path(root_dir)
    sprite_root = base / "sprite"
    _write_complete_sprite_dir(sprite_root / "_complete")
    _write_static_sprite_dir(sprite_root / "_static")

    entries = _build_synthetic_entries()
    stats = {
        "total_entries": len(entries),
        "unique_species": len({int(e["dex"]) for e in entries}),
        "base_entries": sum(1 for e in entries if e["is_base"]),
        "shiny_entries": sum(1 for e in entries if e["is_shiny"]),
        "complete_entries": sum(1 for e in entries if e["complete"]),
        "real_walk_entries": sum(1 for e in entries if e["has_real_walk"]),
    }
    payload = {
        "sprite_root": str(sprite_root),
        "stats": stats,
        "pokemon": entries,
    }
    index_path = base / "index.json"
    index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return index_path


def create_synthetic_pokemon_index() -> tuple[tempfile.TemporaryDirectory[str], Path, PokemonIndex]:
    """Create a TemporaryDirectory-backed synthetic index (caller cleans up tmpdir)."""
    tmpdir = tempfile.TemporaryDirectory(prefix="pokepet_synth_idx_")
    index_path = build_synthetic_index(Path(tmpdir.name))
    return tmpdir, index_path, PokemonIndex(index_path)


@contextmanager
def synthetic_pokemon_index() -> Iterator[tuple[Path, PokemonIndex]]:
    """Context manager yielding ``(index_path, PokemonIndex(index_path))`` in a temp dir."""
    tmpdir, index_path, idx = create_synthetic_pokemon_index()
    try:
        yield index_path, idx
    finally:
        tmpdir.cleanup()
