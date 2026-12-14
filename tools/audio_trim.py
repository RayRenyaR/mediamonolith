"""herramienta para extraer un clip de audio entre un tiempo de inicio y fin con ffmpeg."""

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
# importa extensiones de audio y video ya que ffmpeg recorta la pista de audio directo con -vn
from core.formats import VIDEO_TO_AUDIO_EXTENSIONS


# mapa de codecs de audio por extension para cortes precisos sin desfase
_AUDIO_CODEC_MAP: dict[str, list[str]] = {
    ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    ".wav": ["-c:a", "pcm_s16le"],
    ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    ".oga": ["-c:a", "libvorbis", "-q:a", "6"],
    ".flac": ["-c:a", "flac"],
    ".aac": ["-c:a", "aac", "-b:a", "192k"],
    ".m4a": ["-c:a", "aac", "-b:a", "192k"],
    ".opus": ["-c:a", "libopus", "-b:a", "192k"],
    ".weba": ["-c:a", "libopus", "-b:a", "192k"],
    ".mka": ["-c:a", "libopus", "-b:a", "192k"],
    ".aiff": ["-c:a", "pcm_s16be"],
    ".aif": ["-c:a", "pcm_s16be"],
    ".ac3": ["-c:a", "ac3", "-b:a", "192k"],
}


def parse_timestamp(raw_value: str | float | int) -> float:
    """convierte segundos o cadenas mm:ss / hh:mm:ss a segundos flotantes."""
    if isinstance(raw_value, (int, float)):
        secs = float(raw_value)
        if secs < 0:
            raise ValueError("El tiempo no puede ser negativo.")
        return secs

    text = str(raw_value).strip().replace(",", ".")
    if not text:
        raise ValueError("El tiempo no puede estar vacio.")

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
            f"Formato de tiempo invalido: '{raw_value}'. Usa segundos o mm:ss (ej. 01:15.5)."
        ) from exc

    if secs < 0:
        raise ValueError("El tiempo no puede ser negativo.")
    return secs


class AudioTrimTool(BaseTool):
    """recorta un segmento de audio usando los parametros -ss y -to de ffmpeg."""

    name = "Recortar Clip de Audio"
    description = (
        "Extrae un segmento de audio entre el tiempo de inicio y el tiempo de fin. "
        "Puedes marcar ambos puntos escuchando el reproductor en la vista previa."
    )
    category = ToolCategory.AUDIO
    mode = ToolMode.PER_FILE
    # usa el registro centralizado de audio y video para recortar pistas con ffmpeg
    accepted_extensions = VIDEO_TO_AUDIO_EXTENSIONS
    parameters = (
        ParamSpec(
            key="start_time",
            label="Tiempo de inicio (mm:ss o seg)",
            param_type=ParamType.TEXT,
            default="00:00.0",
            description="Punto inicial del clip en segundos o formato mm:ss.",
        ),
        ParamSpec(
            key="end_time",
            label="Tiempo de fin (mm:ss o seg)",
            param_type=ParamType.TEXT,
            default="00:10.0",
            description="Punto final del clip en segundos o formato mm:ss (debe ser mayor al inicio).",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        start_sec = parse_timestamp(params.get("start_time", "00:00.0"))
        end_sec = parse_timestamp(params.get("end_time", "00:10.0"))
        if end_sec <= start_sec:
            raise ValueError("El tiempo de fin debe ser mayor que el tiempo de inicio.")

        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Recorte de audio cancelado por el usuario."
                return result

            progress_callback(index - 1, total, f"Recortando audio ({index}/{total}): {src.name}")
            # normaliza la extension en minusculas y exporta en mp3 si el contenedor no admite codificacion directa
            ext = src.suffix.lower()
            out_ext = ext if ext in _AUDIO_CODEC_MAP else ".mp3"
            codec_args = _AUDIO_CODEC_MAP.get(out_ext, ["-c:a", "libmp3lame", "-q:a", "2"])

            try:
                with output_resolver.output_for(src, out_ext, suffix="_clip") as target:
                    # coloca -ss y -to despues de -i para obtener un corte exacto al milisegundo
                    args = [
                        "-i",
                        str(src),
                        "-ss",
                        f"{start_sec:.3f}",
                        "-to",
                        f"{end_sec:.3f}",
                        "-vn",
                        *codec_args,
                        "-map_metadata",
                        "0",
                        str(target.work_path),
                    ]
                    run_ffmpeg(args)

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Clip generado ({index}/{total}): {target.final_path.name}",
                )
            except FFmpegNotFoundError:
                raise
            except CancelledError:
                result.cancelled = True
                result.summary = "Recorte de audio cancelado por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Recorte de audio finalizado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
