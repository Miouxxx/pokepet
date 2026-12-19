"""Windows graphical menu backend stub (Step 2 implements native PySide6/tray menu)."""

from __future__ import annotations

import sys

from ..base import MenuBackend


class WindowsMenuBackend(MenuBackend):
    """Placeholder Windows menu backend until Step 2 native tray/launcher UI."""

    def detect_launcher(self) -> tuple[str, list[str]] | None:
        return None

    def choose_item(self, items: list[str], prompt: str = "Pokepet") -> str | None:
        return None

    def run_menu(self, cli_bin: str) -> int:
        print(
            "Le menu graphique Windows natif sera implémenté à l'étape 2 (utilise la CLI `pokepet` en attendant).",
            file=sys.stderr,
        )
        return 1
