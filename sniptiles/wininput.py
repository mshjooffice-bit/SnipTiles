"""Win32 input for a separately approved screen session. No clipboard or layout changes."""

import ctypes as ct
from contextlib import suppress
from ctypes import wintypes as wt

from .win32 import MessageWindow, bind, geometry, interactive, user


class _Mouse(ct.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("data", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", wt.WPARAM),
    ]


class _Keyboard(ct.Structure):
    _fields_ = [
        ("vk", wt.WORD),
        ("scan", wt.WORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", wt.WPARAM),
    ]


class _Event(ct.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Keyboard)]


class _Input(ct.Structure):
    _anonymous_ = ("event",)
    _fields_ = [("type", wt.DWORD), ("event", _Event)]


_send = bind(user, "SendInput", wt.UINT, wt.UINT, ct.POINTER(_Input), ct.c_int)
_cursor = bind(user, "GetCursorPos", wt.BOOL, wt.LPPOINT)
_pressed = bind(user, "GetAsyncKeyState", wt.SHORT, ct.c_int)
_register = bind(user, "RegisterHotKey", wt.BOOL, wt.HWND, ct.c_int, wt.UINT, wt.UINT)
_unregister = bind(user, "UnregisterHotKey", wt.BOOL, wt.HWND, ct.c_int)

_KEYS = {
    "Control_L": 0x11,
    "Alt_L": 0x12,
    "Shift_L": 0x10,
    "Return": 0x0D,
    "Escape": 0x1B,
    "BackSpace": 0x08,
    "Tab": 0x09,
    "space": 0x20,
    "Delete": 0x2E,
    "Prior": 0x21,
    "Next": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "Left": 0x25,
    "Up": 0x26,
    "Right": 0x27,
    "Down": 0x28,
    "F2": 0x71,
    "F4": 0x73,
    "F5": 0x74,
    "F11": 0x7A,
}
_KEYS.update({letter: ord(letter.upper()) for letter in "acvxyzsfnwptlrbui"})
_F8 = 0x77
_KEYUP = 0x02
_UNICODE = 0x04
_MOVE = 0x0001 | 0x4000 | 0x8000  # MOVE | VIRTUALDESK | ABSOLUTE
_LEFT_DOWN, _LEFT_UP, _RIGHT_DOWN, _RIGHT_UP, _WHEEL = 2, 4, 8, 16, 0x0800


def _key(vk, flags, scan=0):
    return _Input(type=1, key=_Keyboard(vk, scan, flags))


def _mouse(flags, x=0, y=0, data=0):
    return _Input(type=0, mouse=_Mouse(x, y, data, flags))


def _inject(events):
    count = len(events)
    return _send(count, (_Input * count)(*events), ct.sizeof(_Input))


def _dispatch(events):
    sent = _inject(events)
    if sent != len(events):
        # A partial batch may have pressed a modifier or mouse button.
        for event in reversed(events[:sent]):
            if event.type == 1 and not event.key.flags & _KEYUP:
                k = event.key
                _inject([_key(k.vk, k.flags | _KEYUP, k.scan)])
            elif event.type == 0 and event.mouse.flags in (_LEFT_DOWN, _RIGHT_DOWN):
                _inject([_mouse(event.mouse.flags << 1)])
        raise OSError("Windows did not accept all input events.")


class InputDevice:
    def __init__(self, size):
        self.bounds = geometry()
        if self.bounds[2:] != size or not interactive():
            raise RuntimeError("The active desktop changed.")
        self.drag = self.emergency = False
        self.events = MessageWindow(self._message)
        if not _register(self.events.hwnd, 1, 0x4000, _F8):  # MOD_NOREPEAT
            self.events.close()
            raise RuntimeError("The emergency stop key F8 is in use.")

    def _message(self, msg, code):
        if msg == 0x0312 and code == 1:  # WM_HOTKEY
            self.emergency = True

    def stopped(self):
        return (
            self.emergency
            or not self.events.hwnd
            or not interactive()
            or geometry() != self.bounds
            or bool(_pressed(_F8) & 0x8000)
        )

    def _check(self):
        if self.stopped():
            raise RuntimeError("Control stopped.")
        if any(_pressed(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
            raise RuntimeError("Release desktop modifiers before sending input.")

    def chord(self, names):
        self._check()
        keys = [_KEYS[name] for name in names]
        events = []
        for up, group in ((0, keys), (_KEYUP, reversed(keys))):
            for vk in group:
                extended = 1 if 0x21 <= vk <= 0x2E else 0
                events.append(_key(vk, up | extended))
        _dispatch(events)

    def type_text(self, text):
        self._check()
        # VK_PACKET uses UTF-16 code units, including both halves of a surrogate pair.
        units = memoryview(text.encode("utf-16-le")).cast("H")
        events = [_key(0, _UNICODE | up, unit) for unit in units for up in (0, _KEYUP)]
        _dispatch(events)
        return False

    def pointer(self, op, x, y, steps=0):
        self._check()
        events = [_mouse(_MOVE, x, y)]
        if op == "down":
            events.append(_mouse(_LEFT_DOWN))
        elif op in ("click", "right"):
            button = _LEFT_DOWN if op == "click" else _RIGHT_DOWN
            events.extend((_mouse(button), _mouse(button << 1)))
        elif op == "scroll":
            events.append(_mouse(_WHEEL, data=-120 * steps))
        _dispatch(events)
        if op == "down":
            self.drag = True

    def position(self):
        point = wt.POINT()
        if not _cursor(ct.byref(point)):
            return None
        x, y, w, h = self.bounds
        return [
            min(65535, max(0, round(65535 * value / max(1, length - 1))))
            for value, length in ((point.x - x, w), (point.y - y, h))
        ]

    def release(self):
        if self.drag:
            _dispatch([_mouse(_LEFT_UP)])
            self.drag = False

    def close(self):
        if self.events.hwnd:
            with suppress(OSError):
                self.release()
            _unregister(self.events.hwnd, 1)
            self.events.close()
