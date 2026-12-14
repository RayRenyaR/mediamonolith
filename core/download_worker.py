"""hilo de ejecucion en segundo plano para descargas multimedia con yt-dlp y ffmpeg."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.util
import os
from pathlib import Path
from threading import Event
import traceback
from typing import Any
import uuid

from PySide6.QtCore import QThread, Signal

from .ffmpeg_runner import FFmpegNotFoundError, find_ffmpeg, run_ffmpeg
# importa el conjunto centralizado de imagenes para filtrar miniaturas en descargas de audio
from .formats import IMAGE_EXTENSIONS_SET


class _DownloadCancelledError(Exception):
    """excepcion interna usada para detener yt-dlp de forma segura al cancelar."""


@dataclass(frozen=True)
class DownloadConfig:
    """configuracion completa de una tarea de descarga."""

    url: str
    output_dir: Path
    download_type: str = "audio"
    download_playlist: bool = False
    audio_format: str = "mp3"
    embed_metadata: bool = True
    normalize_audio: bool = False
    video_format: str = "mp4"
    max_resolution: str = "best"


@dataclass
class DownloadResult:
    """resultado final de una descarga con las rutas generadas en disco."""

    downloaded_paths: list[Path] = field(default_factory=list)
    download_type: str = "audio"
    cancelled: bool = False
    summary: str = ""


class _YtDlpLogger:
    """adaptador de registro para redirigir avisos y errores de yt-dlp a la interfaz."""

    def __init__(self, emit_log) -> None:
        self._emit_log = emit_log

    def debug(self, msg: str) -> None:
        # omite mensajes internos de depuracion para mantener el log limpio
        return

    def info(self, msg: str) -> None:
        clean = msg.strip()
        if clean:
            self._emit_log("info", clean)

    def warning(self, msg: str) -> None:
        clean = msg.strip()
        if clean:
            self._emit_log("warning", clean)

    def error(self, msg: str) -> None:
        clean = msg.strip()
        if clean:
            self._emit_log("error", clean)


def _format_speed(speed_bps: float | None) -> str:
    """formatea la velocidad de descarga en kb/s o mb/s."""
    if not speed_bps or speed_bps <= 0:
        return ""
    mb = speed_bps / (1024 * 1024)
    if mb >= 1.0:
        return f"{mb:.1f} MB/s"
    return f"{speed_bps / 1024:.0f} KB/s"


def _format_eta(eta_seconds: float | None) -> str:
    """formatea el tiempo restante estimado como mm:ss."""
    if eta_seconds is None or eta_seconds < 0:
        return ""
    total = int(eta_seconds)
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def _extract_filepaths_from_info(info: Any) -> list[Path]:
    """extrae recursivamente las rutas finales devueltas por yt-dlp tras extract_info."""
    found: list[Path] = []
    if not isinstance(info, dict):
        return found

    entries = info.get("entries")
    if isinstance(entries, list):
        for entry in entries:
            found.extend(_extract_filepaths_from_info(entry))

    req_downloads = info.get("requested_downloads")
    if isinstance(req_downloads, list):
        for item in req_downloads:
            if isinstance(item, dict) and item.get("filepath"):
                found.append(Path(item["filepath"]))

    if info.get("filepath"):
        found.append(Path(info["filepath"]))
    elif info.get("_filename"):
        found.append(Path(info["_filename"]))

    return found


def _audio_codec_args_for_norm(ext: str) -> list[str]:
    """devuelve argumentos de codificacion ffmpeg adecuados para normalizar cada formato."""
    mapping = {
        ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
        ".wav": ["-c:a", "pcm_s16le"],
        ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
        ".flac": ["-c:a", "flac"],
        ".m4a": ["-c:a", "aac", "-b:a", "192k"],
        ".opus": ["-c:a", "libopus", "-b:a", "192k"],
    }
    return mapping.get(ext.lower(), ["-c:a", "libmp3lame", "-q:a", "2"])


class DownloadWorker(QThread):
    """ejecuta descargas con yt-dlp en un hilo separado y reporta progreso en tiempo real."""

    progress_changed = Signal(int, str)
    log_message = Signal(str, str)
    download_finished = Signal(object)
    download_failed = Signal(str)

    def __init__(self, config: DownloadConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._cancel_event = Event()
        self._collected_paths: list[Path] = []

    def request_cancel(self) -> None:
        """marca la descarga para detenerse en el siguiente hook seguro."""
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def _check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise _DownloadCancelledError("Descarga cancelada por el usuario.")

    def _progress_hook(self, data: dict[str, Any]) -> None:
        """hook conectado a yt-dlp para actualizar progreso, velocidad y cancelacion."""
        self._check_cancelled()
        status = data.get("status")
        info = data.get("info_dict") or {}
        title = str(info.get("title") or Path(str(data.get("filename") or "")).name or "archivo")
        playlist_idx = info.get("playlist_index")
        playlist_total = info.get("n_entries")
        prefix = f"[{playlist_idx}/{playlist_total}] " if playlist_idx and playlist_total else ""

        if status == "downloading":
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            percent = max(0, min(99, int((downloaded / total) * 100))) if total > 0 else 0

            extra_parts: list[str] = []
            speed_str = _format_speed(data.get("speed"))
            eta_str = _format_eta(data.get("eta"))
            if speed_str:
                extra_parts.append(speed_str)
            if eta_str:
                extra_parts.append(f"ETA {eta_str}")
            extra = f" ({' | '.join(extra_parts)})" if extra_parts else ""

            self.progress_changed.emit(percent, f"{prefix}Descargando: {title}{extra}")
        elif status == "finished":
            self.progress_changed.emit(99, f"{prefix}Procesando archivo con ffmpeg: {title}")
            self.log_message.emit("info", f"{prefix}Descarga completada, aplicando postproceso: {title}")

    def _postprocessor_hook(self, data: dict[str, Any]) -> None:
        """registra las rutas finales conforme terminan los postprocesadores de ffmpeg."""
        self._check_cancelled()
        if data.get("status") != "finished":
            return
        info = data.get("info_dict") or {}
        filepath = info.get("filepath")
        if filepath:
            candidate = Path(filepath)
            self._collected_paths.append(candidate)

    def build_ydl_options(self, ffmpeg_dir: str | None = None) -> dict[str, Any]:
        """construye el diccionario de opciones de yt-dlp segun la configuracion activa."""
        cfg = self.config
        outtmpl = str(cfg.output_dir / "%(title).180B.%(ext)s")

        opts: dict[str, Any] = {
            "outtmpl": outtmpl,
            "noplaylist": not cfg.download_playlist,
            "ignoreerrors": cfg.download_playlist,
            "quiet": True,
            "no_warnings": False,
            "nocolor": True,
            "logger": _YtDlpLogger(self.log_message.emit),
            "progress_hooks": [self._progress_hook],
            "postprocessor_hooks": [self._postprocessor_hook],
        }
        if ffmpeg_dir:
            opts["ffmpeg_location"] = ffmpeg_dir

        postprocessors: list[dict[str, Any]] = []

        if cfg.download_type == "audio":
            audio_fmt = cfg.audio_format.lower().lstrip(".")
            opts["format"] = "bestaudio/best"
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": audio_fmt,
                    "preferredquality": "192",
                }
            )
            if cfg.embed_metadata:
                # incrusta etiquetas de metadatos y convierte miniatura a jpg cuando aplica
                postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
                can_embed_thumb = audio_fmt == "mp3" or (
                    audio_fmt == "ogg" and importlib.util.find_spec("mutagen") is not None
                )
                if can_embed_thumb:
                    opts["writethumbnail"] = True
                    postprocessors.append(
                        {
                            "key": "FFmpegThumbnailsConvertor",
                            "format": "jpg",
                        }
                    )
                    postprocessors.append(
                        {
                            "key": "EmbedThumbnail",
                            "already_have_thumbnail": False,
                        }
                    )
                elif audio_fmt == "wav":
                    self.log_message.emit(
                        "info",
                        "El formato WAV no admite portadas incrustadas; se conservaran los metadatos.",
                    )
                elif audio_fmt == "ogg":
                    self.log_message.emit(
                        "warning",
                        "Para incrustar portadas en OGG se requiere 'mutagen'; se incrustaran los metadatos.",
                    )
        else:
            video_fmt = cfg.video_format.lower().lstrip(".")
            res = cfg.max_resolution.lower().strip()
            if res == "best":
                opts["format"] = "bestvideo+bestaudio/best"
            else:
                opts["format"] = f"bestvideo[height<={res}]+bestaudio/best[height<={res}]/best"

            opts["merge_output_format"] = video_fmt
            postprocessors.append(
                {
                    "key": "FFmpegVideoRemuxer",
                    "preferedformat": video_fmt,
                }
            )

        if postprocessors:
            opts["postprocessors"] = postprocessors
        return opts

    def _deduplicate_final_files(self, candidates: list[Path]) -> list[Path]:
        """filtra archivos finales validos en disco eliminando duplicados y miniaturas sueltas."""
        expected_ext = (
            f".{self.config.audio_format.lower().lstrip('.')}"
            if self.config.download_type == "audio"
            else f".{self.config.video_format.lower().lstrip('.')}"
        )
        seen: set[Path] = set()
        valid: list[Path] = []
        fallback: list[Path] = []

        for raw in candidates:
            path = raw
            if not path.exists():
                # si un postprocesador cambio la extension, comprueba la extension esperada
                alt = path.with_suffix(expected_ext)
                if alt.exists():
                    path = alt
                else:
                    continue
            if not path.is_file():
                continue
            # descarta miniaturas de imagen cuando la descarga solicitada es solo audio
            if path.suffix.lower() in IMAGE_EXTENSIONS_SET and self.config.download_type == "audio":
                continue
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            if resolved in seen:
                continue
            seen.add(resolved)
            if path.suffix.lower() == expected_ext:
                valid.append(path)
            else:
                fallback.append(path)

        return valid if valid else fallback

    def _normalize_downloaded_audio(self, files: list[Path]) -> None:
        """aplica loudnorm con ffmpeg a cada audio descargado usando reemplazo atomico."""
        total = len(files)
        filter_expr = "loudnorm=I=-16.0:TP=-1.5:LRA=11.0"

        for idx, file_path in enumerate(files, start=1):
            self._check_cancelled()
            percent = max(0, min(99, int(((idx - 1) / max(1, total)) * 100)))
            self.progress_changed.emit(
                percent,
                f"Normalizando volumen ({idx}/{total}): {file_path.name}",
            )
            self.log_message.emit(
                "info",
                f"Aplicando loudnorm ({idx}/{total}): {file_path.name}",
            )

            ext = file_path.suffix.lower()
            token = uuid.uuid4().hex[:8]
            temp_path = file_path.parent / f".{file_path.stem}.__norm_{token}__{ext}"
            codec_args = _audio_codec_args_for_norm(ext)

            try:
                if ext == ".mp3":
                    # conserva portada incrustada y metadatos al normalizar mp3
                    args = [
                        "-i",
                        str(file_path),
                        "-map",
                        "0:a",
                        "-map",
                        "0:v?",
                        "-af",
                        filter_expr,
                        *codec_args,
                        "-c:v",
                        "copy",
                        "-map_metadata",
                        "0",
                        str(temp_path),
                    ]
                else:
                    args = [
                        "-i",
                        str(file_path),
                        "-vn",
                        "-af",
                        filter_expr,
                        *codec_args,
                        "-map_metadata",
                        "0",
                        str(temp_path),
                    ]
                run_ffmpeg(args)
                os.replace(temp_path, file_path)
            finally:
                if temp_path.exists():
                    try:
                        temp_path.unlink()
                    except OSError:
                        pass

    def run(self) -> None:
        try:
            url = self.config.url.strip()
            if not url:
                self.download_failed.emit("Ingresa una URL valida para iniciar la descarga.")
                return

            try:
                import yt_dlp
            except ImportError:
                self.download_failed.emit(
                    "No se encontro 'yt-dlp'. Instala las dependencias con pip install -r requirements.txt."
                )
                return

            # verifica ffmpeg en el path antes de comenzar la descarga
            ffmpeg_bin = find_ffmpeg()
            ffmpeg_dir = str(Path(ffmpeg_bin).parent)

            self.config.output_dir.mkdir(parents=True, exist_ok=True)
            self._collected_paths.clear()

            mode_label = (
                f"Audio ({self.config.audio_format.upper()})"
                if self.config.download_type == "audio"
                else f"Video ({self.config.video_format.upper()}, {self.config.max_resolution})"
            )
            self.log_message.emit(
                "info",
                f"Iniciando descarga [{mode_label}] en {self.config.output_dir}",
            )
            self.progress_changed.emit(0, "Consultando informacion del enlace...")

            ydl_opts = self.build_ydl_options(ffmpeg_dir=ffmpeg_dir)
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)

            self._check_cancelled()

            # combina rutas capturadas en hooks con las devueltas por extract_info
            extracted_paths = _extract_filepaths_from_info(info)
            final_files = self._deduplicate_final_files(self._collected_paths + extracted_paths)

            if self.config.download_type == "audio" and self.config.normalize_audio and final_files:
                self._normalize_downloaded_audio(final_files)

            self.progress_changed.emit(100, "Descarga finalizada.")
            summary = (
                f"Descarga completada: {len(final_files)} archivo(s) guardado(s)."
                if final_files
                else "Descarga finalizada."
            )
            self.download_finished.emit(
                DownloadResult(
                    downloaded_paths=final_files,
                    download_type=self.config.download_type,
                    cancelled=False,
                    summary=summary,
                )
            )
        except _DownloadCancelledError:
            self.download_finished.emit(
                DownloadResult(
                    downloaded_paths=[],
                    download_type=self.config.download_type,
                    cancelled=True,
                    summary="Descarga cancelada por el usuario.",
                )
            )
        except FFmpegNotFoundError as exc:
            self.download_failed.emit(str(exc))
        except Exception as exc:
            detail = traceback.format_exc().strip().splitlines()[-1]
            self.download_failed.emit(f"Error durante la descarga: {exc} ({detail})")
