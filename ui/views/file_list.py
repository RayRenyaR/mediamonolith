"""lista visual reordenable con miniaturas y soporte de arrastrar y soltar."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QIcon,
    QKeyEvent,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QWidget

from .media_probe import (
    THUMB_HEIGHT,
    THUMB_WIDTH,
    MediaInfo,
    MediaProbeService,
    build_placeholder_thumb,
    format_duration,
    format_file_size,
)


# expresion regular para ordenar secuencias numeradas de forma natural
_NATURAL_RE = re.compile(r"(\d+)")


def _natural_sort_key(path: Path) -> list[Any]:
    """genera clave de orden natural para secuencias como frame_1, frame_2, frame_10."""
    parts = _NATURAL_RE.split(str(path).lower())
    return [int(part) if part.isdigit() else part for part in parts]


def _collect_files(paths: list[Path]) -> list[Path]:
    """expande carpetas recursivamente y devuelve archivos en orden natural."""
    collected: list[Path] = []
    for path in paths:
        if path.is_file():
            collected.append(path)
        elif path.is_dir():
            dir_files = [child for child in path.rglob("*") if child.is_file()]
            dir_files.sort(key=_natural_sort_key)
            collected.extend(dir_files)
    return collected


class VisualFileListWidget(QListWidget):
    """lista visual con miniaturas, drag and drop externo y reordenamiento interno."""

    files_changed = Signal()
    unsupported_dropped = Signal(int)
    # senal opcional para delegar el enrutamiento inteligente a la ventana principal
    external_files_dropped = Signal(list)

    def __init__(
        self,
        media_kind: str,
        allowed_extensions: set[str],
        probe_service: MediaProbeService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.media_kind = media_kind
        self.allowed_extensions = {ext.lower() for ext in allowed_extensions}
        self._probe_service = probe_service
        self._delegate_external_drops = False
        # mapa rapido de ruta normalizada a elemento para actualizar miniaturas asincronas
        self._items_by_path: dict[str, QListWidgetItem] = {}

        self.setObjectName("VisualFileList")
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setIconSize(QSize(THUMB_WIDTH, THUMB_HEIGHT))
        self.setSpacing(2)
        self.setUniformItemSizes(False)

        self.model().rowsMoved.connect(lambda *_: self.files_changed.emit())
        self._probe_service.info_ready.connect(self._on_probe_info_ready)

    def _set_drag_active(self, active: bool) -> None:
        """activa o desactiva el borde resaltado al arrastrar archivos encima."""
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.viewport().update()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        # si el origen es esta misma lista, permite reordenar elementos internamente
        if event.source() is self:
            super().dragEnterEvent(event)
            return
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.source() is self:
            super().dragMoveEvent(event)
            return
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def set_delegate_external_drops(self, enabled: bool) -> None:
        """permite que la ventana principal clasifique y enrute archivos soltados aqui."""
        self._delegate_external_drops = bool(enabled)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        # mantiene intacto el reordenamiento interno de elementos
        if event.source() is self:
            super().dropEvent(event)
            self.files_changed.emit()
            return

        if event.mimeData().hasUrls():
            raw_paths = [
                Path(url.toLocalFile())
                for url in event.mimeData().urls()
                if url.isLocalFile()
            ]
            event.acceptProposedAction()
            if self._delegate_external_drops:
                self.external_files_dropped.emit(raw_paths)
                return

            added, rejected = self.add_paths(raw_paths)
            if rejected > 0:
                self.unsupported_dropped.emit(rejected)
            if added > 0:
                self.files_changed.emit()
            return

        event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # permite borrar seleccionados con suprimir o retroceso
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_selected()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        # dibuja mensaje guia centrado cuando la lista esta vacia
        if self.count() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(QColor("#7D8596"))
            rect = self.viewport().rect().adjusted(24, 24, -24, -24)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Arrastra archivos o carpetas aqui\n\n"
                "Puedes reordenar los elementos arrastrandolos dentro de la lista.",
            )
            painter.end()

    def existing_resolved_paths(self) -> set[Path]:
        existing: set[Path] = set()
        for row in range(self.count()):
            item = self.item(row)
            path = Path(item.data(Qt.ItemDataRole.UserRole))
            try:
                existing.add(path.resolve())
            except OSError:
                existing.add(path)
        return existing

    def _format_item_text(self, path: Path, info: MediaInfo | None) -> str:
        """construye el texto compacto de dos lineas con nombre y metadatos basicos."""
        ext = path.suffix.lstrip(".").upper() or "FILE"
        if info is None:
            try:
                size_text = format_file_size(path.stat().st_size)
            except OSError:
                size_text = "--"
            return f"{path.name}\n{ext}  |  {size_text}"

        parts = [info.format_label or ext, format_file_size(info.file_size)]
        if self.media_kind == "image" and info.width and info.height:
            parts.append(f"{info.width}x{info.height}")
        elif self.media_kind == "video":
            if info.width and info.height:
                parts.append(f"{info.width}x{info.height}")
            if info.duration is not None:
                parts.append(format_duration(info.duration))
        elif self.media_kind == "audio" and info.duration is not None:
            parts.append(format_duration(info.duration))
        return f"{path.name}\n{'  |  '.join(parts)}"

    def _apply_item_visuals(self, item: QListWidgetItem, path: Path, info: MediaInfo | None) -> None:
        """actualiza texto e icono de miniatura de una fila de la lista."""
        item.setText(self._format_item_text(path, info))
        if info is not None and info.thumb_image is not None and not info.thumb_image.isNull():
            pixmap = QPixmap.fromImage(info.thumb_image)
        else:
            pixmap = build_placeholder_thumb(self.media_kind, path.suffix.lstrip("."))
        item.setIcon(QIcon(pixmap))

    def add_paths(self, raw_paths: list[Path]) -> tuple[int, int]:
        """agrega archivos validos para esta seccion y devuelve (agregados, omitidos)."""
        expanded = _collect_files(raw_paths)
        if not expanded:
            return 0, 0

        existing = self.existing_resolved_paths()
        added_count = 0
        rejected_count = 0

        for file_path in expanded:
            # filtra archivos cuya extension no corresponde a la seccion activa
            if self.allowed_extensions and file_path.suffix.lower() not in self.allowed_extensions:
                rejected_count += 1
                continue

            try:
                resolved = file_path.resolve()
            except OSError:
                resolved = file_path
            if resolved in existing:
                continue

            existing.add(resolved)
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, str(file_path))
            item.setToolTip(str(file_path))
            item.setSizeHint(QSize(0, THUMB_HEIGHT + 12))

            # consulta cache o solicita extraccion asincrona de miniatura y metadatos
            cached_info = self._probe_service.request_info(file_path, self.media_kind)
            self._apply_item_visuals(item, file_path, cached_info)

            self.addItem(item)
            self._items_by_path[str(file_path)] = item
            added_count += 1

        if added_count > 0:
            self.viewport().update()
        return added_count, rejected_count

    def _on_probe_info_ready(self, path_str: str, info: MediaInfo) -> None:
        """actualiza la fila correspondiente cuando llega la miniatura desde el hilo de fondo."""
        if info.media_kind != self.media_kind:
            return
        item = self._items_by_path.get(path_str)
        if item is None:
            return
        # verifica que el elemento siga perteneciendo a la lista
        if self.row(item) < 0:
            self._items_by_path.pop(path_str, None)
            return
        self._apply_item_visuals(item, info.path, info)

    def remove_selected(self) -> int:
        selected_items = self.selectedItems()
        if not selected_items:
            return 0
        for item in selected_items:
            path_str = item.data(Qt.ItemDataRole.UserRole)
            self._items_by_path.pop(path_str, None)
            row = self.row(item)
            self.takeItem(row)
        self.viewport().update()
        self.files_changed.emit()
        return len(selected_items)

    def clear_all(self) -> None:
        if self.count() == 0:
            return
        self._items_by_path.clear()
        self.clear()
        self.viewport().update()
        self.files_changed.emit()

    def get_file_paths(self) -> list[Path]:
        paths: list[Path] = []
        for row in range(self.count()):
            item = self.item(row)
            paths.append(Path(item.data(Qt.ItemDataRole.UserRole)))
        return paths

    def current_file_path(self) -> Path | None:
        item = self.currentItem()
        if item is None:
            return None
        return Path(item.data(Qt.ItemDataRole.UserRole))
