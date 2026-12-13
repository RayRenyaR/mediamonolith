"""punto de entrada principal de media monolith."""

from __future__ import annotations

from pathlib import Path
import sys


BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from PySide6.QtWidgets import QApplication

from core.config import ConfigManager
from core.registry import ToolRegistry
from ui.main_window import MainWindow
from ui.themes import render_stylesheet


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Media Monolith")
    app.setStyle("Fusion")

    # carga preferencias guardadas y aplica el tema cozy antes de mostrar la ventana
    config_manager = ConfigManager()
    app.setStyleSheet(render_stylesheet(config_manager.config.theme))

    registry = ToolRegistry("tools")
    registry.discover()

    window = MainWindow(registry, config_manager=config_manager)
    # abre la ventana maximizada por defecto para aprovechar la vista previa y controles
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
