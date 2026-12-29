"""A separate one-source board for explicit whole-window or desktop sharing."""

import struct

import cairo
import gi

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib

from . import platforms
from .engine import CaptureError, Frame, WindowState
from .stream import CHUNK


def _scaled(source, view):
    w, h = view.size
    if min(w, h) <= 0 or max(w, h) > 8192 or w * h > 9_000_000:
        raise CaptureError("Unsupported surface dimensions.")
    scale = min(1, 1280 / w, 800 / h)
    width, height = max(1, round(w * scale)), max(1, round(h * scale))
    if hasattr(source, "scaled"):
        return Gdk.pixbuf_get_from_surface(source.scaled(width, height), 0, 0, width, height)
    # Only an explicitly selected X11 screen may read the root drawable.
    if platforms.X11 and scale == 1:
        from .x11 import Screen

        if isinstance(source, Screen):
            snapshot = _root_snapshot(view.size)
            if snapshot is not None:
                return snapshot
    return _bands(source, view.size, width, height)


def _root_snapshot(size):
    w, h = size
    root = Gdk.get_default_root_window()
    if root and root.get_scale_factor() == 1 and (root.get_width(), root.get_height()) == size:
        # A Cairo pattern can cache an obsolete X drawable. Take a fresh
        # pixel read that includes the children of the root.
        snapshot = Gdk.pixbuf_get_from_window(root, 0, 0, w, h)
        if snapshot is not None and (snapshot.get_width(), snapshot.get_height()) == size:
            return snapshot
    return None


def _bands(source, size, width, height):
    w, h = size
    image = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    ctx = cairo.Context(image)
    ctx.set_antialias(cairo.ANTIALIAS_NONE)
    ctx.scale(width / w, height / h)
    # Bound live X replies even for 4K sources. No full-size second framebuffer.
    rows = max(1, 192000 // w)
    for y in range(0, h, rows):
        n = min(rows, h - y)
        raw = source.read((0, y, w, n))
        band = cairo.ImageSurface.create_for_data(bytearray(raw), cairo.FORMAT_RGB24, w, n, w * 4)
        ctx.set_source_surface(band, 0, y)
        ctx.get_source().set_extend(cairo.EXTEND_PAD)
        ctx.rectangle(0, y, w, n)
        ctx.fill()
    image.flush()
    return Gdk.pixbuf_get_from_surface(image, 0, 0, width, height)


def _encode(image, top, end):
    rgb = image.new_subpixbuf(0, top, image.get_width(), end - top)
    prefix = b""
    if top or end < image.get_height():
        prefix = struct.pack("!2sHHH", b"ST", image.get_width(), image.get_height(), top)
    for quality in ("87", "70", "48"):
        ok, data = rgb.save_to_bufferv("jpeg", ["quality"], [quality])
        if ok and len(data) + len(prefix) <= CHUNK * 96:
            return prefix + data
    raise CaptureError("Cannot fit this image within the frame limit.")


class SurfaceBoard:
    def __init__(self, source, kind):
        if kind not in ("window", "screen"):
            raise ValueError("Unknown surface.")
        self.source = source
        self.kind = kind
        self.initial = source.probe()
        self.previous = None

    def ready(self):
        view = self.source.probe()
        return view.state == WindowState.LIVE and (self.kind == "window" or view == self.initial)

    def refresh(self):
        self.previous = None

    def _update(self, image, view):
        # Only one whole-surface image can be outstanding. Compare strips to
        # the last acknowledged surface, never to a dropped intermediate frame.
        pixels = image.get_pixels()
        stride = image.get_rowstride()
        height = image.get_height()
        band = 32
        top, end = 0, height
        if self.previous and self.previous[0] == view:
            last = self.previous[1]
            changed = []
            for y in range(0, height, band):
                part = slice(y * stride, (y + band) * stride)
                if pixels[part] != last[part]:
                    changed.append(y)
            if not changed:
                return None
            top = changed[0]
            end = min(height, changed[-1] + band)
        payload = _encode(image, top, end)
        self.previous = (view, pixels)
        return payload

    def step(self):
        view = self.source.probe()
        state = view.state
        if state == WindowState.LIVE:
            if self.kind == "screen" and view != self.initial:
                state = WindowState.REVIEW
            else:
                try:
                    image = _scaled(self.source, view)
                    if self.source.probe() == view:
                        return [Frame(state, jpeg=self._update(image, view))]
                except (CaptureError, GLib.Error, cairo.Error, ValueError):
                    pass
                # Discard partial pixels. A live window gets another chance next tick.
                state = self.source.probe().state
                if state == WindowState.LIVE:
                    state = WindowState.REVIEW
        self.refresh()
        return [Frame(state)]
