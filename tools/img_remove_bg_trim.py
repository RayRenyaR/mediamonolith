"""Herramienta para eliminar un color sólido de fondo con tolerancia y recortar bordes transparentes."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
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

_MAX_RGB_DISTANCE = math.sqrt(255.0**2 * 3.0)


def _parse_hex_color(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Color hexadecimal inválido: '{hex_color}'. Usa el formato #RRGGBB.")
    try:
        r = int(cleaned[0:2], 16)
        g = int(cleaned[2:4], 16)
        b = int(cleaned[4:6], 16)
    except ValueError as exc:
        raise ValueError(f"Color hexadecimal inválido: '{hex_color}'.") from exc
    return r, g, b


class ImgRemoveBgTrimTool(BaseTool):
    name = "Quitar Fondo y Auto-Recorte"
    description = (
        "Vuelve transparente un color sólido de fondo según la tolerancia elegida "
        "y recorta automáticamente los márgenes transparentes con getbbox()."
    )
    category = ToolCategory.IMAGE
    mode = ToolMode.PER_FILE
    # acepta todas las extensiones de imagen definidas en core/formats.py
    accepted_extensions = IMAGE_EXTENSIONS
    parameters = (
        ParamSpec(
            key="bg_color",
            label="Color de fondo",
            param_type=ParamType.COLOR,
            default="#FFFFFF",
            description="Color sólido que se volverá transparente (por defecto blanco #FFFFFF).",
        ),
        ParamSpec(
            key="tolerance",
            label="Tolerancia",
            param_type=ParamType.SLIDER,
            default=15,
            min_value=0,
            max_value=100,
            step=1,
            suffix="%",
            description="Distancia máxima en RGB respecto al color de fondo (0 = exacto, 100 = máximo).",
        ),
        ParamSpec(
            key="auto_trim",
            label="Recortar bordes transparentes (auto-trim)",
            param_type=ParamType.CHECKBOX,
            default=True,
            description="Ajusta el lienzo al área visible usando Image.getbbox().",
        ),
        ParamSpec(
            key="padding",
            label="Margen adicional tras recorte",
            param_type=ParamType.SLIDER,
            default=0,
            min_value=0,
            max_value=64,
            step=1,
            suffix=" px",
            description="Espacio transparente opcional alrededor de la imagen recortada.",
        ),
    )

    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        bg_hex = str(params.get("bg_color", "#FFFFFF"))
        target_rgb = np.array(_parse_hex_color(bg_hex), dtype=np.float32)
        tolerance = max(0.0, min(100.0, float(params.get("tolerance", 15))))
        max_distance = (tolerance / 100.0) * _MAX_RGB_DISTANCE
        auto_trim = bool(params.get("auto_trim", True))
        padding = max(0, int(params.get("padding", 0)))

        total = len(input_paths)
        result = ToolResult()

        for index, src in enumerate(input_paths, start=1):
            try:
                output_resolver.check_cancelled()
            except CancelledError:
                result.cancelled = True
                result.summary = "Proceso cancelado por el usuario."
                return result

            progress_callback(index - 1, total, f"Procesando ({index}/{total}): {src.name}")

            try:
                with output_resolver.output_for(src, ".png", suffix="_nobg") as target:
                    with Image.open(src) as raw_img:
                        img = ImageOps.exif_transpose(raw_img).convert("RGBA")
                        arr = np.array(img, dtype=np.uint8)

                        rgb = arr[:, :, :3].astype(np.float32)
                        distance = np.linalg.norm(rgb - target_rgb, axis=2)
                        mask = distance <= max_distance
                        arr[mask, 3] = 0

                        out_img = Image.fromarray(arr, mode="RGBA")
                        if auto_trim:
                            bbox = out_img.getbbox()
                            if bbox is not None:
                                out_img = out_img.crop(bbox)
                                if padding > 0:
                                    canvas = Image.new(
                                        "RGBA",
                                        (
                                            out_img.width + padding * 2,
                                            out_img.height + padding * 2,
                                        ),
                                        (0, 0, 0, 0),
                                    )
                                    canvas.paste(out_img, (padding, padding))
                                    out_img = canvas

                        out_img.save(target.work_path, format="PNG", optimize=True)

                result.succeeded.append(target.final_path)
                progress_callback(
                    index,
                    total,
                    f"Completado ({index}/{total}): {target.final_path.name}",
                )
            except CancelledError:
                result.cancelled = True
                result.summary = "Proceso cancelado por el usuario."
                return result
            except Exception as exc:
                result.failed.append((src.name, str(exc)))
                progress_callback(index, total, f"Error en {src.name}: {exc}")

        result.summary = (
            f"Fondo eliminado: {len(result.succeeded)} exitoso(s), {len(result.failed)} error(es)."
        )
        return result
