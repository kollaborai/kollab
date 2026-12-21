"""The phone app's icons are the Kollab mark, not the stock Tauri logo (#1971).

The Kollab mark is white on near-black. The stock icons `tauri ios init` and
`tauri android init` write are yellow and teal on white, so three plain facts
tell them apart: no pixel has a hue, the iOS images are opaque with a dark
corner, and each image has the size its platform asks for.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "desktop/src-tauri/gen/apple/Assets.xcassets/AppIcon.appiconset"
ANDROID = REPO / "desktop/src-tauri/gen/android/app/src/main/res"
ANDROID_SIZES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def read_png(path: Path) -> tuple[int, int, int, bytes]:
    """Width, height, channels (3 or 4) and raw pixel bytes of an 8-bit PNG."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    at, packed, header = 8, b"", None
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            packed += body
        at += 12 + length
    assert header is not None
    width, height, depth, color, _, _, interlace = header
    assert depth == 8 and color in (2, 6) and interlace == 0, (
        f"{path.name}: write icons as 8-bit RGB or RGBA, not interlaced"
    )
    channels = 3 if color == 2 else 4
    raw, stride = zlib.decompress(packed), width * channels
    pixels, above = bytearray(), bytes(stride)
    for row in range(height):
        start = row * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = above[i]
            corner = above[i - channels] if i >= channels else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                guess = left + up - corner
                near = min((abs(guess - left), 0), (abs(guess - up), 1), (abs(guess - corner), 2))[1]
                line[i] = (line[i] + (left, up, corner)[near]) & 255
        pixels += line
        above = bytes(line)
    return width, height, channels, bytes(pixels)


def has_hue(channels: int, pixels: bytes) -> bool:
    """True when a visible pixel is clearly colored rather than black, grey or white."""
    for i in range(0, len(pixels), channels):
        red, green, blue = pixels[i], pixels[i + 1], pixels[i + 2]
        if channels == 4 and pixels[i + 3] < 32:
            continue
        if max(red, green, blue) - min(red, green, blue) > 40:
            return True
    return False


def ios_icons() -> list[tuple[str, int]]:
    """Each iOS icon file with the pixel width its catalog entry asks for."""
    images = json.loads((IOS / "Contents.json").read_text())["images"]
    return sorted(
        {(image["filename"], round(float(image["size"].split("x")[0]) * int(image["scale"][0]))) for image in images}
    )


def android_icons() -> list[tuple[str, int]]:
    """Each Android launcher image with its pixel width (foreground: 108 dp, others: 48 dp)."""
    found = []
    for density, size in ANDROID_SIZES.items():
        for name in ("ic_launcher", "ic_launcher_round"):
            found.append((f"mipmap-{density}/{name}.png", size))
        found.append((f"mipmap-{density}/ic_launcher_foreground.png", size * 108 // 48))
    return found


def test_ios_catalog_lists_every_icon_file() -> None:
    listed = {name for name, _ in ios_icons()}
    on_disk = {path.name for path in IOS.glob("*.png")}
    assert listed == on_disk


@pytest.mark.parametrize(("name", "size"), ios_icons())
def test_ios_icon_is_the_kollab_mark(name: str, size: int) -> None:
    width, height, channels, pixels = read_png(IOS / name)
    assert (width, height) == (size, size)
    assert channels == 3, "iOS refuses app icons with an alpha channel"
    assert max(pixels[:3]) < 32, "the icon is full-bleed: its corner is the dark background"
    assert not has_hue(channels, pixels), "the Kollab mark is white on near-black"


# Where the mark is white and where it is not, as fractions of the icon's width: the long
# arm, the detached corner and the lower arm; then the notch at the center, the channel
# between corner and arm, and the background.
MARK_WHITE = ((0.586, 0.410), (0.322, 0.391), (0.439, 0.635))
MARK_DARK = ((0.5, 0.5), (0.391, 0.401), (0.098, 0.098))


@pytest.mark.parametrize(("name", "size"), [icon for icon in ios_icons() if icon[1] >= 120])
def test_ios_icon_has_the_shape_of_the_mark(name: str, size: int) -> None:
    width, _, channels, pixels = read_png(IOS / name)

    def red(point: tuple[float, float]) -> int:
        return pixels[(int(point[1] * width) * width + int(point[0] * width)) * channels]

    assert all(red(point) > 200 for point in MARK_WHITE), "the arms and the corner are white"
    assert all(red(point) < 60 for point in MARK_DARK), "the notch, the channel and the background are dark"


@pytest.mark.parametrize(("name", "size"), android_icons())
def test_android_icon_is_the_kollab_mark(name: str, size: int) -> None:
    width, height, channels, pixels = read_png(ANDROID / name)
    assert (width, height) == (size, size)
    assert not has_hue(channels, pixels), "the Kollab mark is white on near-black"
    visible = pixels[::channels] if channels == 3 else pixels[3::4]
    assert any(visible), "the icon is not empty"
