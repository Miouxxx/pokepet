"""Unified desktop/frozen entry point for Pokepet.exe, pokepetw, and `pokepet gui`."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any


def _configure_safe_stdio() -> None:
    """Ensure print() never fails in console=False PyInstaller builds or cp1252 redirected shells."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            try:
                setattr(sys, stream_name, open(os.devnull, "w", encoding="utf-8"))
            except OSError:
                pass
        elif hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

from .. import get_share_dir
from ..config import load_config
from ..ipc import is_running, send_ipc
from ..platform import get_engine_backend
from ..sprite_setup import sprites_ready

# Known CLI subcommands forwarded directly to pokepet.cli.main() when invoked as `Pokepet.exe <cmd>`
CLI_SUBCOMMANDS = frozenset(
    {
        "start", "stop", "toggle", "attack", "random", "shuffle", "add", "remove",
        "status", "search", "info", "scale", "speed", "opacity", "tint", "labels",
        "duel", "follow", "pet", "grab", "activity", "stealth", "zen", "dex",
        "shiny-stats", "team", "pc", "mega", "berry", "egg", "wild", "catch",
        "everstone", "nickname", "celebrate", "fail", "pomo", "bar-status",
        "userdata", "web", "link", "pause", "resume", "fav", "blacklist",
        "history", "update-sprites", "autostart", "menu", "list", "bench",
        "doc", "docs", "_complete-names", "-h", "--help",
    }
)


def _ensure_qt_app() -> tuple[Any, bool]:
    from PySide6.QtWidgets import QApplication  # type: ignore[import-not-found]

    app = QApplication.instance()
    owns = app is None
    if app is None:
        app = QApplication(sys.argv[:1])
        app.setQuitOnLastWindowClosed(False)
    return app, owns


def _ensure_sprites_via_wizard(data_dir: Path | None = None) -> bool:
    target = get_share_dir() if data_dir is None else Path(data_dir)
    if sprites_ready(target):
        return True
    from .wizard import run_first_run_wizard

    _ensure_qt_app()
    return run_first_run_wizard(data_dir=target, auto_start=True)


def _start_overlay_if_needed() -> None:
    if is_running():
        return
    from ..cli import spawn_daemon

    cfg = load_config(create_if_missing=True)
    spawn_daemon(
        targets=[],
        count=cfg.count,
        scale=cfg.scale,
        layer=cfg.layer,
        shuffle=cfg.shuffle_minutes,
        shiny_rate=cfg.shiny_rate,
        floor_only=cfg.floor_only,
        debug_overlay=cfg.debug_overlay,
        speed=cfg.speed_multiplier,
        opacity=cfg.opacity,
        tint=cfg.tint or None,
        quiet=True,
    )


def main(argv: list[str] | None = None) -> int:
    """Unified dispatch for Pokepet.exe / pokepetw / `pokepet gui`.

    Modes:
      - `--engine [args...]`: run the overlay engine directly (detached daemon target in frozen builds).
      - `--autostart [args...]`: silent Windows startup (runs wizard only if sprites are missing,
        then runs the overlay engine without opening the Control Center window).
      - `<cli-subcommand> [args...]`: forward to `pokepet.cli.main()`.
      - no args / `--gui` / `gui`: run First-Run Wizard if needed, focus embedded Control Center
        if overlay is already running, otherwise start overlay + show Desktop Control Center.
    """
    _configure_safe_stdio()
    raw = list(sys.argv[1:] if argv is None else argv)

    if raw and raw[0] == "--engine":
        return get_engine_backend().main(raw[1:])

    if raw and raw[0] == "--autostart":
        if not sprites_ready():
            if not _ensure_sprites_via_wizard():
                return 0
        return get_engine_backend().main(raw[1:])

    if raw and raw[0].lower() in CLI_SUBCOMMANDS:
        from ..cli import main as cli_main

        return cli_main(raw)

    # Interactive Desktop Control Center mode (`Pokepet.exe`, `pokepetw`, `pokepet gui`)
    if raw and raw[0].lower() in ("gui", "--gui"):
        raw = raw[1:]

    if not sprites_ready():
        if not _ensure_sprites_via_wizard():
            return 0

    # If the overlay is already running and supports embedded Control Center, focus it directly
    if is_running():
        resp = send_ipc({"cmd": "open_gui"}, timeout=1.0)
        if resp and resp.get("ok"):
            return 0

    # Otherwise ensure the overlay daemon is started, then ask it to open its embedded GUI
    _start_overlay_if_needed()
    resp = send_ipc({"cmd": "open_gui"}, timeout=1.5)
    if resp and resp.get("ok"):
        return 0

    # Fallback: standalone Control Center window with its own System Tray
    app, owns = _ensure_qt_app()
    from .app import PokepetControlCenterWindow

    win = PokepetControlCenterWindow(engine=None, standalone_tray=True)
    win.show()
    win.raise_()
    win.activateWindow()
    if owns:
        return int(app.exec())
    return 0


if __name__ == "__main__":
    sys.exit(main())
