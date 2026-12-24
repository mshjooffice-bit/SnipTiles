"""Local reapproval, explicit surface scopes and X11 capture on an isolated display."""

import os
import time

import pytest

from sniptiles.demo import Demo
from sniptiles.engine import Engine, View, WindowState
from sniptiles.model import Crop, Layout, Tile
from sniptiles.pairing import Phase
from sniptiles.surface import SurfaceBoard


def test_failure_of_one_crop_keeps_the_entire_source_blocked():
    a, b = Demo(0), Demo(1)
    e = Engine(
        Layout(
            (
                Tile(0, Crop(0, 0, 140, 36)),
                Tile(1, Crop(0, 0, 72, 20)),
                Tile(0, Crop(100, 4, 200, 44, True)),
            )
        ),
        {0: (a, a.size), 1: (b, b.size)},
    )
    assert all(f.image for f in e.step())
    a.size = (200, 140)
    a._frame = -1
    assert [f.status for f in e.step()] == ["review", "live", "review"]
    preview = a.probe()
    c = Crop(0, 0, 96, 20)
    for replacements in ({0: c}, {0: c, 1: c, 2: c}, {0: c, 2: Crop(80, 0, 150, 28)}):
        with pytest.raises(ValueError):
            e.review(0, a, preview, replacements)
        assert [f.status for f in e.step()] == ["review", "live", "review"]
    a.size = (220, 180)
    with pytest.raises(ValueError):
        e.review(0, a, preview, {0: c, 2: c})
    e.review(0, a, a.probe(), {0: c, 2: Crop(34, 7, 101, 26, True)})
    f = e.step()
    assert f[0].png and f[2].png and f[1].status == "live"
    assert e.layout.tiles[2].crop.box(a.size) == (34, 147, 101, 26)


def test_whole_frame_suppresses_unchanged_pixels_and_bounds_scaled_size():
    from gi.repository import GdkPixbuf

    src = Demo(0)
    src.size = (2350, 1390)
    src._frame = -1
    b = SurfaceBoard(src, "window")
    frame = b.step()[0]
    assert frame.jpeg[:2] == b"\xff\xd8"
    loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
    loader.write(frame.jpeg)
    loader.close()
    buf = loader.get_pixbuf()
    assert (buf.get_width(), buf.get_height()) == (1280, 757)
    src.state = WindowState.MINIMIZED
    assert b.step()[0].image is None and b.previous is None
    src.state = WindowState.LIVE
    assert b.step()[0].jpeg


def test_resize_during_capture_discards_unverified_surface():
    class Changing:
        size = (120, 80)

        def probe(self):
            return View(WindowState.LIVE, self.size)

        def read(self, box):
            self.size = (140, 100)
            return b"\0" * box[2] * box[3] * 4

    for mode in ["window", "screen"]:
        board = SurfaceBoard(Changing(), mode)
        assert not board.step()[0].image
        assert bool(board.step()[0].image) == (mode == "window")
        assert not board.step()[0].image


desktop = pytest.mark.skipif(
    os.getenv("SNIPTILES_XTEST") != "1" and os.getenv("SNIPTILES_WINTEST") != "1",
    reason="Requires an isolated X11 or Windows test desktop",
)
isolated = pytest.mark.skipif(
    os.environ.get("SNIPTILES_XTEST") != "1", reason="Use tools/test-display"
)


@isolated
def test_real_whole_window_tracks_resize_without_screen_fallback():
    from Xlib import X, display

    from sniptiles.x11 import Screen, Window

    d = display.Display()
    root = d.screen().root
    w = root.create_window(
        50,
        50,
        360,
        180,
        0,
        X.CopyFromParent,
        X.InputOutput,
        X.CopyFromParent,
        background_pixel=0xA02040,
    )
    try:
        w.set_wm_class("Synthetic", "Editor")
        w.set_wm_name("A test window")
        w.map()
        d.sync()
        time.sleep(0.15)
        with Window(w.id) as src, Screen() as screen:
            src.follow_resize = True
            win = SurfaceBoard(src, "window")
            assert win.step()[0].jpeg
            w.configure(width=620, height=260)
            d.sync()
            time.sleep(0.12)
            assert win.step()[0].jpeg and src.probe().size == (620, 260)
            assert SurfaceBoard(screen, "screen").step()[0].jpeg
            w.destroy()
            d.sync()
            assert win.step()[0].status == "closed"
            assert screen.probe().state == WindowState.LIVE
    finally:
        d.close()


@desktop
def test_extra_consent_and_board_preservation(tmp_path):
    from sniptiles.desktop import Desktop

    ui = Desktop(tmp_path / "board.json")
    try:
        ui.examples()
        old = ui.layout
        for b, kind in ((ui.whole_window, "window"), (ui.screen, "screen")):
            b.clicked()
            assert ui.pairing and ui.surface.kind == kind
            assert ui.surface.previous is None
            assert not ui.listen.get_sensitive()
            ui.trust.set_active(True)
            if kind == "window":
                assert not ui.listen.get_sensitive()
                ui.confirm_surface.set_active(True)
            else:
                assert ui.confirm_surface is None
            assert ui.listen.get_sensitive() == bool(ui.interfaces)
            assert ui.session is None
            ui.stop.clicked()
            assert ui.layout is old and ui.surface is None
            assert ui.share.get_sensitive()
    finally:
        ui.destroy()


@desktop
def test_in_session_gtk_redraw_and_cancel(tmp_path):
    from sniptiles.desktop import Desktop
    from sniptiles.session import Session

    ui = Desktop(tmp_path / "board.json")
    ui.examples()
    ui.prepare()
    link = ui.session = Session(ui.current())
    link.remote = "192.0.2.1"
    try:
        start = time.monotonic()
        assert link.gate.claim(link.gate.secret, start)
        assert link.approve(link.gate.challenge(start))
        ui.sources[0][0].size = (300, 170)
        ui.sources[0][0]._frame = -1
        link.packets(start)
        ui.status()
        ui.reviews[0].clicked()
        assert not ui.review.apply.is_sensitive()
        ui.end_review()
        assert link.engine.blocked[0] == "review"
        ui.reviews[0].clicked()
        r = ui.review
        for i in [0, 2]:
            r.menu.set_active_id(str(i))
            r.draw.select((3, 12 + i * 35), (236, 68 + i * 35))
            r.draw.completed()
        assert r.apply.is_sensitive()
        r.apply.clicked()
        assert ui.review is None and ui.session is link and link.gate.phase == Phase.LIVE
        assert all(f.status == "live" for f in link.engine.step())
    finally:
        ui.session = None
        ui.destroy()


def test_delta_starts_after_full_image_and_is_reset_at_each_boundary():
    import struct

    class Moving:
        size = (512, 224)
        state = WindowState.LIVE
        tick = 1

        def probe(self):
            return View(self.state, self.size)

        def read(self, box):
            assert box == (0, 0, *self.size)
            pixels = bytearray(self.size[0] * self.size[1] * 4)
            pixels[65 * self.size[0] * 4] = self.tick
            return bytes(pixels)

    src = Moving()
    b = SurfaceBoard(src, "window")
    assert b.step()[0].jpeg.startswith(b"\xff\xd8")
    assert b.step()[0].image is None
    src.tick += 1
    patch = b.step()[0].jpeg
    assert (
        struct.unpack("!2sHHH", patch[:8]) == (b"ST", 512, 224, 64) and patch[8:10] == b"\xff\xd8"
    )
    src.state = WindowState.MINIMIZED
    assert not b.step()[0].image
    src.state = WindowState.LIVE
    assert b.step()[0].jpeg[:2] == b"\xff\xd8"
    b.refresh()
    assert b.step()[0].jpeg[:2] == b"\xff\xd8"
    src.size = (640, 256)
    assert b.step()[0].jpeg[:2] == b"\xff\xd8"


@isolated
def test_screen_reads_current_child_pixels_without_cairo_cache():
    from Xlib import X, display

    from sniptiles.surface import _scaled
    from sniptiles.x11 import Screen

    d = display.Display()
    w = d.screen().root.create_window(
        0, 0, 220, 200, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent, override_redirect=True
    )
    w.map()
    try:
        with Screen() as s:
            for color in (0x132033, 0x44A022, 0xEE3322):
                w.change_attributes(background_pixel=color)
                w.clear_area()
                d.sync()
                image = _scaled(s, s.probe())
                i = 90 * image.get_rowstride() + 90 * image.get_n_channels()
                assert image.get_pixels()[i : i + 3] == color.to_bytes(3, "big")
    finally:
        d.close()
