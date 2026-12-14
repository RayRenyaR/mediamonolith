"""nucleo modular del sistema de procesamiento multimedia."""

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
# exporta el registro centralizado de formatos soportados por categoria
from .formats import (
    AUDIO_EXTENSIONS,
    AUDIO_EXTENSIONS_SET,
    IMAGE_EXTENSIONS,
    IMAGE_EXTENSIONS_SET,
    VIDEO_EXTENSIONS,
    VIDEO_EXTENSIONS_SET,
    VIDEO_TO_AUDIO_EXTENSIONS,
    VIDEO_TO_AUDIO_EXTENSIONS_SET,
    build_file_dialog_filter,
    register_pillow_heif,
)
from .registry import ToolRegistry

__all__ = [
    "AUDIO_EXTENSIONS",
    "AUDIO_EXTENSIONS_SET",
    "BaseTool",
    "CancelledError",
    "FFmpegError",
    "FFmpegNotFoundError",
    "IMAGE_EXTENSIONS",
    "IMAGE_EXTENSIONS_SET",
    "OutputMode",
    "OutputResolver",
    "OutputTarget",
    "ParamSpec",
    "ParamType",
    "ToolCategory",
    "ToolMode",
    "ToolRegistry",
    "ToolResult",
    "VIDEO_EXTENSIONS",
    "VIDEO_EXTENSIONS_SET",
    "VIDEO_TO_AUDIO_EXTENSIONS",
    "VIDEO_TO_AUDIO_EXTENSIONS_SET",
    "build_file_dialog_filter",
    "register_pillow_heif",
    "run_ffmpeg",
]
