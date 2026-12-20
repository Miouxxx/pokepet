"""Pokepet — Cross-platform Pokémon desktop pet overlay package (Linux/Wayland & Windows)."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

__version__ = "2.0.0"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller-packaged executable."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    """Return PyInstaller _MEIPASS bundle dir when frozen, or repository root in dev mode."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def get_app_executable() -> Path:
    """Return the active executable path (Pokepet.exe when frozen, or Python interpreter in dev)."""
    return Path(sys.executable)


def _is_win32(platform: str | None = None) -> bool:
    return (sys.platform if platform is None else platform) == "win32"


def get_share_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return data directory: %LOCALAPPDATA%\\pokepet on Windows, ~/.local/share/pokepet (XDG) on Linux."""
    e = os.environ if env is None else env
    h = Path.home() if home is None else home
    if _is_win32(platform):
        local_app = e.get("LOCALAPPDATA")
        base = Path(local_app) if local_app else (h / "AppData" / "Local")
        return base / "pokepet"
    xdg_data = e.get("XDG_DATA_HOME")
    base = Path(xdg_data).expanduser() if xdg_data else (h / ".local" / "share")
    return base / "pokepet"


def get_config_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return config directory: %APPDATA%\\pokepet on Windows, ~/.config/pokepet (XDG) on Linux."""
    e = os.environ if env is None else env
    h = Path.home() if home is None else home
    if _is_win32(platform):
        roaming = e.get("APPDATA")
        base = Path(roaming) if roaming else (h / "AppData" / "Roaming")
        return base / "pokepet"
    xdg_cfg = e.get("XDG_CONFIG_HOME")
    base = Path(xdg_cfg).expanduser() if xdg_cfg else (h / ".config")
    return base / "pokepet"


def get_config_file(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return get_config_dir(platform=platform, env=env, home=home) / "config.toml"


def get_db_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return get_share_dir(platform=platform, env=env, home=home) / "pokepet.db"


def get_docs_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return get_share_dir(platform=platform, env=env, home=home) / "docs"


def get_obsidian_json_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return Obsidian config path: %APPDATA%\\obsidian\\obsidian.json on Windows, ~/.config/obsidian/obsidian.json on Linux."""
    return get_config_dir(platform=platform, env=env, home=home).parent / "obsidian" / "obsidian.json"


SHARE_DIR = get_share_dir()
CONFIG_DIR = get_config_dir()
CONFIG_FILE = CONFIG_DIR / "config.toml"
INDEX_PATH = SHARE_DIR / "index.json"
STATE_FILE = SHARE_DIR / "last_state.json"
DB_PATH = SHARE_DIR / "pokepet.db"
DOCS_DIR = SHARE_DIR / "docs"
CUSTOM_SPRITES_DIR = SHARE_DIR / "custom"
USERDATA_DIR = SHARE_DIR / "userdata"
ENGINE_SHIM_PATH = SHARE_DIR / "pokepet_engine.py"


def runtime_dir(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return runtime directory: %LOCALAPPDATA%\\pokepet on Windows, $XDG_RUNTIME_DIR on Linux."""
    e = os.environ if env is None else env
    if _is_win32(platform):
        rt = get_share_dir(platform="win32", env=e, home=home)
        rt.mkdir(parents=True, exist_ok=True)
        return rt
    xdg = e.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg):
        return Path(xdg)
    uid = os.getuid() if hasattr(os, "getuid") else 0
    fallback = Path(f"/tmp/pokepet-{uid}")
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def socket_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return runtime_dir(platform=platform, env=env, home=home) / "pokepet.sock"


def ipc_info_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return TCP loopback IPC info file (%LOCALAPPDATA%\\pokepet\\ipc.json on Windows)."""
    return runtime_dir(platform=platform, env=env, home=home) / "ipc.json"


def pid_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return runtime_dir(platform=platform, env=env, home=home) / "pokepet.pid"


def log_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    return runtime_dir(platform=platform, env=env, home=home) / "pokepet.log"


def ensure_userdata_layout(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Ensure userdata/ cleanly exposes syncable user data apart from SpriteCollab/ (#58)."""
    if platform is None and env is None and home is None:
        userdata_dir = USERDATA_DIR
        custom_dir = CUSTOM_SPRITES_DIR
        db_file = DB_PATH
        cfg_file = CONFIG_FILE
    else:
        share = get_share_dir(platform=platform, env=env, home=home)
        userdata_dir = share / "userdata"
        custom_dir = share / "custom"
        db_file = share / "pokepet.db"
        cfg_file = get_config_file(platform=platform, env=env, home=home)

    userdata_dir.mkdir(parents=True, exist_ok=True)
    custom_dir.mkdir(parents=True, exist_ok=True)
    links = {
        userdata_dir / "pokepet.db": db_file,
        userdata_dir / "custom": custom_dir,
        userdata_dir / "config.toml": cfg_file,
    }
    for link_path, target in links.items():
        if not link_path.exists() and not link_path.is_symlink():
            try:
                link_path.symlink_to(target)
            except OSError:
                pass
    return userdata_dir
