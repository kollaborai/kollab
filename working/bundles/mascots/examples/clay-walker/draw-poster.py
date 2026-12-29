"""Draw Clay Walker's poster: body.glb at rest, framed and lit the way the web host shows it.

Python standard library only. Usage: python3 draw-poster.py poster.png
"""
import json
import math
import os
import struct
import sys
import zlib
from array import array

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE, SUPER = 512, 2  # drawn at twice the size, then averaged down for smooth edges
FOV = math.radians(32)


def to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def to_srgb(c):
    c = min(1.0, max(0.0, c))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


# The web host's lights: ambient 2, a white key at (-3, 5, 6) and a blue fill at (4, 1, 3).
AMBIENT = 2.0
FILL = tuple(0.8 * to_linear(c / 255) for c in (0xC4, 0xD7, 0xFF))
LIGHTS = [(unit((-3, 5, 6)), (2.2, 2.2, 2.2)), (unit((4, 1, 3)), FILL)]
LINEAR = [to_linear(i / 255) for i in range(256)]


# --- Reading the GLB ---

def read_glb(path):
    data = open(path, "rb").read()
    if data[:4] != b"glTF":
        raise ValueError(f"{path} is not a GLB")
    json_length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + json_length])
    bin_at = 20 + json_length
    bin_length = struct.unpack_from("<I", data, bin_at)[0]
    return doc, memoryview(data)[bin_at + 8 : bin_at + 8 + bin_length]


WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
CODES = {5126: "f", 5125: "I", 5123: "H", 5121: "B"}


def accessor(doc, blob, index):
    """An accessor's values as one flat list."""
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    width, code = WIDTHS[a["type"]], CODES[a["componentType"]]
    size = array(code).itemsize
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = view.get("byteStride", width * size)
    values = array(code)
    if stride == width * size:
        values.frombytes(bytes(blob[start : start + a["count"] * stride]))
    else:
        for i in range(a["count"]):
            values.frombytes(bytes(blob[start + i * stride : start + i * stride + width * size]))
    if sys.byteorder == "big":
        values.byteswap()
    if a.get("normalized"):
        top = float((1 << (8 * size)) - 1)
        return [v / top for v in values], width
    return list(values), width


def read_png(raw):
    """Decode an 8-bit, non-interlaced RGB or RGBA PNG into rows of linear RGB."""
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("texture is not a PNG")
    at, chunks = 8, []
    while at < len(raw):
        length, kind = struct.unpack_from(">I4s", raw, at)
        body = raw[at + 8 : at + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            chunks.append(body)
        at += 12 + length
    if depth != 8 or color not in (2, 6) or interlace:
        raise ValueError("only 8-bit RGB or RGBA PNG textures are supported")
    bpp = 3 if color == 2 else 4
    data, line = zlib.decompress(b"".join(chunks)), width * bpp
    previous, rows = bytearray(line), []
    for y in range(height):
        kind, row = data[y * (line + 1)], bytearray(data[y * (line + 1) + 1 : (y + 1) * (line + 1)])
        for i in range(line):
            left = row[i - bpp] if i >= bpp else 0
            up = previous[i]
            if kind == 1:
                row[i] = (row[i] + left) & 255
            elif kind == 2:
                row[i] = (row[i] + up) & 255
            elif kind == 3:
                row[i] = (row[i] + ((left + up) >> 1)) & 255
            elif kind == 4:
                corner = previous[i - bpp] if i >= bpp else 0
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                row[i] = (row[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)) & 255
        rows.append([LINEAR[row[i + k]] for i in range(0, line, bpp) for k in range(3)])
        previous = row
    return width, height, rows


class Texture:
    """A colour texture with a few box-filtered levels, sampled bilinearly with repeat wrapping."""

    def __init__(self, width, height, rows):
        self.levels = [(width, height, rows)]
        while width > 32:
            w, h = width // 2, height // 2
            half = []
            for y in range(h):
                a, b = rows[2 * y], rows[2 * y + 1]
                half.append([(a[6 * x + k] + a[6 * x + 3 + k] + b[6 * x + k] + b[6 * x + 3 + k]) / 4 for x in range(w) for k in range(3)])
            width, height, rows = w, h, half
            self.levels.append((w, h, half))

    def sample(self, u, v, level):
        width, height, rows = self.levels[level]
        x, y = (u % 1.0) * width - 0.5, (v % 1.0) * height - 0.5
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        x0, x1, y0, y1 = x0 % width, (x0 + 1) % width, y0 % height, (y0 + 1) % height
        r0, r1 = rows[y0], rows[y1]
        out = []
        for k in range(3):
            top = r0[3 * x0 + k] * (1 - fx) + r0[3 * x1 + k] * fx
            bottom = r1[3 * x0 + k] * (1 - fx) + r1[3 * x1 + k] * fx
            out.append(top * (1 - fy) + bottom * fy)
        return out


# --- The scene at rest ---

def trs(node):
    """A node's local matrix, as three rows of four."""
    if "matrix" in node:
        m = node["matrix"]
        return [[m[0], m[4], m[8], m[12]], [m[1], m[5], m[9], m[13]], [m[2], m[6], m[10], m[14]]]
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = node.get("scale", (1, 1, 1))
    tx, ty, tz = node.get("translation", (0, 0, 0))
    return [
        [(1 - 2 * (y * y + z * z)) * sx, 2 * (x * y - w * z) * sy, 2 * (x * z + w * y) * sz, tx],
        [2 * (x * y + w * z) * sx, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z - w * x) * sz, ty],
        [2 * (x * z - w * y) * sx, 2 * (y * z + w * x) * sy, (1 - 2 * (x * x + y * y)) * sz, tz],
    ]


def times(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(3)) + (a[r][3] if c == 3 else 0) for c in range(4)] for r in range(3)]


def meshes_at_rest(doc):
    """Every mesh node with its world matrix. Skinned meshes are drawn by their node too: at rest the joints sit at bind."""
    found = []

    def walk(index, parent):
        node = doc["nodes"][index]
        world = times(parent, trs(node))
        if "mesh" in node:
            found.append((node["mesh"], world))
        for child in node.get("children", []):
            walk(child, world)

    for root in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        walk(root, [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]])
    return found


def frame():
    manifest = json.load(open(os.path.join(HERE, "local.clay-walker.json")))
    return manifest["visual"]["frame"]


def draw(glb, out):
    doc, blob = read_glb(glb)
    box = frame()
    fit = max(box["size"][1], box["size"][0], box["size"][2])
    distance = fit * 0.5 / math.tan(FOV / 2) / 0.8
    eye = (box["center"][0], box["center"][1], box["center"][2] + distance)
    n = SIZE * SUPER
    lens = n / 2 / math.tan(FOV / 2)
    textures = {}

    def texture_for(info):
        if info is None:
            return None
        source = doc["textures"][info["index"]]["source"]
        if source not in textures:
            view = doc["bufferViews"][doc["images"][source]["bufferView"]]
            start = view.get("byteOffset", 0)
            textures[source] = Texture(*read_png(bytes(blob[start : start + view["byteLength"]])))
        return textures[source]

    depth = array("f", bytes(4 * n * n))  # 1 / distance, larger is nearer
    owner = array("i", [-1]) * (n * n)
    weight1, weight2 = array("f", bytes(4 * n * n)), array("f", bytes(4 * n * n))
    triangles, see_through = [], []

    for mesh_index, world in meshes_at_rest(doc):
        normal_matrix = [row[:3] for row in world]
        for primitive in doc["meshes"][mesh_index]["primitives"]:
            attributes = primitive["attributes"]
            position, _ = accessor(doc, blob, attributes["POSITION"])
            normal, _ = accessor(doc, blob, attributes["NORMAL"])
            uv = accessor(doc, blob, attributes["TEXCOORD_0"])[0] if "TEXCOORD_0" in attributes else None
            color, color_width = accessor(doc, blob, attributes["COLOR_0"]) if "COLOR_0" in attributes else (None, 0)
            index = accessor(doc, blob, primitive["indices"])[0] if "indices" in primitive else list(range(len(position) // 3))
            material = doc["materials"][primitive["material"]] if "material" in primitive else {}
            pbr = material.get("pbrMetallicRoughness", {})
            look = {
                "factor": pbr.get("baseColorFactor", [1, 1, 1, 1]),
                "texture": texture_for(pbr.get("baseColorTexture")),
                "unlit": "KHR_materials_unlit" in material.get("extensions", {}),
                "uv": uv, "color": color, "color_width": color_width,
            }
            count = len(position) // 3
            sx, sy, sz, wn = [0.0] * count, [0.0] * count, [0.0] * count, [None] * count
            for i in range(count):
                p = position[3 * i : 3 * i + 3]
                x, y, z = (sum(world[r][k] * p[k] for k in range(3)) + world[r][3] - eye[r] for r in range(3))
                sx[i], sy[i], sz[i] = n / 2 + lens * x / -z, n / 2 - lens * y / -z, -z
                q = normal[3 * i : 3 * i + 3]
                wn[i] = unit([sum(normal_matrix[r][k] * q[k] for k in range(3)) for r in range(3)])
            look.update(sx=sx, sy=sy, sz=sz, normal=wn)
            blend = material.get("alphaMode") == "BLEND"
            for t in range(0, len(index), 3):
                a, b, c = index[t], index[t + 1], index[t + 2]
                (see_through if blend else triangles).append((look, a, b, c))

    def raster(tri, visit):
        look, a, b, c = tri
        sx, sy = look["sx"], look["sy"]
        ax, ay, bx, by, cx, cy = sx[a], sy[a], sx[b], sy[b], sx[c], sy[c]
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if area >= 0:  # facing away (front faces turn clockwise once y points down)
            return
        x0, x1 = max(0, int(min(ax, bx, cx))), min(n - 1, int(max(ax, bx, cx)) + 1)
        y0, y1 = max(0, int(min(ay, by, cy))), min(n - 1, int(max(ay, by, cy)) + 1)
        za, zb, zc = 1 / look["sz"][a], 1 / look["sz"][b], 1 / look["sz"][c]
        for y in range(y0, y1 + 1):
            py = y + 0.5
            for x in range(x0, x1 + 1):
                px = x + 0.5
                w1 = ((px - ax) * (cy - ay) - (cx - ax) * (py - ay)) / area
                w2 = ((bx - ax) * (py - ay) - (px - ax) * (by - ay)) / area
                w0 = 1 - w1 - w2
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                near = w0 * za + w1 * zb + w2 * zc
                visit(y * n + x, near, w1 * zb / near, w2 * zc / near)

    for number, tri in enumerate(triangles):
        def keep(at, near, b1, b2, number=number):
            if near > depth[at]:
                depth[at], owner[at], weight1[at], weight2[at] = near, number, b1, b2
        raster(tri, keep)

    level_of = {}

    def level(number):
        """Which texture level matches how many texels land on a pixel."""
        if number not in level_of:
            look, a, b, c = triangles[number]
            uv, sx, sy, tex = look["uv"], look["sx"], look["sy"], look["texture"]
            width, height, _ = tex.levels[0]
            screen = abs((sx[b] - sx[a]) * (sy[c] - sy[a]) - (sx[c] - sx[a]) * (sy[b] - sy[a]))
            texels = abs((uv[2 * b] - uv[2 * a]) * (uv[2 * c + 1] - uv[2 * a + 1]) - (uv[2 * c] - uv[2 * a]) * (uv[2 * b + 1] - uv[2 * a + 1])) * width * height
            lod = 0.5 * math.log2(max(texels, 1e-12) / max(screen, 1e-6))
            level_of[number] = min(len(tex.levels) - 1, max(0, int(round(lod))))
        return level_of[number]

    def shade(tri, b1, b2, number=-1):
        look, a, b, c = tri
        b0 = 1 - b1 - b2
        albedo = list(look["factor"][:3])
        alpha = look["factor"][3]
        if look["color"] is not None:
            col, w = look["color"], look["color_width"]
            for k in range(3):
                albedo[k] *= b0 * col[w * a + k] + b1 * col[w * b + k] + b2 * col[w * c + k]
            if w == 4:
                alpha *= b0 * col[4 * a + 3] + b1 * col[4 * b + 3] + b2 * col[4 * c + 3]
        if look["texture"] is not None and look["uv"] is not None:
            uv = look["uv"]
            u = b0 * uv[2 * a] + b1 * uv[2 * b] + b2 * uv[2 * c]
            v = b0 * uv[2 * a + 1] + b1 * uv[2 * b + 1] + b2 * uv[2 * c + 1]
            texel = look["texture"].sample(u, v, level(number) if number >= 0 else 0)
            albedo = [albedo[k] * texel[k] for k in range(3)]
        if look["unlit"]:
            return albedo, alpha
        na, nb, nc = look["normal"][a], look["normal"][b], look["normal"][c]
        normal = unit([b0 * na[k] + b1 * nb[k] + b2 * nc[k] for k in range(3)])
        light = [AMBIENT] * 3
        for direction, strength in LIGHTS:
            facing = max(0.0, sum(normal[k] * direction[k] for k in range(3)))
            light = [light[k] + facing * strength[k] for k in range(3)]
        return [albedo[k] * light[k] / math.pi for k in range(3)], alpha

    red, green, blue, cover = (array("f", bytes(4 * n * n)) for _ in range(4))
    for at in range(n * n):
        if owner[at] >= 0:
            (red[at], green[at], blue[at]), _ = shade(triangles[owner[at]], weight1[at], weight2[at], owner[at])
            cover[at] = 1.0

    for tri in see_through:  # the contact shadow: tested against the depth, blended, never hides anything
        def lay(at, near, b1, b2, tri=tri):
            if near < depth[at]:
                return
            (r, g, b), a = shade(tri, b1, b2)
            keep = cover[at] * (1 - a)
            total = a + keep
            if total > 0:
                red[at] = (r * a + red[at] * keep) / total
                green[at] = (g * a + green[at] * keep) / total
                blue[at] = (b * a + blue[at] * keep) / total
            cover[at] = total
        raster(tri, lay)

    # Average each block of SUPER x SUPER samples into one poster pixel.
    pixels = bytearray(SIZE * SIZE * 4)
    for y in range(SIZE):
        for x in range(SIZE):
            r = g = b = a = 0.0
            for dy in range(SUPER):
                row = (y * SUPER + dy) * n + x * SUPER
                for dx in range(SUPER):
                    at = row + dx
                    weight = cover[at]
                    r += red[at] * weight
                    g += green[at] * weight
                    b += blue[at] * weight
                    a += weight
            i = (y * SIZE + x) * 4
            if a > 0:
                pixels[i : i + 4] = bytes((round(255 * to_srgb(r / a)), round(255 * to_srgb(g / a)), round(255 * to_srgb(b / a)), round(255 * a / SUPER ** 2)))
    write_png(out, pixels)


def write_png(path, pixels):
    """RGBA PNG, each row filtered whichever way packs smallest."""
    line, rows, previous = SIZE * 4, [], bytearray(SIZE * 4)
    for y in range(SIZE):
        row = pixels[y * line : (y + 1) * line]
        sub = bytearray((row[i] - (row[i - 4] if i >= 4 else 0)) & 255 for i in range(line))
        up = bytearray((row[i] - previous[i]) & 255 for i in range(line))
        best = min((0, row), (1, sub), (2, up), key=lambda option: sum(v if v < 128 else 256 - v for v in option[1]))
        rows.append(bytes([best[0]]) + bytes(best[1]))
        previous = row

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    if len(png) > 512 * 1024:
        raise ValueError(f"poster is {len(png)} bytes; the host allows 512 KiB")
    with open(path, "wb") as output:
        output.write(png)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 draw-poster.py poster.png")
    draw(os.path.join(HERE, "body.glb"), sys.argv[1])
