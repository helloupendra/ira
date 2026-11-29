#!/usr/bin/env python3
"""Draw every app icon from the one master drawing, ``src/ira/web/static/icon.svg``.

    python3 scripts/make_icons.py

Run it on a Mac after changing the master: ``sips`` (part of macOS) draws the SVG and
Pillow packs the results. It writes

- the web app's PNGs beside the master: ``icon-192`` and ``icon-512`` with the master's
  round corners, and ``icon-180`` (iPhone's home screen) and ``icon-512-maskable`` as full
  squares, which the phone cuts to its own shape;
- Android's adaptive-icon foreground at every density. Its plate is a colour and its
  one-colour themed icon a vector, both kept by hand in ``res/``;
- iPhone's ``AppIcon.png``: a full square with no transparency;
- the Mac app's ``AppIcon.png``, on the Mac's icon grid with its shadow, which
  ``clients/macos/scripts/make-app.sh`` packs into ``Ira.icns``;
- Windows' ``Ira.ico``, 16 to 256 px: the pearl alone, as Windows icons have no plate.
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageFilter

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "src/ira/web/static"
MASTER = STATIC / "icon.svg"
ANDROID_RES = REPO / "clients/android/app/src/main/res"
IOS_ICON = REPO / "clients/ios/Ira/Assets.xcassets/AppIcon.appiconset/AppIcon.png"
MAC_ICON = REPO / "clients/macos/Resources/AppIcon.png"
WINDOWS_ICON = REPO / "clients/windows/Ira.Windows/Assets/Ira.ico"

SVG = "http://www.w3.org/2000/svg"
SIDE = 1024  # the master is drawn in a 1024 square

# An adaptive icon's layers are 108 dp, of which a launcher shows the middle 72.
ANDROID_LAYER = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}
ANDROID_SHOWN = 72 / 108
# A Mac icon is an 824 plate in the middle of a 1024 canvas, over a soft shadow.
MAC_PLATE = 824
WINDOWS_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)
# How much of the square the pearl fills when it stands alone, and the shadow under it.
ALONE_RADIUS = 462
ALONE_SHADOW = (
    '<radialGradient id="alone-shadow" gradientUnits="userSpaceOnUse" cx="512" cy="516" r="504">'
    '<stop offset=".86" stop-color="#1b1030" stop-opacity=".3"/>'
    '<stop offset="1" stop-color="#1b1030" stop-opacity="0"/></radialGradient>'
    '<circle cx="512" cy="516" r="504" fill="url(#alone-shadow)"/>'
)


def master() -> dict[str, str]:
    """The master's pieces as SVG text: its gradients, and the plate, glow and pearl."""
    ET.register_namespace("", SVG)
    root = ET.parse(MASTER).getroot()
    by_id = {element.get("id"): element for element in root.iter() if element.get("id")}
    missing = {"plate", "glow", "pearl"} - by_id.keys()
    defs = root.find(f".//{{{SVG}}}defs")
    if missing or defs is None:
        sys.exit(f"{MASTER} has lost {', '.join(sorted(missing)) or 'its <defs>'}")
    pieces = {
        name: ET.tostring(by_id[name], encoding="unicode") for name in ("plate", "glow", "pearl")
    }
    pieces["defs"] = ET.tostring(defs, encoding="unicode")
    pieces["radius"] = by_id["pearl"][0].get("r", "")
    return pieces


def drawing(defs: str, body: str) -> str:
    return f'<svg xmlns="{SVG}" viewBox="0 0 {SIDE} {SIDE}">{defs}{body}</svg>'


def scaled(body: str, scale: float, lift: float = 0) -> str:
    """The body made larger or smaller about the centre of the square, and lifted."""
    half = SIDE / 2
    move = f"translate({half} {half - lift}) scale({scale:.5f}) translate({-half} {-half})"
    return f'<g transform="{move}">{body}</g>'


def render(svg: str | Path, size: int, work: Path) -> Image.Image:
    """The drawing at size x size pixels, as sips draws it."""
    source = svg if isinstance(svg, Path) else work / "drawing.svg"
    if not isinstance(svg, Path):
        source.write_text(svg, encoding="utf-8")
    target = work / "drawing.png"
    target.unlink(missing_ok=True)
    command = ["sips", "-s", "format", "png", "-z", str(size), str(size), str(source)]
    command += ["--out", str(target)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode or not target.exists():
        sys.exit(f"sips could not draw the icon at {size} px:\n{done.stdout}{done.stderr}")
    with Image.open(target) as image:
        if image.size != (size, size):
            sys.exit(f"sips drew {image.size}, not {size} px")
        return image.convert("RGBA")


def save(image: Image.Image, path: Path, opaque: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    (image.convert("RGB") if opaque else image).save(path, optimize=True)
    print(f"{path.relative_to(REPO)}  {image.width} px  {path.stat().st_size // 1024} KB")


def mac_icon(plate: Image.Image) -> Image.Image:
    """The round-cornered icon on the Mac's grid, over the shadow Mac icons stand on."""
    edge = (SIDE - MAC_PLATE) // 2
    icon = Image.new("RGBA", (SIDE, SIDE))
    icon.paste(plate, (edge, edge))
    shade = Image.new("L", (SIDE, SIDE))
    shade.paste(plate.getchannel("A"), (edge, edge + 10))
    shade = shade.filter(ImageFilter.GaussianBlur(8)).point(lambda alpha: int(alpha * 0.3))
    shadow = Image.new("RGBA", (SIDE, SIDE), "black")
    shadow.putalpha(shade)
    return Image.alpha_composite(shadow, icon)


def ico(images: list[Image.Image], path: Path) -> None:
    """A Windows .ico as Windows' own are packed: 256 px as a PNG, smaller sizes as bitmaps."""
    entries = []
    for image in images:
        side = image.width
        if side >= 256:
            packed = io.BytesIO()
            image.save(packed, "PNG", optimize=True)
            entries.append((side, packed.getvalue()))
            continue
        # A bitmap in an icon: the header says twice the height, for the colour rows (bottom
        # row first, BGRA) and then a one-bit mask of the pixels that are fully clear.
        upside_down = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        header = struct.pack("<IiiHHIIiiII", 40, side, side * 2, 1, 32, 0, 0, 0, 0, 0, 0)
        clear = upside_down.getchannel("A").point(lambda alpha: 255 * (alpha == 0), mode="1")
        row, padded = (side + 7) // 8, (side + 31) // 32 * 4
        bits = clear.tobytes()
        mask = b"".join(bits[y * row : (y + 1) * row].ljust(padded, b"\0") for y in range(side))
        entries.append((side, header + upside_down.tobytes("raw", "BGRA") + mask))
    # The directory: one line per size (256 is written as 0), then the pictures in that order.
    directory, offset = struct.pack("<HHH", 0, 1, len(entries)), 6 + 16 * len(entries)
    for side, data in entries:
        directory += struct.pack(
            "<BBBBHHII", side % 256, side % 256, 0, 0, 1, 32, len(data), offset
        )
        offset += len(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(directory + b"".join(data for _, data in entries))
    sizes = ", ".join(str(side) for side, _ in entries)
    print(f"{path.relative_to(REPO)}  {sizes} px  {path.stat().st_size // 1024} KB")


def main() -> None:
    if shutil.which("sips") is None:
        sys.exit("make_icons.py needs sips, which is part of macOS")
    piece = master()
    square = drawing(piece["defs"], piece["plate"] + piece["glow"] + piece["pearl"])
    foreground = drawing(piece["defs"], scaled(piece["glow"] + piece["pearl"], ANDROID_SHOWN))
    grow = ALONE_RADIUS / float(piece["radius"])
    alone = drawing(piece["defs"], ALONE_SHADOW + scaled(piece["pearl"], grow, lift=14))

    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        save(render(MASTER, 192, work), STATIC / "icon-192.png")
        save(render(MASTER, 512, work), STATIC / "icon-512.png")
        save(render(square, 180, work), STATIC / "icon-180.png", opaque=True)
        save(render(square, 512, work), STATIC / "icon-512-maskable.png", opaque=True)
        for density, size in ANDROID_LAYER.items():
            layer = render(foreground, size, work)
            save(layer, ANDROID_RES / f"mipmap-{density}" / "ic_launcher_foreground.png")
        save(render(square, SIDE, work), IOS_ICON, opaque=True)
        save(mac_icon(render(MASTER, MAC_PLATE, work)), MAC_ICON)
        ico([render(alone, size, work) for size in WINDOWS_SIZES], WINDOWS_ICON)


if __name__ == "__main__":
    main()
