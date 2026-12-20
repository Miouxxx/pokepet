"""First-Run Setup Wizard dialog: downloads PMD SpriteCollab (Git or HTTP ZIP) and builds index.json."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import get_share_dir
from ..platform.windows.menu import create_pokeball_qicon
from ..sprite_setup import sprites_ready, sync_and_index_sprites

WIZARD_STYLESHEET = """
QDialog {
    background-color: #181825;
    color: #cdd6f4;
    font-family: "Segoe UI", "Inter", sans-serif;
}
QLabel#title {
    color: #f5e0dc;
    font-size: 20px;
    font-weight: bold;
}
QLabel#subtitle {
    color: #a6adc8;
    font-size: 12px;
}
QLabel#status {
    color: #89b4fa;
    font-size: 13px;
    font-weight: bold;
}
QProgressBar {
    background-color: #1e1e2e;
    border: 1px solid #45475a;
    border-radius: 8px;
    height: 22px;
    text-align: center;
    color: #cdd6f4;
    font-weight: bold;
}
QProgressBar::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #89b4fa, stop:1 #a6e3a1);
    border-radius: 7px;
}
QPlainTextEdit {
    background-color: #11111b;
    color: #bac2de;
    border: 1px solid #313244;
    border-radius: 8px;
    font-family: "Consolas", monospace;
    font-size: 11px;
    padding: 6px;
}
QPushButton {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 8px;
    padding: 8px 18px;
    font-weight: bold;
    font-size: 13px;
}
QPushButton:hover {
    background-color: #45475a;
}
QPushButton#primary {
    background-color: #89b4fa;
    color: #11111b;
    border: none;
}
QPushButton#primary:hover {
    background-color: #b4befe;
}
QPushButton:disabled {
    background-color: #242536;
    color: #6c7086;
}
"""


def _build_wizard_classes() -> tuple[type[Any], type[Any]]:
    from PySide6.QtCore import Qt, QThread, Signal  # type: ignore[import-not-found]
    from PySide6.QtWidgets import (  # type: ignore[import-not-found]
        QDialog,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QVBoxLayout,
    )

    class _SpriteSyncWorker(QThread):
        progress = Signal(int, str)
        finished_ok = Signal(dict)
        failed = Signal(str)

        def __init__(self, data_dir: Path) -> None:
            super().__init__()
            self.data_dir = data_dir
            self._cancelled = False

        def cancel(self) -> None:
            self._cancelled = True

        def run(self) -> None:
            try:
                res = sync_and_index_sprites(
                    data_dir=self.data_dir,
                    progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                    cancel_check=lambda: self._cancelled,
                )
                self.finished_ok.emit(res)
            except Exception as exc:
                self.failed.emit(str(exc))

    class FirstRunWizardDialog(QDialog):
        """Guided setup dialog that fetches PMD SpriteCollab and builds index.json on first run."""

        def __init__(self, parent: Any = None, data_dir: Path | None = None, auto_start: bool = True) -> None:
            super().__init__(parent)
            self.data_dir = get_share_dir() if data_dir is None else Path(data_dir)
            self._worker: _SpriteSyncWorker | None = None
            self.succeeded: bool = False

            self.setWindowTitle("Pokepet — Configuration initiale")
            icon = create_pokeball_qicon()
            if icon is not None:
                self.setWindowIcon(icon)
            self.setMinimumSize(560, 380)
            self.setStyleSheet(WIZARD_STYLESHEET)

            root = QVBoxLayout(self)
            root.setContentsMargins(22, 20, 22, 18)
            root.setSpacing(12)

            title = QLabel("Bienvenue dans Pokepet !")
            title.setObjectName("title")
            subtitle = QLabel(
                f"Première exécution détectée : Pokepet va télécharger les sprites pixel-art PMD SpriteCollab\n"
                f"et les métadonnées PokéAPI FR/EN dans : {self.data_dir}"
            )
            subtitle.setObjectName("subtitle")
            subtitle.setWordWrap(True)

            self.status_lbl = QLabel("Prêt à télécharger les sprites...")
            self.status_lbl.setObjectName("status")

            self.progress_bar = QProgressBar()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)

            self.log_box = QPlainTextEdit()
            self.log_box.setReadOnly(True)

            btn_row = QHBoxLayout()
            self.btn_cancel = QPushButton("Annuler")
            self.btn_action = QPushButton("Télécharger et installer")
            self.btn_action.setObjectName("primary")
            btn_row.addStretch(1)
            btn_row.addWidget(self.btn_cancel)
            btn_row.addWidget(self.btn_action)

            root.addWidget(title)
            root.addWidget(subtitle)
            root.addWidget(self.status_lbl)
            root.addWidget(self.progress_bar)
            root.addWidget(self.log_box, 1)
            root.addLayout(btn_row)

            self.btn_cancel.clicked.connect(self._on_cancel)
            self.btn_action.clicked.connect(self._on_action)

            wt = getattr(Qt, "WindowType", Qt)
            self.setWindowFlags(self.windowFlags() | getattr(wt, "WindowStaysOnTopHint"))

            if auto_start:
                self._start_download()

        def _append_log(self, text: str) -> None:
            self.log_box.appendPlainText(text)

        def _start_download(self) -> None:
            if self._worker is not None and self._worker.isRunning():
                return
            self.succeeded = False
            self.btn_action.setEnabled(False)
            self.btn_action.setText("Installation en cours...")
            self.progress_bar.setValue(3)
            self.status_lbl.setText("Initialisation du téléchargement...")
            self._append_log("Démarrage du téléchargement PMD SpriteCollab + PokéAPI FR/EN...")

            w = _SpriteSyncWorker(self.data_dir)
            w.progress.connect(self._on_progress)
            w.finished_ok.connect(self._on_finished)
            w.failed.connect(self._on_failed)
            self._worker = w
            w.start()

        def _on_progress(self, pct: int, msg: str) -> None:
            self.progress_bar.setValue(pct)
            self.status_lbl.setText(msg)
            self._append_log(f"[{pct:3d}%] {msg}")

        def _on_finished(self, res: dict[str, Any]) -> None:
            self.succeeded = True
            stats = res.get("stats") or {}
            method = res.get("method", "ok")
            self.progress_bar.setValue(100)
            self.status_lbl.setText(
                f"Installation réussie ({stats.get('total_entries', 0)} sprites indexés via {method}) !"
            )
            self._append_log("Prêt ! Lancement de Pokepet...")
            self.btn_cancel.setVisible(False)
            self.btn_action.setEnabled(True)
            self.btn_action.setText("Lancer Pokepet")
            self.accept()

        def _on_failed(self, err: str) -> None:
            self.status_lbl.setText(f"Erreur : {err}")
            self._append_log(f"[ERREUR] {err}")
            self.btn_action.setEnabled(True)
            self.btn_action.setText("Réessayer")

        def _on_action(self) -> None:
            if self.succeeded:
                self.accept()
            else:
                self._start_download()

        def _on_cancel(self) -> None:
            if self._worker is not None and self._worker.isRunning():
                self._worker.cancel()
                self._worker.wait(2000)
            self.reject()

        def closeEvent(self, event: Any) -> None:
            if self._worker is not None and self._worker.isRunning():
                self._worker.cancel()
                self._worker.wait(2000)
            super().closeEvent(event)

    return FirstRunWizardDialog, _SpriteSyncWorker


def run_first_run_wizard(
    parent: Any = None,
    data_dir: Path | None = None,
    auto_start: bool = True,
) -> bool:
    """Run the guided first-run wizard if sprites/index are missing. Returns True when ready."""
    target = get_share_dir() if data_dir is None else Path(data_dir)
    if sprites_ready(target):
        return True
    wizard_cls, _worker_cls = _build_wizard_classes()
    dlg = wizard_cls(parent=parent, data_dir=target, auto_start=auto_start)
    dlg.exec()
    return bool(dlg.succeeded or sprites_ready(target))
