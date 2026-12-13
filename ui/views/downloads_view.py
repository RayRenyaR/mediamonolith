"""vista placeholder limpia para el futuro modulo de descargas con yt-dlp."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class DownloadsView(QWidget):
    """pantalla provisional para la seccion descargas de la barra lateral."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # tarjeta central sobria indicando la integracion futura de yt-dlp
        card = QFrame()
        card.setObjectName("PlaceholderCard")
        card.setMaximumWidth(520)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 28, 28, 28)
        card_layout.setSpacing(12)

        badge = QLabel("Proximamente")
        badge.setObjectName("BadgeLabel")
        badge.setFixedWidth(104)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Modulo de Descargas")
        title.setObjectName("PlaceholderTitle")

        description = QLabel(
            "Aqui ira el modulo de descargas integrado con yt-dlp en la siguiente fase."
        )
        description.setObjectName("ToolDescription")
        description.setWordWrap(True)

        details = QLabel(
            "Permitira pegar enlaces de video o audio, elegir formato y calidad "
            "de descarga y enviar los archivos directo a las herramientas de lote."
        )
        details.setObjectName("MutedLabel")
        details.setWordWrap(True)

        card_layout.addWidget(badge)
        card_layout.addWidget(title)
        card_layout.addWidget(description)
        card_layout.addWidget(details)

        root.addWidget(card)
