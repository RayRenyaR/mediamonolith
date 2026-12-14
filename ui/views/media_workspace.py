"""espacio de trabajo reutilizable para las secciones de imagenes, video y audio."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.base_tool import BaseTool, ParamSpec, ParamType, ToolCategory, ToolResult
from core.config import ConfigManager, open_in_file_explorer
from core.file_manager import OutputMode
# importa conjuntos centralizados de extensiones y generador de filtros para qfiledialog
from core.formats import (
    IMAGE_EXTENSIONS_SET,
    VIDEO_EXTENSIONS_SET,
    VIDEO_TO_AUDIO_EXTENSIONS_SET,
    build_file_dialog_filter,
)
from core.registry import ToolRegistry
from core.worker import TaskWorker
from ui.icons import make_icon
from ui.themes import ThemePalette, get_theme

from .file_list import VisualFileListWidget
from .media_probe import MediaInfo, MediaProbeService
from .preview_panel import PreviewPanel


class ColorPickerWidget(QWidget):
    """selector de color hexadecimal con vista previa y dialogo de color."""

    value_changed = Signal(str)

    def __init__(self, initial_color: str = "#FFFFFF", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = self._normalize_color(initial_color)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # boton cuadrado que muestra el color actualmente seleccionado
        self._swatch_btn = QPushButton()
        self._swatch_btn.setObjectName("ColorSwatch")
        self._swatch_btn.setToolTip("Seleccionar color")
        self._swatch_btn.clicked.connect(self._open_dialog)

        self._hex_input = QLineEdit(self._color)
        self._hex_input.setMaxLength(7)
        self._hex_input.setFixedWidth(92)
        self._hex_input.editingFinished.connect(self._on_text_edited)

        self._pick_btn = QPushButton("Elegir")
        self._pick_btn.clicked.connect(self._open_dialog)

        layout.addWidget(self._swatch_btn)
        layout.addWidget(self._hex_input)
        layout.addWidget(self._pick_btn)
        layout.addStretch(1)

        self._apply_swatch()

    @staticmethod
    def _normalize_color(color_str: str) -> str:
        qcolor = QColor(color_str.strip())
        if qcolor.isValid():
            return qcolor.name(QColor.NameFormat.HexRgb).upper()
        return "#FFFFFF"

    def value(self) -> str:
        return self._color

    def set_value(self, color_str: str) -> None:
        normalized = self._normalize_color(color_str)
        if normalized == self._color:
            self._hex_input.setText(normalized)
            return
        self._color = normalized
        self._hex_input.setText(self._color)
        self._apply_swatch()
        self.value_changed.emit(self._color)

    def _apply_swatch(self) -> None:
        self._swatch_btn.setStyleSheet(
            f"background-color: {self._color}; border: 1px solid #525A6D; border-radius: 4px;"
        )

    def _open_dialog(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, "Seleccionar color")
        if chosen.isValid():
            self.set_value(chosen.name(QColor.NameFormat.HexRgb).upper())

    def _on_text_edited(self) -> None:
        raw = self._hex_input.text().strip()
        if not raw.startswith("#"):
            raw = f"#{raw}"
        qcolor = QColor(raw)
        if qcolor.isValid():
            self.set_value(qcolor.name(QColor.NameFormat.HexRgb).upper())
        else:
            self._hex_input.setText(self._color)


class MediaWorkspace(QWidget):
    """vista base reutilizable que integra lista visual, vista previa, herramientas y ejecucion."""

    output_mode_changed = Signal(str)

    def __init__(
        self,
        *,
        section_title: str,
        category: ToolCategory,
        media_kind: str,
        base_extensions: set[str],
        registry: ToolRegistry,
        probe_service: MediaProbeService,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.section_title = section_title
        self.category = category
        self.media_kind = media_kind
        self.registry = registry
        self.probe_service = probe_service
        self._config_manager = config_manager

        # filtra solo las herramientas del registro que pertenecen a esta categoria
        self._category_tools: list[BaseTool] = [
            tool
            for tool in self.registry.tools
            if tool.category_label().lower() == self.category.value.lower()
        ]
        # combina extensiones base con las declaradas por las herramientas de la categoria
        self.allowed_extensions: set[str] = {ext.lower() for ext in base_extensions}
        for tool in self._category_tools:
            self.allowed_extensions.update(tool.normalized_extensions())

        self._visible_tools: list[BaseTool] = []
        self._selected_tool: BaseTool | None = None
        self._param_getters: dict[str, Callable[[], Any]] = {}
        self._param_setters: dict[str, Callable[[Any], None]] = {}
        self._saved_params: dict[str, dict[str, Any]] = {}
        self._worker: TaskWorker | None = None
        self._last_output_dir: Path | None = None
        self._syncing_from_preview = False

        # temporizador breve para suavizar la vista previa en vivo al mover sliders
        self._live_preview_timer = QTimer(self)
        self._live_preview_timer.setSingleShot(True)
        self._live_preview_timer.setInterval(20)
        self._live_preview_timer.timeout.connect(self._update_live_image_preview)

        self._build_ui()
        # aplica el modo de salida y tema guardados en config.json
        if self._config_manager is not None:
            self.set_output_mode_value(self._config_manager.config.last_output_mode)
            self.apply_theme(get_theme(self._config_manager.config.theme))
        else:
            self.apply_theme(get_theme("soft_purple"))
        # escucha resultados asincronos de previsualizacion y fotogramas solicitados
        self.probe_service.info_ready.connect(self._on_probe_info_ready)
        self.probe_service.frame_ready.connect(self._on_video_frame_ready)
        self._refresh_tools()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        # divisor principal horizontal entre lista visual izquierda y vista previa/herramientas derecha
        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        main_splitter.setChildrenCollapsible(False)

        left_panel = self._build_left_panel()
        right_panel = self._build_right_panel()

        main_splitter.addWidget(left_panel)
        main_splitter.addWidget(right_panel)
        main_splitter.setStretchFactor(0, 4)
        main_splitter.setStretchFactor(1, 6)
        main_splitter.setSizes([380, 620])

        bottom_bar = self._build_bottom_bar()

        root.addWidget(main_splitter, stretch=1)
        root.addWidget(bottom_bar, stretch=0)

    def _build_left_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("PanelCard")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # cabecera del panel izquierdo con contador de archivos cargados
        header_row = QHBoxLayout()
        title = QLabel(f"Archivos de {self.section_title.lower()}")
        title.setObjectName("SectionTitle")
        self._file_count_badge = QLabel("0 archivos")
        self._file_count_badge.setObjectName("BadgeLabel")
        header_row.addWidget(title)
        header_row.addStretch(1)
        header_row.addWidget(self._file_count_badge)
        layout.addLayout(header_row)

        # lista visual con miniaturas, drag and drop y reordenamiento interno
        self._file_list = VisualFileListWidget(
            media_kind=self.media_kind,
            allowed_extensions=self.allowed_extensions,
            probe_service=self.probe_service,
        )
        self._file_list.files_changed.connect(self._on_files_changed)
        self._file_list.unsupported_dropped.connect(self._on_unsupported_dropped)
        self._file_list.currentItemChanged.connect(self._on_current_file_changed)
        # acepta drops directo en la pestana activa sin redirigir automaticamente por extension
        self._file_list.set_delegate_external_drops(False)
        layout.addWidget(self._file_list, stretch=1)

        # fila compacta de botones para agregar y administrar elementos de la lista
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._add_files_btn = QPushButton("Agregar archivos")
        self._add_files_btn.setObjectName("CompactButton")
        self._add_files_btn.clicked.connect(self._on_add_files)

        self._add_folder_btn = QPushButton("Carpeta")
        self._add_folder_btn.setObjectName("CompactButton")
        self._add_folder_btn.clicked.connect(self._on_add_folder)

        self._remove_selected_btn = QPushButton("Quitar")
        self._remove_selected_btn.setObjectName("CompactButton")
        self._remove_selected_btn.clicked.connect(self._file_list.remove_selected)

        self._clear_list_btn = QPushButton("Limpiar")
        self._clear_list_btn.setObjectName("CompactButton")
        self._clear_list_btn.clicked.connect(self._file_list.clear_all)

        btn_row.addWidget(self._add_files_btn)
        btn_row.addWidget(self._add_folder_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._remove_selected_btn)
        btn_row.addWidget(self._clear_list_btn)
        layout.addLayout(btn_row)

        return panel

    def _build_right_panel(self) -> QSplitter:
        # divisor vertical entre vista previa arriba y herramientas/parametros abajo
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        self._preview_panel = PreviewPanel(self.media_kind)
        # conecta senales interactivas del visor con los parametros de la herramienta activa
        self._preview_panel.color_picked.connect(self._on_preview_color_picked)
        self._preview_panel.live_preview_toggled.connect(self._on_live_preview_toggled)
        self._preview_panel.crop_rect_changed.connect(self._on_preview_crop_changed)
        self._preview_panel.crop_reset_requested.connect(self._on_preview_crop_reset)
        self._preview_panel.trim_range_changed.connect(self._on_preview_trim_range_changed)
        self._preview_panel.video_frame_requested.connect(self._on_preview_video_frame_requested)
        tools_card = self._build_tools_panel()

        splitter.addWidget(self._preview_panel)
        splitter.addWidget(tools_card)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([290, 300])
        return splitter

    def _build_tools_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("SubPanelCard")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # cabecera de herramientas con selector desplegable compacto
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        section_lbl = QLabel("Herramienta")
        section_lbl.setObjectName("SectionTitle")

        self._tool_combo = QComboBox()
        self._tool_combo.setMinimumWidth(220)
        self._tool_combo.currentIndexChanged.connect(self._on_tool_combo_changed)

        self._tool_badge = QLabel("0 disponibles")
        self._tool_badge.setObjectName("BadgeLabel")

        top_row.addWidget(section_lbl)
        top_row.addWidget(self._tool_combo, stretch=1)
        top_row.addWidget(self._tool_badge)
        layout.addLayout(top_row)

        # area desplazable donde se generan los controles dinamicos de la herramienta activa
        self._params_scroll = QScrollArea()
        self._params_scroll.setWidgetResizable(True)
        self._params_container = QWidget()
        self._params_layout = QVBoxLayout(self._params_container)
        self._params_layout.setContentsMargins(2, 4, 8, 4)
        self._params_layout.setSpacing(9)
        self._params_scroll.setWidget(self._params_container)
        layout.addWidget(self._params_scroll, stretch=1)

        return panel

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("BottomBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(8)

        # barra compacta principal con destino, progreso, boton de log y ejecucion
        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)

        out_label = QLabel("Salida:")
        out_label.setObjectName("ParamLabel")

        self._output_mode_combo = QComboBox()
        self._output_mode_combo.setMinimumWidth(210)
        for mode in (OutputMode.CONVERTED_DIR, OutputMode.SAME_FOLDER, OutputMode.REPLACE):
            self._output_mode_combo.addItem(mode.label, mode.value)
        self._output_mode_combo.currentIndexChanged.connect(self._on_output_mode_combo_changed)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("%p%")

        # boton rapido para abrir la carpeta de los ultimos resultados generados
        self._open_output_btn = QPushButton("Abrir carpeta de salida")
        self._open_output_btn.setObjectName("CompactButton")
        self._open_output_btn.setEnabled(False)
        self._open_output_btn.clicked.connect(self._on_open_output_folder)

        # boton desplegable para mostrar u ocultar el panel de registro
        self._toggle_log_btn = QPushButton("Registro")
        self._toggle_log_btn.setObjectName("CompactButton")
        self._toggle_log_btn.setCheckable(True)
        self._toggle_log_btn.setChecked(False)
        self._toggle_log_btn.toggled.connect(self._on_toggle_log)

        self._cancel_btn = QPushButton("Cancelar")
        self._cancel_btn.setObjectName("DangerButton")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)

        self._run_btn = QPushButton("Ejecutar")
        self._run_btn.setObjectName("PrimaryButton")
        self._run_btn.setMinimumWidth(116)
        self._run_btn.clicked.connect(self._on_run_clicked)

        controls_row.addWidget(out_label)
        controls_row.addWidget(self._output_mode_combo)
        controls_row.addWidget(self._progress_bar, stretch=1)
        controls_row.addWidget(self._open_output_btn)
        controls_row.addWidget(self._toggle_log_btn)
        controls_row.addWidget(self._cancel_btn)
        controls_row.addWidget(self._run_btn)
        layout.addLayout(controls_row)

        # linea breve de estado siempre visible debajo de los controles
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self._status_label = QLabel("Listo.")
        self._status_label.setObjectName("StatusLabel")
        status_row.addWidget(self._status_label, stretch=1)
        layout.addLayout(status_row)

        # contenedor desplegable de log oculto por defecto para ahorrar espacio
        self._log_container = QWidget()
        self._log_container.setVisible(False)
        log_layout = QVBoxLayout(self._log_container)
        log_layout.setContentsMargins(0, 2, 0, 0)
        log_layout.setSpacing(4)

        log_toolbar = QHBoxLayout()
        log_title = QLabel("Registro de actividad")
        log_title.setObjectName("MutedLabel")
        self._clear_log_btn = QPushButton("Limpiar registro")
        self._clear_log_btn.setObjectName("CompactButton")
        self._clear_log_btn.clicked.connect(self._on_clear_log)
        log_toolbar.addWidget(log_title)
        log_toolbar.addStretch(1)
        log_toolbar.addWidget(self._clear_log_btn)
        log_layout.addLayout(log_toolbar)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("LogView")
        self._log_view.setReadOnly(True)
        self._log_view.setMaximumBlockCount(400)
        self._log_view.setFixedHeight(96)
        log_layout.addWidget(self._log_view)

        layout.addWidget(self._log_container)
        return bar

    def apply_theme(self, palette: ThemePalette) -> None:
        """actualiza los iconos vectoriales y colores del visor segun el tema activo."""
        icon_col = palette.tokens["icon_color"]
        self._add_files_btn.setIcon(make_icon("file_add", icon_col, 14))
        self._add_folder_btn.setIcon(make_icon("folder_add", icon_col, 14))
        self._remove_selected_btn.setIcon(make_icon("remove", icon_col, 13))
        self._clear_list_btn.setIcon(make_icon("trash", icon_col, 14))
        self._open_output_btn.setIcon(make_icon("folder_open", icon_col, 14))
        self._toggle_log_btn.setIcon(make_icon("log", icon_col, 14))
        self._run_btn.setIcon(make_icon("play", "#F7F8FB", 14))
        for btn in (
            self._add_files_btn,
            self._add_folder_btn,
            self._remove_selected_btn,
            self._clear_list_btn,
            self._open_output_btn,
            self._toggle_log_btn,
            self._run_btn,
        ):
            btn.setIconSize(QSize(14, 14))
        self._preview_panel.apply_theme(palette)

    def set_output_mode_value(self, mode_value: str) -> None:
        """selecciona en el combobox un modo de salida sin disparar guardado redundante."""
        try:
            normalized = OutputMode.from_value(mode_value).value
        except ValueError:
            normalized = OutputMode.CONVERTED_DIR.value
        self._output_mode_combo.blockSignals(True)
        for i in range(self._output_mode_combo.count()):
            if self._output_mode_combo.itemData(i) == normalized:
                self._output_mode_combo.setCurrentIndex(i)
                break
        self._output_mode_combo.blockSignals(False)

    def _on_output_mode_combo_changed(self, _index: int) -> None:
        mode = self._current_output_mode()
        self.output_mode_changed.emit(mode.value)

    def _on_open_output_folder(self) -> None:
        """abre la carpeta de los ultimos archivos procesados en el explorador del sistema."""
        if self._last_output_dir is None:
            return
        if not open_in_file_explorer(self._last_output_dir):
            self._status_label.setText("No se pudo abrir la carpeta de salida.")

    def _on_toggle_log(self, visible: bool) -> None:
        self._log_container.setVisible(visible)

    def _on_clear_log(self) -> None:
        self._log_view.clear()

    def _append_log(self, level: str, message: str, *, auto_open: bool = False) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._log_view.appendPlainText(f"[{timestamp}] [{level.upper()}] {message}")
        # despliega el registro automaticamente si ocurre un error relevante
        if auto_open and not self._toggle_log_btn.isChecked():
            self._toggle_log_btn.setChecked(True)

    def _build_file_dialog_filter(self) -> str:
        """genera el filtro de extensiones para el dialogo de abrir archivos usando core/formats.py."""
        return build_file_dialog_filter(self.section_title, self.allowed_extensions)

    def _on_add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            f"Seleccionar archivos de {self.section_title.lower()}",
            "",
            self._build_file_dialog_filter(),
        )
        if not files:
            return
        added, rejected = self._file_list.add_paths([Path(f) for f in files])
        if rejected > 0:
            self._on_unsupported_dropped(rejected)
        if added > 0:
            self._on_files_changed()

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta")
        if not folder:
            return
        added, rejected = self._file_list.add_paths([Path(folder)])
        if rejected > 0:
            self._on_unsupported_dropped(rejected)
        if added > 0:
            self._on_files_changed()
        else:
            self._status_label.setText("No se encontraron archivos compatibles en la carpeta.")

    def _on_unsupported_dropped(self, count: int) -> None:
        msg = f"Se omitieron {count} archivo(s) no compatibles con la seccion {self.section_title}."
        self._status_label.setText(msg)
        self._append_log("AVISO", msg)

    def _on_files_changed(self) -> None:
        count = self._file_list.count()
        self._file_count_badge.setText("1 archivo" if count == 1 else f"{count} archivos")

        # selecciona el primer archivo automaticamente si no habia ninguno activo
        if count > 0 and self._file_list.currentRow() < 0:
            self._file_list.setCurrentRow(0)
        elif count == 0:
            self._preview_panel.clear()

        self._refresh_tools()

    def add_external_files(self, paths: list[Path], source_label: str | None = None) -> int:
        """agrega archivos recibidos desde el sidebar o descargas en esta vista sin cambiar de pestana."""
        added, rejected = self._file_list.add_paths(paths)
        if rejected > 0:
            self._on_unsupported_dropped(rejected)
        if added > 0:
            self._on_files_changed()
            # selecciona el ultimo archivo recien agregado para mostrar su vista previa
            self._file_list.setCurrentRow(self._file_list.count() - 1)
            if source_label:
                self._status_label.setText(
                    f"Se agregaron {added} archivo(s) desde {source_label}."
                )
            else:
                self._status_label.setText(
                    f"Se cargaron {added} archivo(s) en {self.section_title}."
                )
        return added

    def _on_current_file_changed(self, current, _previous) -> None:
        """actualiza la vista previa al seleccionar un elemento de la lista."""
        if current is None:
            self._preview_panel.clear()
            return

        path = Path(current.data(Qt.ItemDataRole.UserRole))
        cached = self.probe_service.request_info(path, self.media_kind)
        if cached is not None:
            self._preview_panel.show_media_info(cached)
            self._sync_preview_with_active_tool()
        else:
            self._preview_panel.show_loading(path)

    def _on_probe_info_ready(self, path_str: str, info: MediaInfo) -> None:
        """refresca la vista previa cuando termina de cargarse el archivo activo."""
        if info.media_kind != self.media_kind:
            return
        active_path = self._file_list.current_file_path()
        if active_path is not None and str(active_path) == path_str:
            self._preview_panel.show_media_info(info)
            self._sync_preview_with_active_tool()

    def _on_video_frame_ready(self, path_str: str, seconds: float, frame_img: object) -> None:
        """muestra el fotograma extraido al mover la linea de tiempo de video."""
        if self.media_kind != "video":
            return
        active_path = self._file_list.current_file_path()
        if active_path is not None and str(active_path) == path_str:
            self._preview_panel.show_video_frame(active_path, seconds, frame_img)  # type: ignore[arg-type]

    def _refresh_tools(self) -> None:
        """filtra las herramientas de esta categoria segun los archivos cargados."""
        paths = self._file_list.get_file_paths()
        previous_name = self._selected_tool.name if self._selected_tool else None

        if paths:
            self._visible_tools = [t for t in self._category_tools if t.supports_any(paths)]
        else:
            self._visible_tools = list(self._category_tools)

        self._tool_badge.setText(f"{len(self._visible_tools)} disponible(s)")

        self._tool_combo.blockSignals(True)
        self._tool_combo.clear()

        selected_idx = -1
        for idx, tool in enumerate(self._visible_tools):
            label = f"{tool.name}  ({tool.mode_label()})"
            self._tool_combo.addItem(label, tool.name)
            if tool.name == previous_name:
                selected_idx = idx

        self._tool_combo.blockSignals(False)

        if self._visible_tools:
            target_idx = selected_idx if selected_idx >= 0 else 0
            self._tool_combo.setEnabled(True)
            self._tool_combo.setCurrentIndex(target_idx)
            self._on_tool_combo_changed(target_idx)
        else:
            self._tool_combo.setEnabled(False)
            self._selected_tool = None
            self._rebuild_params_ui(None)

        self._update_action_states()

    def _on_tool_combo_changed(self, index: int) -> None:
        if 0 <= index < len(self._visible_tools):
            self._selected_tool = self._visible_tools[index]
        else:
            self._selected_tool = None
        self._rebuild_params_ui(self._selected_tool)
        self._sync_preview_with_active_tool()
        self._update_action_states()

    def _clear_params_layout(self) -> None:
        self._param_getters.clear()
        self._param_setters.clear()
        while self._params_layout.count():
            item = self._params_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

    def _clear_sublayout(self, layout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
            elif child.layout() is not None:
                self._clear_sublayout(child.layout())

    def _rebuild_params_ui(self, tool: BaseTool | None) -> None:
        """genera dinamicamente los controles de parametros de la herramienta elegida."""
        self._clear_params_layout()

        if tool is None:
            if not self._category_tools:
                msg = (
                    f"Aun no hay herramientas de {self.section_title.lower()} cargadas en tools/.\n"
                    f"Agrega un plugin con category = ToolCategory.{self.category.name} para habilitar acciones aqui."
                )
            else:
                msg = "No hay herramientas compatibles con las extensiones de los archivos cargados."
            empty_label = QLabel(msg)
            empty_label.setObjectName("MutedLabel")
            empty_label.setWordWrap(True)
            self._params_layout.addWidget(empty_label)
            self._params_layout.addStretch(1)
            return

        paths = self._file_list.get_file_paths()
        matching = len(tool.filter_supported(paths)) if paths else 0

        if tool.description:
            desc_lbl = QLabel(tool.description)
            desc_lbl.setObjectName("ToolDescription")
            desc_lbl.setWordWrap(True)
            self._params_layout.addWidget(desc_lbl)

        if paths:
            compat_lbl = QLabel(
                f"Modo: {tool.mode_label()}  |  Compatibles: {matching} de {len(paths)}"
            )
            compat_lbl.setObjectName("MutedLabel")
            self._params_layout.addWidget(compat_lbl)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color: #2B303C;")
        self._params_layout.addWidget(divider)

        saved = self._saved_params.setdefault(tool.name, tool.default_params())
        specs = tool.get_parameters()
        if not specs:
            no_params = QLabel("Esta herramienta no requiere parametros adicionales.")
            no_params.setObjectName("MutedLabel")
            self._params_layout.addWidget(no_params)
        else:
            for spec in specs:
                current_val = saved.get(spec.key, spec.default)
                self._add_param_control(tool.name, spec, current_val)

        self._params_layout.addStretch(1)

    def _store_param_value(self, tool_name: str, key: str, value: Any) -> None:
        self._saved_params.setdefault(tool_name, {})[key] = value
        if not self._syncing_from_preview:
            self._on_param_changed_for_preview(key)

    def set_param_value(self, key: str, value: Any) -> None:
        """actualiza programaticamente un control de parametro desde el panel de vista previa."""
        if self._selected_tool is None:
            return
        self._saved_params.setdefault(self._selected_tool.name, {})[key] = value
        setter = self._param_setters.get(key)
        if setter is not None:
            self._syncing_from_preview = True
            try:
                setter(value)
            finally:
                self._syncing_from_preview = False

    def _find_color_param_key(self, tool: BaseTool | None) -> str | None:
        """busca la clave del primer parametro de color declarado por una herramienta."""
        if tool is None:
            return None
        for spec in tool.get_parameters():
            if spec.normalized_type() == ParamType.COLOR:
                return spec.key
        return None

    def _detect_live_image_mode(self, tool: BaseTool | None) -> str | None:
        """identifica si la herramienta de imagen soporta vista previa en vivo de transparencia."""
        if tool is None or self.media_kind != "image":
            return None
        cls_name = type(tool).__name__
        if cls_name == "ImgRemoveBgTrimTool":
            return "remove_bg"
        if cls_name == "ImgKeepColorTool":
            return "keep_color"
        return None

    def _sync_preview_with_active_tool(self) -> None:
        """ajusta los controles interactivos del panel de vista previa segun la herramienta elegida."""
        tool = self._selected_tool

        if self.media_kind == "image":
            color_key = self._find_color_param_key(tool)
            live_mode = self._detect_live_image_mode(tool)
            self._preview_panel.configure_image_tools(
                eyedropper=(color_key is not None),
                supports_live_preview=(live_mode is not None),
            )
            if live_mode is not None and self._preview_panel.is_live_preview_enabled():
                self._update_live_image_preview()
            else:
                self._preview_panel.restore_original_image_preview()
            return

        if self.media_kind == "audio":
            param_keys = {spec.key for spec in tool.get_parameters()} if tool is not None else set()
            is_trim = {"start_time", "end_time"}.issubset(param_keys)
            params = self._collect_current_params() if is_trim else {}
            self._preview_panel.configure_audio_trim(
                enabled=is_trim,
                start_str=str(params.get("start_time", "00:00.0")),
                end_str=str(params.get("end_time", "00:10.0")),
            )
            return

        if self.media_kind == "video":
            param_keys = {spec.key for spec in tool.get_parameters()} if tool is not None else set()
            has_crop = {"x", "y", "w", "h"}.issubset(param_keys)
            has_trim = {"start_time", "end_time"}.issubset(param_keys)
            if has_crop and has_trim:
                self._preview_panel.configure_video_mode("crop_trim")
            elif has_crop:
                self._preview_panel.configure_video_mode("crop")
            elif has_trim:
                self._preview_panel.configure_video_mode("trim")
            else:
                self._preview_panel.configure_video_mode("normal")

            if has_crop:
                params = self._collect_current_params()
                apply_crop = bool(params.get("apply_crop", True))
                w_val = int(params.get("w", 0))
                h_val = int(params.get("h", 0))
                if apply_crop and w_val >= 2 and h_val >= 2:
                    self._preview_panel.set_crop_rect_source(
                        int(params.get("x", 0)),
                        int(params.get("y", 0)),
                        w_val,
                        h_val,
                    )
                else:
                    self._preview_panel.set_crop_rect_source(0, 0, 0, 0)
            if has_trim:
                params = self._collect_current_params()
                self._preview_panel.sync_video_trim_range(
                    str(params.get("start_time", "")),
                    str(params.get("end_time", "")),
                )

    def _on_param_changed_for_preview(self, key: str) -> None:
        """propaga cambios manuales en controles hacia la vista previa activa."""
        if self.media_kind == "image":
            if self._detect_live_image_mode(self._selected_tool) is not None and self._preview_panel.is_live_preview_enabled():
                self._live_preview_timer.start()
            return

        if self.media_kind == "audio" and key in ("start_time", "end_time"):
            params = self._collect_current_params()
            self._preview_panel.configure_audio_trim(
                enabled=True,
                start_str=str(params.get("start_time", "00:00.0")),
                end_str=str(params.get("end_time", "00:10.0")),
            )
            return

        if self.media_kind == "video" and key in ("start_time", "end_time"):
            params = self._collect_current_params()
            self._preview_panel.sync_video_trim_range(
                str(params.get("start_time", "")),
                str(params.get("end_time", "")),
            )
            return

        if self.media_kind == "video" and key in ("apply_crop", "x", "y", "w", "h"):
            params = self._collect_current_params()
            apply_crop = bool(params.get("apply_crop", True))
            w_val = int(params.get("w", 0))
            h_val = int(params.get("h", 0))
            if apply_crop and w_val >= 2 and h_val >= 2:
                self._preview_panel.set_crop_rect_source(
                    int(params.get("x", 0)),
                    int(params.get("y", 0)),
                    w_val,
                    h_val,
                )
            else:
                self._preview_panel.set_crop_rect_source(0, 0, 0, 0)

    def _update_live_image_preview(self) -> None:
        """aplica el filtro de color en memoria sobre el lienzo de vista previa."""
        live_mode = self._detect_live_image_mode(self._selected_tool)
        color_key = self._find_color_param_key(self._selected_tool)
        if live_mode is None or color_key is None:
            return
        params = self._collect_current_params()
        self._preview_panel.apply_live_image_effect(
            mode=live_mode,
            hex_color=str(params.get(color_key, "#FFFFFF")),
            tolerance=float(params.get("tolerance", 15)),
            auto_trim=bool(params.get("auto_trim", True)),
        )

    def _on_live_preview_toggled(self, enabled: bool) -> None:
        if enabled:
            self._update_live_image_preview()
        else:
            self._preview_panel.restore_original_image_preview()

    def _on_preview_color_picked(self, hex_color: str) -> None:
        """actualiza el parametro de color cuando el usuario hace clic sobre la imagen."""
        color_key = self._find_color_param_key(self._selected_tool)
        if color_key is None:
            return
        self.set_param_value(color_key, hex_color)
        self._status_label.setText(f"Color tomado de la imagen: {hex_color}")
        if self._preview_panel.is_live_preview_enabled():
            self._update_live_image_preview()

    def _on_preview_crop_changed(self, x: int, y: int, w: int, h: int) -> None:
        """actualiza los campos x, y, w, h en tiempo real al arrastrar el recuadro de video."""
        if "apply_crop" in self._param_setters:
            self.set_param_value("apply_crop", True)
        self.set_param_value("x", x)
        self.set_param_value("y", y)
        self.set_param_value("w", w)
        self.set_param_value("h", h)
        self._preview_panel.set_crop_rect_source(x, y, w, h)
        self._status_label.setText(f"Area de recorte: x={x}, y={y}, w={w}, h={h} px")

    def _on_preview_crop_reset(self) -> None:
        """restablece el recorte al tamano original sin recortar bordes."""
        if "apply_crop" in self._param_setters:
            self.set_param_value("apply_crop", False)
            self.set_param_value("x", 0)
            self.set_param_value("y", 0)
            self.set_param_value("w", 0)
            self.set_param_value("h", 0)
            if hasattr(self._preview_panel, "_crop_only_check"):
                self._preview_panel._crop_only_check.setChecked(False)
            self._preview_panel.set_crop_rect_source(0, 0, 0, 0)
            self._status_label.setText("Recorte restablecido (se mantendra el tamano original).")
            return

        info = self._preview_panel.current_info
        if info is None or not info.width or not info.height:
            return
        w_even = info.width if info.width % 2 == 0 else max(2, info.width - 1)
        h_even = info.height if info.height % 2 == 0 else max(2, info.height - 1)
        self.set_param_value("x", 0)
        self.set_param_value("y", 0)
        self.set_param_value("w", w_even)
        self.set_param_value("h", h_even)
        self._preview_panel.set_crop_rect_source(0, 0, w_even, h_even)
        self._status_label.setText(f"Recorte restablecido a {w_even} x {h_even} px.")

    def _on_preview_trim_range_changed(self, start_str: str, end_str: str) -> None:
        """actualiza inicio y fin en tiempo real cuando el usuario mueve el range slider."""
        self.set_param_value("start_time", start_str)
        self.set_param_value("end_time", end_str)
        self._status_label.setText(f"Clip seleccionado: {start_str} -> {end_str}")

    def _on_preview_video_frame_requested(self, path: Path, seconds: float) -> None:
        self._status_label.setText(f"Extrayendo fotograma en {seconds:.1f}s...")
        self.probe_service.request_video_frame(path, seconds)

    def stop_media(self) -> None:
        """detiene cualquier reproduccion de medios activa dentro de esta vista."""
        self._preview_panel.stop_media()

    def _add_param_control(self, tool_name: str, spec: ParamSpec, value: Any) -> None:
        param_type = spec.normalized_type()

        block = QVBoxLayout()
        block.setSpacing(4)

        if param_type == ParamType.CHECKBOX:
            checkbox = QCheckBox(spec.label)
            checkbox.setChecked(bool(value))
            if spec.description:
                checkbox.setToolTip(spec.description)
            checkbox.toggled.connect(
                lambda checked, tn=tool_name, k=spec.key: self._store_param_value(tn, k, checked)
            )
            block.addWidget(checkbox)
            self._param_getters[spec.key] = checkbox.isChecked
            self._param_setters[spec.key] = lambda val, cb=checkbox: cb.setChecked(bool(val))
        else:
            label = QLabel(spec.label)
            label.setObjectName("ParamLabel")
            if spec.description:
                label.setToolTip(spec.description)
            block.addWidget(label)

            if param_type == ParamType.DROPDOWN:
                combo = QComboBox()
                options = spec.normalized_options()
                selected_idx = 0
                for idx, (opt_label, opt_val) in enumerate(options):
                    combo.addItem(opt_label, opt_val)
                    if opt_val == value:
                        selected_idx = idx
                combo.setCurrentIndex(selected_idx)
                combo.currentIndexChanged.connect(
                    lambda _idx, c=combo, tn=tool_name, k=spec.key: self._store_param_value(
                        tn, k, c.currentData()
                    )
                )
                block.addWidget(combo)
                self._param_getters[spec.key] = combo.currentData

                def _set_combo(val, c=combo) -> None:
                    for i in range(c.count()):
                        if c.itemData(i) == val:
                            c.setCurrentIndex(i)
                            return

                self._param_setters[spec.key] = _set_combo

            elif param_type == ParamType.SLIDER:
                min_v = spec.min_value if spec.min_value is not None else 0
                max_v = spec.max_value if spec.max_value is not None else 100
                step = spec.step if spec.step else 1
                is_float = any(isinstance(v, float) for v in (min_v, max_v, step, spec.default))
                scale = round(1 / step) if is_float else 1

                slider_row = QHBoxLayout()
                slider_row.setSpacing(10)

                slider = QSlider(Qt.Orientation.Horizontal)
                if is_float:
                    slider.setRange(round(float(min_v) * scale), round(float(max_v) * scale))
                    slider.setSingleStep(1)
                    slider.setValue(round(float(value) * scale))
                else:
                    slider.setRange(int(min_v), int(max_v))
                    slider.setSingleStep(int(step))
                    slider.setValue(int(value))

                def _read_slider(s=slider, flt=is_float, sc=scale) -> int | float:
                    return round(s.value() / sc, 2) if flt else int(s.value())

                def _format_val(val: int | float, sfx=spec.suffix, flt=is_float) -> str:
                    text_num = f"{val:.1f}" if flt else str(val)
                    return f"{text_num}{sfx}"

                val_label = QLabel(_format_val(_read_slider()))
                val_label.setObjectName("SliderValue")
                val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                def _on_slider_change(
                    _raw: int,
                    lbl=val_label,
                    reader=_read_slider,
                    fmt=_format_val,
                    tn=tool_name,
                    k=spec.key,
                ) -> None:
                    current = reader()
                    lbl.setText(fmt(current))
                    self._store_param_value(tn, k, current)

                slider.valueChanged.connect(_on_slider_change)
                slider_row.addWidget(slider, stretch=1)
                slider_row.addWidget(val_label)
                block.addLayout(slider_row)
                self._param_getters[spec.key] = _read_slider
                self._param_setters[spec.key] = (
                    lambda val, s=slider, flt=is_float, sc=scale: s.setValue(
                        round(float(val) * sc) if flt else int(val)
                    )
                )

            elif param_type == ParamType.COLOR:
                picker = ColorPickerWidget(str(value))
                picker.value_changed.connect(
                    lambda hex_val, tn=tool_name, k=spec.key: self._store_param_value(
                        tn, k, hex_val
                    )
                )
                block.addWidget(picker)
                self._param_getters[spec.key] = picker.value
                self._param_setters[spec.key] = lambda val, p=picker: p.set_value(str(val))

            elif param_type == ParamType.INT:
                spin = QSpinBox()
                spin.setRange(
                    int(spec.min_value) if spec.min_value is not None else -1_000_000,
                    int(spec.max_value) if spec.max_value is not None else 1_000_000,
                )
                spin.setSingleStep(int(spec.step) if spec.step else 1)
                if spec.suffix:
                    spin.setSuffix(spec.suffix)
                spin.setValue(int(value))
                spin.valueChanged.connect(
                    lambda v, tn=tool_name, k=spec.key: self._store_param_value(tn, k, v)
                )
                block.addWidget(spin)
                self._param_getters[spec.key] = spin.value
                self._param_setters[spec.key] = lambda val, sp=spin: sp.setValue(int(val))

            elif param_type == ParamType.FLOAT:
                dspin = QDoubleSpinBox()
                dspin.setRange(
                    float(spec.min_value) if spec.min_value is not None else -1_000_000.0,
                    float(spec.max_value) if spec.max_value is not None else 1_000_000.0,
                )
                dspin.setSingleStep(float(spec.step) if spec.step else 0.1)
                if spec.suffix:
                    dspin.setSuffix(spec.suffix)
                dspin.setValue(float(value))
                dspin.valueChanged.connect(
                    lambda v, tn=tool_name, k=spec.key: self._store_param_value(tn, k, v)
                )
                block.addWidget(dspin)
                self._param_getters[spec.key] = dspin.value
                self._param_setters[spec.key] = lambda val, dsp=dspin: dsp.setValue(float(val))

            else:
                line_edit = QLineEdit(str(value))
                line_edit.textChanged.connect(
                    lambda txt, tn=tool_name, k=spec.key: self._store_param_value(tn, k, txt)
                )
                block.addWidget(line_edit)
                self._param_getters[spec.key] = line_edit.text
                self._param_setters[spec.key] = lambda val, le=line_edit: le.setText(str(val))

        if spec.description and param_type != ParamType.CHECKBOX:
            hint = QLabel(spec.description)
            hint.setObjectName("MutedLabel")
            hint.setWordWrap(True)
            block.addWidget(hint)

        self._params_layout.addLayout(block)

    def _collect_current_params(self) -> dict[str, Any]:
        return {key: getter() for key, getter in self._param_getters.items()}

    def _current_output_mode(self) -> OutputMode:
        """convierte siempre el valor del combobox al enum outputmode."""
        return OutputMode.from_value(self._output_mode_combo.currentData())

    def has_running_task(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def cancel_running_task(self, wait_ms: int = 3000) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(wait_ms)

    def _update_action_states(self) -> None:
        running = self.has_running_task()
        has_files = self._file_list.count() > 0
        can_run = (not running) and has_files and (self._selected_tool is not None)

        self._run_btn.setEnabled(can_run)
        self._cancel_btn.setEnabled(running)

        self._file_list.setEnabled(not running)
        self._add_files_btn.setEnabled(not running)
        self._add_folder_btn.setEnabled(not running)
        self._remove_selected_btn.setEnabled((not running) and has_files)
        self._clear_list_btn.setEnabled((not running) and has_files)
        self._tool_combo.setEnabled((not running) and bool(self._visible_tools))
        self._params_scroll.setEnabled(not running)
        self._output_mode_combo.setEnabled(not running)

    def _on_run_clicked(self) -> None:
        if self._selected_tool is None:
            return

        paths = self._file_list.get_file_paths()
        if not paths:
            return

        output_mode = self._current_output_mode()
        if output_mode == OutputMode.REPLACE:
            reply = QMessageBox.question(
                self,
                "Confirmar reemplazo",
                "El modo 'Reemplazar archivo original' sobrescribira los archivos procesados.\n"
                "Deseas continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        params = self._collect_current_params()
        # libera cualquier archivo abierto por el reproductor antes de procesarlo o reemplazarlo
        self.stop_media()
        self._progress_bar.setValue(0)
        self._status_label.setText(f"Ejecutando: {self._selected_tool.name}...")

        try:
            self._worker = TaskWorker(
                tool=self._selected_tool,
                input_paths=paths,
                output_mode=output_mode,
                params=params,
                parent=self,
            )
            self._worker.progress_changed.connect(self._on_worker_progress)
            self._worker.log_message.connect(self._on_worker_log)
            self._worker.task_finished.connect(self._on_worker_finished)
            self._worker.task_failed.connect(self._on_worker_failed)
            self._worker.finished.connect(self._on_worker_cleanup)

            self._update_action_states()
            self._worker.start()
        except Exception as exc:
            self._worker = None
            self._status_label.setText("Error al iniciar la tarea.")
            self._append_log("ERROR", f"No se pudo iniciar la tarea: {exc}", auto_open=True)
            self._update_action_states()

    def _on_cancel_clicked(self) -> None:
        if self.has_running_task():
            self._worker.request_cancel()
            self._cancel_btn.setEnabled(False)
            self._status_label.setText("Cancelando operacion...")
            self._append_log("AVISO", "Solicitud de cancelacion enviada.")

    def _on_worker_progress(self, current: int, total: int, message: str) -> None:
        if total > 0:
            percent = max(0, min(100, int((current / total) * 100)))
            self._progress_bar.setValue(percent)
        if message:
            self._status_label.setText(message)

    def _on_worker_log(self, level: str, message: str) -> None:
        level_map = {
            "info": "INFO",
            "success": "OK",
            "warning": "AVISO",
            "error": "ERROR",
        }
        mapped = level_map.get(level.lower(), level.upper())
        self._append_log(mapped, message, auto_open=(mapped == "ERROR"))

    def _on_worker_finished(self, result: ToolResult) -> None:
        if result.cancelled:
            self._status_label.setText(result.summary or "Operacion cancelada.")
            self._append_log("AVISO", result.summary or "Operacion cancelada.")
            return

        self._progress_bar.setValue(100)
        if result.succeeded:
            # guarda la carpeta del ultimo resultado para el boton abrir carpeta de salida
            self._last_output_dir = result.succeeded[0].parent
            self._open_output_btn.setEnabled(True)
        summary = result.summary or (
            f"Finalizado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        self._status_label.setText(summary)

        if result.has_errors:
            self._append_log("AVISO", summary, auto_open=True)
            for item_name, err in result.failed:
                self._append_log("ERROR", f"{item_name}: {err}", auto_open=True)
        else:
            self._append_log("OK", summary)

    def _on_worker_failed(self, error_message: str) -> None:
        self._status_label.setText("Error durante la ejecucion.")
        self._append_log("ERROR", error_message, auto_open=True)

    def _on_worker_cleanup(self) -> None:
        self._worker = None
        self._update_action_states()


class ImageWorkspace(MediaWorkspace):
    """espacio de trabajo especializado para la seccion de imagenes."""

    def __init__(
        self,
        registry: ToolRegistry,
        probe_service: MediaProbeService,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            section_title="Imagenes",
            category=ToolCategory.IMAGE,
            media_kind="image",
            # usa todas las extensiones de imagen centralizadas en core/formats.py
            base_extensions=set(IMAGE_EXTENSIONS_SET),
            registry=registry,
            probe_service=probe_service,
            config_manager=config_manager,
            parent=parent,
        )


class VideoWorkspace(MediaWorkspace):
    """espacio de trabajo especializado para la seccion de video."""

    def __init__(
        self,
        registry: ToolRegistry,
        probe_service: MediaProbeService,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            section_title="Video",
            category=ToolCategory.VIDEO,
            media_kind="video",
            # usa todas las extensiones de video centralizadas en core/formats.py
            base_extensions=set(VIDEO_EXTENSIONS_SET),
            registry=registry,
            probe_service=probe_service,
            config_manager=config_manager,
            parent=parent,
        )


class AudioWorkspace(MediaWorkspace):
    """espacio de trabajo especializado para la seccion de audio."""

    def __init__(
        self,
        registry: ToolRegistry,
        probe_service: MediaProbeService,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            section_title="Audio",
            category=ToolCategory.AUDIO,
            media_kind="audio",
            # incluye audio y video centralizados para permitir extraccion y edicion directa de pistas
            base_extensions=set(VIDEO_TO_AUDIO_EXTENSIONS_SET),
            registry=registry,
            probe_service=probe_service,
            config_manager=config_manager,
            parent=parent,
        )
