"""Backward-compatible engine module routing to pokepet.platform (Linux GTK3/Wayland or Windows)."""

from __future__ import annotations

import sys

from .platform import get_engine_backend
from .platform.linux.engine import (  # noqa: F401
    LOG,
    TICK_MS,
    PokepetOverlay,
    main as _linux_main,
    notify_shiny_encounter,
    parse_args,
    play_shiny_chime,
)


def main(argv: list[str] | None = None) -> int:
    """Run the overlay engine for the active platform."""
    if sys.platform == "win32":
        return get_engine_backend().main(argv)
    return _linux_main(argv)


__all__ = [
    "LOG",
    "TICK_MS",
    "PokepetOverlay",
    "main",
    "notify_shiny_encounter",
    "parse_args",
    "play_shiny_chime",
]

if __name__ == "__main__":
    sys.exit(main())
