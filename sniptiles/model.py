"""Geometry has no knowledge of desktop handles, applications or the network."""

import json
import os
import struct
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

Size = tuple[int, int]
Box = tuple[int, int, int, int]
MAX_AREA = 360_000
MAX_TILES = 3


@dataclass(frozen=True, slots=True)
class Crop:
    x: int
    y: int
    width: int
    height: int
    bottom: bool = False

    def __post_init__(self):
        if (
            any(
                type(n) is not int or not 0 <= n <= 65535
                for n in (self.x, self.y, self.width, self.height)
            )
            or type(self.bottom) is not bool
        ):
            raise ValueError("Coordinates must be non-negative integers.")
        if self.width < 32 or self.height < 16:
            raise ValueError("Select at least 32 × 16 pixels.")
        if self.width * self.height > MAX_AREA or max(self.width, self.height) > 1920:
            raise ValueError("Choose a smaller region (up to 360,000 pixels, max side 1920).")

    def box(self, size: Size) -> Box:
        w, h = size
        if self.x + self.width > w or self.y + self.height > h:
            raise ValueError("The crop no longer fits this source.")
        y = h - self.height - self.y if self.bottom else self.y
        return self.x, y, self.width, self.height

    @classmethod
    def from_drag(cls, start: Size, end: Size, size: Size, bottom=False):
        x, right = sorted((start[0], end[0]))
        y, lower = sorted((start[1], end[1]))
        crop = cls(x, size[1] - lower if bottom else y, right - x, lower - y, bottom)
        crop.box(size)
        return crop


@dataclass(frozen=True, slots=True)
class Tile:
    source: int
    crop: Crop

    def __post_init__(self):
        if type(self.source) is not int or self.source not in (0, 1):
            raise ValueError("Unknown source slot.")


@dataclass(frozen=True, slots=True)
class Layout:
    tiles: tuple[Tile, ...] = ()

    def __post_init__(self):
        if len(self.tiles) > MAX_TILES:
            raise ValueError("A board supports up to three tiles.")

    def save(self, path: Path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        items = []
        for tile in self.tiles:
            c = tile.crop
            items.append(dict(source=tile.source, crop=[c.x, c.y, c.width, c.height, c.bottom]))
        # Keep the private temporary file in the same directory. Windows requires
        # the writer to be closed before replacing the destination.
        tmp = tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False)
        try:
            with tmp:
                json.dump(dict(version=1, tiles=items), tmp)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path):
        with path.open("rb") as f:
            payload = f.read(4097)
        if len(payload) > 4096:
            raise ValueError("Layout too large.")
        try:
            obj = json.loads(payload)
            if (
                not isinstance(obj, dict)
                or set(obj) != {"version", "tiles"}
                or type(obj["version"]) is not int
                or obj["version"] != 1
                or not isinstance(obj["tiles"], list)
            ):
                raise ValueError("Unknown layout format.")
            tiles = []
            for t in obj["tiles"]:
                if (
                    not isinstance(t, dict)
                    or set(t) != {"source", "crop"}
                    or not isinstance(t["crop"], list)
                    or len(t["crop"]) != 5
                ):
                    raise ValueError("Invalid tile.")
                tiles.append(Tile(t["source"], Crop(*t["crop"])))
            return cls(tuple(tiles))
        except (RecursionError, TypeError, ValueError) as err:
            raise ValueError("Cannot read this layout. Create a new board.") from err


def _chunk(kind: bytes, value: bytes) -> bytes:
    return (
        struct.pack(">I", len(value))
        + kind
        + value
        + struct.pack(">I", zlib.crc32(value, zlib.crc32(kind)))
    )


def pack_png(bgra: bytes, w: int, h: int) -> bytes:
    """Lossless 8-bit RGB, no metadata. Input padding/alpha is never transmitted."""
    if min(w, h) < 1 or w * h > MAX_AREA or len(bgra) != w * h * 4:
        raise ValueError("Invalid frame dimensions.")
    rgb = bytearray(w * h * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    stride = w * 3
    rows = b"".join(b"\0" + rgb[j : j + stride] for j in range(0, len(rgb), stride))
    header = struct.pack(">2I5B", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows, 1))
        + _chunk(b"IEND", b"")
    )
