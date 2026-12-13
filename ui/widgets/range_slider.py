"""widget de doble deslizador (inicio y fin) dibujado con qpainter y adaptado al tema."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.themes import ThemePalette, get_theme


class RangeSlider(QWidget):
    """deslizador con dos manijas arrastrables para seleccionar un rango [inicio, fin]."""

    # senal emitida en tiempo real cada vez que cambia el inicio o el fin
    range_changed = Signal(float, float)
    # senal emitida al soltar una manija indicando cual se movio ("start" o "end") y su valor
    range_released = Signal(str, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._minimum: float = 0.0
        self._maximum: float = 10.0
        self._start: float = 0.0
        self._end: float = 10.0
        self._min_gap: float = 0.1
        # posicion opcional de reproduccion para mostrar una linea vertical sutil
        self._playhead: float | None = None

        self._active_handle: str | None = None
        self._hover_handle: str | None = None
        self._margin_x = 12.0
        self._handle_radius = 7.5
        self._track_height = 6.0

        # colores por defecto sincronizables con el tema activo
        self._track_inactive = QColor("#292436")
        self._track_active = QColor("#7A62A6")
        self._track_border = QColor("#483F5E")
        self._handle_fill = QColor("#EDEAF5")
        self._handle_hover = QColor("#FFFFFF")
        self._handle_border = QColor("#967EC2")
        self._playhead_color = QColor("#D4CEE4")

        self.setMinimumHeight(30)
        self.setMaximumHeight(34)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.apply_theme(get_theme("soft_purple"))

    def apply_theme(self, palette: ThemePalette) -> None:
        """adapta los colores del deslizador al tema cozy actualmente seleccionado."""
        tokens = palette.tokens
        self._track_inactive = QColor(tokens["border_subtle"])
        self._track_active = QColor(tokens["accent"])
        self._track_border = QColor(tokens["border_hover"])
        self._handle_fill = QColor(tokens["text_primary"])
        self._handle_hover = QColor("#FFFFFF")
        self._handle_border = QColor(tokens["accent_border"])
        self._playhead_color = QColor(tokens["icon_color"])
        self.update()

    def minimum(self) -> float:
        return self._minimum

    def maximum(self) -> float:
        return self._maximum

    def start_value(self) -> float:
        return self._start

    def end_value(self) -> float:
        return self._end

    def set_bounds(
        self,
        minimum: float,
        maximum: float,
        *,
        reset_values: bool = False,
    ) -> None:
        """define el rango total permitido y ajusta las manijas dentro de esos limites."""
        self._minimum = float(minimum)
        self._maximum = max(self._minimum, float(maximum))
        span = self._maximum - self._minimum
        self._min_gap = 0.1 if span >= 0.2 else 0.0

        if reset_values:
            self._start = self._minimum
            self._end = self._maximum
        else:
            self._start = max(self._minimum, min(self._maximum, self._start))
            self._end = max(self._start, min(self._maximum, self._end))
            if self._end - self._start < self._min_gap and span >= self._min_gap:
                self._end = min(self._maximum, self._start + self._min_gap)
                if self._end - self._start < self._min_gap:
                    self._start = max(self._minimum, self._end - self._min_gap)
        self.update()

    def set_values(self, start: float, end: float, *, emit_signal: bool = False) -> None:
        """establece inicio y fin asegurando siempre que inicio nunca cruce al fin."""
        clamped_start = max(self._minimum, min(self._maximum, float(start)))
        clamped_end = max(self._minimum, min(self._maximum, float(end)))
        if clamped_start > clamped_end:
            clamped_start, clamped_end = clamped_end, clamped_start
        if clamped_end - clamped_start < self._min_gap and (self._maximum - self._minimum) >= self._min_gap:
            clamped_end = min(self._maximum, clamped_start + self._min_gap)
            if clamped_end - clamped_start < self._min_gap:
                clamped_start = max(self._minimum, clamped_end - self._min_gap)

        changed = abs(clamped_start - self._start) > 1e-6 or abs(clamped_end - self._end) > 1e-6
        self._start = clamped_start
        self._end = clamped_end
        self.update()
        if emit_signal and changed:
            self.range_changed.emit(self._start, self._end)

    def set_playhead(self, value: float | None) -> None:
        """muestra o oculta la linea vertical sutil de posicion actual de reproduccion."""
        if value is None:
            self._playhead = None
        else:
            self._playhead = max(self._minimum, min(self._maximum, float(value)))
        self.update()

    def _value_to_x(self, value: float) -> float:
        """convierte un valor numerico en coordenada horizontal dentro de la barra."""
        usable_w = max(1.0, self.width() - 2.0 * self._margin_x)
        span = self._maximum - self._minimum
        if span <= 0.0:
            return self._margin_x
        ratio = max(0.0, min(1.0, (value - self._minimum) / span))
        return self._margin_x + ratio * usable_w

    def _x_to_value(self, x_pos: float) -> float:
        """convierte una coordenada horizontal del raton al valor correspondiente."""
        usable_w = max(1.0, self.width() - 2.0 * self._margin_x)
        ratio = max(0.0, min(1.0, (x_pos - self._margin_x) / usable_w))
        return self._minimum + ratio * (self._maximum - self._minimum)

    def _hit_test_handle(self, x_pos: float) -> str | None:
        """detecta si el cursor esta sobre la manija de inicio o de fin."""
        sx = self._value_to_x(self._start)
        ex = self._value_to_x(self._end)
        hit_dist = self._handle_radius + 6.0
        dist_s = abs(x_pos - sx)
        dist_e = abs(x_pos - ex)
        if dist_s <= hit_dist and dist_e <= hit_dist:
            return "start" if x_pos <= (sx + ex) / 2.0 else "end"
        if dist_s <= hit_dist:
            return "start"
        if dist_e <= hit_dist:
            return "end"
        return None

    def _move_active_handle(self, x_pos: float) -> None:
        """desplaza la manija activa respetando el limite de la otra manija."""
        raw_val = round(self._x_to_value(x_pos), 2)
        if self._active_handle == "start":
            # evita que la manija de inicio cruce mas alla de la manija de fin
            max_allowed = max(self._minimum, self._end - self._min_gap)
            new_start = max(self._minimum, min(max_allowed, raw_val))
            if abs(new_start - self._start) > 1e-6:
                self._start = new_start
                self.update()
                self.range_changed.emit(self._start, self._end)
        elif self._active_handle == "end":
            # evita que la manija de fin cruce por debajo de la manija de inicio
            min_allowed = min(self._maximum, self._start + self._min_gap)
            new_end = max(min_allowed, min(self._maximum, raw_val))
            if abs(new_end - self._end) > 1e-6:
                self._end = new_end
                self.update()
                self.range_changed.emit(self._start, self._end)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.isEnabled() or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        x_pos = event.position().x()
        hit = self._hit_test_handle(x_pos)
        if hit is not None:
            self._active_handle = hit
        else:
            # al hacer clic directo en la barra selecciona la manija mas cercana
            sx = self._value_to_x(self._start)
            ex = self._value_to_x(self._end)
            self._active_handle = "start" if abs(x_pos - sx) <= abs(x_pos - ex) else "end"

        self._move_active_handle(x_pos)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self.isEnabled():
            return
        x_pos = event.position().x()
        if self._active_handle is not None:
            self._move_active_handle(x_pos)
            event.accept()
            return

        hovered = self._hit_test_handle(x_pos)
        if hovered != self._hover_handle:
            self._hover_handle = hovered
            if hovered is not None:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._active_handle is not None:
            handle = self._active_handle
            value = self._start if handle == "start" else self._end
            self._active_handle = None
            self.update()
            self.range_released.emit(handle, value)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_handle is not None:
            self._hover_handle = None
            self.unsetCursor()
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cy = self.height() / 2.0
        left_x = self._margin_x
        right_x = max(left_x + 1.0, self.width() - self._margin_x)
        track_top = cy - self._track_height / 2.0

        # dibuja la barra base apagada fuera del rango seleccionado
        full_track = QRectF(left_x, track_top, right_x - left_x, self._track_height)
        painter.setPen(QPen(self._track_border, 1.0))
        painter.setBrush(self._track_inactive)
        painter.drawRoundedRect(full_track, 3.0, 3.0)

        # dibuja el segmento resaltado entre inicio y fin con el acento del tema
        sx = self._value_to_x(self._start)
        ex = self._value_to_x(self._end)
        active_rect = QRectF(sx, track_top, max(2.0, ex - sx), self._track_height)
        active_color = QColor(self._track_active)
        if not self.isEnabled():
            active_color.setAlpha(110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(active_color)
        painter.drawRoundedRect(active_rect, 3.0, 3.0)

        # dibuja una linea vertical sutil para indicar la posicion actual del reproductor
        if self._playhead is not None and (self._maximum - self._minimum) > 0.0:
            px = self._value_to_x(self._playhead)
            ph_color = QColor(self._playhead_color)
            ph_color.setAlpha(190)
            painter.setPen(QPen(ph_color, 1.6))
            painter.drawLine(int(round(px)), int(cy - 10), int(round(px)), int(cy + 10))

        # dibuja las dos manijas arrastrables (inicio y fin)
        for handle_name, hx in (("start", sx), ("end", ex)):
            is_highlighted = handle_name in (self._active_handle, self._hover_handle)
            radius = self._handle_radius + (1.0 if is_highlighted else 0.0)
            fill = QColor(self._handle_hover if is_highlighted else self._handle_fill)
            border = QColor(self._handle_border)
            if not self.isEnabled():
                fill.setAlpha(110)
                border.setAlpha(110)

            painter.setPen(QPen(border, 1.8))
            painter.setBrush(fill)
            painter.drawEllipse(QRectF(hx - radius, cy - radius, radius * 2.0, radius * 2.0))

        painter.end()
