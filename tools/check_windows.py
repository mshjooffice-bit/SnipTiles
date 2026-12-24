r"""Opt-in WebRTC + SendInput check on a temporary Windows desktop only.

Run from the checkout with .windows\python.exe -m tools.check_windows --isolated.
The desktop switches briefly. Never inject events into the user's desktop.
"""

import asyncio
import ctypes as ct
import json
import queue
import sys
import threading
import time
import uuid
from ctypes import wintypes as wt
from pathlib import Path

from sniptiles import win32, wininput
from sniptiles.lan import LAN, networks
from sniptiles.surface import SurfaceBoard
from sniptiles.win32 import bind, user
from sniptiles.wincapture import Screen

_create = bind(
    user,
    "CreateDesktopW",
    wt.HANDLE,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.LPVOID,
    wt.DWORD,
    wt.DWORD,
    wt.LPVOID,
)
_close = bind(user, "CloseDesktop", wt.BOOL, wt.HANDLE)
_switch = bind(user, "SwitchDesktop", wt.BOOL, wt.HANDLE)
_assign = bind(user, "SetThreadDesktop", wt.BOOL, wt.HANDLE)
_front = bind(user, "SetForegroundWindow", wt.BOOL, wt.HWND)
_get_front = bind(user, "GetForegroundWindow", wt.HWND)
_focus = bind(user, "SetFocus", wt.HWND, wt.HWND)
_peek = bind(user, "PeekMessageW", wt.BOOL, wt.LPMSG, wt.HWND, wt.UINT, wt.UINT, wt.UINT)
_translate = bind(user, "TranslateMessage", wt.BOOL, wt.LPMSG)
_dispatch = bind(user, "DispatchMessageW", ct.c_ssize_t, wt.LPMSG)
_read = bind(user, "GetWindowTextW", ct.c_int, wt.HWND, wt.LPWSTR, ct.c_int)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


async def exercise(hwnd, iface, peer):
    events = []

    def drain():
        msg = wt.MSG()
        while _peek(ct.byref(msg), None, 0, 0, 1):
            if msg.hWnd == hwnd:
                events.append(msg.message)
                if msg.message in (0x204, 0x205):
                    continue  # Count right clicks without opening a modal context menu.
            _translate(ct.byref(msg))
            _dispatch(ct.byref(msg))

    def guard():
        check(win32.interactive() and _get_front() == hwnd, "Test desktop lost focus.")

    async def wait_for(condition, message):
        end = time.monotonic() + 2.5
        while True:
            drain()
            if condition():
                return
            check(time.monotonic() < end, message)
            await asyncio.sleep(0.01)

    _front(hwnd)
    _focus(hwnd)
    await wait_for(lambda: _get_front() == hwnd, "Could not focus disposable field.")
    guard()
    board = SurfaceBoard(Screen(), "screen")
    link = LAN(board, iface, trust_lan=True)
    await link.start()

    async def receive_frame(ch, inbox):
        parts = []
        while True:
            data = await asyncio.wait_for(inbox.get(), 3)
            if isinstance(data, bytes):
                parts.append(data[9:])
                if len(parts) == int.from_bytes(data[7:9], "big"):
                    check(parts[0][:2] == b"\xff\xd8", "Missing full JPEG.")
                    ch.send(data[:5])
                    await wait_for(lambda: link.flow.delivered, "Frame was not acknowledged.")
                    return

    try:
        async with peer(link, link.gate.secret) as (ch, inbox):
            ch.send("auth:" + link.gate.proof)
            verify = json.loads(await asyncio.wait_for(inbox.get(), 3))
            check(link.approve(verify["code"]), "Pairing failed.")
            grant = json.loads(await asyncio.wait_for(inbox.get(), 3))
            await receive_frame(ch, inbox)
            check(not link.control and link.allow_control(), "Screen control was unavailable.")
            token = link.control.token
            seq = 0

            async def send(*args):
                nonlocal seq
                guard()
                seq += 1
                ch.send("input:" + json.dumps([token, seq, *args]))
                await wait_for(lambda: link.control and link.control.seq == seq, "Input refused.")

            x, y = (round(65535 * 125 / n) for n in board.initial.size)
            await send("click", x, y)
            await send("right", x, y)
            await send("scroll", x, y, -1)
            await send("down", x, y)
            await send("move", x + 4000, y + 2000)
            await send("up")
            await wait_for(
                lambda: (
                    events.count(0x201) >= 2
                    and events.count(0x202) >= 2
                    and 0x204 in events
                    and 0x205 in events
                    and 0x20A in events
                    and 0x200 in events
                ),
                "Missing pointer, button or wheel events.",
            )
            sample = "SnipTiles 123 \u0645\u0631\u062d\u0628\u0627"
            buf = ct.create_unicode_buffer(128)

            def equals(text):
                _read(hwnd, buf, len(buf))
                return buf.value == text

            await send("text", sample)
            await wait_for(lambda: equals(sample), "Unicode round trip failed.")
            await send("key", "Ctrl+A")
            await send("key", "Backspace")
            await wait_for(lambda: equals(""), "Shortcut failed.")
            print(
                "Verified screen JPEG, pairing, mouse, drag, wheel, English, Arabic and shortcuts."
            )
            ch.send("pause")
            await wait_for(lambda: link.peer is None and link.control_paused, "Pause failed.")

        async with peer(link, grant["ticket"], resume=True) as (ch, inbox):
            ch.send("auth:" + grant["proof"])
            await receive_frame(ch, inbox)
            await wait_for(
                lambda: link.control and link.control.token != token,
                "Fresh control grant did not arrive.",
            )
            guard()
            wininput._dispatch([wininput._key(0x77, 0), wininput._key(0x77, 2)])
            await wait_for(lambda: link.control is None, "F8 did not revoke control.")
            print("Verified reconnect, fresh control grant and F8 revocation.")
    finally:
        await link.close()
        board.source.close()


def main():
    if sys.argv[1:] != ["--isolated"]:
        sys.exit("This test requires explicit --isolated and briefly switches desktops.")
    win32.init_dpi()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from test_recovery import peer

    check(win32.interactive(), "Start from an unlocked desktop.")
    check(networks(), "Private adapter required.")
    iface = networks()[0]
    original = win32._desktop(win32._thread())
    private = _create("SnipTiles-" + uuid.uuid4().hex, None, None, 0, 0x01FF, None)
    check(private, "Cannot create an isolated desktop.")
    switched = threading.Event()
    errors = queue.Queue()

    def worker():
        hwnd = None
        try:
            check(_assign(private) and not win32.interactive(), "Isolation unavailable.")
            hwnd = win32._create(
                0, "EDIT", "", 0x90800004, 50, 50, 800, 450, None, None, None, None
            )
            check(hwnd, "Could not create the disposable test field.")
            check(_switch(private), "Cannot activate the test desktop.")
            switched.set()
            check(win32.interactive(), "Cannot confirm isolation.")
            asyncio.run(exercise(hwnd, iface, peer))
        except BaseException as exc:
            errors.put(exc)
        finally:
            if switched.is_set():
                _switch(original)
            if hwnd:
                win32._destroy(hwnd)
            _assign(original)

    thread = threading.Thread(target=worker, daemon=True)
    try:
        thread.start()
        thread.join(timeout=14)
        check(not thread.is_alive(), "Timed out on the temporary desktop.")
        if not errors.empty():
            raise errors.get()
    finally:
        if switched.is_set() and not win32.interactive():
            check(_switch(original), "Could not restore the original desktop.")
        _close(private)
    print("Original desktop restored.")


if __name__ == "__main__":
    main()
