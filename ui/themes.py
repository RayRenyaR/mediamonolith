"""paletas oscuras suaves (cozy) y renderizador dinamico de la hoja de estilos."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ThemePalette:
    """define todos los tonos de color de una paleta oscura suave."""

    key: str
    label: str
    tokens: dict[str, str]


THEMES: dict[str, ThemePalette] = {
    "soft_purple": ThemePalette(
        key="soft_purple",
        label="Purpura suave",
        tokens={
            "bg_top": "#1A1722",
            "bg_bottom": "#131119",
            "sidebar_top": "#16131D",
            "sidebar_bottom": "#100E16",
            "surface_card": "#211E2B",
            "surface_sub": "#1E1B27",
            "surface_input": "#17141F",
            "surface_hover": "#2A2637",
            "surface_pressed": "#1B1824",
            "surface_disabled": "#1D1A25",
            "border": "#332D42",
            "border_hover": "#483F5E",
            "border_subtle": "#292436",
            "text_primary": "#EDEAF5",
            "text_secondary": "#C5BED6",
            "text_muted": "#9B93AE",
            "text_disabled": "#6A637A",
            "accent": "#7A62A6",
            "accent_hover": "#8C74B8",
            "accent_pressed": "#66508E",
            "accent_border": "#967EC2",
            "accent_soft": "#2F2740",
            "accent_disabled_bg": "#2B2438",
            "accent_disabled_border": "#382F47",
            "danger_bg": "#3A242D",
            "danger_hover": "#4A2E3A",
            "danger_border": "#613C4B",
            "danger_text": "#EBCAD6",
            "icon_color": "#D4CEE4",
            "icon_muted": "#A39BB8",
        },
    ),
    "soft_wine": ThemePalette(
        key="soft_wine",
        label="Rojo vino suave",
        tokens={
            "bg_top": "#1E1619",
            "bg_bottom": "#151012",
            "sidebar_top": "#191215",
            "sidebar_bottom": "#120D0F",
            "surface_card": "#251C20",
            "surface_sub": "#22191D",
            "surface_input": "#1A1316",
            "surface_hover": "#312429",
            "surface_pressed": "#1E161A",
            "surface_disabled": "#20181C",
            "border": "#3D2D33",
            "border_hover": "#543E46",
            "border_subtle": "#302328",
            "text_primary": "#F3ECEE",
            "text_secondary": "#D1C0C6",
            "text_muted": "#A9949B",
            "text_disabled": "#75656A",
            "accent": "#9C5462",
            "accent_hover": "#AE6472",
            "accent_pressed": "#844451",
            "accent_border": "#BA7280",
            "accent_soft": "#3B2329",
            "accent_disabled_bg": "#342226",
            "accent_disabled_border": "#422C31",
            "danger_bg": "#422227",
            "danger_hover": "#542C32",
            "danger_border": "#6E3A42",
            "danger_text": "#F0CBD1",
            "icon_color": "#E2D2D7",
            "icon_muted": "#B29BA2",
        },
    ),
    "midnight_blue": ThemePalette(
        key="midnight_blue",
        label="Azul medianoche",
        tokens={
            "bg_top": "#171C26",
            "bg_bottom": "#11151D",
            "sidebar_top": "#131720",
            "sidebar_bottom": "#0E1118",
            "surface_card": "#1D222E",
            "surface_sub": "#1B202B",
            "surface_input": "#141821",
            "surface_hover": "#262D3C",
            "surface_pressed": "#181D27",
            "surface_disabled": "#1A1E28",
            "border": "#2E3749",
            "border_hover": "#424F68",
            "border_subtle": "#242C3B",
            "text_primary": "#E9EEF7",
            "text_secondary": "#C2CCE0",
            "text_muted": "#929FB5",
            "text_disabled": "#657084",
            "accent": "#4E72A6",
            "accent_hover": "#5E84BA",
            "accent_pressed": "#3F5E8C",
            "accent_border": "#6C92C8",
            "accent_soft": "#243248",
            "accent_disabled_bg": "#222D3F",
            "accent_disabled_border": "#2C394F",
            "danger_bg": "#3A2429",
            "danger_hover": "#4A2E34",
            "danger_border": "#613C44",
            "danger_text": "#EBCAD0",
            "icon_color": "#CFD9EA",
            "icon_muted": "#94A2B8",
        },
    ),
    "dark_forest": ThemePalette(
        key="dark_forest",
        label="Verde bosque oscuro",
        tokens={
            "bg_top": "#151D1A",
            "bg_bottom": "#101613",
            "sidebar_top": "#121916",
            "sidebar_bottom": "#0D1210",
            "surface_card": "#1B2521",
            "surface_sub": "#19221E",
            "surface_input": "#131A17",
            "surface_hover": "#24312C",
            "surface_pressed": "#161F1B",
            "surface_disabled": "#18201D",
            "border": "#2C3B35",
            "border_hover": "#3E544B",
            "border_subtle": "#222E29",
            "text_primary": "#E8F0EC",
            "text_secondary": "#BFD1C8",
            "text_muted": "#8FA69B",
            "text_disabled": "#61736A",
            "accent": "#4B8269",
            "accent_hover": "#5A967B",
            "accent_pressed": "#3D6C56",
            "accent_border": "#6AA68B",
            "accent_soft": "#20362C",
            "accent_disabled_bg": "#21312A",
            "accent_disabled_border": "#2B3F36",
            "danger_bg": "#3A2527",
            "danger_hover": "#4B3033",
            "danger_border": "#623F43",
            "danger_text": "#ECCBD0",
            "icon_color": "#CCE0D6",
            "icon_muted": "#91A89D",
        },
    ),
}

THEME_ORDER: tuple[str, ...] = (
    "soft_purple",
    "soft_wine",
    "midnight_blue",
    "dark_forest",
)


def get_theme(theme_key: str) -> ThemePalette:
    """devuelve la paleta solicitada o purpura suave si no existe."""
    return THEMES.get(theme_key, THEMES["soft_purple"])


def render_stylesheet(theme_key: str, qss_path: Path | None = None) -> str:
    """reemplaza los marcadores de color en styles.qss con la paleta elegida."""
    palette = get_theme(theme_key)
    if qss_path is None:
        qss_path = Path(__file__).resolve().parent / "styles.qss"
    template = qss_path.read_text(encoding="utf-8")
    rendered = template
    for token_name, color_value in palette.tokens.items():
        rendered = rendered.replace(f"{{{{{token_name}}}}}", color_value)
    return rendered
