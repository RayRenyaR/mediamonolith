"""generador en memoria de iconos svg minimalistas monocromaticos para la interfaz."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


# definiciones svg minimalistas con trazo fino adaptable al color del tema activo
_SVG_TEMPLATES: dict[str, str] = {
    "image": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
        '<circle cx="8.5" cy="9.5" r="1.5"/>'
        '<path d="M21 15l-5-5-8 8"/>'
        "</svg>"
    ),
    "video": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2.5" y="5" width="14" height="14" rx="2.5"/>'
        '<path d="M16.5 10l5-3v10l-5-3z"/>'
        "</svg>"
    ),
    "audio": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M4 13v-2"/>'
        '<path d="M8 16V8"/>'
        '<path d="M12 19V5"/>'
        '<path d="M16 15V9"/>'
        '<path d="M20 13v-2"/>'
        "</svg>"
    ),
    "download": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 4v11"/>'
        '<path d="M7.5 11.5L12 16l4.5-4.5"/>'
        '<path d="M4 19.5h16"/>'
        "</svg>"
    ),
    "play": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="7,5 19,12 7,19"/>'
        "</svg>"
    ),
    "pause": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="6" y="5" width="4" height="14" rx="1"/>'
        '<rect x="14" y="5" width="4" height="14" rx="1"/>'
        "</svg>"
    ),
    "folder_open": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H10l2 2h6.5A2.5 2.5 0 0 1 21 9.5v1"/>'
        '<path d="M3 10.5h18l-1.8 7.5a2 2 0 0 1-2 1.5H6.8a2 2 0 0 1-2-1.5L3 10.5z"/>'
        "</svg>"
    ),
    "folder_add": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 7a2 2 0 0 1 2-2h4.5l2 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>'
        '<path d="M12 10.5v5"/>'
        '<path d="M9.5 13h5"/>'
        "</svg>"
    ),
    "file_add": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/>'
        '<path d="M14 3v5h5"/>'
        '<path d="M12 11.5v5"/>'
        '<path d="M9.5 14h5"/>'
        "</svg>"
    ),
    "trash": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M4 7h16"/>'
        '<path d="M9.5 4h5"/>'
        '<path d="M6.5 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h6a1.5 1.5 0 0 0 1.5-1.5L17.5 7"/>'
        '<path d="M10 11v6"/>'
        '<path d="M14 11v6"/>'
        "</svg>"
    ),
    "remove": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M6 6l12 12"/>'
        '<path d="M18 6l-12 12"/>'
        "</svg>"
    ),
    "send": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M5 12h13"/>'
        '<path d="M13 6l6 6-6 6"/>'
        "</svg>"
    ),
    "log": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="4" y="4" width="16" height="16" rx="2"/>'
        '<path d="M8 9h8"/>'
        '<path d="M8 13h8"/>'
        '<path d="M8 17h5"/>'
        "</svg>"
    ),
    "palette": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="8.5"/>'
        '<circle cx="9.5" cy="9.5" r="1"/>'
        '<circle cx="14.5" cy="9.5" r="1"/>'
        '<circle cx="9.5" cy="14.5" r="1"/>'
        '<circle cx="14.5" cy="14.5" r="1"/>'
        "</svg>"
    ),
    "refresh": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M20 12a8 8 0 1 1-2.3-5.6"/>'
        '<path d="M20 4v5h-5"/>'
        "</svg>"
    ),
}

# cache en memoria por nombre, color y tamano para evitar renderizar el mismo svg varias veces
_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def make_icon(name: str, color: str = "#D5DCE8", size: int = 16) -> QIcon:
    """renderiza un icono vectorial svg en memoria con el color y tamano indicados."""
    cache_key = (name, color.lower(), size)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached

    svg_template = _SVG_TEMPLATES.get(name)
    if not svg_template:
        return QIcon()

    svg_bytes = QByteArray(svg_template.format(color=color).encode("utf-8"))
    renderer = QSvgRenderer(svg_bytes)

    # dibuja a doble resolucion interna para nitidez en pantallas hidpi
    render_px = max(16, size * 2)
    pixmap = QPixmap(render_px, render_px)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()

    icon = QIcon(pixmap)
    _ICON_CACHE[cache_key] = icon
    return icon
