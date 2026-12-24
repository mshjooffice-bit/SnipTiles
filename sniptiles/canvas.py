"""A single local snapshot for drawing. A live stream never sends this snapshot."""

import math

import cairo
from gi.repository import Gdk, Gtk

from .model import Crop


class Canvas(Gtk.DrawingArea):
    def __init__(self, changed):
        super().__init__()
        self.changed = changed
        self.completed = None
        self.snapshot = None
        self.pending = None
        self.origin = None
        self.boxes = []
        self.message = ""
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_size_request(310, 180)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
        )
        self.connect("draw", self._paint)
        self.connect("button-press-event", self._down)
        self.connect("motion-notify-event", self._move)
        self.connect("button-release-event", self._up)
        self.connect("realize", self._cursor)

    def _cursor(self, *_):
        if self.get_realized():
            shape = "crosshair" if self.snapshot else "default"
            self.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(), shape))

    def reset(self, message=""):
        self.snapshot = None
        self.message = message
        self.pending = None
        self.origin = None
        self.boxes = []
        self._cursor()
        self.queue_draw()

    def preview(self, source, view):
        """Downsample by strips. Keep coordinates in the source's native pixels."""
        self.reset()
        w, h = view.size
        k = min(1.0, 1024 / w, 660 / h)
        tw, th = max(1, round(w * k)), max(1, round(h * k))
        if hasattr(source, "scaled"):
            image = source.scaled(tw, th)
        else:
            image = self._strips(source, w, h, tw, th)
        if source.probe() != view:
            from .engine import CaptureError

            raise CaptureError("Source changed during preview.")
        self.snapshot = image
        self._original = view.size
        self._cursor()
        self.queue_draw()

    @staticmethod
    def _strips(source, w, h, tw, th):
        image = cairo.ImageSurface(cairo.FORMAT_RGB24, tw, th)
        c = cairo.Context(image)
        c.scale(tw / w, th / h)
        c.set_antialias(cairo.ANTIALIAS_NONE)
        rows = max(1, 128000 // w)
        for y in range(0, h, rows):
            height = min(rows, h - y)
            raw = source.read((0, y, w, height))
            band = cairo.ImageSurface.create_for_data(
                bytearray(raw), cairo.FORMAT_RGB24, w, height, w * 4
            )
            c.set_source_surface(band, 0, y)
            c.get_source().set_extend(cairo.EXTEND_PAD)
            c.rectangle(0, y, w, height)
            c.fill()
        return image

    def dimensions(self):
        return self._original if self.snapshot is not None else (0, 0)

    def _fit(self):
        w, h = self.dimensions()
        aw, ah = self.get_allocated_width(), self.get_allocated_height()
        scale = min((aw - 24) / w, (ah - 24) / h)
        return (aw - w * scale) / 2, (ah - h * scale) / 2, scale

    def _point(self, event, clamp=False):
        if not self.snapshot:
            return None
        x, y, scale = self._fit()
        u, v = (event.x - x) / scale, (event.y - y) / scale
        w, h = self.dimensions()
        if not clamp and not (0 <= u <= w and 0 <= v <= h):
            return None
        return max(0, min(w, round(u))), max(0, min(h, round(v)))

    def _down(self, _widget, ev):
        if ev.button != 1:
            return False
        self.origin = self._point(ev)
        self.pending = None
        self.changed()
        self.queue_draw()
        return self.origin is not None

    def _move(self, _widget, ev):
        if self.origin:
            self.select(self.origin, self._point(ev, True))
            return True
        return False

    def _up(self, widget, ev):
        if self.origin and ev.button == 1:
            self._move(widget, ev)
            self.origin = None
            if self.completed:
                self.completed()
            return True
        return False

    def select(self, origin, end):
        self.pending = (origin, end)
        self.queue_draw()
        self.changed()

    def crop(self, bottom):
        if not self.pending:
            raise ValueError("Drag a rectangle to select a tile.")
        return Crop.from_drag(*self.pending, self.dimensions(), bottom)

    def _paint(self, _widget, c):
        aw, ah = self.get_allocated_width(), self.get_allocated_height()
        c.set_source_rgb(0.05, 0.074, 0.10)
        c.paint()
        c.set_source_rgb(0.109, 0.155, 0.184)
        for i in range(12, aw, 18):
            for j in range(12, ah, 18):
                c.rectangle(i, j, 1.5, 1.5)
        c.fill()
        if not self.snapshot:
            x, y = aw / 2, ah / 2
            c.set_line_width(2)
            c.set_source_rgb(0.33, 0.55, 0.55)
            c.rectangle(x - 59, y - 58, 118, 77)
            c.stroke()
            c.move_to(x - 24, y + 28)
            c.line_to(x + 24, y + 28)
            c.stroke()
            for dx, dy, w, h, tone in [
                (-50, -48, 53, 29, (0.20, 0.32, 0.37)),
                (9, -48, 41, 29, (0.37, 0.85, 0.70)),
                (-50, -13, 53, 22, (0.97, 0.73, 0.42)),
                (9, -13, 41, 22, (0.20, 0.32, 0.37)),
            ]:
                c.set_source_rgb(*tone)
                c.rectangle(x + dx, y + dy, w, h)
                c.fill()
            c.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            c.set_font_size(13)
            c.set_source_rgb(0.67, 0.74, 0.79)
            c.move_to(x - c.text_extents(self.message).width / 2, y + 62)
            c.show_text(self.message)
            return
        x, y, k = self._fit()
        c.save()
        c.translate(x, y)
        w, h = self.dimensions()
        c.scale(k * w / self.snapshot.get_width(), k * h / self.snapshot.get_height())
        c.set_source_surface(self.snapshot, 0, 0)
        c.paint()
        c.restore()

        def outline(rect, text, tone):
            left, top, w, h = rect
            xx, yy = x + left * k, y + top * k
            c.rectangle(xx, yy, w * k, h * k)
            c.set_source_rgba(*tone, 0.09)
            c.fill_preserve()
            c.set_line_width(2)
            c.set_source_rgb(*tone)
            c.stroke()
            if text:
                tx = max(1, xx - 8)
                ty = max(1, yy - 9)
                c.arc(tx + 10, ty + 10, 10, 0, math.tau)
                c.fill()
                c.set_source_rgb(0.05, 0.09, 0.10)
                c.set_font_size(12)
                c.move_to(tx + 6, ty + 14)
                c.show_text(text)

        for num, box in self.boxes:
            outline(box, str(num), (0.43, 0.9, 0.74))
        if self.pending:
            (x1, y1), (x2, y2) = self.pending
            outline((min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)), "", (1, 0.76, 0.37))
