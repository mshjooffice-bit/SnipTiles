"""Pull one bounded frame per tile. A source transition invalidates the entire source."""

import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from .events import Monitor
from .model import Box, Layout, Size, pack_png


class WindowState(StrEnum):
    LIVE = "live"
    MINIMIZED = "minimized"
    CLOSED = "closed"
    REVIEW = "review"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class View:
    state: WindowState
    size: Size
    generation: int = 0


class CaptureError(Exception):
    """A read could not be confirmed as belonging to the reviewed window."""


class Source(Protocol):
    def probe(self) -> View: ...
    def read(self, box: Box) -> bytes: ...
    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Frame:
    status: WindowState
    # Retain the original PNG accessor for existing tile consumers.
    png: bytes | None = None
    jpeg: bytes | None = None

    @property
    def image(self):
        return self.jpeg or self.png


class Engine:
    def __init__(
        self,
        layout: Layout,
        sources: dict[int, tuple[Source, Size]],
        *,
        monitor: Monitor | None = None,
    ):
        self.monitor = monitor
        self.layout = layout
        self.sources = dict(sources)
        self.blocked: dict[int, WindowState] = {}
        self.previous: dict[int, bytes] = {}

    def refresh(self):
        self.previous.clear()
        if self.monitor is not None:
            for i in range(len(self.layout.tiles)):
                self.monitor.reset(i)

    def review(self, index: int, replacement: Source, preview: View, crops: dict):
        """Commit one approved local preview, without unblocking any other source."""
        slots = {i for i, t in enumerate(self.layout.tiles) if t.source == index}
        if (
            self.blocked.get(index) != WindowState.REVIEW
            or not slots
            or slots != set(crops)
            or preview.state != WindowState.LIVE
            or replacement.probe() != preview
        ):
            raise ValueError("The source changed. Open a new preview.")
        from .model import Tile

        tiles = list(self.layout.tiles)
        for slot in slots:
            crop = crops[slot]
            crop.box(preview.size)
            tiles[slot] = Tile(index, crop)
        self.layout = Layout(tuple(tiles))
        self.sources[index] = (replacement, preview.size)
        del self.blocked[index]
        for slot in slots:
            self.previous.pop(slot, None)

    def _check(self, index: int) -> View:
        if index in self.blocked:
            return View(self.blocked[index], (0, 0))
        if index not in self.sources:
            return View(WindowState.MISSING, (0, 0))
        src, expected = self.sources[index]
        try:
            view = src.probe()
            if view.state in (WindowState.CLOSED, WindowState.REVIEW):
                self.blocked[index] = view.state
            if view.state != WindowState.LIVE:
                return view
            if view.size != expected:
                raise ValueError("Source resized")
            for tile in self.layout.tiles:
                if tile.source == index:
                    tile.crop.box(view.size)
        except (CaptureError, ValueError):
            self.blocked[index] = WindowState.REVIEW
            return View(WindowState.REVIEW, (0, 0))
        return view

    def ready(self) -> bool:
        return bool(self.layout.tiles) and all(
            self._check(t.source).state == WindowState.LIVE for t in self.layout.tiles
        )

    def step(self, *, now: float | None = None) -> list[Frame]:
        frames = [Frame(WindowState.MISSING) for _ in self.layout.tiles]
        for index in {tile.source for tile in self.layout.tiles}:
            slots = [i for i, tile in enumerate(self.layout.tiles) if tile.source == index]
            view = self._check(index)
            state = view.state
            if state == WindowState.LIVE:
                src = self.sources[index][0]
                try:
                    boxes = [self.layout.tiles[i].crop.box(view.size) for i in slots]
                    # Some native APIs paint the whole client per request. Let
                    # them extract all selected rectangles from a single paint.
                    reads = (
                        src.read_many(boxes)
                        if hasattr(src, "read_many")
                        else (src.read(box) for box in boxes)
                    )
                    for i, box, raw in zip(slots, boxes, reads, strict=True):
                        data = None
                        if raw != self.previous.get(i):
                            data = pack_png(raw, box[2], box[3])
                            self.previous[i] = raw
                        frames[i] = Frame(state, data)
                    # A resize/unmap may have raced the last read. Never deliver that batch.
                    after = self._check(index)
                    if after == view:
                        if self.monitor is not None:
                            if now is None:
                                now = time.monotonic()
                            for i in slots:
                                crop = self.layout.tiles[i].crop
                                self.monitor.feed(
                                    i, (crop.width, crop.height), self.previous[i], now
                                )
                        continue
                    state = (
                        after.state if after.state != WindowState.LIVE else WindowState.MINIMIZED
                    )
                except (CaptureError, ValueError):
                    # Distinguish an unmap during GetImage from a permanently
                    # invalid selection. A pause must not latch REVIEW.
                    after = self._check(index)
                    if after.state != WindowState.LIVE:
                        state = after.state
                    elif after.generation != view.generation:
                        state = WindowState.MINIMIZED
                    else:
                        state = WindowState.REVIEW
                        self.blocked[index] = state
            for i in slots:
                self.previous.pop(i, None)
                if self.monitor is not None:
                    self.monitor.reset(i)
                frames[i] = Frame(state)
        return frames
