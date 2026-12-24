"""Native Windows capture. Only Screen is allowed to copy from the display DC."""

import ctypes as ct
import os
import threading
from contextlib import contextmanager
from ctypes import wintypes as wt
from dataclasses import dataclass

import cairo

from .engine import CaptureError, View, WindowState
from .win32 import bind, geometry, interactive, user

gdi = ct.WinDLL("gdi32", use_last_error=True)
dwm = ct.WinDLL("dwmapi", use_last_error=True)
INT = ct.c_int
_enum_proc = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
_enum = bind(user, "EnumWindows", wt.BOOL, _enum_proc, wt.LPARAM)
_thread = bind(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, wt.LPDWORD)
_visible = bind(user, "IsWindowVisible", wt.BOOL, wt.HWND)
_iconic = bind(user, "IsIconic", wt.BOOL, wt.HWND)
_hung = bind(user, "IsHungAppWindow", wt.BOOL, wt.HWND)
_class_name = bind(user, "GetClassNameW", INT, wt.HWND, wt.LPWSTR, INT)
_text = bind(user, "GetWindowTextW", INT, wt.HWND, wt.LPWSTR, INT)
_style = bind(user, "GetWindowLongW", wt.LONG, wt.HWND, INT)
_rect = bind(user, "GetClientRect", wt.BOOL, wt.HWND, wt.LPRECT)
_dpi = bind(user, "GetDpiForWindow", wt.UINT, wt.HWND)
_affinity = bind(user, "GetWindowDisplayAffinity", wt.BOOL, wt.HWND, wt.LPDWORD)
_attribute = bind(dwm, "DwmGetWindowAttribute", wt.LONG, wt.HWND, wt.DWORD, wt.LPVOID, wt.DWORD)
_print = bind(user, "PrintWindow", wt.BOOL, wt.HWND, wt.HDC, wt.UINT)
_get_dc = bind(user, "GetDC", wt.HDC, wt.HWND)
_release_dc = bind(user, "ReleaseDC", INT, wt.HWND, wt.HDC)
_create_dc = bind(gdi, "CreateCompatibleDC", wt.HDC, wt.HDC)
_delete_dc = bind(gdi, "DeleteDC", wt.BOOL, wt.HDC)
_select = bind(gdi, "SelectObject", wt.HANDLE, wt.HDC, wt.HANDLE)
_delete = bind(gdi, "DeleteObject", wt.BOOL, wt.HANDLE)
_flush = bind(gdi, "GdiFlush", wt.BOOL)
_create_dib = bind(
    gdi,
    "CreateDIBSection",
    wt.HBITMAP,
    wt.HDC,
    wt.LPVOID,
    wt.UINT,
    ct.POINTER(wt.LPVOID),
    wt.HANDLE,
    wt.DWORD,
)
_stretch = bind(
    gdi, "StretchBlt", wt.BOOL, wt.HDC, INT, INT, INT, INT, wt.HDC, INT, INT, INT, INT, wt.DWORD
)
_mode = bind(gdi, "SetStretchBltMode", INT, wt.HDC, INT)
_origin = bind(gdi, "SetBrushOrgEx", wt.BOOL, wt.HDC, INT, INT, wt.LPPOINT)

_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_SYSTEM = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
}
_painters = threading.BoundedSemaphore(2)


def _supported(w, h):
    return min(w, h) > 0 and max(w, h) <= 8192 and w * h <= 9_000_000


def _bounds(box, size):
    x, y, w, h = box
    if min(x, y) < 0 or not _supported(w, h) or x + w > size[0] or y + h > size[1]:
        raise CaptureError("Invalid capture rectangle.")


@contextmanager
def _bitmap(w, h):
    """Top-down 32-bit BI_RGB. Re-select the original object on every exit."""
    if not _supported(w, h):
        raise CaptureError("Unsupported capture dimensions.")
    dc = _create_dc(None)
    if not dc:
        raise CaptureError("Cannot allocate a drawing context.")
    # BITMAPINFOHEADER, negative height requests top-down rows. No color table.
    header = (wt.LONG * 10)(40, w, -h, (32 << 16) | 1)
    bits = wt.LPVOID()
    bitmap = _create_dib(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
    old = _select(dc, bitmap) if bitmap else None
    try:
        if not old or not bits.value:
            raise CaptureError("Cannot allocate a capture bitmap.")
        yield dc, bits.value
    finally:
        if old:
            _select(dc, old)
        if bitmap:
            _delete(bitmap)
        _delete_dc(dc)


def _pixels(bits, size, writable):
    length = size[0] * size[1] * 4
    if writable:
        # Cairo can retain this buffer. Avoid an intermediate full-frame bytes copy.
        return bytearray((ct.c_ubyte * length).from_address(bits))
    return ct.string_at(bits, length)


def _blit(src, rect, size, *, display=False, writable=False):
    """Downsample in GDI before copying to Python, including multi-monitor screens."""
    w, h = size
    with _bitmap(w, h) as (dc, bits):
        if rect[2:] != size:
            _mode(dc, 4)  # HALFTONE
            _origin(dc, 0, 0, None)
        op = _SRCCOPY | _CAPTUREBLT if display else _SRCCOPY
        if not _stretch(dc, 0, 0, w, h, src, *rect, op) or not _flush():
            raise CaptureError("Windows could not copy the selected pixels.")
        return _pixels(bits, size, writable)


def _image(raw, width, height):
    return cairo.ImageSurface.create_for_data(raw, cairo.FORMAT_RGB24, width, height)


class Screen:
    def __init__(self):
        self.initial = geometry()
        self.size = self.initial[2:]
        self.state = WindowState.LIVE
        if not _supported(*self.size) or not interactive():
            raise CaptureError("Check the active desktop and display dimensions.")

    def close(self):
        self.state = WindowState.CLOSED

    def probe(self):
        if self.state == WindowState.LIVE and (geometry() != self.initial or not interactive()):
            self.state = WindowState.REVIEW
        return View(self.state, self.size)

    def _copy(self, box, size, *, writable=False):
        _bounds(box, self.size)
        if self.probe().state != WindowState.LIVE:
            raise CaptureError("The desktop changed.")
        dc = _get_dc(None)
        if not dc:
            raise CaptureError("Cannot open the active desktop.")
        try:
            x, y, w, h = box
            rect = (self.initial[0] + x, self.initial[1] + y, w, h)
            pixels = _blit(dc, rect, size, display=True, writable=writable)
        finally:
            _release_dc(None, dc)
        if self.probe().state != WindowState.LIVE:
            raise CaptureError("The desktop changed during capture.")
        return pixels

    def read(self, box):
        return self._copy(box, box[2:])

    def scaled(self, width, height):
        return _image(self._copy((0, 0, *self.size), (width, height), writable=True), width, height)


def _identity(hwnd):
    pid = wt.DWORD()
    thread = _thread(hwnd, ct.byref(pid))
    name = ct.create_unicode_buffer(256)
    if not thread or pid.value == os.getpid() or not _class_name(hwnd, name, len(name)):
        return None
    # Exclude shell surfaces, tool windows and child windows on open as well as in the list.
    if name.value in _SYSTEM or _style(hwnd, -20) & 0x80 or _style(hwnd, -16) & 0x40000000:
        return None
    return hwnd, pid.value, thread, name.value


def _hidden(hwnd):
    cloaked = wt.DWORD()
    return (
        not _visible(hwnd)
        or _iconic(hwnd)
        or _attribute(hwnd, 14, ct.byref(cloaked), ct.sizeof(cloaked)) != 0
        or bool(cloaked.value)
    )


def _protected(hwnd):
    affinity = wt.DWORD()
    return bool(_affinity(hwnd, ct.byref(affinity)) and affinity.value)


@dataclass(frozen=True)
class Choice:
    key: tuple
    title: str

    def open(self):
        return Window(self.key)


def windows():
    items = []

    @_enum_proc
    def collect(hwnd, _):
        key = _identity(hwnd)
        if key and not _hidden(hwnd) and not _protected(hwnd):
            title = ct.create_unicode_buffer(512)
            if _text(hwnd, title, len(title)) and title.value.strip():
                items.append(Choice(key, title.value.strip()))
        return True

    if not interactive() or not _enum(collect, 0):
        raise CaptureError("Cannot list application windows.")
    return items


class Window:
    def __init__(self, key):
        self.key = key
        self.hwnd = key[0]
        self.follow_resize = False
        self.state = WindowState.LIVE
        self.generation = 0
        self.size = None
        self.dpi = None
        self._first_frame = True
        if self.probe().state != WindowState.LIVE:
            raise CaptureError("Window unavailable. Restore it or select another application.")

    def close(self):
        self.state = WindowState.CLOSED

    def probe(self):
        if self.state not in (WindowState.CLOSED, WindowState.REVIEW):
            hwnd = self.hwnd
            rect = wt.RECT()
            if _identity(hwnd) != self.key:
                self.state = WindowState.CLOSED
            elif not interactive() or _protected(hwnd):
                self.state = WindowState.REVIEW
            elif _hidden(hwnd):
                if self.state != WindowState.MINIMIZED:
                    self.generation += 1
                self.state = WindowState.MINIMIZED
            elif not _rect(hwnd, ct.byref(rect)) or not _supported(rect.right, rect.bottom):
                self.state = WindowState.REVIEW
            else:
                size, dpi = (rect.right, rect.bottom), _dpi(hwnd)
                self.state = WindowState.LIVE
                if self.size and (size != self.size or dpi != self.dpi):
                    self.generation += 1
                    if not self.follow_resize:
                        self.state = WindowState.REVIEW
                self.size, self.dpi = size, dpi
        return View(self.state, self.size or (0, 0), self.generation)

    def _paint(self, boxes, output=None):
        view = self.probe()
        if view.state != WindowState.LIVE or _hung(self.hwnd):
            raise CaptureError("Window unavailable.")
        for box in boxes:
            _bounds(box, view.size)
        result = []
        done = threading.Event()

        def paint():
            try:
                with _bitmap(*view.size) as (dc, bits):
                    # PW_CLIENTONLY | PW_RENDERFULLCONTENT. Never sample the
                    # screen under this window, even if the window is covered.
                    if not _print(self.hwnd, dc, 3) or not _flush():
                        return
                    for box in boxes:
                        if box == (0, 0, *view.size) and output in (None, view.size):
                            result.append(_pixels(bits, view.size, output is not None))
                        else:
                            result.append(
                                _blit(dc, box, output or box[2:], writable=output is not None)
                            )
            except CaptureError:
                result.clear()
            finally:
                _painters.release()
                done.set()

        # PrintWindow is synchronous and the target can hang. Bound both the
        # wait and the number of workers, and never reuse a late result.
        if not _painters.acquire(blocking=False):
            raise CaptureError("Capture is busy.")
        try:
            threading.Thread(target=paint, daemon=True).start()
        except RuntimeError as exc:
            _painters.release()
            raise CaptureError("Cannot start capture.") from exc
        # Allow for a cold process and paged-out DWM resources on the first
        # sample. Keep subsequent waits short enough for session heartbeats.
        timeout = 1.6 if self._first_frame else 0.5
        self._first_frame = False
        if not done.wait(timeout) or len(result) != len(boxes) or self.probe() != view:
            raise CaptureError("Window changed or did not respond.")
        return result

    def read_many(self, boxes):
        return self._paint(boxes)

    def read(self, box):
        return self.read_many([box])[0]

    def scaled(self, width, height):
        raw = self._paint([(0, 0, *self.size)], (width, height))[0]
        return _image(raw, width, height)
