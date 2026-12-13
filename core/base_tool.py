"""Clase base abstracta y tipos declarativos para los plugins de herramientas."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .file_manager import OutputResolver


class CancelledError(Exception):
    """Se lanza cuando el usuario cancela la ejecución en curso."""


class ToolCategory(str, Enum):
    """Categorías soportadas para agrupar herramientas en la interfaz."""

    AUDIO = "Audio"
    VIDEO = "Video"
    IMAGE = "Imagen"


class ToolMode(str, Enum):
    """Modo de ejecución de una herramienta."""

    PER_FILE = "per_file"
    BATCH = "batch"


class ParamType(str, Enum):
    """Tipos de controles declarativos generados automáticamente por la UI."""

    DROPDOWN = "dropdown"
    SLIDER = "slider"
    CHECKBOX = "checkbox"
    COLOR = "color"
    INT = "int"
    FLOAT = "float"
    TEXT = "text"


@dataclass(frozen=True)
class ParamSpec:
    """Especificación declarativa de un parámetro configurable de herramienta."""

    key: str
    label: str
    param_type: ParamType | str
    default: Any
    options: Sequence[str | tuple[str, Any]] | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None
    step: int | float = 1
    suffix: str = ""
    description: str = ""

    def normalized_type(self) -> ParamType:
        if isinstance(self.param_type, ParamType):
            return self.param_type
        return ParamType(str(self.param_type).lower())

    def normalized_options(self) -> list[tuple[str, Any]]:
        if not self.options:
            return []
        result: list[tuple[str, Any]] = []
        for opt in self.options:
            if isinstance(opt, tuple) and len(opt) == 2:
                result.append((str(opt[0]), opt[1]))
            else:
                result.append((str(opt), opt))
        return result


@dataclass
class ToolResult:
    """Resultado estructurado de la ejecución de una herramienta."""

    succeeded: list[Path] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    cancelled: bool = False
    summary: str = ""

    @property
    def has_errors(self) -> bool:
        return bool(self.failed)


ProgressCallback = Callable[[int, int, str], None]


class BaseTool(ABC):
    """Clase base que debe heredar cada plugin en la carpeta tools/.

    Para añadir una nueva herramienta basta con crear un archivo .py en tools/
    que defina una subclase concreta de BaseTool.
    """

    name: str = ""
    description: str = ""
    category: ToolCategory | str = ToolCategory.IMAGE
    accepted_extensions: Sequence[str] = ()
    mode: ToolMode | str = ToolMode.PER_FILE
    parameters: Sequence[ParamSpec] = ()

    def normalized_extensions(self) -> set[str]:
        """Devuelve las extensiones aceptadas en minúsculas con punto inicial."""
        exts: set[str] = set()
        for ext in self.accepted_extensions:
            clean = ext.strip().lower()
            if not clean:
                continue
            if not clean.startswith("."):
                clean = f".{clean}"
            exts.add(clean)
        return exts

    def category_label(self) -> str:
        if isinstance(self.category, ToolCategory):
            return self.category.value
        return str(self.category)

    def mode_value(self) -> ToolMode:
        if isinstance(self.mode, ToolMode):
            return self.mode
        return ToolMode(str(self.mode).lower())

    def mode_label(self) -> str:
        return "Lote" if self.mode_value() == ToolMode.BATCH else "Por archivo"

    def get_parameters(self) -> list[ParamSpec]:
        """Devuelve la lista declarativa de parámetros para la UI."""
        return list(self.parameters)

    def default_params(self) -> dict[str, Any]:
        """Devuelve un diccionario con los valores por defecto de los parámetros."""
        return {spec.key: spec.default for spec in self.get_parameters()}

    def supports_path(self, path: Path) -> bool:
        return path.suffix.lower() in self.normalized_extensions()

    def supports_any(self, paths: Sequence[Path]) -> bool:
        accepted = self.normalized_extensions()
        return any(p.suffix.lower() in accepted for p in paths)

    def filter_supported(self, paths: Sequence[Path]) -> list[Path]:
        accepted = self.normalized_extensions()
        return [p for p in paths if p.suffix.lower() in accepted]

    @abstractmethod
    def execute(
        self,
        input_paths: list[Path],
        output_resolver: OutputResolver,
        params: dict[str, Any],
        progress_callback: ProgressCallback,
    ) -> ToolResult:
        """Ejecuta la herramienta sobre las rutas de entrada indicadas.

        Args:
            input_paths: Lista ordenada de archivos compatibles a procesar.
            output_resolver: Gestor que resuelve rutas finales y archivos temporales.
            params: Diccionario con los valores actuales de los parámetros.
            progress_callback: Función (actual, total, mensaje) para reportar progreso.
        """
        raise NotImplementedError
