"""extraccion asincrona y cache de miniaturas y metadatos multimedia."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap

# habilita lectura opcional de imagenes heic/heif en miniaturas y vista previa
from core.formats import register_pillow_heif

register_pillow_heif()


# tamano estandar de miniatura para las filas de la lista visual
THUMB_WIDTH = 64
THUMB_HEIGHT = 48
# lado maximo de la imagen cargada para la vista previa grande
PREVIEW_MAX_SIDE = 960


@dataclass
class MediaInfo:
    """datos multimedia y miniaturas cacheadas de un archivo."""

    path: Path
    media_kind: str
    file_size: int = 0
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    bitrate: int | None = None
    sample_rate: int | None = None
    channels: int | None = None
    codec: str = ""
    format_label: str = ""
    thumb_image: QImage | None = None
    preview_image: QImage | None = None
    error: str = ""


def format_file_size(num_bytes: int) -> str:
    """convierte bytes a una cadena legible en kb, mb o gb."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    kb = num_bytes / 1024.0
    if kb < 1024:
        return f"{kb:.1f} KB"
    mb = kb / 1024.0
    if mb < 1024:
        return f"{mb:.1f} MB"
    gb = mb / 1024.0
    return f"{gb:.2f} GB"


def format_duration(seconds: float | None) -> str:
    """formatea segundos como mm:ss o hh:mm:ss."""
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_timestamp_precise(seconds: float | None) -> str:
    """formatea segundos con decimas como mm:ss.d o hh:mm:ss.d para recortes precisos."""
    if seconds is None or seconds < 0:
        return "00:00.0"
    whole = int(seconds)
    tenths = int(round((seconds - whole) * 10))
    if tenths >= 10:
        whole += 1
        tenths = 0
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{tenths}"
    return f"{minutes:02d}:{secs:02d}.{tenths}"


def format_bitrate(bits_per_sec: int | None) -> str:
    """convierte bitrate en bits por segundo a kbps."""
    if not bits_per_sec or bits_per_sec <= 0:
        return "--"
    return f"{round(bits_per_sec / 1000)} kbps"


def _subprocess_flags() -> dict[str, object]:
    """evita que aparezcan ventanas negras de consola en windows."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _pil_to_qimage(img: Image.Image) -> QImage:
    """convierte una imagen pillow rgba en un qimage seguro para hilos."""
    rgba = img.convert("RGBA")
    raw_bytes = rgba.tobytes("raw", "RGBA")
    qimg = QImage(
        raw_bytes,
        rgba.width,
        rgba.height,
        rgba.width * 4,
        QImage.Format.Format_RGBA8888,
    )
    # copia la memoria para desvincularla del buffer temporal de bytes
    return qimg.copy()


def _fit_thumb_image(source: QImage) -> QImage:
    """escala un qimage y lo centra en un lienzo uniforme para la lista."""
    canvas = QImage(THUMB_WIDTH, THUMB_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(QColor("#14171D"))
    if source.isNull():
        return canvas

    scaled = source.scaled(
        THUMB_WIDTH - 2,
        THUMB_HEIGHT - 2,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    x_pos = (THUMB_WIDTH - scaled.width()) // 2
    y_pos = (THUMB_HEIGHT - scaled.height()) // 2

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(x_pos, y_pos, scaled)
    painter.setPen(QColor("#2F3543"))
    painter.drawRect(0, 0, THUMB_WIDTH - 1, THUMB_HEIGHT - 1)
    painter.end()
    return canvas


def build_placeholder_thumb(media_kind: str, ext_label: str = "") -> QPixmap:
    """dibuja una miniatura vectorial sobria mientras carga o para archivos de audio."""
    pixmap = QPixmap(THUMB_WIDTH, THUMB_HEIGHT)
    pixmap.fill(QColor("#171A21"))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # dibuja borde sutil de la tarjeta de miniatura
    painter.setPen(QColor("#313746"))
    painter.drawRoundedRect(1, 1, THUMB_WIDTH - 2, THUMB_HEIGHT - 2, 4, 4)

    if media_kind == "audio":
        # dibuja barras minimalistas de onda sonora para identificar audio
        bar_heights = (10, 20, 28, 16, 24, 12)
        bar_w = 4
        gap = 3
        total_w = len(bar_heights) * bar_w + (len(bar_heights) - 1) * gap
        start_x = (THUMB_WIDTH - total_w) // 2
        center_y = THUMB_HEIGHT // 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#5B7EB3"))
        for idx, bh in enumerate(bar_heights):
            bx = start_x + idx * (bar_w + gap)
            by = center_y - bh // 2
            painter.drawRoundedRect(bx, by, bar_w, bh, 2, 2)
    elif media_kind == "video":
        # dibuja marco de fotograma y triangulo de reproduccion sobrio
        painter.setPen(QPen(QColor("#6B768B"), 1.5))
        painter.drawRoundedRect(14, 10, 36, 28, 3, 3)
        painter.setBrush(QColor("#8E9BB2"))
        painter.setPen(Qt.PenStyle.NoPen)
        from PySide6.QtCore import QPoint

        triangle = [QPoint(28, 18), QPoint(28, 30), QPoint(39, 24)]
        painter.drawPolygon(triangle)
    else:
        # dibuja texto de extension limpio como respaldo para imagenes
        painter.setPen(QColor("#8892A6"))
        label = (ext_label or "IMG").upper()[:5]
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, label)

    painter.end()
    return pixmap


def _run_ffprobe(path: Path) -> dict:
    """consulta metadatos de video o audio usando ffprobe en formato json."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return {}
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            **_subprocess_flags(),
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return {}
        return json.loads(completed.stdout)
    except Exception:
        return {}


def extract_video_frame_at(path: Path, seconds: float = 0.0) -> QImage | None:
    """extrae un fotograma del video en un segundo especifico en memoria usando ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    safe_sec = max(0.0, float(seconds))
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
    ]
    # usa busqueda rapida antes de -i cuando el tiempo es mayor a cero
    if safe_sec > 0.0:
        cmd.extend(["-ss", f"{safe_sec:.3f}"])
    cmd.extend(
        [
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={PREVIEW_MAX_SIDE}:-2:force_original_aspect_ratio=decrease",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "pipe:1",
        ]
    )
    try:
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            **_subprocess_flags(),
        )
        if completed.returncode != 0 or not completed.stdout:
            return None
        qimg = QImage()
        if qimg.loadFromData(completed.stdout, "PNG") and not qimg.isNull():
            return qimg
        return None
    except Exception:
        return None


def _extract_video_first_frame(path: Path) -> QImage | None:
    """extrae el primer frame del video en memoria usando ffmpeg sin archivos temporales."""
    return extract_video_frame_at(path, 0.0)


def probe_media_file(path: Path, media_kind: str) -> MediaInfo:
    """inspecciona un archivo segun su tipo y construye su miniatura y vista previa."""
    ext_label = path.suffix.lstrip(".").upper() or "FILE"
    try:
        file_size = path.stat().st_size
    except OSError:
        file_size = 0

    info = MediaInfo(
        path=path,
        media_kind=media_kind,
        file_size=file_size,
        format_label=ext_label,
    )

    if media_kind == "image":
        try:
            with Image.open(path) as raw_img:
                # aplica orientacion exif para evitar imagenes rotadas
                img = ImageOps.exif_transpose(raw_img)
                info.width, info.height = img.size
                info.format_label = (raw_img.format or ext_label).upper()

                # convierte modos especiales a rgba antes de escalar para evitar fallos en lanczos
                preview_copy = img.convert("RGBA")
                preview_copy.thumbnail(
                    (PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE),
                    Image.Resampling.LANCZOS,
                )
                preview_qimg = _pil_to_qimage(preview_copy)
                info.preview_image = preview_qimg
                info.thumb_image = _fit_thumb_image(preview_qimg)
        except Exception as exc:
            info.error = str(exc)
        return info

    # para video y audio consulta metadatos con ffprobe
    probe_data = _run_ffprobe(path)
    fmt = probe_data.get("format", {}) if isinstance(probe_data, dict) else {}
    streams = probe_data.get("streams", []) if isinstance(probe_data, dict) else []

    raw_duration = fmt.get("duration")
    if raw_duration is not None:
        try:
            info.duration = float(raw_duration)
        except (TypeError, ValueError):
            pass

    raw_bitrate = fmt.get("bit_rate")
    if raw_bitrate is not None:
        try:
            info.bitrate = int(float(raw_bitrate))
        except (TypeError, ValueError):
            pass

    if media_kind == "video":
        video_stream = next(
            (s for s in streams if s.get("codec_type") == "video"),
            None,
        )
        if video_stream:
            info.width = video_stream.get("width")
            info.height = video_stream.get("height")
            info.codec = str(video_stream.get("codec_name", "")).upper()
            if info.duration is None and video_stream.get("duration"):
                try:
                    info.duration = float(video_stream["duration"])
                except (TypeError, ValueError):
                    pass

        frame_img = _extract_video_first_frame(path)
        if frame_img is not None:
            info.preview_image = frame_img
            info.thumb_image = _fit_thumb_image(frame_img)
            if info.width is None or info.height is None:
                info.width = frame_img.width()
                info.height = frame_img.height()
        return info

    # metadatos especificos de pistas de audio
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )
    if audio_stream:
        info.codec = str(audio_stream.get("codec_name", "")).upper()
        if info.bitrate is None and audio_stream.get("bit_rate"):
            try:
                info.bitrate = int(float(audio_stream["bit_rate"]))
            except (TypeError, ValueError):
                pass
        if audio_stream.get("sample_rate"):
            try:
                info.sample_rate = int(audio_stream["sample_rate"])
            except (TypeError, ValueError):
                pass
        if audio_stream.get("channels"):
            try:
                info.channels = int(audio_stream["channels"])
            except (TypeError, ValueError):
                pass
        if info.duration is None and audio_stream.get("duration"):
            try:
                info.duration = float(audio_stream["duration"])
            except (TypeError, ValueError):
                pass
    return info


class _ProbeSignals(QObject):
    """senales emitidas al terminar la inspeccion en segundo plano."""

    finished = Signal(str, object)


class _ProbeTask(QRunnable):
    """tarea ligera ejecutada en qthreadpool para no bloquear la interfaz."""

    def __init__(self, cache_key: str, path: Path, media_kind: str) -> None:
        super().__init__()
        self.cache_key = cache_key
        self.path = path
        self.media_kind = media_kind
        self.signals = _ProbeSignals()

    def run(self) -> None:
        info = probe_media_file(self.path, self.media_kind)
        self.signals.finished.emit(self.cache_key, info)


class _FrameSignals(QObject):
    """senales emitidas al extraer un fotograma en un instante especifico."""

    finished = Signal(str, float, object)


class _FrameTask(QRunnable):
    """tarea ligera en segundo plano para obtener un fotograma de video en el segundo pedido."""

    def __init__(self, path: Path, seconds: float) -> None:
        super().__init__()
        self.path = path
        self.seconds = seconds
        self.signals = _FrameSignals()

    def run(self) -> None:
        frame = extract_video_frame_at(self.path, self.seconds)
        self.signals.finished.emit(str(self.path), self.seconds, frame)


class MediaProbeService(QObject):
    """servicio con cache en memoria que coordina la carga asincrona de miniaturas."""

    info_ready = Signal(str, object)
    frame_ready = Signal(str, float, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache: dict[str, MediaInfo] = {}
        self._pending: set[str] = set()
        # pool dedicado con pocos hilos para evitar saturar disco o cpu con ffmpeg
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)

    @staticmethod
    def _make_cache_key(path: Path, media_kind: str) -> str:
        try:
            st = path.stat()
            return f"{media_kind}|{path.resolve()}|{st.st_mtime_ns}|{st.st_size}"
        except OSError:
            return f"{media_kind}|{path}"

    def get_cached(self, path: Path, media_kind: str) -> MediaInfo | None:
        """devuelve la informacion en cache si ya fue procesada antes."""
        key = self._make_cache_key(path, media_kind)
        return self._cache.get(key)

    def request_info(self, path: Path, media_kind: str) -> MediaInfo | None:
        """devuelve el dato en cache o encola la extraccion en segundo plano."""
        key = self._make_cache_key(path, media_kind)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        if key in self._pending:
            return None

        self._pending.add(key)
        task = _ProbeTask(key, path, media_kind)
        task.signals.finished.connect(self._on_task_finished)
        self._pool.start(task)
        return None

    def _on_task_finished(self, cache_key: str, info: MediaInfo) -> None:
        self._pending.discard(cache_key)
        self._cache[cache_key] = info
        self.info_ready.emit(str(info.path), info)

    def request_video_frame(self, path: Path, seconds: float) -> None:
        """encola la extraccion de un fotograma de video en el segundo indicado."""
        task = _FrameTask(path, max(0.0, float(seconds)))
        task.signals.finished.connect(self._on_frame_finished)
        self._pool.start(task)

    def _on_frame_finished(self, path_str: str, seconds: float, frame_img: object) -> None:
        self.frame_ready.emit(path_str, seconds, frame_img)

    def wait_all(self, timeout_ms: int = 2000) -> None:
        """espera brevemente al cierre para finalizar tareas pendientes."""
        self._pool.waitForDone(timeout_ms)
