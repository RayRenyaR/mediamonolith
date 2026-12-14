"""Herramienta en modo lote para unir una secuencia de imágenes en un GIF o WebP animado."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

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
from core.file_manager import OutputResolver
# importa extensiones centralizadas de imagen y habilita soporte opcional pillow_heif
from core.formats import IMAGE_EXTENSIONS, register_pillow_heif

register_pillow_heif()


def _rgba_to_gif_frame(frame: Image.Image, *, reserve_transparency: bool) -> Image.Image:
    """Convierte un frame RGBA a imagen paletizada con manejo consistente de transparencia."""
    if reserve_transparency:
        alpha = frame.getchannel("A")
        rgb = frame.convert("RGB")
        quantized = rgb.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
        mask = Image.eval(alpha, lambda a: 255 if a < 128 else 0)
        quantized.paste(255, mask)
        quantized.info["transparency"] = 255
        return quantized
    return frame.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT)


def _derive_output_name(raw_name: str, input_paths: list[Path]) -> str:
    """Devuelve un nombre base válido; si está vacío usa el primer archivo o carpeta."""
    cleaned = raw_name.strip()
    if cleaned:
        return cleaned
    if input_paths:
        first = input_paths[0]
        if first.stem:
            return f"{first.stem}_anim"
        if first.parent.name:
            return f"{first.parent.name}_anim"
    return "animacion"


def _normalize_canvas(frames: list[Image.Image]) -> list[Image.Image]:
    """Centra los frames en un lienzo común transparente si tienen tamaños distintos."""
    if not frames:
        return frames
    first_size = frames[0].size
    if all(frame.size == first_size for frame in frames):
        return frames

    max_w = max(frame.width for frame in frames)
    max_h = max(frame.height for frame in frames)
    normalized: list[Image.Image] = []
    for frame in frames:
        if frame.size == (max_w, max_h):
            normalized.append(frame)
        else:
            canvas = Image.new("RGBA", (max_w, max_h), (0, 0, 0, 0))
            offset = ((max_w - frame.width) // 2, (max_h - frame.height) // 2)
            canvas.paste(frame, offset, frame)
            normalized.append(canvas)
    return normalized


class ImgToAnimTool(BaseTool):
    name = "Secuencia a GIF / WebP Animado"
    description = (
        "Combina todas las imágenes de la lista en su orden actual para crear "
        "un archivo WebP animado o GIF."
    )
    category = ToolCategory.IMAGE
    mode = ToolMode.BATCH
    # acepta todas las extensiones de imagen definidas en core/formats.py
    accepted_extensions = IMAGE_EXTENSIONS
    parameters = (
        ParamSpec(
            key="format",
            label="Formato de salida",
            param_type=ParamType.DROPDOWN,
            default="webp",
            options=(
                ("WebP animado (.webp)", "webp"),
                ("GIF animado (.gif)", "gif"),
            ),
            description="Formato del archivo animado resultante.",
        ),
        ParamSpec(
            key="fps",
            label="Velocidad (FPS)",
            param_type=ParamType.SLIDER,
            default=12,
            min_value=1,
            max_value=60,
            step=1,
            suffix=" FPS",
            description="Cuadros por segundo de la animación.",
        ),
        ParamSpec(
            key="loop_forever",
            label="Bucle infinito",
            param_type=ParamType.CHECKBOX,
            default=True,
            description="Si se desactiva, la animación se reproduce una sola vez.",
        ),
        ParamSpec(
            key="quality",
            label="Calidad (WebP)",
            param_type=ParamType.SLIDER,
            default=85,
            min_value=1,
            max_value=100,
            step=1,
            suffix="%",
            description="Calidad de compresión aplicada al exportar en formato WebP.",
        ),
        ParamSpec(
            key="output_name",
            label="Nombre del archivo",
            param_type=ParamType.TEXT,
            default="animacion",
            description="Nombre base sin extensión para el archivo de salida.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        out_format = str(params.get("format", "webp")).lower().lstrip(".")
        fps = max(1, int(params.get("fps", 12)))
        loop_forever = bool(params.get("loop_forever", True))
        quality = max(1, min(100, int(params.get("quality", 85))))
        output_name = _derive_output_name(str(params.get("output_name", "")), input_paths)

        duration_ms = max(10, round(1000 / fps))
        loop_value = 0 if loop_forever else 1

        total_steps = len(input_paths) + 1
        result = ToolResult()
        frames: list[Image.Image] = []

        for index, src in enumerate(input_paths, start=1):
            output_resolver.check_cancelled()
            progress_callback(
                index - 1,
                total_steps,
                f"Cargando cuadro ({index}/{len(input_paths)}): {src.name}",
            )
            try:
                with Image.open(src) as raw_img:
                    frames.append(ImageOps.exif_transpose(raw_img).convert("RGBA"))
            except Exception as exc:
                result.failed.append((src.name, f"No se pudo leer el cuadro: {exc}"))
                return result

        if not frames:
            result.failed.append(("lote", "No hay imágenes válidas para generar la animación."))
            return result

        output_resolver.check_cancelled()
        frames = _normalize_canvas(frames)
        has_transparency = any(
            frame.getchannel("A").getextrema()[0] < 255 for frame in frames
        )

        progress_callback(
            len(input_paths),
            total_steps,
            f"Generando {out_format.upper()} con {len(frames)} cuadro(s) a {fps} FPS...",
        )

        try:
            with output_resolver.batch_output(
                input_paths,
                base_name=output_name,
                target_extension=f".{out_format}",
                suffix="_anim",
            ) as target:
                if out_format == "webp":
                    webp_frames = (
                        frames if has_transparency else [f.convert("RGB") for f in frames]
                    )
                    first, rest = webp_frames[0], webp_frames[1:]
                    save_kwargs: dict[str, Any] = {
                        "format": "WEBP",
                        "save_all": True,
                        "append_images": rest,
                        "duration": duration_ms,
                        "loop": loop_value,
                        "quality": quality,
                        "method": 4,
                    }
                    if has_transparency:
                        save_kwargs["background"] = (0, 0, 0, 0)
                    first.save(target.work_path, **save_kwargs)
                elif out_format == "gif":
                    gif_frames = [
                        _rgba_to_gif_frame(frame, reserve_transparency=has_transparency)
                        for frame in frames
                    ]
                    first, rest = gif_frames[0], gif_frames[1:]
                    save_kwargs = {
                        "format": "GIF",
                        "save_all": True,
                        "append_images": rest,
                        "duration": duration_ms,
                        "loop": loop_value,
                        "disposal": 2,
                    }
                    if has_transparency:
                        save_kwargs["transparency"] = 255
                    first.save(target.work_path, **save_kwargs)
                else:
                    raise ValueError(f"Formato de animación no soportado: {out_format}")

            result.succeeded.append(target.final_path)
            progress_callback(
                total_steps,
                total_steps,
                f"Animación guardada en: {target.final_path}",
            )
            result.summary = (
                f"Animación {out_format.upper()} generada con {len(frames)} cuadro(s) "
                f"({fps} FPS): {target.final_path.name}"
            )
        except CancelledError:
            result.cancelled = True
            result.summary = "Generación cancelada por el usuario."
        except Exception as exc:
            result.failed.append((output_name, str(exc)))
            result.summary = f"Error al generar la animación: {exc}"

        return result
