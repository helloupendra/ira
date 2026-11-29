"""The app icons that ``scripts/make_icons.py`` draws from the master drawing: each is the
size and kind its platform asks for, and the master still has the pieces the script reads."""

from __future__ import annotations

import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
STATIC = REPO / "src/ira/web/static"
ANDROID_RES = REPO / "clients/android/app/src/main/res"
IOS_ICON = REPO / "clients/ios/Ira/Assets.xcassets/AppIcon.appiconset/AppIcon.png"
MAC_ICON = REPO / "clients/macos/Resources/AppIcon.png"
WINDOWS_ICON = REPO / "clients/windows/Ira.Windows/Assets/Ira.ico"

CLEAR, SOLID = True, False  # with transparency, or none


def png(path: Path) -> tuple[int, int, bool]:
    """(width, height, has transparency) from a PNG's header."""
    head = path.read_bytes()[:26]
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR", path
    width, height, _depth, colour = struct.unpack(">IIBB", head[16:26])
    return width, height, colour in (4, 6)


@pytest.mark.parametrize(
    ("path", "side", "transparency"),
    [
        (STATIC / "icon-192.png", 192, CLEAR),
        (STATIC / "icon-512.png", 512, CLEAR),
        # A phone cuts these two to its own shape, so they are full squares.
        (STATIC / "icon-180.png", 180, SOLID),
        (STATIC / "icon-512-maskable.png", 512, SOLID),
        # The App Store refuses an icon with transparency.
        (IOS_ICON, 1024, SOLID),
        (MAC_ICON, 1024, CLEAR),
        (ANDROID_RES / "mipmap-mdpi/ic_launcher_foreground.png", 108, CLEAR),
        (ANDROID_RES / "mipmap-hdpi/ic_launcher_foreground.png", 162, CLEAR),
        (ANDROID_RES / "mipmap-xhdpi/ic_launcher_foreground.png", 216, CLEAR),
        (ANDROID_RES / "mipmap-xxhdpi/ic_launcher_foreground.png", 324, CLEAR),
        (ANDROID_RES / "mipmap-xxxhdpi/ic_launcher_foreground.png", 432, CLEAR),
    ],
    ids=lambda value: value.name if isinstance(value, Path) else None,
)
def test_each_icon_is_the_size_and_kind_its_platform_asks_for(path, side, transparency):
    assert png(path) == (side, side, transparency)


def test_the_windows_icon_holds_every_size_from_16_to_256():
    data = WINDOWS_ICON.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sides = []
    for index in range(count):
        width, height, _, _, _, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * index
        )
        assert width == height and bits == 32
        assert offset + size <= len(data)
        sides.append(width or 256)
    assert sides == [16, 20, 24, 32, 40, 48, 64, 256]


def test_the_manifest_names_icons_that_exist():
    manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    for icon in manifest["icons"]:
        path = STATIC / icon["src"].split("?")[0].lstrip("/")
        assert path.is_file(), icon["src"]
        if path.suffix == ".png":
            side = int(icon["sizes"].split("x")[0])
            assert png(path)[:2] == (side, side)


def test_the_master_drawing_has_the_pieces_the_script_reads():
    ids = {element.get("id") for element in ET.parse(STATIC / "icon.svg").getroot().iter()}
    assert {"plate", "glow", "pearl"} <= ids
