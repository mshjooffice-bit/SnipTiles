"""Local synthetic boards allow a first run without granting window access."""

import time

import cairo

from .engine import View, WindowState


class Demo:
    def __init__(self, index: int):
        self.index = index
        self.state = WindowState.LIVE
        self.size = (640, 320)
        self.born = time.monotonic()
        self._frame = -1

    def probe(self):
        return View(self.state, self.size)

    def close(self):
        self.state = WindowState.CLOSED

    def _draw(self, tick):
        w, h = self.size
        self._surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        ctx = cairo.Context(self._surface)
        ctx.set_source_rgb(0.067, 0.094, 0.137)
        ctx.paint()

        def line(x, y, text, color, size=22):
            ctx.select_font_face(
                "DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD
            )
            ctx.set_font_size(size)
            ctx.set_source_rgb(*color)
            ctx.move_to(x, y)
            ctx.show_text(text)

        green = (0.35, 0.93, 0.76)
        white = (0.92, 0.95, 0.99)
        slate = (0.56, 0.65, 0.74)
        amber = (1, 0.76, 0.37)
        if self.index == 0:
            line(20, 38, "$  make test", slate)
            line(
                20,
                78,
                "PASS  " + str(34 + tick % 9) + " tests    " + str(tick % 7 + 2) + " suites",
                green,
                26,
            )
            line(20, 167, "Local sample  /  No apps captured", slate)
            line(20, 249, f"Exporting    {tick % 101:3d}%     {tick // 2:03d}s", amber)
            ctx.set_source_rgb(0.17, 0.23, 0.31)
            ctx.rectangle(20, 271, w - 40, 12)
            ctx.fill()
            ctx.set_source_rgb(*amber)
            ctx.rectangle(20, 271, (w - 40) * (tick % 101) / 100, 12)
            ctx.fill()
        else:
            line(20, 44, "LOCAL WORKER", slate)
            line(20, 94, f"Queue    {13 - tick % 12:02d} jobs       #{tick:04d}", white, 24)
            line(20, 140, "Running    " + str(tick % 5 + 1) + " of 5", green)
            for i in range(28):
                ctx.set_source_rgb(*green)
                n = (i + tick) % 13 * 7
                ctx.rectangle(20 + i * 21, 282 - n, 14, n + 3)
                ctx.fill()
        self._surface.flush()
        self._frame = tick

    def read(self, box):
        tick = int((time.monotonic() - self.born) * 2)
        if tick != self._frame:
            self._draw(tick)
        x, y, w, h = box
        buf = self._surface.get_data()
        step = self._surface.get_stride()
        return b"".join(buf[j * step + 4 * x : j * step + 4 * (x + w)] for j in range(y, y + h))
