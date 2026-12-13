"""Auto-descubrimiento dinámico de herramientas (plugins) en la carpeta tools/."""

from __future__ import annotations

from collections.abc import Sequence
import importlib
import inspect
from pathlib import Path
import pkgutil

from .base_tool import BaseTool


class ToolRegistry:
    """Descubre, instancia y filtra herramientas registradas automáticamente."""

    def __init__(self, package_name: str = "tools") -> None:
        self.package_name = package_name
        self._tools: list[BaseTool] = []
        self._load_errors: list[tuple[str, str]] = []

    @property
    def tools(self) -> list[BaseTool]:
        return list(self._tools)

    @property
    def load_errors(self) -> list[tuple[str, str]]:
        return list(self._load_errors)

    def discover(self) -> list[BaseTool]:
        """Escanea todos los módulos dentro de tools/ y registra subclases de BaseTool."""
        self._tools.clear()
        self._load_errors.clear()

        try:
            package = importlib.import_module(self.package_name)
        except Exception as exc:
            self._load_errors.append((self.package_name, str(exc)))
            return []

        package_paths = getattr(package, "__path__", None)
        if not package_paths:
            return []

        seen_classes: set[type[BaseTool]] = set()
        discovered: list[BaseTool] = []

        for module_info in pkgutil.iter_modules(package_paths):
            if module_info.name.startswith("_"):
                continue

            full_module_name = f"{self.package_name}.{module_info.name}"
            try:
                module = importlib.import_module(full_module_name)
            except Exception as exc:
                self._load_errors.append((full_module_name, str(exc)))
                continue

            for _, obj in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(obj, BaseTool)
                    and obj is not BaseTool
                    and not inspect.isabstract(obj)
                    and obj.__module__ == module.__name__
                    and obj not in seen_classes
                ):
                    try:
                        instance = obj()
                        if not instance.name:
                            instance.name = obj.__name__
                        discovered.append(instance)
                        seen_classes.add(obj)
                    except Exception as exc:
                        self._load_errors.append((f"{full_module_name}.{obj.__name__}", str(exc)))

        discovered.sort(key=lambda t: (t.category_label().lower(), t.name.lower()))
        self._tools = discovered
        return list(self._tools)

    def get_compatible_tools(self, paths: Sequence[Path]) -> list[BaseTool]:
        """Devuelve solo las herramientas compatibles con al menos un archivo cargado."""
        if not paths:
            return []
        return [tool for tool in self._tools if tool.supports_any(paths)]
