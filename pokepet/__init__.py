"""Pokepet — Native Wayland/Hyprland Pokémon desktop pet overlay package."""

from __future__ import annotations

import os
from pathlib import Path

__version__ = "2.0.0"

_XDG_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")).expanduser()
_XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")).expanduser()

SHARE_DIR = _XDG_DATA_HOME / "pokepet"
CONFIG_DIR = _XDG_CONFIG_HOME / "pokepet"
CONFIG_FILE = CONFIG_DIR / "config.toml"
INDEX_PATH = SHARE_DIR / "index.json"
STATE_FILE = SHARE_DIR / "last_state.json"
DB_PATH = SHARE_DIR / "pokepet.db"
DOCS_DIR = SHARE_DIR / "docs"
CUSTOM_SPRITES_DIR = SHARE_DIR / "custom"
USERDATA_DIR = SHARE_DIR / "userdata"
ENGINE_SHIM_PATH = SHARE_DIR / "pokepet_engine.py"


def runtime_dir() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg):
        return Path(xdg)
    fallback = Path(f"/tmp/pokepet-{os.getuid()}")
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def socket_path() -> Path:
    return runtime_dir() / "pokepet.sock"


def pid_path() -> Path:
    return runtime_dir() / "pokepet.pid"


def log_path() -> Path:
    return runtime_dir() / "pokepet.log"


def ensure_userdata_layout() -> Path:
    """Ensure ~/.local/share/pokepet/userdata/ cleanly exposes syncable user data apart from SpriteCollab/ (#58)."""
    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    CUSTOM_SPRITES_DIR.mkdir(parents=True, exist_ok=True)
    links = {
        USERDATA_DIR / "pokepet.db": DB_PATH,
        USERDATA_DIR / "custom": CUSTOM_SPRITES_DIR,
        USERDATA_DIR / "config.toml": CONFIG_FILE,
    }
    for link_path, target in links.items():
        if not link_path.exists() and not link_path.is_symlink():
            try:
                link_path.symlink_to(target)
            except OSError:
                pass
    return USERDATA_DIR
