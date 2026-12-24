"""Short-lived input authority for one approved full-desktop data channel."""

import json
import secrets
import time
from collections import deque

SPECIAL = {
    "Enter": "Return",
    "Esc": "Escape",
    "Tab": "Tab",
    "Backspace": "BackSpace",
    "Delete": "Delete",
    "Space": "space",
    "Left": "Left",
    "Right": "Right",
    "Up": "Up",
    "Down": "Down",
    "Home": "Home",
    "End": "End",
    "PgUp": "Prior",
    "PgDn": "Next",
    "F2": "F2",
    "F5": "F5",
    "F11": "F11",
}
KEYS = {label: (key,) for label, key in SPECIAL.items()}
for letter in "acvxyzsfnwptlrbui":
    KEYS["Ctrl+" + letter.upper()] = ("Control_L", letter)
KEYS.update(
    {
        "Alt+Tab": ("Alt_L", "Tab"),
        "Alt+F4": ("Alt_L", "F4"),
        "Shift+Tab": ("Shift_L", "Tab"),
        "Ctrl+Tab": ("Control_L", "Tab"),
        "Ctrl+Shift+V": ("Control_L", "Shift_L", "v"),
        "Ctrl+Shift+Z": ("Control_L", "Shift_L", "z"),
        "Ctrl+Left": ("Control_L", "Left"),
        "Ctrl+Right": ("Control_L", "Right"),
        "Shift+Left": ("Shift_L", "Left"),
        "Shift+Right": ("Shift_L", "Right"),
    }
)


class Control:
    """No retained modifiers. Commands must belong to this exact grant and epoch."""

    def __init__(self, device):
        self.device = device
        self.token = secrets.token_urlsafe(24)
        self.seq = 0
        self.touched = self.refill = time.monotonic()
        self.drag_until = 0.0
        self.credit = 32.0
        self.text_credit = 512.0
        self._pending = deque()
        self._paste_until = 0.0

    def check(self, now):
        if not self.token or now - self.touched >= 120 or self.device.stopped():
            return False
        if self.drag_until and now >= self.drag_until:
            self.device.release()
            self.drag_until = 0
        return True

    def handle(self, payload, now, *, dispatch=True):
        if len(payload) > 2048 or not self.token:
            return False
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            return False
        if not isinstance(data, list) or not 3 <= len(data) <= 6:
            return False
        token, seq, op, *args = data
        if (
            not isinstance(token, str)
            or not token.isascii()
            or not secrets.compare_digest(self.token, token)
            or type(seq) is not int
            or seq != self.seq + 1
            or type(op) is not str
        ):
            return False
        self.credit = min(32, self.credit + max(0, now - self.refill) * 55)
        self.text_credit = min(512, self.text_credit + max(0, now - self.refill) * 120)
        self.refill = now
        if self.credit < 1 or not self.check(now):
            return False
        self.credit -= 1
        self.seq = seq
        self.touched = now
        if op in ("move", "down", "click", "right", "scroll"):
            if (
                len(args) != (3 if op == "scroll" else 2)
                or any(type(n) is not int for n in args)
                or not all(0 <= n <= 65535 for n in args[:2])
                or (op == "scroll" and not 1 <= abs(args[2]) <= 4)
            ):
                return False
        elif op == "text" and len(args) == 1 and type(args[0]) is str:
            text = args[0]
            if not 1 <= len(text) <= self.text_credit or not all(
                c.isprintable() or c in "\u200c\u200d" for c in text
            ):
                return False
            self.text_credit -= len(text)
            if dispatch and self._pending and self._pending[-1][0] == "text":
                previous = self._pending[-1][1]
                if len(previous[0]) + len(text) <= 512:
                    previous[0] += text
                    return self.flush(now)
        elif op == "key" and len(args) == 1 and type(args[0]) is str:
            if args[0] not in KEYS:
                return False
        elif op != "up" or args:
            # Release of the grant, or malformed input, takes effect immediately.
            return False
        if len(self._pending) >= 12:
            return False
        if not dispatch:
            return True
        self._pending.append((op, args, now))
        return self.flush(now)

    def flush(self, now):
        # Clipboard reads happen asynchronously. Never overwrite a paste in the
        # same event-loop turn or let Enter overtake it. The existing 50 ms
        # control guard drains short bursts after rechecking the live grant.
        while self.token and self._pending and now >= self._paste_until:
            op, args, arrived = self._pending.popleft()
            if now - arrived > 0.25 or (self.drag_until and op not in ("move", "up")):
                return False
            if op == "up":
                self.device.release()
                self.drag_until = 0
            elif op == "key":
                self.device.chord(KEYS[args[0]])
            elif op == "text":
                if self.device.type_text(args[0]):
                    self._paste_until = max(now, time.monotonic()) + 0.045
            else:
                self.device.pointer(op, *args)
                if op == "down" or self.drag_until:
                    self.drag_until = now + 2
        return bool(self.token)

    def pause(self):
        self.token = ""
        self._pending.clear()
        self.drag_until = 0.0
        self.device.release()
        return self.device

    def close(self):
        self._pending.clear()
        self.token = ""
        self.device.close()
