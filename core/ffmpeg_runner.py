"""Helper para invocar ffmpeg mediante subprocess con captura limpia de errores."""

from __future__ import annotations

from collections.abc import Sequence
import shutil
import subprocess
import sys


class FFmpegNotFoundError(RuntimeError):
    """Se lanza cuando el ejecutable ffmpeg no está disponible en el PATH."""


class FFmpegError(RuntimeError):
    """Error devuelto por ffmpeg con detalle compacto de stderr."""

    def __init__(self, message: str, command: list[str], returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.command = command
        self.returncode = returncode
        self.stderr = stderr


def find_ffmpeg() -> str:
    """Devuelve la ruta de ffmpeg en el PATH o lanza FFmpegNotFoundError."""
    executable = shutil.which("ffmpeg")
    if not executable:
        raise FFmpegNotFoundError(
            "No se encontró 'ffmpeg' en el PATH del sistema. "
            "Instala FFmpeg y asegúrate de que el comando 'ffmpeg' esté disponible."
        )
    return executable


def _summarize_stderr(stderr: str, max_lines: int = 4) -> str:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if not lines:
        return "Sin detalle adicional en stderr."
    return " | ".join(lines[-max_lines:])


def run_ffmpeg(
    args: Sequence[str],
    *,
    overwrite: bool = True,
    loglevel: str = "error",
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Ejecuta ffmpeg de forma segura sin abrir ventanas de consola en Windows.

    Args:
        args: Argumentos para ffmpeg (sin incluir el binario 'ffmpeg').
        overwrite: Añade '-y' para sobrescribir archivos temporales sin pedir confirmación.
        loglevel: Nivel de verbosidad de ffmpeg (por defecto 'error').
        timeout: Tiempo máximo de espera en segundos (opcional).

    Returns:
        CompletedProcess con stdout/stderr decodificados.

    Raises:
        FFmpegNotFoundError: Si ffmpeg no está en el PATH.
        FFmpegError: Si ffmpeg devuelve un código de salida distinto de 0 o expira el timeout.
    """
    executable = find_ffmpeg()
    cmd: list[str] = [executable, "-hide_banner", "-loglevel", loglevel]
    if overwrite:
        cmd.append("-y")
    cmd.extend(str(arg) for arg in args)

    kwargs: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        completed = subprocess.run(cmd, timeout=timeout, **kwargs)  # type: ignore[arg-type]
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(
            f"FFmpeg superó el tiempo límite de {timeout} s.",
            command=cmd,
            returncode=-1,
            stderr=str(exc),
        ) from exc
    except OSError as exc:
        raise FFmpegError(
            f"No se pudo ejecutar FFmpeg: {exc}",
            command=cmd,
            returncode=-1,
            stderr=str(exc),
        ) from exc

    if completed.returncode != 0:
        detail = _summarize_stderr(completed.stderr)
        raise FFmpegError(
            f"FFmpeg finalizó con código {completed.returncode}: {detail}",
            command=cmd,
            returncode=completed.returncode,
            stderr=completed.stderr,
        )

    return completed
