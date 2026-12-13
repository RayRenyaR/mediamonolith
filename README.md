# Media Monolith

Aplicación de escritorio en Python y PySide6 para automatizar tareas multimedia por lotes (**Imágenes**, **Video**, **Audio** y **Descargas con yt-dlp**), construida sobre una arquitectura modular de plugins.

## Funcionalidades principales

- **Arquitectura de plugins (`tools/`)**: añade nuevas herramientas creando un archivo `.py` que herede de `BaseTool`; la interfaz las detecta y genera sus controles automáticamente.
- **Imágenes**: conversión a PNG, eliminación de color de fondo + auto-recorte (`getbbox()`), **Modo Calca** (conservar un color objetivo), cuentagotas interactivo, vista previa en vivo sobre cuadrícula y creación de GIF/WebP animados desde secuencias reordenables.
- **Video**: conversión de formato/resolución (`scale=-2:ALTURA`), herramienta unificada de recorte espacial (`crop`) y corte temporal (`trim`) en una sola pasada de FFmpeg, recuadro de recorte visual con vista previa limitada al recorte y doble deslizador de tiempo (`RangeSlider`).
- **Audio**: conversión y extracción de audio desde video (con `-c copy` en MP3), normalización de volumen (`loudnorm`), reproductor integrado (`QtMultimedia`) y recorte de clips con `RangeSlider`.
- **Descargas (`yt-dlp` + `ffmpeg`)**: descarga de audio (con metadatos, portada JPG y normalización opcional) o video (resolución y contenedor configurables) con envío directo a las pestañas de edición.
- **Calidad de vida**: auto-enrutamiento inteligente al arrastrar y soltar archivos en cualquier parte de la ventana, 3 modos de salida seguros (`convertido/`, `same_folder`, `replace` atómico), persistencia en `config.json` y 4 temas oscuros suaves seleccionables en vivo.

## Requisitos

- **Python 3.10+**
- **FFmpeg** (y `ffprobe`) disponibles en el `PATH` del sistema.

## Instalación y ejecución

```bash
pip install -r requirements.txt
python main.py
```

## Estructura del proyecto

```text
media_monolith/
├── main.py                  # Punto de entrada
├── requirements.txt         # Dependencias (PySide6, Pillow, numpy, yt-dlp)
├── core/                    # Motor de plugins, hilos QThread, salidas, FFmpeg y config
├── tools/                   # Plugins autodescubiertos por categoría
└── ui/                      # Ventana principal, temas, iconos SVG, widgets y vistas
```
