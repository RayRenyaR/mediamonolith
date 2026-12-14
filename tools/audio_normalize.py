"""Herramienta para normalizar el volumen de archivos de audio con el filtro loudnorm."""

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
# importa extensiones de audio y video ya que ffmpeg procesa ambas con -vn
from core.formats import VIDEO_TO_AUDIO_EXTENSIONS


# mapa de codecs de salida compatibles por extension de audio
_CODEC_MAP: dict[str, list[str]] = {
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


class AudioNormalizeTool(BaseTool):
    name = "Normalizar Volumen (loudnorm)"
    description = (
        "Nivela el volumen percibido del audio aplicando el filtro EBU R128 loudnorm de FFmpeg."
    )
    category = ToolCategory.AUDIO
    mode = ToolMode.PER_FILE
    # usa el registro centralizado de audio y video soportado directamente por ffmpeg
    accepted_extensions = VIDEO_TO_AUDIO_EXTENSIONS
    parameters = (
        ParamSpec(
            key="target_lufs",
            label="Sonoridad objetivo (I)",
            param_type=ParamType.SLIDER,
            default=-16,
            min_value=-24,
            max_value=-8,
            step=1,
            suffix=" LUFS",
            description="Nivel integrado objetivo. -16 LUFS es estándar para web/podcasts; -14 LUFS para streaming.",
        ),
        ParamSpec(
            key="true_peak",
            label="Pico real máximo (TP)",
            param_type=ParamType.SLIDER,
            default=-1.5,
            min_value=-3.0,
            max_value=0.0,
            step=0.5,
            suffix=" dBTP",
            description="Límite máximo de pico real para evitar saturación.",
        ),
        ParamSpec(
            key="lra",
            label="Rango dinámico (LRA)",
            param_type=ParamType.SLIDER,
            default=11,
            min_value=1,
            max_value=20,
            step=1,
            suffix=" LU",
            description="Rango de sonoridad objetivo (Loudness Range).",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        target_lufs = float(params.get("target_lufs", -16))
        true_peak = float(params.get("true_peak", -1.5))
        lra = float(params.get("lra", 11))
        filter_expr = f"loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA={lra:.1f}"

        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Normalización cancelada por el usuario."
                return result

            progress_callback(index - 1, total, f"Normalizando ({index}/{total}): {src.name}")
            # normaliza la extension en minusculas y usa mp3 como respaldo para contenedores no directos
            ext = src.suffix.lower()
            out_ext = ext if ext in _CODEC_MAP else ".mp3"
            codec_args = _CODEC_MAP.get(out_ext, ["-c:a", "libmp3lame", "-q:a", "2"])

            try:
                with output_resolver.output_for(src, out_ext, suffix="_norm") as target:
                    args = [
                        "-i",
                        str(src),
                        "-vn",
                        "-af",
                        filter_expr,
                        *codec_args,
                        str(target.work_path),
                    ]
                    run_ffmpeg(args)

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Normalizado ({index}/{total}): {target.final_path.name}",
                )
            except FFmpegNotFoundError:
                raise
            except CancelledError:
                result.cancelled = True
                result.summary = "Normalización cancelada por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Normalización finalizada: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
