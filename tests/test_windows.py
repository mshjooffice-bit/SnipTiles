"""Win32 adapter checks. Input is recorded in memory, never injected by pytest."""

import asyncio
import ctypes as ct
import os
import subprocess
import sys
import time
from ctypes import wintypes as wt
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Windows adapters", allow_module_level=True)

from sniptiles import wincapture, wininput
from sniptiles.control import KEYS
from sniptiles.engine import CaptureError, Engine, WindowState
from sniptiles.model import Crop, Layout, Tile
from sniptiles.surface import SurfaceBoard
from sniptiles.win32 import bind, user

native = pytest.mark.skipif(
    os.getenv("SNIPTILES_WINTEST") != "1", reason="Requires an interactive Windows test desktop"
)


@pytest.fixture
def recorded(monkeypatch):
    events = []

    def record(batch):
        events.extend(batch)
        return len(batch)

    monkeypatch.setattr(wininput, "_inject", record)
    monkeypatch.setattr(wininput, "_pressed", lambda vk: 0)
    monkeypatch.setattr(wininput, "interactive", lambda: True)
    monkeypatch.setattr(wininput, "_register", lambda *args: True)
    monkeypatch.setattr(wininput, "_unregister", lambda *args: True)
    device = wininput.InputDevice(wininput.geometry()[2:])
    try:
        yield device, events
    finally:
        device.close()


def test_unicode_and_shortcuts(recorded):
    device, events = recorded
    text = "Test \u0645\u0631\u062d\u0628\u0627 \U0001f44b"
    assert not device.type_text(text)
    units = memoryview(text.encode("utf-16-le")).cast("H")
    assert [(e.key.vk, e.key.scan, e.key.flags) for e in events] == [
        (0, unit, flag) for unit in units for flag in (4, 6)
    ]
    for keys in KEYS.values():
        events.clear()
        device.chord(keys)
        assert len(events) == len(keys) * 2
        assert all(e.type == 1 and e.key.vk != 0x77 for e in events)
        assert [e.key.vk for e in events[: len(keys)]] == [
            e.key.vk for e in reversed(events[len(keys) :])
        ]


def test_virtual_desktop_scroll_drag_and_stop(recorded, monkeypatch):
    device, events = recorded
    device.pointer("scroll", 0, 65535, 2)
    assert events[0].mouse.flags == 0xC001 and events[0].mouse.dy == 65535
    assert ct.c_long(events[1].mouse.data).value == -240
    device.pointer("down", 300, 500)
    device.pointer("move", 50, 600)
    device.release()
    assert events[-1].mouse.flags == 4 and not device.drag
    monkeypatch.setattr(wininput, "geometry", lambda: (-1366, 0, 2732, 768))
    assert device.stopped()
    with pytest.raises(RuntimeError):
        device.type_text("x")


def test_partial_injection_releases_modifier(recorded, monkeypatch):
    device, events = recorded

    def partial(batch):
        events.append(batch[0])
        return 1

    monkeypatch.setattr(wininput, "_inject", partial)
    with pytest.raises(OSError):
        device.chord(KEYS["Ctrl+A"])
    assert [(e.key.vk, e.key.flags) for e in events] == [(0x11, 0), (0x11, 2)]


def test_secure_desktop_and_changed_origin_stop_screen(monkeypatch):
    monkeypatch.setattr(wincapture, "interactive", lambda: False)
    with pytest.raises(CaptureError):
        wincapture.Screen()
    monkeypatch.setattr(wincapture, "interactive", lambda: True)
    monkeypatch.setattr(wincapture, "geometry", lambda: (-900, 0, 1800, 900))
    s = wincapture.Screen()
    monkeypatch.setattr(wincapture, "geometry", lambda: (0, 0, 1800, 900))
    assert s.probe().state == WindowState.REVIEW
    with pytest.raises(CaptureError):
        s.read((0, 0, 1, 1))
    s.close()
    assert s.probe().state == WindowState.CLOSED


@pytest.fixture
def target():
    # Own the fixture in a separate process. Never choose a personal window by title.
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("win_fixture.py"))],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        hwnd = int(proc.stdout.readline())
        time.sleep(0.25)
        item = next(c for c in wincapture.windows() if c.key[:2] == (hwnd, proc.pid))
        yield item
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=8)


@native
def test_real_window_occlusion_resize_minimize_and_loss(target, monkeypatch):
    from sniptiles.win32 import _create, _destroy

    show = bind(user, "ShowWindow", wt.BOOL, wt.HWND, ct.c_int)
    move = bind(user, "MoveWindow", wt.BOOL, wt.HWND, *([ct.c_int] * 5))
    hwnd = target.key[0]
    src = target.open()
    whole = target.open()
    whole.follow_resize = True
    board = SurfaceBoard(whole, "window")
    layout = Layout((Tile(0, Crop(10, 10, 50, 25)), Tile(0, Crop(80, 30, 60, 40))))
    engine = Engine(layout, {0: (src, src.size)})
    calls = []
    original = wincapture._print

    def paint(*args):
        calls.append(args[-1])
        return original(*args)

    monkeypatch.setattr(wincapture, "_print", paint)
    # Cover the white fixture with a solid black window in this process.
    cover = _create(0x08000008, "STATIC", "", 0x90000004, 20, 20, 360, 180, None, None, None, None)
    assert cover
    try:
        assert src.size == (360, 180)
        assert all(frame.png for frame in engine.step()) and calls == [3]
        assert engine.previous[0][:3] == b"\xff\xff\xff"
        assert all(frame.image is None for frame in engine.step())
        assert board.step()[0].jpeg.startswith(b"\xff\xd8")
        assert board.step()[0].image is None
        show(hwnd, 6)  # SW_MINIMIZE
        assert all(f.status == "minimized" and f.image is None for f in engine.step())
        show(hwnd, 4)  # SW_SHOWNOACTIVATE
        time.sleep(0.15)
        assert all(frame.png for frame in engine.step())
        assert move(hwnd, 20, 20, 520, 224, True)
        assert all(f.status == "review" and f.image is None for f in engine.step())
        assert board.step()[0].jpeg and whole.size == (520, 224)
        show(hwnd, 0)
        assert not board.step()[0].image
        with pytest.raises(CaptureError):
            target.open()
        post = bind(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        assert post(hwnd, 0x10, 0, 0)  # WM_CLOSE to the disposable fixture only.
        for _ in range(60):
            if whole.probe().state == WindowState.CLOSED:
                break
            time.sleep(0.02)
        assert board.step()[0].status == WindowState.CLOSED
    finally:
        _destroy(cover)
        src.close()
        whole.close()


@native
async def test_windows_editor_opens_real_source_and_stops(target, tmp_path):
    from sniptiles.desktop import Desktop
    from sniptiles.win32 import run_desktop

    ui = Desktop(tmp_path / "layout.json")
    job = asyncio.create_task(run_desktop(ui))
    try:
        ui.choose(0, target)
        assert ui.draw.dimensions() == (360, 180)
        ui.draw.select((20, 18), (220, 100))
        ui.add.clicked()
        assert ui.share.get_sensitive()
        ui.whole_window.clicked()
        assert ui.surface.kind == "window" and not ui.listen.get_sensitive()
        ui.stop.clicked()
        assert ui.draw.snapshot and ui.layout.tiles
        await asyncio.sleep(0.12)
    finally:
        ui.destroy()
        await asyncio.wait_for(job, 4)


@native
@pytest.mark.parametrize("mode", ["tiles", "window"])
async def test_native_capture_over_real_webrtc(target, mode):
    import json

    from gi.repository import GdkPixbuf
    from test_recovery import peer, wait_until

    from sniptiles.lan import LAN, networks

    if not networks():
        pytest.skip("Private test adapter required")
    source = target.open()
    if mode == "tiles":
        board = Engine(Layout((Tile(0, Crop(10, 30, 96, 44)),)), {0: (source, source.size)})
        size = (96, 44)
    else:
        board = SurfaceBoard(source, mode)
        size = source.size
    link = LAN(board, networks()[0], trust_lan=True)
    try:
        await link.start()
        async with peer(link, link.gate.secret) as (channel, inbox):
            channel.send("auth:" + link.gate.proof)
            challenge = json.loads(await asyncio.wait_for(inbox.get(), 4))
            assert link.approve(challenge["code"])
            assert json.loads(await asyncio.wait_for(inbox.get(), 4))["type"] == "grant"
            status = json.loads(await asyncio.wait_for(inbox.get(), 4))
            assert status["kind"] == mode and status["states"] == ["live"]
            frame = await asyncio.wait_for(inbox.get(), 4)
            assert int.from_bytes(frame[7:9], "big") == 1
            loader = GdkPixbuf.PixbufLoader.new()
            loader.write(frame[9:])
            loader.close()
            image = loader.get_pixbuf()
            assert (image.get_width(), image.get_height()) == size
            assert min(image.get_pixels()[:3]) >= 250
            channel.send(frame[:5])
            await wait_until(lambda: link.flow.delivered == 1)
            assert not link.allow_control()
    finally:
        await link.close()
        source.close()


def test_bounded_screen_buffer_and_jpeg(monkeypatch):
    from gi.repository import GdkPixbuf

    monkeypatch.setattr(wincapture, "interactive", lambda: True)
    monkeypatch.setattr(wincapture, "geometry", lambda: (0, 0, 1366, 768))
    # Use only a generated in-memory GDI bitmap. Never copy the personal display.
    with wincapture._bitmap(1366, 768) as (dc, bits):
        ct.memset(bits, 220, 1366 * 768 * 4)
        monkeypatch.setattr(wincapture, "_get_dc", lambda hwnd: dc)
        monkeypatch.setattr(wincapture, "_release_dc", lambda hwnd, handle: None)
        board = SurfaceBoard(wincapture.Screen(), "screen")
        image = board.step()[0].jpeg
        loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
        loader.write(image)
        loader.close()
        decoded = loader.get_pixbuf()
        assert (decoded.get_width(), decoded.get_height()) == (1280, 720)
        assert abs(decoded.get_pixels()[0] - 220) < 3
        assert board.step()[0].image is None
        ct.memset(bits, 10, 1366 * 60 * 4)
        assert board.step()[0].jpeg.startswith(b"ST")
        board.source.close()


@native
async def test_gtk_dispatches_emergency_hotkey(recorded, tmp_path):
    from sniptiles.desktop import Desktop
    from sniptiles.win32 import run_desktop

    ui = Desktop(tmp_path / "layout.json")
    task = asyncio.create_task(run_desktop(ui))
    device, _ = recorded
    post = bind(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    try:
        assert not device.stopped()
        assert post(device.events.hwnd, 0x0312, 1, 0)  # WM_HOTKEY only to our own hidden window
        for _ in range(100):
            if device.stopped():
                break
            await asyncio.sleep(0.02)
        assert device.stopped()
    finally:
        ui.destroy()
        await asyncio.wait_for(task, 4)


@native
def test_windows_demo_entry_point(tmp_path):
    proc = subprocess.Popen(
        [sys.executable, "-m", "sniptiles", "--demo"],
        env={**os.environ, "LOCALAPPDATA": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                pytest.fail("The Windows demo exited during startup.")
            own = [
                item
                for item in wincapture.windows()
                if item.key[1] == proc.pid and item.title == "SnipTiles"
            ]
            if own:
                break
            time.sleep(0.2)
        else:
            pytest.fail("Demo window did not appear.")
        post = bind(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        assert wincapture._identity(own[0].key[0]) == own[0].key
        assert post(own[0].key[0], 0x10, 0, 0)
        output = proc.communicate(timeout=15)[0]
        assert proc.returncode == 0 and b"Traceback" not in output and b"CRITICAL" not in output
        assert not (tmp_path / "SnipTiles/layout.json").exists()
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)
