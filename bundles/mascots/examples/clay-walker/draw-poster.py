"""Create the transparent, hand-drawn-style poster shipped with Clay Walker."""
import math
import struct
import sys
import zlib

SIZE = 512
pixels = bytearray(SIZE * SIZE * 4)


def ellipse(cx, cy, rx, ry, color, shade=True):
    left, right = max(0, int(cx - rx - 1)), min(SIZE, int(cx + rx + 2))
    top, bottom = max(0, int(cy - ry - 1)), min(SIZE, int(cy + ry + 2))
    for y in range(top, bottom):
        for x in range(left, right):
            dx = (x - cx) / rx
            dy = (y - cy) / ry
            d = dx * dx + dy * dy
            if d > 1:
                continue
            light = max(0.72, min(1.12, 1.04 - 0.18 * dx - 0.12 * dy)) if shade else 1
            a = max(0, min(255, int(255 * min(1, (1 - d) * 24))))
            i = (y * SIZE + x) * 4
            pixels[i : i + 4] = bytes((*[int(max(0, min(255, c * light))) for c in color], a))


ellipse(258, 439, 112, 22, (54, 36, 42), False)
ellipse(213, 373, 32, 80, (119, 61, 50))
ellipse(304, 373, 32, 80, (119, 61, 50))
ellipse(257, 325, 104, 130, (201, 111, 72))
ellipse(258, 181, 109, 106, (201, 111, 72))
ellipse(215, 187, 12, 17, (51, 45, 53), False)
ellipse(300, 187, 12, 17, (51, 45, 53), False)
ellipse(257, 229, 28, 9, (119, 61, 50), False)
ellipse(258, 89, 83, 30, (119, 61, 50))
ellipse(258, 61, 74, 36, (232, 173, 67))
ellipse(218, 75, 18, 11, (255, 228, 197), False)
ellipse(294, 53, 13, 9, (255, 228, 197), False)

def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

raw = b"".join(b"\0" + pixels[y * SIZE * 4 : (y + 1) * SIZE * 4] for y in range(SIZE))
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
with open(sys.argv[1], "wb") as output:
    output.write(png)
