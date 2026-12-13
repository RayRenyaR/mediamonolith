"""Hilo de ejecución en segundo plano (QThread) para mantener la UI responsiva."""

from __future__ import annotations

from pathlib import Path
from threading import Event
import traceback
from typing import Any

from PySide6.QtCore import QThread, Signal

from .base_tool import BaseTool, CancelledError, ToolResult
from .file_manager import OutputMode, OutputResolver


class TaskWorker(QThread):
    """Ejecuta una BaseTool en un hilo secundario y emite señales de progreso y estado."""

    progress_changed = Signal(int, int, str)
    log_message = Signal(str, str)
    task_finished = Signal(object)
    task_failed = Signal(str)

    def __init__(
        self,
        tool: BaseTool,
        input_paths: list[Path],
        output_mode: OutputMode | str,
        params: dict[str, Any],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.tool = tool
        self.input_paths = list(input_paths)
        self.output_mode = OutputMode.from_value(output_mode)
        self.params = dict(params)
        self._cancel_event = Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def _on_progress(self, current: int, total: int, message: str) -> None:
        self.progress_changed.emit(current, total, message)
        if message:
            self.log_message.emit("info", message)

    def run(self) -> None:
        try:
            mode = OutputMode.from_value(self.output_mode)
            self.output_mode = mode

            compatible = self.tool.filter_supported(self.input_paths)
            compatible_set = set(compatible)
            skipped_paths = [p for p in self.input_paths if p not in compatible_set]

            if not compatible:
                self.task_failed.emit(
                    f"Ningún archivo cargado es compatible con '{self.tool.name}'."
                )
                return

            if skipped_paths:
                self.log_message.emit(
                    "warning",
                    f"Se omitirán {len(skipped_paths)} archivo(s) con extensión no compatible.",
                )

            self.log_message.emit(
                "info",
                f"Iniciando '{self.tool.name}' ({len(compatible)} archivo(s) | destino: {mode.label}).",
            )

            resolver = OutputResolver(
                mode=mode,
                cancel_check=self.is_cancelled,
            )

            result = self.tool.execute(
                compatible,
                resolver,
                self.params,
                self._on_progress,
            )
            if skipped_paths:
                result.skipped.extend(str(p.name) for p in skipped_paths)
            self.task_finished.emit(result)
        except CancelledError:
            result = ToolResult(
                cancelled=True,
                summary="Ejecución cancelada por el usuario.",
            )
            self.task_finished.emit(result)
        except Exception as exc:
            detail = traceback.format_exc().strip().splitlines()[-1]
            self.task_failed.emit(f"Error inesperado al ejecutar '{self.tool.name}': {exc} ({detail})")
