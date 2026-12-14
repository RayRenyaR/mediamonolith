"""Herramienta para convertir audio o extraer audio de video a MP3, WAV u OGG."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.base_tool import (
    BaseTool,
    CancelledError,
    ParamSpec,
    ParamType,
    ProgressCallback,
    ToolCategory,
    ToolMode,
    ToolResult,
)
from core.ffmpeg_runner import FFmpegNotFoundError, run_ffmpeg
from core.file_manager import OutputResolver
# usa el registro centralizado para aceptar cualquier audio o video al extraer pistas
from core.formats import VIDEO_TO_AUDIO_EXTENSIONS


class AudioConvertTool(BaseTool):
    name = "Convertir / Extraer Audio"
    description = (
        "Convierte archivos de audio o extrae la pista de audio de videos a MP3, WAV u OGG. "
        "Si el origen ya es MP3 y el destino es MP3, copia el flujo sin recomprimir."
    )
    category = ToolCategory.AUDIO
    mode = ToolMode.PER_FILE
    # acepta todas las extensiones de audio y video centralizadas en core/formats.py
    accepted_extensions = VIDEO_TO_AUDIO_EXTENSIONS
    parameters = (
        ParamSpec(
            key="format",
            label="Formato de salida",
            param_type=ParamType.DROPDOWN,
            default="mp3",
            options=(
                ("MP3 (.mp3)", "mp3"),
                ("WAV sin compresión (.wav)", "wav"),
                ("OGG Vorbis (.ogg)", "ogg"),
            ),
            description="Formato de audio destino.",
        ),
        ParamSpec(
            key="bitrate",
            label="Tasa de bits (MP3 / OGG)",
            param_type=ParamType.DROPDOWN,
            default="192k",
            options=("128k", "192k", "256k", "320k"),
            description="Calidad aplicada al codificar a MP3 u OGG.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        target_format = str(params.get("format", "mp3")).lower().lstrip(".")
        bitrate = str(params.get("bitrate", "192k"))
        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Conversión cancelada por el usuario."
                return result

            progress_callback(index - 1, total, f"Procesando ({index}/{total}): {src.name}")

            try:
                with output_resolver.output_for(
                    src,
                    f".{target_format}",
                    suffix=f"_{target_format}",
                ) as target:
                    if src.suffix.lower() == ".mp3" and target_format == "mp3":
                        args = ["-i", str(src), "-c", "copy", str(target.work_path)]
                    elif target_format == "mp3":
                        args = [
                            "-i",
                            str(src),
                            "-vn",
                            "-c:a",
                            "libmp3lame",
                            "-b:a",
                            bitrate,
                            str(target.work_path),
                        ]
                    elif target_format == "wav":
                        args = [
                            "-i",
                            str(src),
                            "-vn",
                            "-c:a",
                            "pcm_s16le",
                            str(target.work_path),
                        ]
                    elif target_format == "ogg":
                        args = [
                            "-i",
                            str(src),
                            "-vn",
                            "-c:a",
                            "libvorbis",
                            "-b:a",
                            bitrate,
                            str(target.work_path),
                        ]
                    else:
                        raise ValueError(f"Formato de audio no soportado: {target_format}")

                    run_ffmpeg(args)

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Completado ({index}/{total}): {target.final_path.name}",
                )
            except FFmpegNotFoundError:
                raise
            except CancelledError:
                result.cancelled = True
                result.summary = "Conversión cancelada por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Audio procesado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
