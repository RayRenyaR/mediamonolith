"""persistencia de configuracion de usuario en config.json y apertura de carpetas."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices


@dataclass
class AppConfig:
    """preferencias persistentes de la aplicacion."""

    # tema purpura suave por defecto cuando aun no existe config.json
    theme: str = "soft_purple"
    last_download_dir: str = ""
    last_output_mode: str = "convertido"


class ConfigManager:
    """carga y guarda de forma segura el archivo config.json del usuario."""

    def __init__(self, config_path: Path | None = None) -> None:
        if config_path is None:
            # guarda config.json en la raiz del proyecto media_monolith
            config_path = Path(__file__).resolve().parent.parent / "config.json"
        self.config_path = config_path
        self.config = self.load()

    def load(self) -> AppConfig:
        """lee config.json si existe o devuelve valores por defecto seguros."""
        if not self.config_path.is_file():
            return AppConfig()
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return AppConfig()
            return AppConfig(
                theme=str(raw.get("theme") or "soft_purple"),
                last_download_dir=str(raw.get("last_download_dir") or ""),
                last_output_mode=str(raw.get("last_output_mode") or "convertido"),
            )
        except Exception:
            return AppConfig()

    def save(self) -> None:
        """escribe la configuracion actual en disco en formato json legible."""
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(asdict(self.config), indent=2, ensure_ascii=False)
            self.config_path.write_text(payload + "\n", encoding="utf-8")
        except OSError:
            pass

    def set_theme(self, theme_key: str) -> None:
        self.config.theme = theme_key
        self.save()

    def set_download_dir(self, directory: Path | str) -> None:
        self.config.last_download_dir = str(directory)
        self.save()

    def set_output_mode(self, mode_value: str) -> None:
        self.config.last_output_mode = str(mode_value)
        self.save()


def open_in_file_explorer(path: Path) -> bool:
    """abre la carpeta de salida en el explorador de archivos del sistema."""
    target_dir = path if path.is_dir() else path.parent
    if not target_dir.exists():
        return False
    try:
        if sys.platform == "win32":
            os.startfile(str(target_dir))  # type: ignore[attr-defined]
            return True
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(target_dir)))
    except Exception:
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(target_dir)))
