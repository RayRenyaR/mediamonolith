"""Herramienta para convertir imágenes WebP, JPG o BMP a formato PNG sin pérdida."""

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
# importa el conjunto centralizado de imagenes y habilita heic/heif si pillow_heif existe
from core.formats import IMAGE_EXTENSIONS, register_pillow_heif

# registra el decodificador heif en pillow de forma silenciosa al cargar la herramienta
register_pillow_heif()


# modos de imagen que se normalizan a rgba antes de guardar en png
_FORCE_RGBA_MODES = frozenset({"CMYK", "P", "PA", "LA", "1", "RGBA"})


def _prepare_for_png(img: Image.Image) -> Image.Image:
    """convierte modos especiales o con transparencia a rgba antes de exportar a png."""
    if img.mode in _FORCE_RGBA_MODES or "transparency" in img.info:
        return img.convert("RGBA")
    if img.mode in ("RGB", "L"):
        return img.copy()
    return img.convert("RGBA")


class ImgToPngTool(BaseTool):
    name = "Convertir a PNG"
    description = (
        "Convierte imágenes WebP, JPG, BMP u otros formatos a PNG preservando la transparencia."
    )
    category = ToolCategory.IMAGE
    mode = ToolMode.PER_FILE
    # acepta todas las extensiones de imagen centralizadas en core/formats.py
    accepted_extensions = IMAGE_EXTENSIONS
    parameters = (
        ParamSpec(
            key="compress_level",
            label="Nivel de compresión PNG",
            param_type=ParamType.SLIDER,
            default=6,
            min_value=0,
            max_value=9,
            step=1,
            description="0 = sin compresión (más rápido), 9 = máxima compresión sin pérdida.",
        ),
        ParamSpec(
            key="optimize",
            label="Optimizar tamaño de archivo",
            param_type=ParamType.CHECKBOX,
            default=True,
            description="Realiza un paso adicional para reducir el tamaño del PNG resultante.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        compress_level = int(params.get("compress_level", 6))
        optimize = bool(params.get("optimize", True))
        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Conversión cancelada por el usuario."
                return result

            progress_callback(index - 1, total, f"Convirtiendo ({index}/{total}): {src.name}")

            try:
                with output_resolver.output_for(src, ".png", suffix="_png") as target:
                    with Image.open(src) as raw_img:
                        # corrige orientacion exif y normaliza modos cmyk, p, la o 1 a rgba limpio
                        img = ImageOps.exif_transpose(raw_img)
                        converted = _prepare_for_png(img)
                        converted.save(
                            target.work_path,
                            format="PNG",
                            compress_level=compress_level,
                            optimize=optimize,
                        )

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Convertido ({index}/{total}): {target.final_path.name}",
                )
            except CancelledError:
                result.cancelled = True
                result.summary = "Conversión cancelada por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Conversión a PNG finalizada: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
