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


def _has_transparency(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA", "PA"):
        return True
    if img.mode == "P" and "transparency" in img.info:
        return True
    return False


class ImgToPngTool(BaseTool):
    name = "Convertir a PNG"
    description = (
        "Convierte imágenes WebP, JPG, BMP u otros formatos a PNG preservando la transparencia."
    )
    category = ToolCategory.IMAGE
    mode = ToolMode.PER_FILE
    accepted_extensions = (".webp", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")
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
                        img = ImageOps.exif_transpose(raw_img)
                        if _has_transparency(img):
                            converted = img.convert("RGBA")
                        elif img.mode in ("RGB", "L"):
                            converted = img.copy()
                        else:
                            converted = img.convert("RGB")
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
