"""registro centralizado de extensiones multimedia soportadas en todo el proyecto."""

from __future__ import annotations

from collections.abc import Iterable


# centraliza todas las extensiones de audio soportadas en minusculas
# incluye .opus y .m4a para notas de voz de whatsapp y grabaciones de telefono
AUDIO_EXTENSIONS: tuple[str, ...] = (
    ".mp3",
    ".wav",
    ".ogg",
    ".opus",
    ".flac",
    ".aac",
    ".m4a",
    ".wma",
    ".aiff",
    ".aif",
    ".alac",
    ".ac3",
    ".dts",
    ".amr",
    ".mid",
    ".midi",
    ".mka",
    ".oga",
    ".caf",
    ".weba",
)

# centraliza todas las extensiones de video soportadas en minusculas
VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".webm",
    ".mpeg",
    ".mpg",
    ".m2v",
    ".ts",
    ".mts",
    ".m2ts",
    ".flv",
    ".wmv",
    ".3gp",
    ".3g2",
    ".m4v",
    ".vob",
    ".ogv",
    ".f4v",
    ".divx",
    ".asf",
)

# centraliza todas las extensiones de imagen soportadas en minusculas
IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".gif",
    ".tiff",
    ".tif",
    ".ico",
    ".avif",
    ".heic",
    ".heif",
    ".tga",
    ".ppm",
    ".pgm",
    ".pbm",
    ".jfif",
    ".dib",
)

# combina audio y video para herramientas capaces de extraer o procesar audio desde videos
VIDEO_TO_AUDIO_EXTENSIONS: tuple[str, ...] = tuple(
    dict.fromkeys((*AUDIO_EXTENSIONS, *VIDEO_EXTENSIONS))
)

# conjuntos inmutables en minusculas para busquedas rapidas en enrutamiento y filtros
AUDIO_EXTENSIONS_SET: frozenset[str] = frozenset(AUDIO_EXTENSIONS)
VIDEO_EXTENSIONS_SET: frozenset[str] = frozenset(VIDEO_EXTENSIONS)
IMAGE_EXTENSIONS_SET: frozenset[str] = frozenset(IMAGE_EXTENSIONS)
VIDEO_TO_AUDIO_EXTENSIONS_SET: frozenset[str] = frozenset(VIDEO_TO_AUDIO_EXTENSIONS)

# bandera interna para registrar pillow_heif una sola vez por sesion
_HEIF_REGISTER_ATTEMPTED = False
_HEIF_REGISTERED = False


def normalize_extension(ext: str) -> str:
    """normaliza una extension a minusculas con punto inicial."""
    clean = ext.strip().lower()
    if not clean:
        return ""
    return clean if clean.startswith(".") else f".{clean}"


def build_file_dialog_filter(section_title: str, extensions: Iterable[str]) -> str:
    """construye el filtro de extensiones para qfiledialog a partir de un conjunto normalizado."""
    normalized = sorted({normalize_extension(ext) for ext in extensions if normalize_extension(ext)})
    if not normalized:
        return "Todos los archivos (*.*)"
    patterns = " ".join(f"*{ext}" for ext in normalized)
    return f"Archivos de {section_title} ({patterns});;Todos los archivos (*.*)"


def register_pillow_heif() -> bool:
    """registra soporte heic y heif en pillow si pillow_heif esta instalado."""
    global _HEIF_REGISTER_ATTEMPTED, _HEIF_REGISTERED
    if _HEIF_REGISTER_ATTEMPTED:
        return _HEIF_REGISTERED
    _HEIF_REGISTER_ATTEMPTED = True
    try:
        # intento silencioso para habilitar apertura de heic/heif sin obligar la dependencia
        import pillow_heif

        pillow_heif.register_heif_opener()
        _HEIF_REGISTERED = True
    except ImportError:
        _HEIF_REGISTERED = False
    return _HEIF_REGISTERED
