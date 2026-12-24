import asyncio
import os

import pytest

from sniptiles import desktop

pytestmark = pytest.mark.skipif(
    os.getenv("SNIPTILES_XTEST") != "1" and os.getenv("SNIPTILES_WINTEST") != "1",
    reason="Requires tools/test-display or a Windows test desktop",
)


@pytest.fixture
def panel(tmp_path):
    ui = desktop.Desktop(tmp_path / "layout.json")
    try:
        yield ui
    finally:
        ui.destroy()


def test_english_layout_and_counter_with_rtl_desktop(tmp_path):
    gtk = desktop.Gtk
    original = gtk.Widget.get_default_direction()
    gtk.Widget.set_default_direction(gtk.TextDirection.RTL)
    ui = desktop.Desktop(tmp_path / "board.json")
    try:
        assert ui.screen.get_parent() is ui.actions
        assert ui.screen.get_style_context().has_class("primary")
        assert ui.screen.get_label() == "Share entire screen"
        assert ui.title_text.get_text() == "Select a window"
        assert ui.detail.get_text() == "Drag to select a region."
        assert not ui.draw.message and not ui.selection.get_text() and not ui.slots.get_children()
        assert ui.share.get_label() == "Connect phone" and ui.sample.get_label() == "Try demo"
        assert ui.count.get_text() == "0/3"
        ui.choose(0, None)
        for index in range(3):
            y = 10 + 35 * index
            ui.draw.select((10, y), (200, y + 30))
            ui.add.clicked()
            assert ui.count.get_text() == f"{index + 1}/3"
        for w in (ui, ui.count, ui.side, ui.share, ui.screen, *ui.slots.get_children()):
            assert w.get_direction() == gtk.TextDirection.LTR
        ui.remove(1)
        assert ui.count.get_text() == "2/3"
        ui.clear.clicked()
        assert ui.count.get_text() == "0/3"
    finally:
        ui.destroy()
        gtk.Widget.set_default_direction(original)


def test_demo_to_saved_profile_requires_fresh_selection(panel):
    panel.sample.clicked()
    assert len(panel.layout.tiles) == 3
    assert panel.share.get_sensitive()
    panel.save.clicked()
    panel.clear.clicked()
    assert not panel.layout.tiles
    panel.load.clicked()
    assert len(panel.layout.tiles) == 3
    assert not panel.sources
    assert not panel.share.get_sensitive()


def test_pointer_crop_is_bounded_and_uses_image_coordinates(panel):
    panel.choose(0, None)
    panel.draw.select((50, 40), (400, 130))
    panel.bottom.set_active(True)
    panel.add.clicked()
    crop = panel.layout.tiles[0].crop
    assert (crop.x, crop.y, crop.width, crop.height, crop.bottom) == (50, 190, 350, 90, True)
    panel.remove(0)
    assert not panel.layout.tiles


async def test_cancel_pairing_leaves_no_server(panel):
    panel.sample.clicked()
    panel.share.clicked()
    assert not panel.listen.get_sensitive()
    assert panel.session is None
    panel.trust.set_active(True)
    panel.listen.clicked()
    for _ in range(80):
        if panel.session and panel.session.url and panel.session.origin:
            break
        await asyncio.sleep(0.02)
    assert panel.session and panel.session.url.startswith("http")
    assert not panel.clear.is_sensitive()
    panel.stop.clicked()
    await asyncio.sleep(0.25)
    assert panel.session is None and panel.clear.is_sensitive()


def test_too_small_source_does_not_enable_sharing(panel):
    from sniptiles.model import Crop, Layout, Tile

    panel.layout = Layout((Tile(0, Crop(500, 10, 300, 50)),))
    panel.choose(0, None)
    assert not panel.share.get_sensitive()


def test_snapshot_is_local_and_closing_drops_handle(panel):
    panel.choose(0, None)
    source = panel.sources[0][0]
    panel.clear.clicked()
    assert not panel.sources
    assert source.probe().state == "closed"
    assert panel.draw.snapshot is None


def test_lock_hides_local_snapshot_and_cancels_consent(panel):
    panel.sample.clicked()
    panel.share.clicked()
    panel.on_lock()
    assert not panel.pairing and panel.draw.snapshot is None
    assert not panel.sources and len(panel.layout.tiles) == 3


def test_large_preview_keeps_source_coordinates_but_bounds_backing_image(panel):
    panel.choose(0, None)
    src = panel.sources[0][0]
    src.size = (2400, 1320)
    src._frame = -1
    panel.sources[0] = (src, src.size)
    panel.resnapshot()
    assert panel.draw.dimensions() == (2400, 1320)
    assert panel.draw.snapshot.get_width() <= 1024
    panel.draw.select((2000, 1190), (2300, 1280))
    panel.add.clicked()
    assert panel.layout.tiles[0].crop.box((2400, 1320)) == (2000, 1190, 300, 90)


@pytest.mark.skipif(os.name == "nt", reason="X11 capture")
def test_window_list_to_selection_and_destruction(panel):
    import time

    from gi.repository import Gtk
    from Xlib import X, display

    d = display.Display()
    try:
        win = d.screen().root.create_window(
            10,
            10,
            500,
            268,
            0,
            X.CopyFromParent,
            X.InputOutput,
            X.CopyFromParent,
            background_pixel=0x334455,
        )
        win.set_wm_name("SnipTiles test target")
        win.set_wm_class("Synthetic", "Editor")
        win.map()
        d.sync()
        time.sleep(0.2)
        panel.pick[0].clicked()

        def find(widget):
            if isinstance(widget, Gtk.Button) and widget.get_label() == "SnipTiles test target":
                return widget
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    found = find(child)
                    if found:
                        return found
            return None

        chosen = find(panel._picker)
        assert chosen is not None
        chosen.clicked()
        assert panel.draw.dimensions() == (500, 268)
        panel.draw.select((20, 20), (200, 80))
        panel.add.clicked()
        assert panel.share.get_sensitive()
        win.destroy()
        d.sync()
        panel.resnapshot()
        panel.render()
        assert not panel.share.get_sensitive()
        assert panel.sources[0][0].probe().state == "closed"
    finally:
        d.close()


def test_picker_accepts_backend_without_x11_handles(tmp_path):
    from dataclasses import dataclass

    from sniptiles.demo import Demo

    @dataclass
    class Pick:
        key: str
        title: str

        def open(self):
            return Demo(0)

    pick = Pick("video-track", "Video input")
    ui = desktop.Desktop(tmp_path / "board.json", catalog=lambda: [pick])
    try:
        ui.choose(0, pick)
        ui.choose(1, pick)
        assert tuple(ui.sources) == (0,)
        assert ui.draw.dimensions() == Demo(0).size
    finally:
        ui.destroy()


async def test_immediate_cancel_does_not_leave_a_listening_socket(panel):
    panel.sample.clicked()
    panel.share.clicked()
    if not panel.interfaces:
        pytest.skip("Private IPv4 adapter required")
    panel.trust.set_active(True)
    panel.listen.clicked()
    session = panel.session
    panel.stop.clicked()
    await asyncio.gather(panel._start_task, panel._cleanup_task)
    assert panel.session is None and not panel.starting
    assert not session.origin and session._runner is None and not session.url


def test_source_states_are_actionable_without_showing_stale_preview(panel):
    from sniptiles.engine import WindowState

    panel.examples()
    source = panel.sources[0][0]
    for state, word in [
        (WindowState.MINIMIZED, "minimized"),
        (WindowState.REVIEW, "review"),
        (WindowState.CLOSED, "closed"),
    ]:
        source.state = state
        panel._refresh()
        panel.render()
        assert panel.draw.snapshot is None
        assert word in panel.draw.message.lower() and not panel.share.is_sensitive()


def test_paused_view_has_its_own_state_and_stop_button(panel):
    import time

    from sniptiles.session import Session

    panel.examples()
    panel.prepare()
    link = panel.session = Session(panel.current())
    now = time.monotonic()
    link.remote = "192.168.10.5"
    assert link.gate.claim(link.gate.secret, now)
    assert link.approve(link.gate.challenge(now))
    link.suspend()
    panel.status()
    assert panel.badge.get_text() == "Paused"
    assert "stop" in panel.stop.get_label().lower()
    assert "resume" in panel.info.get_text().lower()
    panel.session = None


def test_failed_code_shows_remaining_attempts_until_corrected(panel):
    import time

    from sniptiles.session import Session

    panel.examples()
    panel.prepare()
    link = panel.session = Session(panel.current())
    now = time.monotonic()
    link.remote = "192.168.10.5"
    assert link.gate.claim(link.gate.secret, now)
    code = link.gate.challenge(now)
    panel.status()
    assert not panel.pin_hint.get_visible()
    assert not panel.allow.get_sensitive()
    panel.pin.set_text(str((int(code) + 1) % 1000000).zfill(6))
    assert panel.allow.get_sensitive()
    panel.confirm()
    panel.status()
    assert panel.pin_hint.get_visible() and "2 attempts" in panel.pin_hint.get_text()
    panel.session = None


def test_escape_ends_a_drag_even_before_mouse_up(panel):
    from types import SimpleNamespace

    panel.choose(0, None)
    panel.draw.origin = (20, 20)
    panel.draw.select((20, 20), (400, 75))
    panel._key(None, SimpleNamespace(keyval=desktop.Gdk.KEY_Escape))
    assert not panel.draw.origin and not panel.draw.pending and not panel.add.is_sensitive()
