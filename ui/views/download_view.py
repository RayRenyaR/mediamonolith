"""vista del modulo de descargas con yt-dlp en layout limpio con scroll y botones qol."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager, open_in_file_explorer
from core.download_worker import DownloadConfig, DownloadResult, DownloadWorker
from ui.icons import make_icon
from ui.themes import ThemePalette, get_theme


def _default_download_dir(saved_dir: str = "") -> Path:
    """devuelve la ultima carpeta guardada si existe o la carpeta descargas del usuario."""
    if saved_dir:
        candidate = Path(saved_dir)
        if candidate.is_dir():
            return candidate
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return downloads
    return Path.cwd()


class DownloadView(QWidget):
    """interfaz espaciada para descargar audio o video con yt-dlp y abrir o enviar resultados."""

    # senal emitida para mandar los archivos descargados a la pestana audio o video
    send_to_workspace = Signal(str, list)

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config_manager = config_manager
        self._worker: DownloadWorker | None = None
        saved_dir = config_manager.config.last_download_dir if config_manager else ""
        self._last_output_dir: Path = _default_download_dir(saved_dir)
        self._last_downloaded_files: list[Path] = []
        self._last_download_type: str = "audio"

        self._build_ui()
        self.apply_theme(get_theme(config_manager.config.theme if config_manager else "soft_purple"))
        self._update_controls_state()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # area desplazable sin bordes para evitar que los controles se aplasten
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 6, 4)
        content_layout.setSpacing(12)

        # tarjeta superior de enlace a ancho completo
        content_layout.addWidget(self._build_url_card())

        # fila de dos columnas equilibradas: opciones a la izquierda, destino y resultados a la derecha
        columns_row = QHBoxLayout()
        columns_row.setSpacing(12)
        columns_row.addWidget(self._build_options_card(), stretch=5)
        columns_row.addWidget(self._build_destination_and_results_card(), stretch=5)
        content_layout.addLayout(columns_row, stretch=1)

        scroll.setWidget(content)

        root.addWidget(scroll, stretch=1)
        root.addWidget(self._build_bottom_bar(), stretch=0)

    def _build_url_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PanelCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        title = QLabel("Enlace de descarga")
        title.setObjectName("SectionTitle")
        badge = QLabel("yt-dlp + ffmpeg")
        badge.setObjectName("BadgeLabel")
        header_row.addWidget(title)
        header_row.addStretch(1)
        header_row.addWidget(badge)
        layout.addLayout(header_row)

        url_row = QHBoxLayout()
        url_row.setSpacing(8)

        self._url_input = QLineEdit()
        self._url_input.setMinimumHeight(34)
        self._url_input.setPlaceholderText("Pega aqui la URL de un video o una playlist...")
        self._url_input.textChanged.connect(self._update_controls_state)

        self._paste_btn = QPushButton("Pegar")
        self._paste_btn.setObjectName("CompactButton")
        self._paste_btn.setMinimumHeight(34)
        self._paste_btn.clicked.connect(self._on_paste_url)

        self._clear_url_btn = QPushButton("Limpiar")
        self._clear_url_btn.setObjectName("CompactButton")
        self._clear_url_btn.setMinimumHeight(34)
        self._clear_url_btn.clicked.connect(self._url_input.clear)

        url_row.addWidget(self._url_input, stretch=1)
        url_row.addWidget(self._paste_btn)
        url_row.addWidget(self._clear_url_btn)
        layout.addLayout(url_row)

        # casilla desactivada por defecto para evitar descargar playlists enteras por accidente
        self._playlist_check = QCheckBox("Descargar playlist completa")
        self._playlist_check.setMinimumHeight(24)
        self._playlist_check.setChecked(False)
        self._playlist_check.setToolTip(
            "Desactivado por defecto para bajar solo el video individual cuando el enlace incluye list=."
        )
        layout.addWidget(self._playlist_check)

        return card

    def _build_options_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PanelCard")
        card.setMinimumHeight(250)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("Tipo y calidad de descarga")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        # selector segmentado para alternar entre solo audio y video
        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)

        self._audio_mode_btn = QPushButton("Solo Audio")
        self._audio_mode_btn.setObjectName("SegmentButton")
        self._audio_mode_btn.setMinimumHeight(34)
        self._audio_mode_btn.setCheckable(True)
        self._audio_mode_btn.setChecked(True)

        self._video_mode_btn = QPushButton("Video")
        self._video_mode_btn.setObjectName("SegmentButton")
        self._video_mode_btn.setMinimumHeight(34)
        self._video_mode_btn.setCheckable(True)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self._audio_mode_btn, 0)
        self._mode_group.addButton(self._video_mode_btn, 1)
        self._mode_group.idClicked.connect(self._on_download_type_changed)

        mode_row.addWidget(self._audio_mode_btn, stretch=1)
        mode_row.addWidget(self._video_mode_btn, stretch=1)
        layout.addLayout(mode_row)

        # panel apilado con opciones limpias en filas verticales amplias
        self._options_stack = QStackedWidget()
        self._options_stack.addWidget(self._build_audio_options_page())
        self._options_stack.addWidget(self._build_video_options_page())
        layout.addWidget(self._options_stack, stretch=1)

        return card

    def _build_audio_options_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        fmt_label = QLabel("Formato de audio")
        fmt_label.setObjectName("ParamLabel")
        self._audio_format_combo = QComboBox()
        self._audio_format_combo.setMinimumHeight(34)
        self._audio_format_combo.addItem("MP3 (.mp3)", "mp3")
        self._audio_format_combo.addItem("WAV (.wav)", "wav")
        self._audio_format_combo.addItem("OGG (.ogg)", "ogg")

        self._embed_metadata_check = QCheckBox("Incrustar portada y metadatos")
        self._embed_metadata_check.setMinimumHeight(26)
        self._embed_metadata_check.setChecked(True)
        self._embed_metadata_check.setToolTip(
            "Descarga la miniatura, la convierte a JPG y la incrusta junto a los metadatos."
        )

        self._normalize_audio_check = QCheckBox("Normalizar volumen al terminar (loudnorm)")
        self._normalize_audio_check.setMinimumHeight(26)
        self._normalize_audio_check.setChecked(False)
        self._normalize_audio_check.setToolTip(
            "Aplica el filtro loudnorm de ffmpeg al terminar la descarga."
        )

        layout.addWidget(fmt_label)
        layout.addWidget(self._audio_format_combo)
        layout.addSpacing(4)
        layout.addWidget(self._embed_metadata_check)
        layout.addWidget(self._normalize_audio_check)
        layout.addStretch(1)
        return page

    def _build_video_options_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        fmt_label = QLabel("Formato de video")
        fmt_label.setObjectName("ParamLabel")
        self._video_format_combo = QComboBox()
        self._video_format_combo.setMinimumHeight(34)
        self._video_format_combo.addItem("MP4 (.mp4)", "mp4")
        self._video_format_combo.addItem("MKV (.mkv)", "mkv")
        self._video_format_combo.addItem("WebM (.webm)", "webm")

        res_label = QLabel("Resolucion maxima")
        res_label.setObjectName("ParamLabel")
        self._video_res_combo = QComboBox()
        self._video_res_combo.setMinimumHeight(34)
        self._video_res_combo.addItem("Mejor disponible", "best")
        self._video_res_combo.addItem("1080p", "1080")
        self._video_res_combo.addItem("720p", "720")
        self._video_res_combo.addItem("480p", "480")

        layout.addWidget(fmt_label)
        layout.addWidget(self._video_format_combo)
        layout.addWidget(res_label)
        layout.addWidget(self._video_res_combo)
        layout.addStretch(1)
        return page

    def _build_destination_and_results_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PanelCard")
        card.setMinimumHeight(250)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        dest_title = QLabel("Carpeta de destino")
        dest_title.setObjectName("SectionTitle")
        layout.addWidget(dest_title)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)

        self._dir_input = QLineEdit(str(self._last_output_dir))
        self._dir_input.setMinimumHeight(34)
        self._dir_input.setReadOnly(True)

        self._browse_dir_btn = QPushButton("Elegir")
        self._browse_dir_btn.setObjectName("CompactButton")
        self._browse_dir_btn.setMinimumHeight(34)
        self._browse_dir_btn.clicked.connect(self._on_choose_directory)

        # boton directo para abrir la carpeta donde se guardan las descargas
        self._open_folder_btn = QPushButton("Abrir carpeta de salida")
        self._open_folder_btn.setObjectName("CompactButton")
        self._open_folder_btn.setMinimumHeight(34)
        self._open_folder_btn.clicked.connect(self._on_open_output_folder)

        dir_row.addWidget(self._dir_input, stretch=1)
        dir_row.addWidget(self._browse_dir_btn)
        layout.addLayout(dir_row)
        layout.addWidget(self._open_folder_btn)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color: rgba(255, 255, 255, 0.08);")
        layout.addWidget(divider)

        res_header = QHBoxLayout()
        res_title = QLabel("Archivos descargados")
        res_title.setObjectName("SectionTitle")
        self._downloaded_badge = QLabel("0 archivos")
        self._downloaded_badge.setObjectName("BadgeLabel")
        res_header.addWidget(res_title)
        res_header.addStretch(1)
        res_header.addWidget(self._downloaded_badge)
        layout.addLayout(res_header)

        self._downloaded_list = QListWidget()
        self._downloaded_list.setObjectName("VisualFileList")
        self._downloaded_list.setMinimumHeight(110)
        layout.addWidget(self._downloaded_list, stretch=1)

        # boton para enviar lo descargado directo a la pestana audio o video
        self._send_workspace_btn = QPushButton("Enviar a espacio de trabajo")
        self._send_workspace_btn.setObjectName("CompactButton")
        self._send_workspace_btn.setMinimumHeight(34)
        self._send_workspace_btn.setEnabled(False)
        self._send_workspace_btn.clicked.connect(self._on_send_to_workspace)
        layout.addWidget(self._send_workspace_btn)

        return card

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("BottomBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("%p%")

        self._toggle_log_btn = QPushButton("Registro")
        self._toggle_log_btn.setObjectName("CompactButton")
        self._toggle_log_btn.setCheckable(True)
        self._toggle_log_btn.setChecked(False)
        self._toggle_log_btn.toggled.connect(self._on_toggle_log)

        self._cancel_btn = QPushButton("Cancelar")
        self._cancel_btn.setObjectName("DangerButton")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel_clicked)

        self._download_btn = QPushButton("Descargar")
        self._download_btn.setObjectName("PrimaryButton")
        self._download_btn.setMinimumWidth(124)
        self._download_btn.clicked.connect(self._on_download_clicked)

        controls_row.addWidget(self._progress_bar, stretch=1)
        controls_row.addWidget(self._toggle_log_btn)
        controls_row.addWidget(self._cancel_btn)
        controls_row.addWidget(self._download_btn)
        layout.addLayout(controls_row)

        self._status_label = QLabel("Listo para descargar.")
        self._status_label.setObjectName("StatusLabel")
        layout.addWidget(self._status_label)

        # registro desplegable oculto por defecto para mantener limpia la vista
        self._log_container = QWidget()
        self._log_container.setVisible(False)
        log_layout = QVBoxLayout(self._log_container)
        log_layout.setContentsMargins(0, 2, 0, 0)
        log_layout.setSpacing(4)

        log_header = QHBoxLayout()
        log_lbl = QLabel("Registro de descargas")
        log_lbl.setObjectName("MutedLabel")
        self._clear_log_btn = QPushButton("Limpiar registro")
        self._clear_log_btn.setObjectName("CompactButton")
        self._clear_log_btn.clicked.connect(self._on_clear_log)
        log_header.addWidget(log_lbl)
        log_header.addStretch(1)
        log_header.addWidget(self._clear_log_btn)
        log_layout.addLayout(log_header)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("LogView")
        self._log_view.setReadOnly(True)
        self._log_view.setMaximumBlockCount(400)
        self._log_view.setFixedHeight(98)
        log_layout.addWidget(self._log_view)

        layout.addWidget(self._log_container)
        return bar

    def apply_theme(self, palette: ThemePalette) -> None:
        """actualiza los iconos vectoriales de la vista de descargas segun el tema."""
        icon_col = palette.tokens["icon_color"]
        self._audio_mode_btn.setIcon(make_icon("audio", icon_col, 15))
        self._video_mode_btn.setIcon(make_icon("video", icon_col, 15))
        self._browse_dir_btn.setIcon(make_icon("folder_add", icon_col, 14))
        self._open_folder_btn.setIcon(make_icon("folder_open", icon_col, 14))
        self._send_workspace_btn.setIcon(make_icon("send", icon_col, 14))
        self._toggle_log_btn.setIcon(make_icon("log", icon_col, 14))
        self._download_btn.setIcon(make_icon("download", "#F7F8FB", 15))
        self._clear_url_btn.setIcon(make_icon("trash", icon_col, 14))
        for btn in (
            self._audio_mode_btn,
            self._video_mode_btn,
            self._browse_dir_btn,
            self._open_folder_btn,
            self._send_workspace_btn,
            self._toggle_log_btn,
            self._download_btn,
            self._clear_url_btn,
        ):
            btn.setIconSize(QSize(15, 15))

    def _on_toggle_log(self, visible: bool) -> None:
        self._log_container.setVisible(visible)

    def _on_paste_url(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            text = clipboard.text().strip()
            if text:
                self._url_input.setText(text)

    def _on_download_type_changed(self, page_index: int) -> None:
        self._options_stack.setCurrentIndex(page_index)

    def _on_choose_directory(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta de destino",
            str(self._last_output_dir),
        )
        if not chosen:
            return
        self._last_output_dir = Path(chosen)
        self._dir_input.setText(str(self._last_output_dir))
        if self._config_manager is not None:
            self._config_manager.set_download_dir(self._last_output_dir)

    def _on_open_output_folder(self) -> None:
        """abre la carpeta de salida de descargas en el explorador del sistema."""
        target = self._last_downloaded_files[0].parent if self._last_downloaded_files else self._last_output_dir
        if not open_in_file_explorer(target):
            self._status_label.setText("No se pudo abrir la carpeta de salida.")

    def _on_clear_log(self) -> None:
        self._log_view.clear()

    def _append_log(self, level: str, message: str, *, auto_open: bool = False) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._log_view.appendPlainText(f"[{timestamp}] [{level.upper()}] {message}")
        if auto_open and not self._toggle_log_btn.isChecked():
            self._toggle_log_btn.setChecked(True)

    def has_running_task(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def cancel_running_task(self, wait_ms: int = 3000) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(wait_ms)

    def _current_download_type(self) -> str:
        return "audio" if self._options_stack.currentIndex() == 0 else "video"

    def _build_config(self) -> DownloadConfig:
        """recopila la configuracion actual de los controles de descarga."""
        return DownloadConfig(
            url=self._url_input.text().strip(),
            output_dir=self._last_output_dir,
            download_type=self._current_download_type(),
            download_playlist=self._playlist_check.isChecked(),
            audio_format=str(self._audio_format_combo.currentData()),
            embed_metadata=self._embed_metadata_check.isChecked(),
            normalize_audio=self._normalize_audio_check.isChecked(),
            video_format=str(self._video_format_combo.currentData()),
            max_resolution=str(self._video_res_combo.currentData()),
        )

    def _update_controls_state(self) -> None:
        running = self.has_running_task()
        has_url = bool(self._url_input.text().strip())

        self._download_btn.setEnabled((not running) and has_url)
        self._cancel_btn.setEnabled(running)

        self._url_input.setEnabled(not running)
        self._paste_btn.setEnabled(not running)
        self._clear_url_btn.setEnabled(not running)
        self._playlist_check.setEnabled(not running)
        self._audio_mode_btn.setEnabled(not running)
        self._video_mode_btn.setEnabled(not running)
        self._options_stack.setEnabled(not running)
        self._browse_dir_btn.setEnabled(not running)

        has_results = bool(self._last_downloaded_files)
        self._send_workspace_btn.setEnabled((not running) and has_results)
        if has_results:
            target_label = "Audio" if self._last_download_type == "audio" else "Video"
            self._send_workspace_btn.setText(f"Enviar a espacio de trabajo ({target_label})")
        else:
            self._send_workspace_btn.setText("Enviar a espacio de trabajo")

    def _on_download_clicked(self) -> None:
        config = self._build_config()
        if not config.url:
            return

        if self._config_manager is not None:
            self._config_manager.set_download_dir(config.output_dir)

        self._progress_bar.setValue(0)
        self._status_label.setText("Iniciando descarga...")

        # inicia la descarga en un hilo separado para mantener fluida la interfaz
        try:
            self._worker = DownloadWorker(config=config, parent=self)
            self._worker.progress_changed.connect(self._on_worker_progress)
            self._worker.log_message.connect(self._on_worker_log)
            self._worker.download_finished.connect(self._on_worker_finished)
            self._worker.download_failed.connect(self._on_worker_failed)
            self._worker.finished.connect(self._on_worker_cleanup)

            self._update_controls_state()
            self._worker.start()
        except Exception as exc:
            self._worker = None
            self._status_label.setText("Error al iniciar la descarga.")
            self._append_log("ERROR", f"No se pudo iniciar la descarga: {exc}", auto_open=True)
            self._update_controls_state()

    def _on_cancel_clicked(self) -> None:
        if self.has_running_task():
            self._worker.request_cancel()
            self._cancel_btn.setEnabled(False)
            self._status_label.setText("Cancelando descarga...")
            self._append_log("AVISO", "Solicitud de cancelacion enviada.")

    def _on_worker_progress(self, percent: int, status_text: str) -> None:
        self._progress_bar.setValue(max(0, min(100, percent)))
        if status_text:
            self._status_label.setText(status_text)

    def _on_worker_log(self, level: str, message: str) -> None:
        level_map = {
            "info": "INFO",
            "warning": "AVISO",
            "error": "ERROR",
            "success": "OK",
        }
        mapped = level_map.get(level.lower(), level.upper())
        self._append_log(mapped, message, auto_open=(mapped == "ERROR"))

    def _on_worker_finished(self, result: DownloadResult) -> None:
        if result.cancelled:
            self._status_label.setText(result.summary or "Descarga cancelada.")
            self._append_log("AVISO", result.summary or "Descarga cancelada.")
            return

        self._progress_bar.setValue(100)
        self._last_downloaded_files = [p for p in result.downloaded_paths if p.exists()]
        self._last_download_type = result.download_type

        self._downloaded_list.clear()
        for file_path in self._last_downloaded_files:
            item = QListWidgetItem(f"{file_path.name}   ({file_path.parent})")
            item.setToolTip(str(file_path))
            self._downloaded_list.addItem(item)

        count = len(self._last_downloaded_files)
        self._downloaded_badge.setText("1 archivo" if count == 1 else f"{count} archivos")

        summary = result.summary or f"Descarga completada ({count} archivo(s))."
        self._status_label.setText(summary)
        self._append_log("OK", summary)

    def _on_worker_failed(self, error_message: str) -> None:
        self._status_label.setText("Error durante la descarga.")
        self._append_log("ERROR", error_message, auto_open=True)

    def _on_worker_cleanup(self) -> None:
        self._worker = None
        self._update_controls_state()

    def _on_send_to_workspace(self) -> None:
        """envia los archivos descargados a la pestana correspondiente de audio o video."""
        existing = [p for p in self._last_downloaded_files if p.exists()]
        if not existing:
            self._append_log("AVISO", "Los archivos descargados ya no estan disponibles en disco.")
            return
        self.send_to_workspace.emit(self._last_download_type, existing)
