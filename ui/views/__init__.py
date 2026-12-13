"""paquete de vistas modulares para cada seccion de la interfaz."""

from .download_view import DownloadView
from .downloads_view import DownloadsView
from .media_workspace import AudioWorkspace, ImageWorkspace, MediaWorkspace, VideoWorkspace

__all__ = [
    "AudioWorkspace",
    "DownloadView",
    "DownloadsView",
    "ImageWorkspace",
    "MediaWorkspace",
    "VideoWorkspace",
]
