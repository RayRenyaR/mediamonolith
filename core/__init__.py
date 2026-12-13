"""Núcleo modular del sistema de procesamiento multimedia."""

from .base_tool import (
    BaseTool,
    CancelledError,
    ParamSpec,
    ParamType,
    ToolCategory,
    ToolMode,
    ToolResult,
)
from .ffmpeg_runner import FFmpegError, FFmpegNotFoundError, run_ffmpeg
from .file_manager import OutputMode, OutputResolver, OutputTarget
from .registry import ToolRegistry

__all__ = [
    "BaseTool",
    "CancelledError",
    "FFmpegError",
    "FFmpegNotFoundError",
    "OutputMode",
    "OutputResolver",
    "OutputTarget",
    "ParamSpec",
    "ParamType",
    "ToolCategory",
    "ToolMode",
    "ToolRegistry",
    "ToolResult",
    "run_ffmpeg",
]
