"""Local XTEST adapter. Only created by a deliberate desktop control grant."""

from contextlib import suppress

from Xlib import XK, X, display, error
from Xlib.ext import xtest


class InputDevice:
    def __init__(self, size):
        self.conn = d = display.Display()
        self.drag = False
        try:
            if not d.has_extension("XTEST"):
                raise RuntimeError("XTEST is unavailable.")
            self.root = d.screen().root
            self.size = size
            self.stop_key = self._key("F8")
            # AnyModifier also claims desktop shortcuts like XFCE's Alt+F8.
            # Grab plain F8 in every lock state, using the server's modifier map.
            masks = {0, X.LockMask}
            locks = {XK.XK_Caps_Lock, XK.XK_Num_Lock, XK.XK_Scroll_Lock}
            for index, keys in enumerate(d.get_modifier_mapping()):
                if any(d.keycode_to_keysym(key, 0) in locks for key in keys if key):
                    masks |= {mask | (1 << index) for mask in masks}
            failed = error.CatchError()
            for mask in sorted(masks):
                self.root.grab_key(
                    self.stop_key, mask, False, X.GrabModeAsync, X.GrabModeAsync, onerror=failed
                )
            d.sync()
            if failed.get_error():
                raise RuntimeError("The emergency stop key F8 is in use.")
        except Exception:
            self.close()
            raise

    def stopped(self):
        if self.conn is None:
            return True
        while self.conn.pending_events():
            ev = self.conn.next_event()
            if ev.type == X.KeyPress and ev.detail == self.stop_key:
                return True
        return False

    def _key(self, name):
        key = self.conn.keysym_to_keycode(XK.string_to_keysym(name))
        if not key:
            raise RuntimeError("Key unavailable in the current keyboard layout.")
        return key

    def chord(self, names):
        self._press([self._key(name) for name in names])

    def _press(self, keys):
        down = []
        try:
            for key in keys:
                xtest.fake_input(self.conn, X.KeyPress, key)
                down.append(key)
        finally:
            for key in reversed(down):
                xtest.fake_input(self.conn, X.KeyRelease, key)
            self.conn.flush()

    def type_text(self, text):
        """Send a committed string. Return whether it required a clipboard read."""
        from gi.repository import Gdk, Gtk

        # Resolve the whole commit before typing anything. Never switch the
        # desktop layout or remap keys, even for a mixed-language commit.
        screen = Gdk.Display.get_default()
        keymap = Gdk.Keymap.get_for_display(screen)
        state = self.root.query_pointer().mask
        if state & (X.ControlMask | X.ShiftMask | X.Mod1Mask | X.Mod4Mask | X.Mod5Mask):
            raise RuntimeError("Release desktop modifiers before typing.")
        group = (state >> 13) & 3
        shift = self._key("Shift_L")
        strokes = []
        for char in text[:32]:
            sym = Gdk.unicode_to_keyval(ord(char))
            keys = keymap.get_entries_for_keyval(sym).keys
            stroke = None
            for key in keys:
                for flags in (0, X.ShiftMask):
                    translated = keymap.translate_keyboard_state(
                        key.keycode, Gdk.ModifierType(state | flags), group
                    )
                    if translated.keyval == sym:
                        stroke = (shift, key.keycode) if flags else (key.keycode,)
                        break
                if stroke:
                    break
            if not stroke:
                break
            strokes.append(stroke)
        if len(strokes) == len(text):
            for stroke in strokes:
                self._press(stroke)
            return False

        # Unmapped Unicode uses the existing clipboard fallback. Never read
        # previous contents or request clipboard persistence.
        board = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        board.set_text(text, -1)
        Gdk.Display.get_default().sync()
        self.chord(("Control_L", "v"))
        return True

    def pointer(self, op, x, y, steps=0):
        w, h = self.size
        xtest.fake_input(
            self.conn,
            X.MotionNotify,
            root=self.root.id,
            x=round(x * (w - 1) / 65535),
            y=round(y * (h - 1) / 65535),
        )
        if op == "down":
            self.drag = True
            xtest.fake_input(self.conn, X.ButtonPress, 1)
        elif op != "move":
            button = {"click": 1, "right": 3, "scroll": 4 if steps < 0 else 5}[op]
            for _ in range(abs(steps) or 1):
                xtest.fake_input(self.conn, X.ButtonPress, button)
                xtest.fake_input(self.conn, X.ButtonRelease, button)
        self.conn.flush()

    def position(self):
        point = self.root.query_pointer()
        return [
            round(65535 * p / max(1, d - 1))
            for p, d in zip((point.root_x, point.root_y), self.size, strict=True)
        ]

    def release(self):
        if self.drag:
            xtest.fake_input(self.conn, X.ButtonRelease, 1)
            self.conn.flush()
            self.drag = False

    def close(self):
        if self.conn is not None:
            with suppress(Exception):
                self.release()
                self.conn.sync()
            self.conn.close()
            self.conn = None
