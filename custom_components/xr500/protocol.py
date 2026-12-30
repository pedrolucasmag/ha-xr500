"""Robot data formats: commands, quiet hours, map and path. No Home Assistant imports.

For the Liectroux XR500 (Tuya product kljjvealoaepeysi).

Two map files are known for it, both big-endian.
"01", Tuya's standard partition map, is the usual one: 24-byte header (STANDARD), then one LZ4 block with width * height
cells and the room list (47 bytes a room plus its outline, with the name given in the app). Its room outlines have x and y swapped;
paths, walls and areas do not. Worked out from the XR500 sample in the tests of the tuya-vacuum project (MIT).
"a3be" (not documented anywhere; from the sample in github.com/oven-lab/tuya_cloud_map_extractor/issues/38): 18-byte header, then one
LZ4 block of width * height cells.
    a3 be 01 | cell size in cm (1 byte) | width | height | origin x, y | dock x, y (tenths of a cell) | compressed size
Cells, in both: 255 unknown, 249 wall, 244 floor without a room, multiples of 4 below 240 = room number * 4.
Commands (Tuya's laser robot protocol): aa | length (2 bytes) | command | data | checksum. The ones for saved maps are
ab | 00 | length (4 bytes) | command | data | checksum; the app sends the same bytes (seen in Tuya's device log).
"""

import base64
from dataclasses import dataclass, field
from importlib.util import find_spec
import io
from pathlib import Path
import struct
import unicodedata

from PIL import Image, ImageDraw, ImageFont

MAGIC, HEADER = b"\xa3\xbe", struct.Struct(">3sB7H")
STANDARD = struct.Struct(">BHB7HIH")  # version, id, type, width, height, origin x, y, cell size, dock x, y, full size, compressed size
ROOM_BYTES, MAX_ROOM_LIST = 47, 200_000
UNKNOWN, WALL, FLOOR = 255, 249, 244
MAX_CELLS, MIN_ROOM_M2 = 4_000_000, 0.5
SAVE_MAP, SAVE_MAP_RESULT, USE_MAP, USE_MAP_RESULT = 0x2A, 0x2B, 0x2E, 0x2F
WALLS, WALLS_STATUS, AREAS, AREAS_STATUS, ZONE_CLEAN, POINT_CLEAN = 0x12, 0x13, 0x1A, 0x1B, 0x28, 0x16
SPLIT, SPLIT_RESULT, JOIN, JOIN_RESULT = 0x1C, 0x1D, 0x1E, 0x1F
SETTINGS, SETTINGS_STATUS, NAMES, NAMES_STATUS, ORDER, ORDER_STATUS = 0x22, 0x23, 0x24, 0x25, 0x26, 0x27
NO_ORDER = 0xFFFF
ROOM_CHANGES = {SPLIT_RESULT, JOIN_RESULT, SETTINGS_STATUS, NAMES_STATUS, ORDER_STATUS}  # answers that mean the map file will change
ROOM_CLEAN, ROOM_CLEAN_STATUS, QUIET_SET, QUIET_STATUS = 0x14, 0x15, 0x32, 0x33
COLORS = ("#5b8def", "#f2a65a", "#5fbf8f", "#c77dcf", "#e5c04b", "#4fc1c9", "#e57373", "#9a8cf0", "#8fbf5a", "#d98cb3")


class MapError(Exception):
    """The file is not a map this module understands."""


@dataclass
class RobotMap:
    width: int
    height: int
    cell_cm: int
    origin: tuple[float, float]
    dock: tuple[float, float]
    cells: bytes
    path: list[tuple[float, float]] = field(default_factory=list)
    names: dict[int, str] = field(default_factory=dict)
    settings: dict[int, tuple[int, int, int, int]] = field(default_factory=dict)  # suction, water, Y mopping, times
    order: dict[int, int] = field(default_factory=dict)  # room number -> place in the order, when the user chose one

    @property
    def rooms(self) -> dict[int, float]:
        """Room number -> area in m2. Fragments of a few cells, left over when the robot splits rooms, are not rooms."""
        areas = {v // 4: self.cells.count(v) * self.cell_cm**2 / 10_000 for v in sorted(set(self.cells)) if is_room(v)}
        return {room: round(area, 1) for room, area in areas.items() if area >= MIN_ROOM_M2}


def is_room(cell: int) -> bool:
    return cell < 240 and cell % 4 == 0


def lz4_block(data: bytes, size: int) -> bytes:
    """Unpack one LZ4 block into `size` bytes. Written from the format's description, lz4_Block_format.md of the LZ4 project."""
    source, out = io.BytesIO(data), bytearray()

    def take(count: int) -> bytes:
        piece = source.read(count)
        if len(piece) < count:
            raise MapError("the compressed data ends too early")
        return piece

    def length(nibble: int) -> int:  # 15 means that more bytes follow, up to the first one below 255
        total, more = nibble, nibble == 15
        while more:
            step = take(1)[0]
            total, more = total + step, step == 255
        return total

    while token := source.read(1):
        literals, match = divmod(token[0], 16)
        out += take(length(literals))
        if source.tell() == len(data):  # the last sequence has no match
            break
        distance, missing = int.from_bytes(take(2), "little"), length(match) + 4
        if distance == 0 or distance > len(out) or missing > size - len(out):
            raise MapError("the compressed data is damaged")
        while missing:  # a match may repeat what it is writing
            chunk = out[len(out) - distance :][:missing]
            out += chunk
            missing -= len(chunk)
    if len(out) != size:
        raise MapError(f"unpacked {len(out)} bytes instead of {size}")
    return bytes(out)


def decode_map(raw: bytes) -> RobotMap:
    if raw[:1] == b"\x01":
        return decode_standard(raw)
    if len(raw) < HEADER.size or raw[:2] != MAGIC:
        raise MapError(f"unknown map format, starts with {raw[:4].hex()}")
    _, cell, width, height, ox, oy, dx, dy, packed = HEADER.unpack_from(raw)
    if not width or not height or width * height > MAX_CELLS or not cell:
        raise MapError(f"impossible size: {width} x {height}")
    body = raw[HEADER.size : HEADER.size + packed]
    if len(body) != packed:
        raise MapError("map file is cut short")
    return RobotMap(width, height, cell, (ox / 10, oy / 10), (dx / 10, dy / 10), lz4_block(body, width * height))


def decode_standard(raw: bytes) -> RobotMap:
    if len(raw) < STANDARD.size:
        raise MapError("map file is cut short")
    _, _, _, width, height, ox, oy, cell, dx, dy, full, packed = STANDARD.unpack_from(raw)
    area = width * height
    if not area or area > MAX_CELLS or not area <= full <= area + MAX_ROOM_LIST or cell > 50:
        raise MapError(f"map size {width}x{height} is not valid, starts with {raw[:24].hex()}")
    body = raw[STANDARD.size : STANDARD.size + (packed or full)]
    data = lz4_block(body, full) if packed else body  # some robots give a wrong compressed size: only the full size is checked
    if len(data) != full:
        raise MapError("map file is cut short")
    cells = data[:area].replace(b"\xf3", bytes([UNKNOWN])).replace(b"\xf0", bytes([FLOOR]))
    names, settings, order = room_list(data[area:])
    return RobotMap(width, height, cell or 5, (ox / 10, oy / 10), (dx / 10, dy / 10), cells, names=names, settings=settings,
                    order=order)


def room_list(data: bytes) -> tuple[dict[int, str], dict[int, tuple[int, int, int, int]], dict[int, int]]:
    """Names, settings and order given in the app, by room number. A list that does not make sense gives none; the map is still good."""
    names, settings, order, pos = {}, {}, {}, 2
    for _ in range(data[1] if len(data) > 1 else 0):
        room = data[pos : pos + ROOM_BYTES]
        if len(room) < ROOM_BYTES or room[26] > 19:
            return {}, {}, {}
        settings[int.from_bytes(room[:2])] = room[11], room[12], room[13], room[5]
        if (place := int.from_bytes(room[2:4])) != NO_ORDER:
            order[int.from_bytes(room[:2])] = place
        name = "".join(c for c in room[27 : 27 + room[26]].decode("utf-8", "ignore") if c.isprintable()).strip()
        if name:
            names[int.from_bytes(room[:2])] = name
        pos += ROOM_BYTES + room[46] * 4
    return (names, settings, order) if pos <= len(data) else ({}, {}, {})


def decode_path(raw: bytes, robot_map: RobotMap) -> list[tuple[float, float]]:
    """Tuya's standard path file. The usual placing (x to the right, y up), right for this robot, is kept unless another one fits the floor
    clearly better; a path that does not fall on the map is refused."""
    if len(raw) < 13:
        return []
    count, packed = struct.unpack_from(">I", raw, 5)[0], struct.unpack_from(">H", raw, 11)[0]
    if not 0 < count <= 200_000:
        return []
    try:
        body = lz4_block(raw[13 : 13 + packed], count * 4) if packed else raw[13 : 13 + count * 4]
    except MapError:
        return []
    points = [((x & ~1) / 10, (y & ~1) / 10) for x, y in struct.iter_unpack(">hh", body[: len(body) // 4 * 4])]
    if not points:
        return []
    (ox, oy), width, height = robot_map.origin, robot_map.width, robot_map.height
    ways = [(swap, sx, sy) for swap in (False, True) for sx, sy in ((1, -1), (1, 1), (-1, -1), (-1, 1))]
    best, best_fit = [], 0.0
    for swap, sx, sy in ways:
        placed = [(ox + sx * (y if swap else x), oy + sy * (x if swap else y)) for x, y in points]
        fit = sum(1 for x, y in placed if 0 <= x < width and 0 <= y < height
                  and robot_map.cells[int(y) * width + int(x)] not in (UNKNOWN, WALL)) / len(placed)
        if fit > best_fit + 0.05:
            best, best_fit = placed, fit
    return best if best_fit >= 0.85 else []


def frame(command: int, data: bytes) -> str:
    body = bytes([command]) + data
    return base64.b64encode(b"\xaa" + struct.pack(">H", len(body)) + body + bytes([sum(body) & 255])).decode()


def long_frame(command: int, data: bytes) -> str:
    body = bytes([command]) + data
    return base64.b64encode(b"\xab\x00" + struct.pack(">I", len(body)) + body + bytes([sum(body) & 255])).decode()


def save_map() -> str:
    return long_frame(SAVE_MAP, b"\x01")


def use_map(map_id: int, url: str) -> str:
    link = url.encode("ascii")
    return long_frame(USE_MAP, struct.pack(">II", map_id, len(link)) + link)


def frames(value: str | None) -> dict[int, bytes]:
    """Command -> data, for every valid frame in a value (the robot joins several)."""
    try:
        raw = base64.b64decode(value or "", validate=True)
    except ValueError:
        return {}
    found, pos = {}, 0
    while pos + 5 <= len(raw) and raw[pos] in (0xAA, 0xAB):
        head = 3 if raw[pos] == 0xAA else 6
        size = int.from_bytes(raw[pos + (1 if head == 3 else 2) : pos + head])
        body = raw[pos + head : pos + head + size]
        if not size or pos + head + size >= len(raw) or sum(body) & 255 != raw[pos + head + size]:
            break
        found[body[0]] = body[1:]
        pos += head + size + 1
    return found


def clean_rooms(rooms: list[int], times: int = 1) -> str:
    if not rooms or not all(0 <= r < 60 for r in rooms) or not 1 <= times <= 3:
        raise ValueError("rooms must be 0 to 59 and times 1 to 3")
    return frame(ROOM_CLEAN, bytes([times, len(rooms), *rooms]))


def _point(robot_map: RobotMap, x: float, y: float) -> bytes:
    """A place on the map, in cells, as the robot counts it: tenths of a cell from the origin, y up."""
    return struct.pack(">hh", round((x - robot_map.origin[0]) * 10), round((robot_map.origin[1] - y) * 10))


def _place(robot_map: RobotMap, x: int, y: int) -> tuple[float, float]:
    return robot_map.origin[0] + x / 10, robot_map.origin[1] - y / 10


def _box(robot_map: RobotMap, box) -> bytes:
    """Clockwise from the top left. Counter-clockwise boxes make this robot give up and go home (xr500-re project)."""
    left, right, top, bottom = min(box[0], box[2]), max(box[0], box[2]), min(box[1], box[3]), max(box[1], box[3])
    return b"\x04" + b"".join(_point(robot_map, *p) for p in ((left, top), (right, top), (right, bottom), (left, bottom)))


def clean_zones(robot_map: RobotMap, boxes: list, times: int = 1) -> str:
    """This robot ignores the number of times here, so each area is repeated."""
    boxes = [b for b in boxes for _ in range(times)]
    return frame(ZONE_CLEAN, bytes([1, len(boxes)]) + b"".join(_box(robot_map, b) for b in boxes))


def clean_point(robot_map: RobotMap, x: float, y: float) -> str:
    return frame(POINT_CLEAN, _point(robot_map, x, y))


def set_walls(robot_map: RobotMap, walls: list) -> str:
    return frame(WALLS, bytes([len(walls)]) + b"".join(_point(robot_map, *w[:2]) + _point(robot_map, *w[2:]) for w in walls))


def read_walls(robot_map: RobotMap, data: bytes) -> list[list[float]]:
    if not data or len(data) < 1 + data[0] * 8:
        return []
    return [[*_place(robot_map, a, b), *_place(robot_map, c, d)] for a, b, c, d in struct.iter_unpack(">4h", data[1 : 1 + data[0] * 8])]


def set_areas(robot_map: RobotMap, areas: list[dict]) -> str:
    """Forbidden areas. Kind: 0 nothing, 1 no vacuuming, 2 no mopping."""
    return frame(AREAS, bytes([len(areas)]) + b"".join(bytes([a["kind"]]) + _box(robot_map, a["area"]) for a in areas))


def read_areas(robot_map: RobotMap, data: bytes) -> list[dict]:
    found, pos = [], 1
    for _ in range(data[0] if data else 0):
        if pos + 2 > len(data) or pos + 2 + data[pos + 1] * 4 > len(data) or not data[pos + 1]:
            return []
        points = [_place(robot_map, *p) for p in struct.iter_unpack(">hh", data[pos + 2 : pos + 2 + data[pos + 1] * 4])]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        found.append({"kind": data[pos], "area": [min(xs), min(ys), max(xs), max(ys)]})
        pos += 2 + data[pos + 1] * 4
    return found


def same_places(sent: list[list[float]], kept: list[list[float]]) -> bool:
    """The robot moves walls by half a cell when it keeps them."""
    return len(sent) == len(kept) and all(abs(a - b) <= 2 for one, other in zip(sent, kept) for a, b in zip(one, other))


def join_rooms(first: int, second: int) -> str:
    return frame(JOIN, bytes([first, second]))


def split_room(robot_map: RobotMap, room: int, line: list[float]) -> str:
    return frame(SPLIT, bytes([room]) + _point(robot_map, *line[:2]) + _point(robot_map, *line[2:]))


def set_settings(rooms: dict[int, tuple[int, int, int, int]]) -> str:
    return frame(SETTINGS, bytes([len(rooms)]) + b"".join(bytes([room, *values]) for room, values in rooms.items()))


def set_order(rooms: list[int]) -> str:
    return frame(ORDER, bytes([len(rooms), *rooms]))


def set_names(names: dict[int, str]) -> str:
    data = bytes([len(names)])
    for room, name in names.items():
        text = name.encode()
        if len(text) > 19:
            raise ValueError("room names have up to 19 bytes")
        data += bytes([room, len(text)]) + text.ljust(19, b"\0")
    return frame(NAMES, data)


def quiet_hours(value: str | None) -> tuple[int, int, int, int] | None:
    """(start hour, start minute, end hour, end minute)."""
    data = frames(value).get(QUIET_STATUS)
    if not data or len(data) < 6 or data[1] > 23 or data[2] > 59 or data[4] > 23 or data[5] > 59:
        return None
    return data[1], data[2], data[4], data[5]


def set_quiet_hours(hours: tuple[int, int, int, int], utc_offset: int) -> str:
    h1, m1, h2, m2 = hours
    return frame(QUIET_SET, bytes([utc_offset & 255, h1, m1, 0, h2, m2, int(h1 * 60 + m1 > h2 * 60 + m2)]))


def label_spots(robot_map: RobotMap) -> dict[int, tuple[float, float]]:
    """Where to write each room's name. The centre of an L-shaped room can be outside it: use the room's own cell closest to it."""
    w, places = robot_map.width, {}
    for room in robot_map.rooms:
        spots = [i for i, v in enumerate(robot_map.cells) if v == room * 4]
        cx, cy = sum(i % w for i in spots) / len(spots), sum(i // w for i in spots) / len(spots)
        spot = min(spots, key=lambda i: (i % w - cx) ** 2 + (i // w - cy) ** 2)
        places[room] = spot % w + 0.5, spot // w + 0.5
    return places


def for_card(robot_map: RobotMap, names: dict[int, str]) -> dict:
    """The map cut to the known part, for the dashboard card. Positions stay in cells of the whole map."""
    w, h, cells = robot_map.width, robot_map.height, robot_map.cells
    rows = [y for y in range(h) if cells[y * w : (y + 1) * w].count(UNKNOWN) < w] or [0]
    cols = [x for x in range(w) if cells[x::w].count(UNKNOWN) < h] or [0]
    left, right, top, bottom = max(0, cols[0] - 3), min(w, cols[-1] + 4), max(0, rows[0] - 3), min(h, rows[-1] + 4)
    area, spots = robot_map.rooms, label_spots(robot_map)
    return {
        "cell": robot_map.cell_cm, "x": left, "y": top, "w": right - left, "h": bottom - top,
        "cells": base64.b64encode(b"".join(cells[y * w + left : y * w + right] for y in range(top, bottom))).decode(),
        "dock": list(robot_map.dock) if any(robot_map.dock) else None,
        "path": [round(v, 1) for p in robot_map.path for v in p],
        "rooms": [{"id": r, "name": names.get(r, ""), "m2": area[r], "x": spots[r][0], "y": spots[r][1],
                   "set": list(robot_map.settings.get(r, ())), "order": robot_map.order.get(r)} for r in area],
    }


def label_font(size: int):
    """(font, whether it has accents). Pillow's own font has none; Home Assistant's squeezebox library brings DejaVu."""
    try:
        return ImageFont.truetype(str(Path(find_spec("aioslimproto").origin).parent / "font" / "DejaVu-Sans-Condensed-Bold.ttf"), size), True
    except (AttributeError, OSError, ValueError):
        return ImageFont.load_default(size), False


def draw(robot_map: RobotMap, names: dict[int, str], scale: int = 5) -> bytes:
    """PNG cropped to the known area, with a transparent background."""
    w, h = robot_map.width, robot_map.height
    palette = {}
    for v in range(256):
        color = "#8a93a3" if v == FLOOR else COLORS[v // 4 % len(COLORS)] if is_room(v) else "#39424f"
        palette[v] = (0, 0, 0, 0) if v == UNKNOWN else (*bytes.fromhex(color[1:]), 255)
    image = Image.new("RGBA", (w, h))
    image.putdata([palette[v] for v in robot_map.cells])
    left, top, right, bottom = image.getbbox() or (0, 0, w, h)
    left, top, right, bottom = max(0, left - 3), max(0, top - 3), min(w, right + 3), min(h, bottom + 3)
    image = image.crop((left, top, right, bottom)).resize(((right - left) * scale, (bottom - top) * scale), Image.Resampling.NEAREST)
    pen = ImageDraw.Draw(image)
    at = lambda p: ((p[0] - left) * scale, (p[1] - top) * scale)
    if len(robot_map.path) > 1:
        pen.line([at(p) for p in robot_map.path], fill=(255, 255, 255, 210), width=3, joint="curve")

    def dot(point, color, radius):
        x, y = at(point)
        pen.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color, outline="white", width=3)

    if any(robot_map.dock):
        dot(robot_map.dock, "#2e9e4f", 13)
    if robot_map.path:
        dot(robot_map.path[-1], "#1f6feb", 13)
    font, accents = label_font(34)
    for room, spot in label_spots(robot_map).items():
        name = names.get(room, str(room))
        if not accents:
            name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        pen.text(at(spot), name, font=font, fill="white", stroke_width=3,
                 stroke_fill="#1b2028", anchor="mm")
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
