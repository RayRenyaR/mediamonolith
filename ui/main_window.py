"""ventana principal con sidebar de iconos svg, selector de temas cozy y persistencia."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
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


# extensiones principales usadas para detectar automaticamente la pestana destino al arrastrar
_IMAGE_ROUTE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
_VIDEO_ROUTE_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".flv"}
_AUDIO_ROUTE_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".opus", ".wma"}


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
        # habilita arrastrar y soltar en cualquier parte de la ventana para auto-enrutamiento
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
        # sincroniza el modo de salida y conecta el auto-enrutamiento de archivos soltados
        for ws in self._workspaces:
            ws.output_mode_changed.connect(self._on_output_mode_changed)
            ws.external_files_dropped.connect(self.route_dropped_paths)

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

        # grupo exclusivo de botones con iconos svg minimalistas
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[QPushButton] = []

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
            layout.addWidget(btn)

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
        """determina la categoria multimedia principal de un archivo segun su extension."""
        ext = path.suffix.lower()
        if ext in _IMAGE_ROUTE_EXTS:
            return "image"
        if ext in _VIDEO_ROUTE_EXTS:
            return "video"
        if ext in _AUDIO_ROUTE_EXTS:
            return "audio"
        return None

    def route_dropped_paths(self, raw_paths: list[Path]) -> dict[str, int]:
        """clasifica archivos arrastrados en sus pestanas correspondientes y cambia a la pestana destino."""
        expanded = _collect_files(raw_paths)
        if not expanded:
            return {}

        grouped: dict[str, list[Path]] = {"image": [], "video": [], "audio": []}
        first_kind: str | None = None
        unknown_count = 0

        for file_path in expanded:
            kind = self._classify_media_kind(file_path)
            if kind is None:
                unknown_count += 1
                continue
            if first_kind is None:
                first_kind = kind
            grouped[kind].append(file_path)

        kind_to_target: dict[str, tuple[int, MediaWorkspace, str]] = {
            "image": (0, self._image_workspace, "Imagenes"),
            "video": (1, self._video_workspace, "Video"),
            "audio": (2, self._audio_workspace, "Audio"),
        }

        added_by_kind: dict[str, int] = {}
        for kind, files in grouped.items():
            if not files:
                continue
            _, workspace, _ = kind_to_target[kind]
            added = workspace.add_external_files(files)
            if added > 0:
                added_by_kind[kind] = added

        # elige la pestana que recibio mas archivos (desempata con el primer archivo reconocido)
        non_empty_kinds = [k for k, files in grouped.items() if files]
        if non_empty_kinds:
            target_kind = max(
                non_empty_kinds,
                key=lambda k: (len(grouped[k]), 1 if k == first_kind else 0),
            )
            target_idx, target_ws, target_label = kind_to_target[target_kind]
            # cambia automaticamente a la pestana correspondiente al archivo arrastrado
            if self._stack.currentIndex() != target_idx:
                if self._stack.currentIndex() == 2 and target_idx != 2:
                    self._audio_workspace.stop_media()
                self._nav_buttons[target_idx].setChecked(True)
                self._stack.setCurrentIndex(target_idx)

            if len(non_empty_kinds) > 1:
                summary_parts = [
                    f"{len(grouped[k])} en {kind_to_target[k][2]}" for k in non_empty_kinds
                ]
                target_ws._status_label.setText(
                    f"Archivos clasificados automaticamente: {', '.join(summary_parts)}."
                )
            elif target_kind in added_by_kind:
                target_ws._status_label.setText(
                    f"Se cargaron {added_by_kind[target_kind]} archivo(s) en {target_label}."
                )

            if unknown_count > 0:
                target_ws._append_log(
                    "AVISO",
                    f"Se omitieron {unknown_count} archivo(s) con extension no soportada.",
                )

        return added_by_kind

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
        if event.mimeData().hasUrls():
            raw_paths = [
                Path(url.toLocalFile())
                for url in event.mimeData().urls()
                if url.isLocalFile()
            ]
            self.route_dropped_paths(raw_paths)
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

        self._nav_buttons[target_index].setChecked(True)
        self._stack.setCurrentIndex(target_index)
        target_ws.add_external_files(paths)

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
