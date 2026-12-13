"""panel de previsualizacion interactivo para imagenes, video y audio."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ui.icons import make_icon
from ui.themes import ThemePalette, get_theme
from ui.widgets.range_slider import RangeSlider

from .media_probe import (
    MediaInfo,
    format_bitrate,
    format_duration,
    format_file_size,
    format_timestamp_precise,
)


def _parse_time_to_seconds(raw: str) -> float | None:
    """convierte una cadena mm:ss.s o segundos a flotante sin lanzar excepciones."""
    text = str(raw or "").strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    try:
        if len(parts) == 1:
            return max(0.0, float(parts[0]))
        if len(parts) == 2:
            return max(0.0, int(parts[0]) * 60 + float(parts[1]))
        if len(parts) == 3:
            return max(0.0, int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
    except ValueError:
        return None
    return None


# distancia maxima posible entre dos colores rgb
_MAX_RGB_DISTANCE = math.sqrt(255.0**2 * 3.0)


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int] | None:
    """convierte un codigo hexadecimal #rrggbb a enteros rgb o devuelve none."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return None
    try:
        return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
    except ValueError:
        return None


def _qimage_to_rgba_array(qimg: QImage) -> np.ndarray:
    """convierte un qimage a un arreglo numpy rgba modificable."""
    rgba = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    width = rgba.width()
    height = rgba.height()
    ptr = rgba.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((height, width, 4)).copy()
    return arr


def _rgba_array_to_qimage(arr: np.ndarray) -> QImage:
    """convierte un arreglo numpy rgba en un qimage independiente."""
    contiguous = np.ascontiguousarray(arr, dtype=np.uint8)
    height, width, _ = contiguous.shape
    qimg = QImage(
        contiguous.data,
        width,
        height,
        width * 4,
        QImage.Format.Format_RGBA8888,
    )
    return qimg.copy()


def _make_even(value: int, minimum: int = 2) -> int:
    """ajusta una medida a un numero par valido para filtros de video."""
    clean = max(minimum, int(value))
    return clean if clean % 2 == 0 else max(minimum, clean - 1)


class PreviewCanvas(QWidget):
    """lienzo escalable con soporte interactivo para cuentagotas y recorte rectangular."""

    color_picked = Signal(str)
    crop_rect_changed = Signal(int, int, int, int)

    def __init__(self, *, show_checkerboard: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        # conserva la imagen original sin filtros para tomar colores reales con el cuentagotas
        self._sample_qimage: QImage | None = None
        self._placeholder_text = "Selecciona un archivo para ver su vista previa."
        self._show_checkerboard = show_checkerboard
        self._displayed_rect = QRect()

        # modo de interaccion actual: none, eyedropper o crop
        self._interaction_mode = "none"
        # resolucion original en pixeles del archivo (usada para mapear el recorte real)
        self._source_size: tuple[int, int] = (0, 0)
        # rectangulo de recorte en coordenadas reales de la fuente (x, y, w, h)
        self._crop_source_rect: tuple[int, int, int, int] | None = None
        self._crop_preview_only = False
        self._accent_color = QColor("#6C92C8")
        self._dragging_crop = False
        self._drag_origin = QPoint()
        self._drag_current = QPoint()

        self.setMinimumHeight(180)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_accent_color(self, hex_color: str) -> None:
        """ajusta el color del borde de seleccion segun el tema activo."""
        self._accent_color = QColor(hex_color)
        self.update()

    def set_crop_preview_only(self, enabled: bool) -> None:
        """alterna entre ver el fotograma completo con recuadro o solo la region recortada."""
        self._crop_preview_only = bool(enabled)
        self._dragging_crop = False
        if self._crop_preview_only:
            self.unsetCursor()
        elif self._interaction_mode in ("eyedropper", "crop"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        self._refresh_display_pixmap()

    def _refresh_display_pixmap(self) -> None:
        """actualiza el qpixmap mostrado aplicando el recorte visual cuando el modo solo recorte esta activo."""
        if self._sample_qimage is None or self._sample_qimage.isNull():
            self.update()
            return

        if (
            self._crop_preview_only
            and self._crop_source_rect is not None
            and self._source_size[0] > 0
            and self._source_size[1] > 0
        ):
            cx, cy, cw, ch = self._crop_source_rect
            src_w, src_h = self._source_size
            img_w = self._sample_qimage.width()
            img_h = self._sample_qimage.height()
            # convierte coordenadas reales del video al tamano del fotograma de vista previa
            px = max(0, min(img_w - 1, int(round(cx * (img_w / src_w)))))
            py = max(0, min(img_h - 1, int(round(cy * (img_h / src_h)))))
            pw = max(1, min(img_w - px, int(round(cw * (img_w / src_w)))))
            ph = max(1, min(img_h - py, int(round(ch * (img_h / src_h)))))
            cropped = self._sample_qimage.copy(px, py, pw, ph)
            self._pixmap = QPixmap.fromImage(cropped)
        else:
            self._pixmap = QPixmap.fromImage(self._sample_qimage)
        self.update()

    @property
    def displayed_rect(self) -> QRect:
        """devuelve el area renderizada del fotograma actual en coordenadas del widget."""
        return QRect(self._displayed_rect)

    def set_interaction_mode(self, mode: str) -> None:
        """cambia el modo interactivo entre none, eyedropper y crop."""
        self._interaction_mode = mode
        self._dragging_crop = False
        if mode in ("eyedropper", "crop"):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()
        self.update()

    def set_source_resolution(self, width: int, height: int) -> None:
        """guarda la resolucion real del archivo original para convertir coordenadas."""
        self._source_size = (max(0, int(width)), max(0, int(height)))
        self.update()

    def set_crop_rect_source(self, x: int, y: int, w: int, h: int) -> None:
        """actualiza el recuadro de recorte dibujado a partir de coordenadas reales."""
        if w < 2 or h < 2:
            self._crop_source_rect = None
        else:
            self._crop_source_rect = (max(0, int(x)), max(0, int(y)), int(w), int(h))
        if self._crop_preview_only:
            self._refresh_display_pixmap()
        else:
            self.update()

    def clear_crop_rect(self) -> None:
        self._crop_source_rect = None
        self._dragging_crop = False
        if self._crop_preview_only:
            self._refresh_display_pixmap()
        else:
            self.update()

    def set_preview_images(
        self,
        display_qimage: QImage | None,
        *,
        sample_qimage: QImage | None = None,
        placeholder: str = "",
    ) -> None:
        """actualiza la imagen mostrada y opcionalmente la imagen base para el cuentagotas."""
        if sample_qimage is not None:
            self._sample_qimage = sample_qimage
        if placeholder:
            self._placeholder_text = placeholder
        if self._crop_preview_only and self._crop_source_rect is not None and self._sample_qimage is not None:
            self._refresh_display_pixmap()
            return
        if display_qimage is not None and not display_qimage.isNull():
            self._pixmap = QPixmap.fromImage(display_qimage)
        else:
            self._pixmap = None
        self.update()

    def clear_preview(self, placeholder: str = "Selecciona un archivo para ver su vista previa.") -> None:
        self._pixmap = None
        self._sample_qimage = None
        self._displayed_rect = QRect()
        self._source_size = (0, 0)
        self._crop_source_rect = None
        self._dragging_crop = False
        self._placeholder_text = placeholder
        self.update()

    def _clamp_to_display(self, pos: QPoint) -> QPoint:
        """restringe un punto del raton al interior del area visible del fotograma."""
        r = self._displayed_rect
        x = max(r.left(), min(r.right(), pos.x()))
        y = max(r.top(), min(r.bottom(), pos.y()))
        return QPoint(x, y)

    def _widget_rect_to_source_crop(self, rect: QRect) -> tuple[int, int, int, int] | None:
        """calcula las coordenadas reales del recorte sobre la resolucion original."""
        disp = self._displayed_rect
        src_w, src_h = self._source_size
        if disp.width() <= 0 or disp.height() <= 0 or src_w <= 0 or src_h <= 0:
            return None

        norm = rect.normalized().intersected(disp)
        if norm.width() < 2 or norm.height() < 2:
            return None

        scale_x = src_w / disp.width()
        scale_y = src_h / disp.height()

        rx = int(round((norm.left() - disp.left()) * scale_x))
        ry = int(round((norm.top() - disp.top()) * scale_y))
        rw = _make_even(round(norm.width() * scale_x))
        rh = _make_even(round(norm.height() * scale_y))

        rx = max(0, min(max(0, src_w - 2), rx))
        ry = max(0, min(max(0, src_h - 2), ry))
        if rx + rw > src_w:
            rw = _make_even(src_w - rx)
        if ry + rh > src_h:
            rh = _make_even(src_h - ry)
        return rx, ry, rw, rh

    def _source_crop_to_widget_rect(self) -> QRect | None:
        """proyecta las coordenadas reales del recorte al rectangulo actual en pantalla."""
        if self._crop_source_rect is None:
            return None
        disp = self._displayed_rect
        src_w, src_h = self._source_size
        if disp.width() <= 0 or disp.height() <= 0 or src_w <= 0 or src_h <= 0:
            return None

        cx, cy, cw, ch = self._crop_source_rect
        sx = disp.width() / src_w
        sy = disp.height() / src_h

        wx = disp.left() + int(round(cx * sx))
        wy = disp.top() + int(round(cy * sy))
        ww = max(2, int(round(cw * sx)))
        wh = max(2, int(round(ch * sy)))
        return QRect(wx, wy, ww, wh).intersected(disp)

    def _pick_color_at(self, pos: QPoint) -> None:
        """toma el color exacto del pixel en la imagen original bajo el cursor."""
        if self._sample_qimage is None or self._sample_qimage.isNull():
            return
        disp = self._displayed_rect
        if not disp.contains(pos) or disp.width() <= 0 or disp.height() <= 0:
            return

        rel_x = (pos.x() - disp.left()) / disp.width()
        rel_y = (pos.y() - disp.top()) / disp.height()
        px = max(0, min(self._sample_qimage.width() - 1, int(rel_x * self._sample_qimage.width())))
        py = max(0, min(self._sample_qimage.height() - 1, int(rel_y * self._sample_qimage.height())))
        color = self._sample_qimage.pixelColor(px, py)
        hex_code = color.name(QColor.NameFormat.HexRgb).upper()
        self.color_picked.emit(hex_code)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._displayed_rect.isNull():
            pos = event.position().toPoint()
            if self._interaction_mode == "eyedropper" and self._displayed_rect.contains(pos):
                self._pick_color_at(pos)
                event.accept()
                return
            if (
                self._interaction_mode == "crop"
                and not self._crop_preview_only
                and self._displayed_rect.contains(pos)
            ):
                clamped = self._clamp_to_display(pos)
                self._dragging_crop = True
                self._drag_origin = clamped
                self._drag_current = clamped
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_crop and self._interaction_mode == "crop":
            self._drag_current = self._clamp_to_display(event.position().toPoint())
            crop_vals = self._widget_rect_to_source_crop(QRect(self._drag_origin, self._drag_current))
            if crop_vals is not None:
                self._crop_source_rect = crop_vals
                self.crop_rect_changed.emit(*crop_vals)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging_crop:
            self._dragging_crop = False
            self._drag_current = self._clamp_to_display(event.position().toPoint())
            crop_vals = self._widget_rect_to_source_crop(QRect(self._drag_origin, self._drag_current))
            if crop_vals is not None:
                self._crop_source_rect = crop_vals
                self.crop_rect_changed.emit(*crop_vals)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _paint_checkerboard(self, painter: QPainter, rect: QRect) -> None:
        """dibuja una cuadricula sutil detras de imagenes para distinguir transparencia."""
        tile = 10
        color_a = QColor("#20242D")
        color_b = QColor("#2C323E")
        painter.save()
        painter.setClipRect(rect)
        for y in range(rect.top(), rect.bottom() + 1, tile):
            row_idx = (y - rect.top()) // tile
            for x in range(rect.left(), rect.right() + 1, tile):
                col_idx = (x - rect.left()) // tile
                painter.fillRect(x, y, tile, tile, color_a if (row_idx + col_idx) % 2 == 0 else color_b)
        painter.restore()

    def _paint_crop_overlay(self, painter: QPainter, image_rect: QRect) -> None:
        """dibuja el recuadro de recorte con oscurecimiento exterior y etiqueta de tamano."""
        if self._interaction_mode != "crop" or self._crop_preview_only:
            return

        sel_rect = (
            QRect(self._drag_origin, self._drag_current).normalized().intersected(image_rect)
            if self._dragging_crop
            else self._source_crop_to_widget_rect()
        )
        if sel_rect is None or sel_rect.width() < 2 or sel_rect.height() < 2:
            return

        # oscurece las zonas fuera del area seleccionada para resaltar el recorte
        shade = QColor(10, 12, 16, 145)
        painter.fillRect(
            QRect(image_rect.left(), image_rect.top(), image_rect.width(), sel_rect.top() - image_rect.top()),
            shade,
        )
        painter.fillRect(
            QRect(image_rect.left(), sel_rect.bottom() + 1, image_rect.width(), image_rect.bottom() - sel_rect.bottom()),
            shade,
        )
        painter.fillRect(
            QRect(image_rect.left(), sel_rect.top(), sel_rect.left() - image_rect.left(), sel_rect.height()),
            shade,
        )
        painter.fillRect(
            QRect(sel_rect.right() + 1, sel_rect.top(), image_rect.right() - sel_rect.right(), sel_rect.height()),
            shade,
        )

        # dibuja el borde adaptado al tema y pequenos indicadores en las esquinas
        painter.setPen(QPen(self._accent_color, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sel_rect)

        handle_size = 6
        painter.setBrush(QColor("#EDF1F8"))
        painter.setPen(self._accent_color)
        for pt in (sel_rect.topLeft(), sel_rect.topRight(), sel_rect.bottomLeft(), sel_rect.bottomRight()):
            painter.drawRect(pt.x() - handle_size // 2, pt.y() - handle_size // 2, handle_size, handle_size)

        # muestra dimensiones reales del recorte en una etiqueta discreta
        if self._crop_source_rect is not None:
            _, _, cw, ch = self._crop_source_rect
            tag_text = f"{cw} x {ch} px"
            tag_rect = QRect(sel_rect.left() + 4, sel_rect.top() + 4, 96, 20)
            if tag_rect.right() > image_rect.right():
                tag_rect.moveRight(image_rect.right() - 4)
            if tag_rect.bottom() > image_rect.bottom():
                tag_rect.moveBottom(image_rect.bottom() - 4)
            painter.fillRect(tag_rect, QColor(18, 21, 28, 210))
            painter.setPen(QColor("#E6EAF2"))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag_text)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        outer = self.rect().adjusted(1, 1, -1, -1)
        painter.fillRect(outer, QColor("#14171D"))
        painter.setPen(QColor("#2A2F3B"))
        painter.drawRoundedRect(outer, 5, 5)

        if self._pixmap is None or self._pixmap.isNull():
            self._displayed_rect = QRect()
            painter.setPen(QColor("#7D8596"))
            painter.drawText(
                outer.adjusted(16, 16, -16, -16),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._placeholder_text,
            )
            painter.end()
            return

        avail = outer.adjusted(10, 10, -10, -10)
        scaled = self._pixmap.scaled(
            avail.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pos_x = avail.left() + (avail.width() - scaled.width()) // 2
        pos_y = avail.top() + (avail.height() - scaled.height()) // 2
        target_rect = QRect(pos_x, pos_y, scaled.width(), scaled.height())
        self._displayed_rect = target_rect

        if self._show_checkerboard:
            self._paint_checkerboard(painter, target_rect)

        painter.drawPixmap(target_rect, scaled)
        painter.setPen(QColor("#343B4A"))
        painter.drawRect(target_rect)

        self._paint_crop_overlay(painter, target_rect)
        painter.end()


class AudioPlayerWidget(QFrame):
    """reproductor ligero de audio con qmediaplayer y range slider de recorte estilo whatsapp."""

    trim_range_changed = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AudioInfoCard")
        self._duration_ms = 0
        self._seeking = False
        self._has_source = False
        self._loaded_path: Path | None = None

        # inicializa reproductor multimedia de qt con salida de audio
        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(0.85)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)

        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # fila principal de controles: reproducir/pausar, barra y tiempo actual/total
        play_row = QHBoxLayout()
        play_row.setSpacing(8)

        self._play_btn = QPushButton("Reproducir")
        self._play_btn.setObjectName("CompactButton")
        self._play_btn.setMinimumWidth(104)
        self._play_btn.setIconSize(QSize(14, 14))
        self._play_btn.setEnabled(False)
        self._play_btn.clicked.connect(self._on_toggle_play)
        self._icon_color = get_theme("soft_purple").tokens["icon_color"]
        self._play_btn.setIcon(make_icon("play", self._icon_color, 14))

        self._seek_slider = QSlider(Qt.Orientation.Horizontal)
        self._seek_slider.setRange(0, 0)
        self._seek_slider.setEnabled(False)
        self._seek_slider.sliderPressed.connect(self._on_slider_pressed)
        self._seek_slider.sliderMoved.connect(self._on_slider_moved)
        self._seek_slider.sliderReleased.connect(self._on_slider_released)

        self._time_label = QLabel("00:00.0 / 00:00.0")
        self._time_label.setObjectName("SliderValue")
        self._time_label.setMinimumWidth(116)
        self._time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        play_row.addWidget(self._play_btn)
        play_row.addWidget(self._seek_slider, stretch=1)
        play_row.addWidget(self._time_label)
        layout.addLayout(play_row)

        # doble deslizador de recorte visible cuando se elige audio_trim
        self._trim_bar = QWidget()
        self._trim_bar.setVisible(False)
        trim_layout = QVBoxLayout(self._trim_bar)
        trim_layout.setContentsMargins(0, 4, 0, 0)
        trim_layout.setSpacing(4)

        trim_header = QHBoxLayout()
        trim_title = QLabel("Rango de recorte")
        trim_title.setObjectName("MutedLabel")
        self._clip_range_label = QLabel("Clip: 00:00.0 -> 00:10.0")
        self._clip_range_label.setObjectName("SliderValue")
        self._clip_range_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        trim_header.addWidget(trim_title)
        trim_header.addStretch(1)
        trim_header.addWidget(self._clip_range_label)
        trim_layout.addLayout(trim_header)

        self._range_slider = RangeSlider()
        self._range_slider.setEnabled(False)
        self._range_slider.range_changed.connect(self._on_range_slider_changed)
        trim_layout.addWidget(self._range_slider)

        layout.addWidget(self._trim_bar)

    def set_trim_controls_visible(self, visible: bool) -> None:
        self._trim_bar.setVisible(visible)

    def set_clip_range_from_strings(self, start_str: str, end_str: str) -> None:
        """sincroniza las manijas del range slider desde los campos de texto de la herramienta."""
        dur_sec = max(0.1, self._duration_ms / 1000.0) if self._duration_ms > 0 else 10.0
        start_val = _parse_time_to_seconds(start_str)
        end_val = _parse_time_to_seconds(end_str)
        if start_val is None:
            start_val = 0.0
        if end_val is None or end_val <= start_val:
            end_val = dur_sec
        self._range_slider.set_bounds(0.0, max(dur_sec, end_val), reset_values=False)
        self._range_slider.set_values(start_val, end_val, emit_signal=False)
        self._update_clip_label(self._range_slider.start_value(), self._range_slider.end_value())

    def _update_clip_label(self, start_sec: float, end_sec: float) -> None:
        self._clip_range_label.setText(
            f"Clip: {format_timestamp_precise(start_sec)} -> {format_timestamp_precise(end_sec)}"
        )

    def _on_range_slider_changed(self, start_sec: float, end_sec: float) -> None:
        self._update_clip_label(start_sec, end_sec)
        self.trim_range_changed.emit(
            format_timestamp_precise(start_sec),
            format_timestamp_precise(end_sec),
        )

    def load_file(self, path: Path, fallback_duration_sec: float | None = None) -> None:
        """carga un archivo de audio en qmediaplayer sin recargarlo si ya esta abierto."""
        if self._loaded_path == path and self._has_source:
            if self._duration_ms <= 0 and fallback_duration_sec is not None and fallback_duration_sec > 0:
                self._apply_duration_ms(int(fallback_duration_sec * 1000), reset_range=True)
            return

        self.stop_and_clear()
        self._loaded_path = path
        self._has_source = True
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        if fallback_duration_sec is not None and fallback_duration_sec > 0:
            self._apply_duration_ms(int(fallback_duration_sec * 1000), reset_range=True)
        self._play_btn.setEnabled(True)
        self._seek_slider.setEnabled(True)
        self._range_slider.setEnabled(True)

    def _apply_duration_ms(self, duration_ms: int, *, reset_range: bool) -> None:
        self._duration_ms = duration_ms
        self._seek_slider.setRange(0, duration_ms)
        dur_sec = max(0.1, duration_ms / 1000.0)
        self._range_slider.set_bounds(0.0, dur_sec, reset_values=reset_range)
        self._range_slider.set_playhead(self._player.position() / 1000.0)
        self._update_clip_label(self._range_slider.start_value(), self._range_slider.end_value())
        self._update_time_label(self._player.position())

    def stop_and_clear(self) -> None:
        """detiene la reproduccion y libera el archivo cargado."""
        self._player.stop()
        self._player.setSource(QUrl())
        self._loaded_path = None
        self._has_source = False
        self._duration_ms = 0
        self._seek_slider.setRange(0, 0)
        self._seek_slider.setValue(0)
        self._play_btn.setText("Reproducir")
        self._play_btn.setEnabled(False)
        self._seek_slider.setEnabled(False)
        self._range_slider.setEnabled(False)
        self._range_slider.set_playhead(None)
        self._range_slider.set_bounds(0.0, 10.0, reset_values=True)
        self._time_label.setText("00:00.0 / 00:00.0")
        self._clip_range_label.setText("Clip: 00:00.0 -> 00:10.0")

    def _update_time_label(self, pos_ms: int) -> None:
        cur_txt = format_timestamp_precise(pos_ms / 1000.0)
        tot_txt = format_timestamp_precise(self._duration_ms / 1000.0)
        self._time_label.setText(f"{cur_txt} / {tot_txt}")

    def _on_toggle_play(self) -> None:
        if not self._has_source:
            return
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def apply_theme(self, palette: ThemePalette) -> None:
        """actualiza el color de iconos y del range slider al cambiar el tema."""
        self._icon_color = palette.tokens["icon_color"]
        is_playing = self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self._play_btn.setIcon(make_icon("pause" if is_playing else "play", self._icon_color, 14))
        self._range_slider.apply_theme(palette)

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._play_btn.setText("Pausar")
            self._play_btn.setIcon(make_icon("pause", self._icon_color, 14))
        else:
            self._play_btn.setText("Reproducir")
            self._play_btn.setIcon(make_icon("play", self._icon_color, 14))

    def _on_duration_changed(self, duration_ms: int) -> None:
        if duration_ms > 0:
            had_duration = self._duration_ms > 0
            self._apply_duration_ms(duration_ms, reset_range=not had_duration)

    def _on_position_changed(self, pos_ms: int) -> None:
        if not self._seeking:
            self._seek_slider.setValue(pos_ms)
            self._update_time_label(pos_ms)
            # actualiza la linea vertical sutil de reproduccion sobre el range slider
            self._range_slider.set_playhead(pos_ms / 1000.0)

    def _on_slider_pressed(self) -> None:
        self._seeking = True

    def _on_slider_moved(self, pos_ms: int) -> None:
        self._update_time_label(pos_ms)
        self._range_slider.set_playhead(pos_ms / 1000.0)

    def _on_slider_released(self) -> None:
        self._seeking = False
        self._player.setPosition(self._seek_slider.value())


class PreviewPanel(QFrame):
    """panel superior derecho con vista previa interactiva segun el tipo multimedia."""

    color_picked = Signal(str)
    live_preview_toggled = Signal(bool)
    crop_rect_changed = Signal(int, int, int, int)
    crop_reset_requested = Signal()
    trim_range_changed = Signal(str, str)
    video_frame_requested = Signal(object, float)

    def __init__(self, media_kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.media_kind = media_kind
        self._current_path: Path | None = None
        self._current_info: MediaInfo | None = None
        self._video_duration_sec: float = 0.0
        self.setObjectName("SubPanelCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # cabecera de vista previa con dimensiones o duracion
        header_row = QHBoxLayout()
        self._title_label = QLabel("Vista previa")
        self._title_label.setObjectName("SectionTitle")
        self._meta_badge = QLabel("Sin seleccion")
        self._meta_badge.setObjectName("BadgeLabel")
        header_row.addWidget(self._title_label)
        header_row.addStretch(1)
        header_row.addWidget(self._meta_badge)
        layout.addLayout(header_row)

        self._canvas: PreviewCanvas | None = None
        self._image_toolbar: QWidget | None = None
        self._live_preview_check: QCheckBox | None = None
        self._eyedropper_hint: QLabel | None = None
        self._video_crop_bar: QWidget | None = None
        self._video_trim_bar: QWidget | None = None
        self._audio_player: AudioPlayerWidget | None = None

        if self.media_kind == "image":
            self._canvas = PreviewCanvas(show_checkerboard=True)
            self._canvas.color_picked.connect(self.color_picked.emit)
            layout.addWidget(self._canvas, stretch=1)
            layout.addWidget(self._build_image_toolbar())
        elif self.media_kind == "video":
            self._canvas = PreviewCanvas(show_checkerboard=False)
            self._canvas.crop_rect_changed.connect(self.crop_rect_changed.emit)
            layout.addWidget(self._canvas, stretch=1)
            layout.addWidget(self._build_video_crop_bar())
            layout.addWidget(self._build_video_trim_bar())
        else:
            self._audio_info_box = QFrame()
            self._audio_info_box.setObjectName("AudioInfoCard")
            info_layout = QVBoxLayout(self._audio_info_box)
            info_layout.setContentsMargins(12, 10, 12, 10)
            info_layout.setSpacing(4)

            self._audio_name_label = QLabel("Ningun archivo de audio seleccionado")
            self._audio_name_label.setObjectName("ToolTitle")
            self._audio_name_label.setWordWrap(True)
            info_layout.addWidget(self._audio_name_label)

            self._audio_details_label = QLabel(
                "Selecciona un archivo de la lista para reproducirlo y ver sus metadatos."
            )
            self._audio_details_label.setObjectName("MutedLabel")
            self._audio_details_label.setWordWrap(True)
            info_layout.addWidget(self._audio_details_label)

            layout.addWidget(self._audio_info_box)

            self._audio_player = AudioPlayerWidget()
            self._audio_player.trim_range_changed.connect(self.trim_range_changed.emit)
            layout.addWidget(self._audio_player)
            layout.addStretch(1)

        # pie compacto con ruta o detalles rapidos
        self._footer_label = QLabel("Selecciona un archivo de la lista para inspeccionarlo.")
        self._footer_label.setObjectName("MutedLabel")
        self._footer_label.setWordWrap(True)
        layout.addWidget(self._footer_label)

    def _build_image_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setVisible(False)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self._eyedropper_hint = QLabel("Cuentagotas activo: haz clic en la imagen para tomar color")
        self._eyedropper_hint.setObjectName("MutedLabel")

        self._live_preview_check = QCheckBox("Vista previa en vivo")
        self._live_preview_check.setChecked(False)
        self._live_preview_check.toggled.connect(self.live_preview_toggled.emit)

        row.addWidget(self._eyedropper_hint, stretch=1)
        row.addWidget(self._live_preview_check)
        self._image_toolbar = bar
        return bar

    def _build_video_crop_bar(self) -> QWidget:
        bar = QWidget()
        bar.setVisible(False)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        hint = QLabel("Arrastra sobre el fotograma para recortar")
        hint.setObjectName("MutedLabel")

        # alterna entre el fotograma completo editable y la vista previa limitada al recorte
        self._crop_only_check = QCheckBox("Previsualizar solo recorte")
        self._crop_only_check.setChecked(False)
        self._crop_only_check.toggled.connect(self._on_crop_only_toggled)

        reset_btn = QPushButton("Restablecer recorte")
        reset_btn.setObjectName("CompactButton")
        reset_btn.clicked.connect(self.crop_reset_requested.emit)

        row.addWidget(hint, stretch=1)
        row.addWidget(self._crop_only_check)
        row.addWidget(reset_btn)
        self._video_crop_bar = bar
        return bar

    def _on_crop_only_toggled(self, enabled: bool) -> None:
        if self._canvas is not None:
            self._canvas.set_crop_preview_only(enabled)

    def apply_theme(self, palette: ThemePalette) -> None:
        """adapta iconos, superposiciones y range sliders al tema activo."""
        if self._canvas is not None:
            self._canvas.set_accent_color(palette.tokens["accent_border"])
        if self._audio_player is not None:
            self._audio_player.apply_theme(palette)
        if hasattr(self, "_vid_range_slider"):
            self._vid_range_slider.apply_theme(palette)
        if hasattr(self, "_vid_refresh_btn"):
            self._vid_refresh_btn.setIcon(make_icon("refresh", palette.tokens["icon_color"], 14))

    def _build_video_trim_bar(self) -> QWidget:
        bar = QWidget()
        bar.setVisible(False)
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, 2, 0, 0)
        outer.setSpacing(5)

        # cabecera del rango temporal con etiqueta clip: inicio -> fin
        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        range_lbl = QLabel("Rango de tiempo")
        range_lbl.setObjectName("MutedLabel")

        self._vid_clip_label = QLabel("Clip: 00:00.0 -> 00:00.0")
        self._vid_clip_label.setObjectName("SliderValue")
        self._vid_clip_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._vid_refresh_btn = QPushButton("Ver fotograma")
        self._vid_refresh_btn.setObjectName("CompactButton")
        self._vid_refresh_btn.clicked.connect(self._request_active_video_frame)

        header_row.addWidget(range_lbl)
        header_row.addStretch(1)
        header_row.addWidget(self._vid_clip_label)
        header_row.addWidget(self._vid_refresh_btn)
        outer.addLayout(header_row)

        # doble deslizador estilo whatsapp para elegir inicio y fin del clip de video
        self._vid_range_slider = RangeSlider()
        self._vid_range_slider.range_changed.connect(self._on_video_range_changed)
        self._vid_range_slider.range_released.connect(self._on_video_range_released)
        outer.addWidget(self._vid_range_slider)

        self._last_vid_handle_sec = 0.0
        self._video_trim_bar = bar
        return bar

    @property
    def current_path(self) -> Path | None:
        return self._current_path

    @property
    def current_info(self) -> MediaInfo | None:
        return self._current_info

    def is_live_preview_enabled(self) -> bool:
        return self._live_preview_check is not None and self._live_preview_check.isChecked()

    def configure_image_tools(self, *, eyedropper: bool, supports_live_preview: bool) -> None:
        """habilita o deshabilita el cuentagotas y la vista previa en vivo para imagenes."""
        if self.media_kind != "image" or self._canvas is None:
            return
        self._canvas.set_interaction_mode("eyedropper" if eyedropper else "none")
        if self._image_toolbar is not None:
            self._image_toolbar.setVisible(eyedropper or supports_live_preview)
        if self._eyedropper_hint is not None:
            self._eyedropper_hint.setVisible(eyedropper)
        if self._live_preview_check is not None:
            self._live_preview_check.setVisible(supports_live_preview)
            if not supports_live_preview:
                self._live_preview_check.setChecked(False)

    def configure_video_mode(self, mode: str) -> None:
        """configura el visor de video en modo normal, crop, trim o combinado crop_trim."""
        if self.media_kind != "video" or self._canvas is None:
            return
        show_crop = mode in ("crop", "crop_trim")
        show_trim = mode in ("trim", "crop_trim")
        self._canvas.set_interaction_mode("crop" if show_crop else "none")
        if not show_crop and hasattr(self, "_crop_only_check"):
            self._crop_only_check.setChecked(False)
        if self._video_crop_bar is not None:
            self._video_crop_bar.setVisible(show_crop)
        if self._video_trim_bar is not None:
            self._video_trim_bar.setVisible(show_trim)

    def configure_audio_trim(self, enabled: bool, start_str: str = "00:00.0", end_str: str = "00:10.0") -> None:
        """muestra u oculta el doble deslizador de recorte en el reproductor de audio."""
        if self._audio_player is not None:
            self._audio_player.set_trim_controls_visible(enabled)
            if enabled:
                self._audio_player.set_clip_range_from_strings(start_str, end_str)

    def sync_video_trim_range(self, start_str: str, end_str: str) -> None:
        """sincroniza las manijas de video desde los campos de tiempo de la herramienta."""
        if self._video_trim_bar is None or self.media_kind != "video":
            return
        dur = self._video_duration_sec if self._video_duration_sec > 0 else 10.0
        start_val = _parse_time_to_seconds(start_str)
        end_val = _parse_time_to_seconds(end_str)
        if start_val is None:
            start_val = 0.0
        if end_val is None or end_val <= start_val:
            end_val = dur
        self._vid_range_slider.set_bounds(0.0, max(dur, end_val), reset_values=False)
        self._vid_range_slider.set_values(start_val, end_val, emit_signal=False)
        self._update_video_clip_label(self._vid_range_slider.start_value(), self._vid_range_slider.end_value())

    def set_crop_rect_source(self, x: int, y: int, w: int, h: int) -> None:
        if self._canvas is not None and self.media_kind == "video":
            self._canvas.set_crop_rect_source(x, y, w, h)

    def apply_live_image_effect(
        self,
        *,
        mode: str,
        hex_color: str,
        tolerance: float,
        auto_trim: bool,
    ) -> None:
        """calcula en memoria la vista previa en vivo sobre cuadricula sin alterar el archivo."""
        if self.media_kind != "image" or self._canvas is None or self._current_info is None:
            return
        base_img = self._current_info.preview_image
        if base_img is None or base_img.isNull():
            return

        if not self.is_live_preview_enabled():
            self._canvas.set_preview_images(base_img, sample_qimage=base_img)
            return

        target_rgb_tuple = _parse_hex_rgb(hex_color)
        if target_rgb_tuple is None:
            return

        arr = _qimage_to_rgba_array(base_img)
        rgb = arr[:, :, :3].astype(np.float32)
        target_rgb = np.array(target_rgb_tuple, dtype=np.float32)
        distance = np.linalg.norm(rgb - target_rgb, axis=2)
        max_dist = (max(0.0, min(100.0, float(tolerance))) / 100.0) * _MAX_RGB_DISTANCE

        if mode == "remove_bg":
            arr[distance <= max_dist, 3] = 0
        elif mode == "keep_color":
            arr[distance > max_dist, 3] = 0

        if auto_trim:
            # recorta el arreglo al area no transparente para previsualizar getbbox
            alpha_mask = arr[:, :, 3] > 0
            ys, xs = np.where(alpha_mask)
            if ys.size > 0 and xs.size > 0:
                arr = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]

        processed_qimg = _rgba_array_to_qimage(arr)
        # mantiene base_img como referencia para que el cuentagotas siga tomando el color real
        self._canvas.set_preview_images(processed_qimg, sample_qimage=base_img)

    def restore_original_image_preview(self) -> None:
        if self.media_kind != "image" or self._canvas is None or self._current_info is None:
            return
        base_img = self._current_info.preview_image
        if base_img is not None and not base_img.isNull():
            self._canvas.set_preview_images(base_img, sample_qimage=base_img)

    def _update_video_clip_label(self, start_sec: float, end_sec: float) -> None:
        self._vid_clip_label.setText(
            f"Clip: {format_timestamp_precise(start_sec)} -> {format_timestamp_precise(end_sec)}"
        )

    def _on_video_range_changed(self, start_sec: float, end_sec: float) -> None:
        self._update_video_clip_label(start_sec, end_sec)
        self.trim_range_changed.emit(
            format_timestamp_precise(start_sec),
            format_timestamp_precise(end_sec),
        )

    def _on_video_range_released(self, _handle: str, seconds: float) -> None:
        """al soltar una manija extrae el fotograma de ese segundo para verificar el corte."""
        self._last_vid_handle_sec = seconds
        self._request_active_video_frame()

    def _request_active_video_frame(self) -> None:
        if self._current_path is None:
            return
        self.video_frame_requested.emit(self._current_path, self._last_vid_handle_sec)

    def show_video_frame(self, path: Path, seconds: float, frame_img: QImage | None) -> None:
        """muestra un fotograma extraido en un instante especifico del video actual."""
        if self.media_kind != "video" or self._canvas is None:
            return
        if self._current_path is None or str(self._current_path) != str(path):
            return
        if frame_img is not None and not frame_img.isNull():
            self._canvas.set_preview_images(frame_img, sample_qimage=frame_img)
            self._footer_label.setText(
                f"{path.name}  |  Fotograma en {format_timestamp_precise(seconds)}"
            )

    def stop_media(self) -> None:
        """detiene cualquier reproduccion de audio activa al cambiar de pestana o cerrar."""
        if self._audio_player is not None:
            self._audio_player.stop_and_clear()

    def clear(self) -> None:
        """restablece la vista previa al estado vacio."""
        self._current_path = None
        self._current_info = None
        self._video_duration_sec = 0.0
        self._meta_badge.setText("Sin seleccion")
        self._footer_label.setText("Selecciona un archivo de la lista para inspeccionarlo.")
        if self._canvas is not None:
            self._canvas.clear_preview("Selecciona un archivo de la lista para ver su vista previa.")
        if self._audio_player is not None:
            self._audio_name_label.setText("Ningun archivo de audio seleccionado")
            self._audio_details_label.setText(
                "Selecciona un archivo de la lista para reproducirlo y ver sus metadatos."
            )
            self._audio_player.stop_and_clear()

    def show_loading(self, path: Path) -> None:
        """muestra estado de carga mientras se extrae el fotograma o los metadatos."""
        self._current_path = path
        self._current_info = None
        self._meta_badge.setText("Cargando...")
        self._footer_label.setText(path.name)
        if self._canvas is not None:
            self._canvas.clear_preview(f"Cargando vista previa de {path.name}...")
        if self._audio_player is not None:
            self._audio_name_label.setText(path.name)
            self._audio_details_label.setText("Analizando metadatos del archivo de audio...")
            self._audio_player.load_file(path)

    def show_media_info(self, info: MediaInfo) -> None:
        """renderiza la previsualizacion y metadatos reales del archivo inspeccionado."""
        self._current_path = info.path
        self._current_info = info

        if self.media_kind == "image":
            dims = f"{info.width} x {info.height} px" if info.width and info.height else "Dimensiones desconocidas"
            self._meta_badge.setText(dims)
            self._footer_label.setText(
                f"{info.path.name}  |  {info.format_label}  |  {format_file_size(info.file_size)}"
            )
            if self._canvas is not None:
                if info.width and info.height:
                    self._canvas.set_source_resolution(info.width, info.height)
                if info.preview_image is not None and not info.preview_image.isNull():
                    self._canvas.set_preview_images(info.preview_image, sample_qimage=info.preview_image)
                else:
                    msg = f"No se pudo cargar la imagen: {info.error}" if info.error else "Sin vista previa disponible."
                    self._canvas.clear_preview(msg)
            return

        if self.media_kind == "video":
            self._video_duration_sec = info.duration or 0.0
            if self._video_trim_bar is not None:
                dur = self._video_duration_sec if self._video_duration_sec > 0 else 10.0
                self._vid_range_slider.set_bounds(0.0, dur, reset_values=True)
                self._last_vid_handle_sec = 0.0
                self._update_video_clip_label(0.0, dur)

            parts: list[str] = []
            if info.width and info.height:
                parts.append(f"{info.width}x{info.height}")
            if info.duration is not None:
                parts.append(format_duration(info.duration))
            self._meta_badge.setText("  |  ".join(parts) if parts else info.format_label)

            footer_parts = [info.path.name, info.format_label, format_file_size(info.file_size)]
            if info.codec:
                footer_parts.append(f"Codec: {info.codec}")
            if info.bitrate:
                footer_parts.append(format_bitrate(info.bitrate))
            self._footer_label.setText("  |  ".join(footer_parts))

            if self._canvas is not None:
                if info.width and info.height:
                    self._canvas.set_source_resolution(info.width, info.height)
                if info.preview_image is not None and not info.preview_image.isNull():
                    self._canvas.set_preview_images(info.preview_image, sample_qimage=info.preview_image)
                else:
                    self._canvas.clear_preview("No se pudo extraer el primer frame del video con ffmpeg.")
            return

        # actualiza ficha tecnica y carga el audio en el reproductor ligero
        dur_text = format_duration(info.duration)
        self._meta_badge.setText(f"{info.format_label}  |  {dur_text}")
        if self._audio_player is not None:
            self._audio_name_label.setText(info.path.name)
            detail_parts = [
                f"Formato: {info.format_label}",
                f"Duracion: {dur_text}",
                f"Bitrate: {format_bitrate(info.bitrate)}",
                f"Tamano: {format_file_size(info.file_size)}",
            ]
            if info.codec:
                detail_parts.append(f"Codec: {info.codec}")
            if info.sample_rate:
                detail_parts.append(f"Muestreo: {info.sample_rate} Hz")
            if info.channels:
                ch_label = "Estereo" if info.channels == 2 else ("Mono" if info.channels == 1 else f"{info.channels} ch")
                detail_parts.append(f"Canales: {ch_label}")
            self._audio_details_label.setText("   |   ".join(detail_parts))
            self._audio_player.load_file(info.path, fallback_duration_sec=info.duration)
        self._footer_label.setText(str(info.path))
