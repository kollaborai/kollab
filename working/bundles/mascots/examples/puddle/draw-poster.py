"""Create Puddle's transparent still from simple original geometry."""
import struct
import sys
import zlib

N = 512
pixels = bytearray(N * N * 4)


def ellipse(cx, cy, rx, ry, color):
    for y in range(max(0, int(cy - ry - 1)), min(N, int(cy + ry + 2))):
        for x in range(max(0, int(cx - rx - 1)), min(N, int(cx + rx + 2))):
            d = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
            if d > 1:
                continue
            light = max(0.7, min(1.12, 1.04 - 0.2 * (x - cx) / rx - 0.1 * (y - cy) / ry))
            alpha = max(0, min(255, int(255 * min(1, (1 - d) * 24))))
            i = (y * N + x) * 4
            pixels[i : i + 4] = bytes([min(255, int(c * light)) for c in color] + [alpha])


ellipse(256, 350, 150, 40, (27, 100, 95))
ellipse(256, 282, 142, 158, (73, 185, 173))
ellipse(218, 269, 13, 20, (18, 59, 66))
ellipse(294, 269, 13, 20, (18, 59, 66))
ellipse(256, 320, 29, 10, (23, 103, 95))
ellipse(256, 93, 82, 22, (42, 120, 111))


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


raw = b"".join(b"\0" + pixels[y * N * 4 : (y + 1) * N * 4] for y in range(N))
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", N, N, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
with open(sys.argv[1], "wb") as output:
    output.write(png)
