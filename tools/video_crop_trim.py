"""herramienta unificada para recortar area (crop) y rango de tiempo (trim) de video en una sola pasada."""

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


# mapa de codecs de salida compatibles con cada contenedor de video
_VIDEO_CODEC_MAP: dict[str, list[str]] = {
    ".mp4": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ],
    ".mov": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
    ],
    ".mkv": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
    ],
    ".avi": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "192k",
    ],
    ".webm": [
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


def _make_even(value: int) -> int:
    """ajusta una medida a un numero par mayor o igual a 2 para yuv420p."""
    clean = max(2, int(value))
    return clean if clean % 2 == 0 else clean - 1


def parse_optional_timestamp(raw_value: str | float | int | None) -> float | None:
    """convierte una marca de tiempo opcional a segundos o devuelve none si esta vacia."""
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float)):
        secs = float(raw_value)
        if secs < 0:
            raise ValueError("El tiempo no puede ser negativo.")
        return secs

    text = str(raw_value).strip().replace(",", ".")
    if not text:
        return None

    parts = text.split(":")
    try:
        if len(parts) == 1:
            secs = float(parts[0])
        elif len(parts) == 2:
            secs = int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            secs = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        else:
            raise ValueError
    except ValueError as exc:
        raise ValueError(
            f"Formato de tiempo invalido: '{raw_value}'. Usa segundos o mm:ss (ej. 00:15.5)."
        ) from exc

    if secs < 0:
        raise ValueError("El tiempo no puede ser negativo.")
    return secs


class VideoCropTrimTool(BaseTool):
    """combina recorte espacial (crop) y recorte temporal (trim) en una sola pasada de ffmpeg."""

    name = "Recortar Video (Area y Tiempo)"
    description = (
        "Permite recortar un area especifica del fotograma y/o extraer un rango de tiempo "
        "en una sola pasada de ffmpeg. Si no defines recorte mantiene el tamano original; "
        "si dejas inicio y fin vacios mantiene la duracion completa."
    )
    category = ToolCategory.VIDEO
    mode = ToolMode.PER_FILE
    # acepta todas las extensiones de video definidas en core/formats.py
    accepted_extensions = VIDEO_EXTENSIONS
    parameters = (
        ParamSpec(
            key="apply_crop",
            label="Aplicar recorte de area (Crop)",
            param_type=ParamType.CHECKBOX,
            default=False,
            description="Se activa automaticamente al dibujar un recuadro sobre la vista previa.",
        ),
        ParamSpec(
            key="x",
            label="Posicion X",
            param_type=ParamType.INT,
            default=0,
            min_value=0,
            max_value=16384,
            step=1,
            suffix=" px",
            description="Coordenada horizontal inicial en pixeles reales.",
        ),
        ParamSpec(
            key="y",
            label="Posicion Y",
            param_type=ParamType.INT,
            default=0,
            min_value=0,
            max_value=16384,
            step=1,
            suffix=" px",
            description="Coordenada vertical inicial en pixeles reales.",
        ),
        ParamSpec(
            key="w",
            label="Ancho (W)",
            param_type=ParamType.INT,
            default=0,
            min_value=0,
            max_value=16384,
            step=2,
            suffix=" px",
            description="Ancho del recorte en pixeles (0 mantiene el tamano original).",
        ),
        ParamSpec(
            key="h",
            label="Alto (H)",
            param_type=ParamType.INT,
            default=0,
            min_value=0,
            max_value=16384,
            step=2,
            suffix=" px",
            description="Alto del recorte en pixeles (0 mantiene el tamano original).",
        ),
        ParamSpec(
            key="start_time",
            label="Inicio de clip (mm:ss o seg)",
            param_type=ParamType.TEXT,
            default="",
            description="Dejalo vacio para empezar desde el segundo 0.",
        ),
        ParamSpec(
            key="end_time",
            label="Fin de clip (mm:ss o seg)",
            param_type=ParamType.TEXT,
            default="",
            description="Dejalo vacio para conservar hasta el final del video.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        apply_crop = bool(params.get("apply_crop", False))
        crop_x = max(0, int(params.get("x", 0)))
        crop_y = max(0, int(params.get("y", 0)))
        raw_w = int(params.get("w", 0))
        raw_h = int(params.get("h", 0))
        use_crop = apply_crop and raw_w >= 2 and raw_h >= 2

        start_sec = parse_optional_timestamp(params.get("start_time"))
        end_sec = parse_optional_timestamp(params.get("end_time"))
        if end_sec is not None and end_sec <= (start_sec or 0.0):
            raise ValueError("El tiempo de fin debe ser mayor que el tiempo de inicio.")

        use_trim = (start_sec is not None and start_sec > 0.0) or (end_sec is not None)
        if not use_crop and not use_trim:
            raise ValueError(
                "Define un recorte de area o un rango de tiempo antes de ejecutar."
            )

        crop_filter = f"crop={_make_even(raw_w)}:{_make_even(raw_h)}:{crop_x}:{crop_y}" if use_crop else ""
        if use_crop and use_trim:
            suffix = "_crop_clip"
        elif use_crop:
            suffix = "_crop"
        else:
            suffix = "_clip"

        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Procesamiento de video cancelado por el usuario."
                return result

            progress_callback(index - 1, total, f"Recortando video ({index}/{total}): {src.name}")
            # conserva el contenedor si tiene perfil propio o exporta a mp4 para formatos heredados
            ext = src.suffix.lower()
            out_ext = ext if ext in _VIDEO_CODEC_MAP else ".mp4"
            codec_args = _VIDEO_CODEC_MAP[out_ext]

            try:
                with output_resolver.output_for(src, out_ext, suffix=suffix) as target:
                    # construye un unico comando ffmpeg que combina corte temporal y filtro crop
                    args: list[str] = ["-i", str(src)]
                    if start_sec is not None and start_sec > 0.0:
                        args.extend(["-ss", f"{start_sec:.3f}"])
                    if end_sec is not None:
                        args.extend(["-to", f"{end_sec:.3f}"])
                    if crop_filter:
                        args.extend(["-vf", crop_filter])
                    args.extend(codec_args)
                    args.append(str(target.work_path))

                    run_ffmpeg(args)

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Video listo ({index}/{total}): {target.final_path.name}",
                )
            except FFmpegNotFoundError:
                raise
            except CancelledError:
                result.cancelled = True
                result.summary = "Procesamiento de video cancelado por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Video recortado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
