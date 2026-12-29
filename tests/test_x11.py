"""Only run with tools/test-display. Test windows are owned by this process."""

import os
import sys
import time
from contextlib import closing

import pytest

if sys.platform != "linux":
    pytest.skip("Linux X11 tests", allow_module_level=True)

from Xlib import XK, X, display, error

from sniptiles import x11
from sniptiles.engine import CaptureError, WindowState
from sniptiles.xinput import InputDevice

pytestmark = pytest.mark.skipif(
    os.getenv("SNIPTILES_XTEST") != "1", reason="Use tools/test-display"
)


@pytest.fixture
def client():
    d = display.Display()
    w = d.screen().root.create_window(
        20,
        20,
        320,
        180,
        0,
        X.CopyFromParent,
        X.InputOutput,
        X.CopyFromParent,
        background_pixel=0x112233,
    )
    w.set_wm_name("SnipTiles fixture")
    w.set_wm_class("unit", "Synthetic")
    w.map()
    d.sync()
    for _ in range(30):
        if w.get_attributes().map_state == X.IsViewable:
            break
        time.sleep(0.03)
    time.sleep(0.05)
    try:
        yield d, w
    finally:
        d.close()


def test_f8_coexists_with_desktop_shortcuts_and_requires_all_lock_states(client):
    d, _ = client
    key = d.keysym_to_keycode(XK.XK_F8)

    def grab(mask):
        failed = error.CatchError()
        d.screen().root.grab_key(key, mask, False, X.GrabModeAsync, X.GrabModeAsync, onerror=failed)
        d.sync()
        return failed.get_error()

    # XFCE reserves Ctrl+F8 and Alt+F8. Xvfb maps Num Lock to Mod2.
    assert grab(X.ControlMask) is None
    assert grab(X.Mod1Mask) is None
    with closing(InputDevice((1280, 800))):
        for mask in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
            assert isinstance(grab(mask), error.BadAccess)

    # A real conflict must block control and release any partial grabs.
    assert grab(X.LockMask) is None
    with pytest.raises(RuntimeError, match="F8 is in use"):
        InputDevice((1280, 800))
    assert grab(0) is None


def test_real_cover_does_not_contaminate_pixels(client):
    d, w = client
    assert any(item.xid == w.id and item.title == "SnipTiles fixture" for item in x11.windows())
    with x11.Window(w.id) as src:
        shield = d.screen().root.create_window(
            0,
            0,
            1200,
            760,
            0,
            X.CopyFromParent,
            X.InputOutput,
            X.CopyFromParent,
            background_pixel=0xAABBCC,
            override_redirect=True,
        )
        shield.map()
        d.sync()
        assert src.probe().state == WindowState.LIVE

        def paint(color):
            w.change_attributes(background_pixel=color)
            w.clear_area()
            d.sync()
            return src.read((0, 0, 70, 25))

        assert paint(0x112233)[:3] == bytes((51, 34, 17))
        assert paint(0x778899)[:3] == bytes((153, 136, 119))
        with pytest.raises(CaptureError):
            src.read((319, 0, 80, 24))


def test_unmap_then_restore_gets_fresh_backing_store(client):
    d, w = client
    with x11.Window(w.id) as src:
        assert src.probe().state == WindowState.LIVE
        w.unmap()
        d.sync()
        time.sleep(0.1)
        assert src.probe().state == WindowState.MINIMIZED
        with pytest.raises(CaptureError):
            src.read((0, 0, 64, 30))
        w.map()
        d.sync()
        time.sleep(0.15)
        w.change_attributes(background_pixel=0xFF9900)
        w.clear_area()
        d.sync()
        assert src.probe().state == WindowState.LIVE
        assert src.read((1, 1, 64, 30))[:3] == bytes((0, 153, 255))


def test_destroy_cannot_switch_to_another_window(client):
    d, w = client
    with x11.Window(w.id) as src:
        w.destroy()
        d.sync()
        assert src.probe().state == WindowState.CLOSED
        with pytest.raises(CaptureError):
            src.read((0, 0, 64, 30))


def test_resize_and_restore_requires_new_review(client):
    d, w = client
    with x11.Window(w.id) as src:
        assert src.probe().size == (320, 180)
        w.configure(width=360)
        d.sync()
        time.sleep(0.1)
        w.configure(width=320)
        d.sync()
        time.sleep(0.1)
        assert src.probe().state == WindowState.REVIEW


def test_exclude_controller_and_reject_root(client):
    d, w = client
    assert not any(x.xid == w.id for x in x11.windows({w.id}))
    with pytest.raises(CaptureError):
        x11.Window(d.screen().root.id)


@pytest.mark.parametrize(
    "kind", ["DOCK", "DESKTOP", "NOTIFICATION", "TOOLTIP", "MENU", "SPLASH", "DIALOG"]
)
def test_exclude_system_windows_before_redirecting(client, kind):
    from Xlib import Xatom

    d, w = client
    w.change_property(
        d.intern_atom("_NET_WM_WINDOW_TYPE"),
        Xatom.ATOM,
        32,
        [d.intern_atom("_NET_WM_WINDOW_TYPE_" + kind)],
    )
    d.sync()
    assert w.id not in [c.xid for c in x11.windows()]
    with pytest.raises(CaptureError):
        x11.Window(w.id)


def test_bare_panel_class_is_never_a_capture_target(client):
    d, w = client
    w.set_wm_class("xfce4-panel", "Xfce4-panel")
    d.sync()
    assert w.id not in [c.xid for c in x11.windows()]
    with pytest.raises(CaptureError):
        x11.Window(w.id)


def test_hidden_hint_on_still_mapped_window_clears_pixels_until_restored(client):
    from Xlib import Xatom

    d, w = client
    atom = d.intern_atom("_NET_WM_STATE")
    original = list(x11._property(w, "_NET_WM_STATE", Xatom.ATOM))
    with x11.Window(w.id) as source:
        before = source.probe()
        w.change_property(atom, Xatom.ATOM, 32, [*original, d.intern_atom("_NET_WM_STATE_HIDDEN")])
        d.sync()
        assert source.probe().state == WindowState.MINIMIZED
        with pytest.raises(CaptureError):
            source.read((0, 0, 32, 16))
        w.change_property(atom, Xatom.ATOM, 32, original)
        d.sync()
        assert source.probe().state == WindowState.LIVE
        assert source.probe().generation > before.generation


def test_reclassifying_an_open_target_revokes_it(client):
    d, w = client
    with x11.Window(w.id) as source:
        w.set_wm_class("xfce4-panel", "Xfce4-panel")
        d.sync()
        assert source.probe().state in (WindowState.REVIEW, WindowState.CLOSED)
        with pytest.raises(CaptureError):
            source.read((0, 0, 32, 16))


def test_real_crop_does_not_include_adjacent_pixels(client):
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    from sniptiles.engine import Engine
    from sniptiles.model import Crop, Layout, Tile

    d, w = client
    with x11.Window(w.id) as src:
        paint = w.create_gc(foreground=0xE2A530)
        w.fill_rectangle(paint, 43, 18, 55, 26)
        d.sync()
        e = Engine(Layout((Tile(0, Crop(43, 18, 55, 26)),)), {0: (src, src.probe().size)})
        decoded = GdkPixbuf.PixbufLoader.new_with_type("png")
        decoded.write(e.step()[0].png)
        decoded.close()
        image = decoded.get_pixbuf()
        assert (image.get_width(), image.get_height()) == (55, 26)
        data = image.get_pixels()
        for i in range(26):
            offset = i * image.get_rowstride()
            assert data[offset : offset + 165] == bytes.fromhex("e2a530") * 55
