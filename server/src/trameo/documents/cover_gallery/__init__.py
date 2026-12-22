"""Covers shipped with Trameo (#29): colors, gradients and photos a page can take in one
click, stored as `{"gallery": name}` (`covers.py`) and served by the server, so that they
survive a change of host and need no file.

The colors and gradients were made for Trameo. The photos are in the public domain or
dedicated to it (CC0); `credit` and `source` say where each one comes from.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

DIRECTORY: Final = Path(__file__).parent
# Directory of the gallery images in an export.
EXPORT_DIR: Final = "couvertures"


@dataclass(frozen=True, slots=True)
class GalleryCover:
    name: str
    kind: Literal["color", "gradient", "photo"]
    credit: str | None = None
    source: str | None = None


def _commons(file: str) -> str:
    return f"https://commons.wikimedia.org/wiki/File:{file}"


GALLERY: Final[tuple[GalleryCover, ...]] = (
    *(
        GalleryCover(f"color-{c}", "color")
        for c in ("red", "orange", "yellow", "green", "blue", "purple", "grey")
    ),
    *(
        GalleryCover(f"gradient-{g}", "gradient")
        for g in ("sunrise", "peach", "lavender", "mint", "ocean", "forest", "dusk", "night")
    ),
    GalleryCover(
        "photo-mountains",
        "photo",
        "Ali Sabbagh, CC0",
        _commons("Snowy_Annapurna_Range_-_panorama.jpg"),
    ),
    GalleryCover(
        "photo-sea-cliffs",
        "photo",
        "Fons Heijnsbroek, CC0",
        _commons(
            "2007.09_-_%27Sunny_sea-scape_with_cliffs%27,_a_wide_view_over_the_shore_and_"
            "quite_surf_near_Petit-Dalle_in_Normandy_France_with_a_quiet_sea;_French_landscape"
            "_photography,_Fons_Heijnsbroek_(10545861545).jpg"
        ),
    ),
    GalleryCover(
        "photo-forest", "photo", "DimiTalen, CC0", _commons("Forest_path,_%C3%85nnaboda.jpg")
    ),
    GalleryCover("photo-dunes", "photo", "Bernard Gagnon, CC0", _commons("Khongoryn_Els_10.jpg")),
    GalleryCover(
        "photo-cosmic-cliffs",
        "photo",
        "NASA, ESA, CSA, STScI",
        _commons(
            "NASA%E2%80%99s_Webb_Reveals_Cosmic_Cliffs,_Glittering_Landscape_of_Star_Birth.jpg"
        ),
    ),
    GalleryCover(
        "photo-autumn-leaves", "photo", "iurie.ph, CC0", _commons("Three_autumn_leaves.jpg")
    ),
    GalleryCover(
        "photo-rapeseed-field",
        "photo",
        "水だらけのプール, CC0",
        _commons("Rapeseed_flower_fields_in_Mushirouchi,_Koga_City.jpg"),
    ),
    GalleryCover("photo-clouds", "photo", "W.carter, CC0", _commons("Pink_clouds_panorama.jpg")),
    GalleryCover(
        "photo-great-wave",
        "photo",
        "Katsushika Hokusai, The Metropolitan Museum of Art",
        "https://www.metmuseum.org/art/collection/search/45434",
    ),
    GalleryCover(
        "photo-red-fuji",
        "photo",
        "Katsushika Hokusai",
        _commons("Red_Fuji_southern_wind_clear_morning.jpg"),
    ),
)
NAMES: Final = frozenset(c.name for c in GALLERY)


def gallery_path(name: str) -> Path | None:
    """The image of a gallery cover, or None for a name Trameo does not ship."""
    return DIRECTORY / f"{name}.jpg" if name in NAMES else None


def gallery_export_path(name: str) -> str:
    """Path of a gallery cover in an export: `couvertures/<name>.jpg`."""
    return f"{EXPORT_DIR}/{name}.jpg"
