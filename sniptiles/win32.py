"""Pointer-sized Win32 bindings and session notifications for the GTK editor."""

import asyncio
import ctypes as ct
from ctypes import wintypes as wt

user = ct.WinDLL("user32", use_last_error=True)
kernel = ct.WinDLL("kernel32", use_last_error=True)
wts = ct.WinDLL("wtsapi32", use_last_error=True)


def bind(dll, name, result, *args):
    func = getattr(dll, name)
    func.argtypes = args
    func.restype = result
    return func


_thread = bind(kernel, "GetCurrentThreadId", wt.DWORD)
_desktop = bind(user, "GetThreadDesktop", wt.HANDLE, wt.DWORD)
_info = bind(
    user, "GetUserObjectInformationW", wt.BOOL, wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD, wt.LPDWORD
)
_metrics = bind(user, "GetSystemMetrics", ct.c_int, ct.c_int)
_set_dpi = bind(user, "SetProcessDpiAwarenessContext", wt.BOOL, wt.HANDLE)


def init_dpi():
    # Process only. Establish physical pixels before GTK creates any windows.
    _set_dpi(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2


def interactive():
    """UOI_IO is false on a switched-out, locked or secure desktop."""
    active = wt.BOOL()
    return bool(
        _info(_desktop(_thread()), 6, ct.byref(active), ct.sizeof(active), None) and active.value
    )


def geometry():
    # SM_X/Y/CX/CYVIRTUALSCREEN. A monitor may start left of or above the primary.
    return tuple(_metrics(i) for i in range(76, 80))


_proc = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_create = bind(
    user,
    "CreateWindowExW",
    wt.HWND,
    wt.DWORD,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.DWORD,
    ct.c_int,
    ct.c_int,
    ct.c_int,
    ct.c_int,
    wt.HWND,
    wt.HMENU,
    wt.HINSTANCE,
    wt.LPVOID,
)
_subclass = bind(user, "SetWindowLongPtrW", wt.LPVOID, wt.HWND, ct.c_int, wt.LPVOID)
_call = bind(
    user, "CallWindowProcW", ct.c_ssize_t, wt.LPVOID, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM
)
_destroy = bind(user, "DestroyWindow", wt.BOOL, wt.HWND)
_register = bind(wts, "WTSRegisterSessionNotification", wt.BOOL, wt.HWND, wt.DWORD)
_unregister = bind(wts, "WTSUnRegisterSessionNotification", wt.BOOL, wt.HWND)


class MessageWindow:
    """Hidden top-level window for session, power or hotkey messages on GTK's thread."""

    def __init__(self, on_message):
        self.hwnd = _create(0, "STATIC", None, 0x80000000, 0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            raise ct.WinError(ct.get_last_error())

        @_proc
        def receive(hwnd, msg, wparam, lparam):
            on_message(msg, wparam)
            return _call(self.original, hwnd, msg, wparam, lparam)

        self.callback = receive
        self.original = _subclass(self.hwnd, -4, self.callback)  # GWLP_WNDPROC
        if not self.original:
            _destroy(self.hwnd)
            raise OSError("Could not listen for Windows messages.")

    def close(self):
        if self.hwnd:
            _subclass(self.hwnd, -4, self.original)
            _destroy(self.hwnd)
            self.hwnd = None
            self.callback = None


async def run_desktop(ui):
    """Keep asyncio's Windows socket support. Drain GTK without a busy loop."""
    from gi.repository import GLib

    from .lan import load_transport

    locked = False

    def notify(msg, code):
        nonlocal locked
        # WM_WTSSESSION_CHANGE: disconnect, logoff or lock. WM_POWERBROADCAST: suspend.
        if (msg == 0x02B1 and code in (2, 4, 6, 7)) or (msg == 0x0218 and code == 4):
            locked = True

    events = MessageWindow(notify)
    subscribed = _register(events.hwnd, 0)
    context = GLib.MainContext.default()
    task = asyncio.create_task(ui.run())
    # Warm libraries while the user selects a source. No socket is opened.
    warmup = asyncio.create_task(asyncio.to_thread(load_transport))
    inactive = False
    try:
        while not task.done() and not ui.finished.is_set():
            # Bound work per pass so a busy drawing area cannot starve WebRTC.
            for _ in range(32):
                if not context.iteration(False) or ui.finished.is_set():
                    break
            now_inactive = not interactive()
            if (locked or (now_inactive and not inactive)) and not ui.finished.is_set():
                ui.on_lock()
            locked = False
            inactive = now_inactive
            await asyncio.sleep(0.03 if ui.pairing or inactive else 0.016)
    finally:
        if subscribed:
            _unregister(events.hwnd)
        events.close()
        if not ui.finished.is_set():
            ui.destroy()
        # LAN.start reports any import error when the user tries to pair.
        await asyncio.gather(warmup, return_exceptions=True)
        await task
