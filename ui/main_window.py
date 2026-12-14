"""ventana principal con sidebar de iconos svg, selector de temas cozy y persistencia."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager
# importa los conjuntos centralizados de formatos para auto-enrutar drag and drop
from core.formats import AUDIO_EXTENSIONS_SET, IMAGE_EXTENSIONS_SET, VIDEO_EXTENSIONS_SET
from core.registry import ToolRegistry
from ui.icons import make_icon
from ui.themes import THEME_ORDER, THEMES, get_theme, render_stylesheet
from ui.views.download_view import DownloadView
from ui.views.file_list import _collect_files
from ui.views.media_probe import MediaProbeService
from ui.views.media_workspace import (
    AudioWorkspace,
    ImageWorkspace,
    MediaWorkspace,
    VideoWorkspace,
)


# conjuntos centralizados de core/formats.py usados solo como ayuda de clasificacion visual
_IMAGE_ROUTE_EXTS = IMAGE_EXTENSIONS_SET
_VIDEO_ROUTE_EXTS = VIDEO_EXTENSIONS_SET
_AUDIO_ROUTE_EXTS = AUDIO_EXTENSIONS_SET

# retardo en milisegundos para cambiar de pestana al mantener el arrastre sobre el sidebar
_SIDEBAR_HOVER_SWITCH_MS = 400


class SidebarNavContainer(QWidget):
    """contenedor de botones de seccion del sidebar con hover-switch y drop directo."""

    # se emite cuando el cursor permanece arrastrando sobre otra seccion el tiempo del timer
    section_hover_triggered = Signal(int)
    # se emite cuando el usuario suelta archivos directamente encima de una seccion del sidebar
    files_dropped_on_section = Signal(int, list)

    def __init__(
        self,
        active_index_getter: Callable[[], int],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._active_index_getter = active_index_getter
        self._buttons_by_index: list[tuple[int, QPushButton]] = []
        self._hovered_index: int | None = None
        self._pending_index: int | None = None

        # habilita drops sobre el area de secciones del sidebar para detectar hover-switch
        self.setAcceptDrops(True)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)

        # temporizador de disparo unico para evitar cambios accidentales al cruzar rapido el sidebar
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(_SIDEBAR_HOVER_SWITCH_MS)
        self._hover_timer.timeout.connect(self._on_hover_timeout)

    def add_section_button(self, page_index: int, button: QPushButton) -> None:
        """agrega un boton de seccion al contenedor asegurando que los eventos drag suban aqui."""
        # mantiene acceptdrops desactivado en el boton hijo para recibir coordenadas continuas en el contenedor
        button.setAcceptDrops(False)
        self._buttons_by_index.append((page_index, button))
        self._layout.addWidget(button)

    def _index_at_pos(self, pos: QPoint) -> int | None:
        """detecta bajo que boton de seccion del sidebar se encuentra el cursor."""
        for page_index, button in self._buttons_by_index:
            if button.geometry().contains(pos):
                return page_index
        return None

    def _set_hovered_index(self, target_index: int | None) -> None:
        """actualiza el resaltado visual draghover del boton objetivo en el sidebar."""
        if target_index == self._hovered_index:
            return
        self._hovered_index = target_index
        for page_index, button in self._buttons_by_index:
            is_target = target_index is not None and page_index == target_index
            if bool(button.property("dragHover")) != is_target:
                button.setProperty("dragHover", is_target)
                button.style().unpolish(button)
                button.style().polish(button)
                button.update()

    def _clear_drag_state(self) -> None:
        """detiene el temporizador y limpia cualquier resaltado visual del sidebar."""
        self._hover_timer.stop()
        self._pending_index = None
        self._set_hovered_index(None)

    def _handle_drag_position(self, pos: QPoint) -> None:
        """evalua la seccion bajo el cursor y programa el cambio de pestana si difiere de la actual."""
        target_index = self._index_at_pos(pos)
        self._set_hovered_index(target_index)

        if target_index is None or target_index == self._active_index_getter():
            # si sale de los botones o ya esta en la seccion activa, cancela cualquier cambio pendiente
            self._hover_timer.stop()
            self._pending_index = None
            return

        if target_index != self._pending_index:
            # cambia de seccion al mantener el arrastre sobre un item distinto del sidebar
            self._pending_index = target_index
            self._hover_timer.start(_SIDEBAR_HOVER_SWITCH_MS)

    def _on_hover_timeout(self) -> None:
        """cambia a la seccion pendiente al cumplirse el tiempo del temporizador de hover."""
        if self._pending_index is None:
            return
        target_index = self._pending_index
        self._pending_index = None
        if target_index != self._active_index_getter():
            self.section_hover_triggered.emit(target_index)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._handle_drag_position(event.position().toPoint())
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._handle_drag_position(event.position().toPoint())
            return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._clear_drag_state()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        target_index = self._index_at_pos(event.position().toPoint())
        if target_index is None:
            target_index = self._hovered_index
        self._clear_drag_state()

        if event.mimeData().hasUrls() and target_index is not None:
            raw_paths = [
                Path(url.toLocalFile())
                for url in event.mimeData().urls()
                if url.isLocalFile()
            ]
            event.acceptProposedAction()
            self.files_dropped_on_section.emit(target_index, raw_paths)
            return
        event.ignore()


class MainWindow(QMainWindow):
    """ventana principal de media monolith con navegacion lateral y temas dinamicos."""

    def __init__(
        self,
        registry: ToolRegistry,
        config_manager: ConfigManager | None = None,
    ) -> None:
        super().__init__()
        self.registry = registry
        self.config_manager = config_manager or ConfigManager()
        # servicio compartido para cachear miniaturas y metadatos entre secciones
        self._probe_service = MediaProbeService(self)

        self.setWindowTitle("Media Monolith")
        self.resize(1240, 800)
        self.setMinimumSize(960, 620)
        # habilita arrastrar y soltar en la ventana para agregar archivos a la seccion activa
        self.setAcceptDrops(True)

        self._workspaces: list[MediaWorkspace] = []
        self._nav_icon_names = ["image", "video", "audio", "download"]
        self._build_ui()
        # aplica el tema guardado en config.json al iniciar
        self.apply_theme(self.config_manager.config.theme, save=False)
        self._report_plugin_errors()

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralWidget")
        self.setCentralWidget(central)

        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # crea las vistas especializadas que iran dentro del qstackedwidget
        self._image_workspace = ImageWorkspace(self.registry, self._probe_service, self.config_manager)
        self._video_workspace = VideoWorkspace(self.registry, self._probe_service, self.config_manager)
        self._audio_workspace = AudioWorkspace(self.registry, self._probe_service, self.config_manager)
        self._download_view = DownloadView(self.config_manager)
        # conecta el envio rapido desde descargas hacia las pestanas de audio o video
        self._download_view.send_to_workspace.connect(self._on_send_downloads_to_workspace)

        self._workspaces = [
            self._image_workspace,
            self._video_workspace,
            self._audio_workspace,
        ]
        # sincroniza el modo de salida entre secciones sin auto-enrutar drops por extension
        for ws in self._workspaces:
            ws.output_mode_changed.connect(self._on_output_mode_changed)

        # contenedor derecho que cambia de vista segun el boton activo del sidebar
        self._stack = QStackedWidget()
        self._stack.setObjectName("ContentStack")
        self._stack.addWidget(self._image_workspace)
        self._stack.addWidget(self._video_workspace)
        self._stack.addWidget(self._audio_workspace)
        self._stack.addWidget(self._download_view)

        sidebar = self._build_sidebar()

        root_layout.addWidget(sidebar)
        root_layout.addWidget(self._stack, stretch=1)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(212)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 14)
        layout.setSpacing(6)

        # cabecera discreta con titulo de la aplicacion
        app_title = QLabel("Media Monolith")
        app_title.setObjectName("SidebarTitle")
        app_subtitle = QLabel("Automatizacion por lotes")
        app_subtitle.setObjectName("SidebarSubtitle")
        layout.addWidget(app_title)
        layout.addWidget(app_subtitle)
        layout.addSpacing(14)

        nav_header = QLabel("SECCIONES")
        nav_header.setObjectName("SidebarSectionHeader")
        layout.addWidget(nav_header)

        # grupo exclusivo de botones con iconos svg dentro del contenedor con hover-switch
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []
        self._sidebar_nav = SidebarNavContainer(self._stack.currentIndex)
        self._sidebar_nav.section_hover_triggered.connect(self._switch_to_section)
        self._sidebar_nav.files_dropped_on_section.connect(self._on_sidebar_files_dropped)

        sections = [
            ("Imagenes", 0),
            ("Video", 1),
            ("Audio", 2),
            ("Descargas", 3),
        ]
        for label, page_index in sections:
            btn = QPushButton(f"  {label}")
            btn.setObjectName("SidebarButton")
            btn.setCheckable(True)
            btn.setIconSize(QSize(16, 16))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._nav_group.addButton(btn, page_index)
            self._nav_buttons.append(btn)
            self._sidebar_nav.add_section_button(page_index, btn)

        layout.addWidget(self._sidebar_nav)

        self._nav_group.idClicked.connect(self._on_section_changed)
        # selecciona imagenes como vista inicial
        self._nav_buttons[0].setChecked(True)
        self._stack.setCurrentIndex(0)

        layout.addStretch(1)

        # selector compacto de tema cozy en la parte inferior del sidebar
        theme_header_row = QHBoxLayout()
        theme_header_row.setContentsMargins(4, 0, 4, 0)
        theme_header_row.setSpacing(6)

        self._theme_icon_label = QLabel()
        self._theme_icon_label.setFixedSize(16, 16)
        theme_lbl = QLabel("Tema")
        theme_lbl.setObjectName("SidebarSectionHeader")
        theme_header_row.addWidget(self._theme_icon_label)
        theme_header_row.addWidget(theme_lbl)
        theme_header_row.addStretch(1)
        layout.addLayout(theme_header_row)

        self._theme_combo = QComboBox()
        self._theme_combo.setMinimumHeight(30)
        saved_theme = get_theme(self.config_manager.config.theme).key
        selected_idx = 0
        for idx, key in enumerate(THEME_ORDER):
            palette = THEMES[key]
            self._theme_combo.addItem(palette.label, palette.key)
            if palette.key == saved_theme:
                selected_idx = idx
        self._theme_combo.setCurrentIndex(selected_idx)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        layout.addWidget(self._theme_combo)
        layout.addSpacing(6)

        # resumen discreto al pie del sidebar con cantidad de plugins descubiertos
        plugin_count = len(self.registry.tools)
        footer = QLabel(f"{plugin_count} plugin(s) cargados")
        footer.setObjectName("SidebarFooter")
        layout.addWidget(footer)

        return sidebar

    def _on_theme_combo_changed(self, _index: int) -> None:
        theme_key = str(self._theme_combo.currentData())
        self.apply_theme(theme_key, save=True)

    def apply_theme(self, theme_key: str, *, save: bool = True) -> None:
        """aplica la paleta seleccionada en vivo a toda la aplicacion y actualiza iconos."""
        palette = get_theme(theme_key)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(render_stylesheet(palette.key))

        # actualiza iconos del sidebar y del selector de tema con el tono de la paleta
        icon_col = palette.tokens["icon_color"]
        muted_col = palette.tokens["icon_muted"]
        for btn, icon_name in zip(self._nav_buttons, self._nav_icon_names):
            btn.setIcon(make_icon(icon_name, icon_col, 16))
        self._theme_icon_label.setPixmap(make_icon("palette", muted_col, 15).pixmap(15, 15))

        for ws in self._workspaces:
            ws.apply_theme(palette)
        self._download_view.apply_theme(palette)

        if save:
            self.config_manager.set_theme(palette.key)

    def _on_output_mode_changed(self, mode_value: str) -> None:
        """guarda el modo de salida en config.json y lo sincroniza en todas las secciones."""
        self.config_manager.set_output_mode(mode_value)
        for ws in self._workspaces:
            ws.set_output_mode_value(mode_value)

    def _classify_media_kind(self, path: Path) -> str | None:
        """helper de clasificacion por extension para avisos sin forzar cambios de pestana."""
        ext = path.suffix.lower()
        if ext in _IMAGE_ROUTE_EXTS:
            return "image"
        if ext in _VIDEO_ROUTE_EXTS:
            return "video"
        if ext in _AUDIO_ROUTE_EXTS:
            return "audio"
        return None

    def _switch_to_section(self, page_index: int) -> None:
        """activa la seccion solicitada en el sidebar y en el qstackedwidget."""
        if not (0 <= page_index < len(self._nav_buttons)):
            return
        if self._stack.currentIndex() == page_index:
            self._nav_buttons[page_index].setChecked(True)
            return
        if self._stack.currentIndex() == 2 and page_index != 2:
            self._audio_workspace.stop_media()
        self._nav_buttons[page_index].setChecked(True)
        self._stack.setCurrentIndex(page_index)

    def _add_files_to_section(self, page_index: int, raw_paths: list[Path]) -> int:
        """agrega archivos soltados directamente a la vista indicada sin cambiar de pestana."""
        if not (0 <= page_index < len(self._workspaces)):
            return 0
        expanded = _collect_files(raw_paths)
        if not expanded:
            return 0
        workspace = self._workspaces[page_index]
        return workspace.add_external_files(expanded)

    def _on_sidebar_files_dropped(self, page_index: int, raw_paths: list[Path]) -> None:
        """activa la seccion del sidebar donde se solto y carga ahi los archivos si aplica."""
        self._switch_to_section(page_index)
        if 0 <= page_index < len(self._workspaces):
            self._add_files_to_section(page_index, raw_paths)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        # respeta siempre la pestana activa del usuario y no cambia de seccion por extension
        if event.mimeData().hasUrls():
            raw_paths = [
                Path(url.toLocalFile())
                for url in event.mimeData().urls()
                if url.isLocalFile()
            ]
            current_index = self._stack.currentIndex()
            if 0 <= current_index < len(self._workspaces):
                self._add_files_to_section(current_index, raw_paths)
            event.acceptProposedAction()
            return
        event.ignore()

    def _on_section_changed(self, page_index: int) -> None:
        """cambia la pagina activa del qstackedwidget y detiene audio si se sale de esa seccion."""
        if page_index != 2:
            self._audio_workspace.stop_media()
        self._stack.setCurrentIndex(page_index)

    def _on_send_downloads_to_workspace(self, media_kind: str, paths: list[Path]) -> None:
        """envia archivos descargados a la pestana audio o video y cambia la navegacion."""
        if media_kind == "video":
            target_index = 1
            target_ws = self._video_workspace
        else:
            target_index = 2
            target_ws = self._audio_workspace

        self._switch_to_section(target_index)
        target_ws.add_external_files(paths, source_label="Descargas")

    def _report_plugin_errors(self) -> None:
        """registra en la primera vista cualquier error ocurrido al descubrir plugins."""
        if not self.registry.load_errors:
            return
        for mod_name, err in self.registry.load_errors:
            self._image_workspace._append_log(
                "ERROR",
                f"Error al cargar plugin '{mod_name}': {err}",
                auto_open=True,
            )

    def closeEvent(self, event) -> None:
        """verifica si hay tareas o descargas en ejecucion antes de cerrar."""
        running_tasks = [ws for ws in self._workspaces if ws.has_running_task()]
        if self._download_view.has_running_task():
            running_tasks.append(self._download_view)

        if running_tasks:
            reply = QMessageBox.question(
                self,
                "Tarea en ejecucion",
                "Hay una o mas tareas o descargas en curso. Deseas cancelarlas y cerrar la aplicacion?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            for task_owner in running_tasks:
                task_owner.cancel_running_task()

        # detiene reproductores de audio y espera brevemente a que terminen las miniaturas
        for ws in self._workspaces:
            ws.stop_media()
        self._probe_service.wait_all(1500)
        event.accept()
