"""PyInstaller frozen entry script for Pokepet.exe (delegates to pokepet.gui.launcher)."""

from __future__ import annotations

import sys

from pokepet.gui.launcher import main

if __name__ == "__main__":
    sys.exit(main())
