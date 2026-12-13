"""Resolución segura de rutas de salida y reemplazo atómico con archivos temporales."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
import os
from pathlib import Path
import re
import uuid

from .base_tool import CancelledError


_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


class OutputMode(str, Enum):
    """Modos globales de destino seleccionables desde la interfaz."""

    CONVERTED_DIR = "convertido"
    SAME_FOLDER = "same_folder"
    REPLACE = "replace"

    @property
    def label(self) -> str:
        labels = {
            OutputMode.CONVERTED_DIR: "Subcarpeta convertido/",
            OutputMode.SAME_FOLDER: "Misma carpeta (con sufijo)",
            OutputMode.REPLACE: "Reemplazar archivo original",
        }
        return labels[self]

    @classmethod
    def from_value(cls, value: OutputMode | str | None) -> OutputMode:
        """Convierte de forma segura un OutputMode o str al Enum OutputMode."""
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.CONVERTED_DIR
        raw = str(value).strip()
        lowered = raw.lower()
        for member in cls:
            if lowered == member.value.lower() or lowered == member.name.lower():
                return member
            if lowered == member.label.lower():
                return member
        raise ValueError(f"Modo de salida no reconocido: {value!r}")


@dataclass(frozen=True)
class OutputTarget:
    """Rutas de trabajo y destino final dentro de una operación de guardado."""

    work_path: Path
    final_path: Path
    source_path: Path | None = None


def _normalize_ext(extension: str) -> str:
    clean = extension.strip().lower()
    if not clean:
        raise ValueError("La extensión de salida no puede estar vacía.")
    if not clean.startswith("."):
        clean = f".{clean}"
    return clean


def _unique_path(directory: Path, stem: str, extension: str, suffix: str = "") -> Path:
    """Devuelve una ruta que no colisione con archivos existentes."""
    candidate = directory / f"{stem}{extension}"
    if not candidate.exists():
        return candidate

    if suffix:
        candidate_with_suffix = directory / f"{stem}{suffix}{extension}"
        if not candidate_with_suffix.exists():
            return candidate_with_suffix
        base_stem = f"{stem}{suffix}"
    else:
        base_stem = stem

    counter = 1
    while True:
        numbered = directory / f"{base_stem}_{counter}{extension}"
        if not numbered.exists():
            return numbered
        counter += 1


def _make_temp_path(target_dir: Path, stem: str, extension: str) -> Path:
    """Crea un nombre temporal en el mismo directorio y con la misma extensión.

    Mantener la misma extensión asegura que ffmpeg y Pillow detecten el formato
    correcto, y mantener el mismo directorio permite os.replace atómico.
    """
    token = uuid.uuid4().hex[:8]
    return target_dir / f".{stem}.__tmp_{token}__{extension}"


class OutputResolver:
    """Resuelve rutas de salida según el OutputMode activo con seguridad ante errores."""

    CONVERTED_SUBDIR_NAME = "convertido"

    def __init__(
        self,
        mode: OutputMode | str = OutputMode.CONVERTED_DIR,
        cancel_check: Callable[[], bool] | None = None,
    ) -> None:
        self.mode = OutputMode.from_value(mode)
        self._cancel_check = cancel_check

    def check_cancelled(self) -> None:
        """Lanza CancelledError si el usuario solicitó detener el proceso."""
        if self._cancel_check is not None and self._cancel_check():
            raise CancelledError("Operación cancelada por el usuario.")

    @contextmanager
    def output_for(
        self,
        source_path: Path,
        target_extension: str,
        suffix: str = "_conv",
    ) -> Iterator[OutputTarget]:
        """Prepara el archivo de trabajo para una operación por archivo.

        En modo 'replace' escribe en un archivo temporal dentro de la misma carpeta
        y reemplaza el original de forma atómica solo si la operación completa sin
        errores. Si falla, elimina el archivo temporal y deja intacto el original.
        """
        self.check_cancelled()
        ext = _normalize_ext(target_extension)
        parent = source_path.parent
        stem = source_path.stem

        if self.mode == OutputMode.CONVERTED_DIR:
            out_dir = parent / self.CONVERTED_SUBDIR_NAME
            out_dir.mkdir(parents=True, exist_ok=True)
            final_path = _unique_path(out_dir, stem, ext)
            work_path = _make_temp_path(out_dir, stem, ext)
        elif self.mode == OutputMode.SAME_FOLDER:
            candidate = parent / f"{stem}{ext}"
            if candidate.exists() or candidate.resolve() == source_path.resolve():
                final_path = _unique_path(parent, stem, ext, suffix=suffix)
            else:
                final_path = candidate
            work_path = _make_temp_path(parent, final_path.stem, ext)
        elif self.mode == OutputMode.REPLACE:
            final_path = parent / f"{stem}{ext}"
            work_path = _make_temp_path(parent, stem, ext)
        else:
            raise ValueError(f"Modo de salida no soportado: {self.mode}")

        target = OutputTarget(
            work_path=work_path,
            final_path=final_path,
            source_path=source_path,
        )

        try:
            yield target
            if not work_path.exists() or work_path.stat().st_size == 0:
                raise RuntimeError(
                    f"No se generó un archivo de salida válido para '{source_path.name}'."
                )

            os.replace(work_path, final_path)

            if self.mode == OutputMode.REPLACE:
                # Si la extensión cambió (ej. .webp -> .png), borramos el original
                # únicamente después de confirmar que el nuevo archivo quedó escrito.
                try:
                    same_file = source_path.resolve() == final_path.resolve()
                except OSError:
                    same_file = source_path == final_path
                if not same_file and source_path.exists():
                    source_path.unlink()
        finally:
            if work_path.exists():
                try:
                    work_path.unlink()
                except OSError:
                    pass

    @contextmanager
    def batch_output(
        self,
        source_paths: Sequence[Path],
        base_name: str,
        target_extension: str,
        suffix: str = "_batch",
    ) -> Iterator[OutputTarget]:
        """Prepara la ruta de salida para una operación en modo lote (batch).

        Usa el directorio del primer archivo como carpeta base. En modo 'replace'
        sobrescribe el archivo de salida previo si existe, sin eliminar las imágenes
        o archivos fuente originales.
        """
        self.check_cancelled()
        if not source_paths:
            raise ValueError("No hay archivos de entrada para resolver la salida en lote.")

        ext = _normalize_ext(target_extension)
        anchor_dir = source_paths[0].parent
        raw_name = base_name.strip()
        if raw_name.lower().endswith(ext):
            raw_name = raw_name[: -len(ext)]
        clean_stem = _INVALID_FILENAME_RE.sub("_", raw_name).strip(" .")
        if not clean_stem:
            fallback_source = source_paths[0].stem or anchor_dir.name or "salida"
            clean_stem = _INVALID_FILENAME_RE.sub("_", fallback_source).strip(" .") or "salida"

        if self.mode == OutputMode.CONVERTED_DIR:
            out_dir = anchor_dir / self.CONVERTED_SUBDIR_NAME
            out_dir.mkdir(parents=True, exist_ok=True)
            final_path = _unique_path(out_dir, clean_stem, ext)
            work_path = _make_temp_path(out_dir, clean_stem, ext)
        elif self.mode == OutputMode.SAME_FOLDER:
            final_path = _unique_path(anchor_dir, clean_stem, ext, suffix=suffix)
            work_path = _make_temp_path(anchor_dir, final_path.stem, ext)
        elif self.mode == OutputMode.REPLACE:
            final_path = anchor_dir / f"{clean_stem}{ext}"
            work_path = _make_temp_path(anchor_dir, clean_stem, ext)
        else:
            raise ValueError(f"Modo de salida no soportado: {self.mode}")

        target = OutputTarget(
            work_path=work_path,
            final_path=final_path,
            source_path=None,
        )

        try:
            yield target
            if not work_path.exists() or work_path.stat().st_size == 0:
                raise RuntimeError("No se generó un archivo de salida válido en modo lote.")
            os.replace(work_path, final_path)
        finally:
            if work_path.exists():
                try:
                    work_path.unlink()
                except OSError:
                    pass
