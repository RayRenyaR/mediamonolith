"""herramienta para convertir formato y redimensionar archivos de video con ffmpeg."""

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
# importa el conjunto centralizado de formatos de video soportados
from core.formats import VIDEO_EXTENSIONS


# mapa de codecs recomendados por contenedor de video destino
_VIDEO_CODEC_MAP: dict[str, list[str]] = {
    "mp4": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ],
    "mov": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ],
    "mkv": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
    ],
    "webm": [
        "-c:v",
        "libvpx-vp9",
        "-crf",
        "32",
        "-b:v",
        "0",
        "-c:a",
        "libopus",
        "-b:a",
        "128k",
    ],
}


class VideoConvertTool(BaseTool):
    """convierte videos de formato y opcionalmente escala su altura manteniendo proporcion."""

    name = "Convertir / Redimensionar Video"
    description = (
        "Convierte videos a MP4, MKV, WebM o MOV y permite ajustar la resolucion "
        "vertical manteniendo la proporcion con dimensiones pares."
    )
    category = ToolCategory.VIDEO
    mode = ToolMode.PER_FILE
    # acepta todas las extensiones de video definidas en core/formats.py
    accepted_extensions = VIDEO_EXTENSIONS
    parameters = (
        ParamSpec(
            key="format",
            label="Formato de salida",
            param_type=ParamType.DROPDOWN,
            default="mp4",
            options=(
                ("MP4 (.mp4)", "mp4"),
                ("MKV (.mkv)", "mkv"),
                ("WebM (.webm)", "webm"),
                ("MOV (.mov)", "mov"),
            ),
            description="Contenedor de video destino.",
        ),
        ParamSpec(
            key="resolution",
            label="Resolucion vertical",
            param_type=ParamType.DROPDOWN,
            default="original",
            options=(
                ("Original", "original"),
                ("1080p", "1080"),
                ("720p", "720"),
                ("480p", "480"),
                ("360p", "360"),
            ),
            description="Aplica scale=-2:ALTURA para mantener proporcion y ancho par.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        target_format = str(params.get("format", "mp4")).lower().lstrip(".")
        resolution = str(params.get("resolution", "original")).lower().strip()

        codec_args = _VIDEO_CODEC_MAP.get(target_format)
        if codec_args is None:
            raise ValueError(f"Formato de video no soportado: {target_format}")

        # prepara el sufijo descriptivo para el modo misma carpeta en caso de colision
        suffix = f"_{resolution}p" if resolution != "original" else f"_{target_format}"
        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Conversion de video cancelada por el usuario."
                return result

            progress_callback(index - 1, total, f"Convirtiendo video ({index}/{total}): {src.name}")

            try:
                with output_resolver.output_for(
                    src,
                    f".{target_format}",
                    suffix=suffix,
                ) as target:
                    args: list[str] = ["-i", str(src)]

                    # aplica filtro de escala proporcional cuando el usuario elige una altura especifica
                    if resolution != "original":
                        height = int(resolution)
                        args.extend(["-vf", f"scale=-2:{height}"])

                    args.extend(codec_args)
                    args.append(str(target.work_path))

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
                result.summary = "Conversion de video cancelada por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Video procesado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
