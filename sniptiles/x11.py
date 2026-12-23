"""Separate, explicit X11 capture sources. No root fallback for a window."""

import os
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass

from Xlib import X, Xatom, display, error
from Xlib.ext import composite

from .engine import CaptureError, View, WindowState
from .model import Box

_X_ERRORS = (error.XError, error.ConnectionClosedError, error.DisplayError, OSError)


@dataclass(frozen=True)
class Choice:
    xid: int
    title: str
    owner: tuple[int, str]

    @property
    def key(self):
        return self.xid

    def open(self):
        return Window(self.xid, self.owner)


def _property(w, name, kind, limit=256):
    p = w.get_property(w.display.get_atom(name), kind, 0, limit)
    return p.value if p is not None else ()


def _owner(w):
    pid = _property(w, "_NET_WM_PID", Xatom.CARDINAL, 1)
    cls = _property(w, "WM_CLASS", Xatom.STRING)
    return (int(pid[0]) if len(pid) else 0, bytes(cls).decode("latin1", "replace"))


def _clients(d):
    return _property(d.screen().root, "_NET_CLIENT_LIST_STACKING", Xatom.WINDOW, 4096)


_SYSTEM_CLASSES = {
    "xfce4-panel",
    "xfdesktop",
    "xfwm4",
    "plasmashell",
    "gnome-shell",
    "mate-panel",
    "lxpanel",
    "tint2",
    "cinnamon",
    "xfce4-notifyd",
    "xfce4-screensaver",
    "light-locker",
}


def _eligible(w, owner):
    if owner[0] == os.getpid() or _SYSTEM_CLASSES.intersection(owner[1].casefold().split("\0")):
        return False
    types = _property(w, "_NET_WM_WINDOW_TYPE", Xatom.ATOM)
    if len(types) and types[0] != w.display.get_atom("_NET_WM_WINDOW_TYPE_NORMAL"):
        return False
    state = _property(w, "_NET_WM_STATE", Xatom.ATOM)
    return not (
        w.display.get_atom("_NET_WM_STATE_SKIP_TASKBAR") in state
        or len(_property(w, "WM_TRANSIENT_FOR", Xatom.WINDOW, 1))
    )


def _hidden(w):
    flags = _property(w, "_NET_WM_STATE", Xatom.ATOM)
    state = _property(w, "WM_STATE", w.display.get_atom("WM_STATE"), 2)
    return (
        w.display.get_atom("_NET_WM_STATE_HIDDEN") in flags
        or w.display.get_atom("_NET_WM_STATE_SHADED") in flags
        or bool(len(state) and state[0] == 3)
    )  # ICCCM IconicState


def windows(excluded=()) -> list[Choice]:
    entries = []
    d = display.Display()
    try:
        for xid in reversed(_clients(d)):
            if xid in excluded:
                continue
            w = d.create_resource_object("window", xid)
            try:
                user = _owner(w)
                if (
                    w.get_attributes().map_state != X.IsViewable
                    or not _eligible(w, user)
                    or _hidden(w)
                ):
                    continue
                name = _property(w, "_NET_WM_NAME", X.AnyPropertyType)
                if not len(name):
                    name = _property(w, "WM_NAME", X.AnyPropertyType)
                title = " ".join(bytes(name).decode("utf8", "replace").split())[:140]
                if title:
                    entries.append(Choice(xid, title, user))
            except _X_ERRORS:
                continue
        return entries
    finally:
        d.close()


class Window(AbstractContextManager):
    def __init__(self, xid: int, owner=None):
        self.xid = xid
        self._conn = None
        self._pix = None
        self._size = (0, 0)
        self._generation = 0
        self._dead = False
        self._review = False
        self.follow_resize = False
        try:
            self._conn = d = display.Display()
            d.set_error_handler(self._on_error)
            if not d.has_extension("Composite") or xid not in _clients(d):
                raise CaptureError(
                    "Select a visible application on an X11 desktop with XComposite."
                )
            v = d.composite_query_version()
            if (v.major_version, v.minor_version) < (0, 2):
                raise CaptureError("XComposite 0.2 or newer is required.")
            w = self._window = d.create_resource_object("window", xid)
            w.change_attributes(event_mask=X.StructureNotifyMask | X.PropertyChangeMask)
            self._visibility_atoms = {d.display.get_atom(a) for a in ("_NET_WM_STATE", "WM_STATE")}
            self._identity_atoms = {
                d.display.get_atom(a)
                for a in ("_NET_WM_WINDOW_TYPE", "_NET_WM_PID", "WM_CLASS", "WM_TRANSIENT_FOR")
            }
            self._owner = _owner(w)
            if owner is not None and self._owner != owner:
                raise CaptureError("The window changed. Select it again.")
            if not _eligible(w, self._owner) or _hidden(w):
                raise CaptureError(
                    "Choose a normal application window. Panels and system windows are excluded."
                )
            self._hidden = False
            geo = w.get_geometry()
            self._size = (geo.width, geo.height)
            self._border = geo.border_width
            attr = w.get_attributes()
            info = d.display.info
            formats = [f for f in info.pixmap_formats if f.depth == geo.depth]
            visuals = [
                vis
                for depth in d.screen().allowed_depths
                for vis in depth.visuals
                if vis.visual_id == attr.visual
            ]
            if (
                not formats
                or formats[0].bits_per_pixel != 32
                or info.image_byte_order != X.LSBFirst
                or not visuals
                or (visuals[0].red_mask, visuals[0].green_mask, visuals[0].blue_mask)
                != (0xFF0000, 0xFF00, 0xFF)
            ):
                raise CaptureError("This X11 pixel format is not supported.")
            if geo.width * geo.height > 9_000_000 or max(self._size) > 8192:
                raise CaptureError("Resize the window to 4K or smaller before adding it.")
            w.composite_redirect_window(composite.RedirectAutomatic)
            d.sync()
            if self.probe().state != WindowState.LIVE:
                raise CaptureError("Window not available. Restore it and try again.")
        except Exception as exc:
            self.close()
            if isinstance(exc, _X_ERRORS):
                raise CaptureError("Cannot open this window.") from exc
            raise

    def _on_error(self, err, request):
        self._dead = True

    def _drop_pix(self):
        if self._pix is not None:
            self._pix.free()
            self._pix = None
        self._generation += 1

    def _events(self):
        d = self._conn
        while d.pending_events():
            ev = d.next_event()
            if ev.type == X.PropertyNotify:
                if ev.atom in self._visibility_atoms:
                    self._hidden = _hidden(self._window)
                if ev.atom in self._identity_atoms:
                    if _owner(self._window) != self._owner or not _eligible(
                        self._window, self._owner
                    ):
                        self._review = True
                        self._drop_pix()
            elif ev.type == X.DestroyNotify:
                self._dead = True
            elif ev.type in (X.MapNotify, X.UnmapNotify):
                self._drop_pix()
            elif ev.type == X.ConfigureNotify and (
                (ev.width, ev.height) != self._size or ev.border_width != self._border
            ):
                if (
                    self.follow_resize
                    and ev.width * ev.height <= 9_000_000
                    and max(ev.width, ev.height) <= 8192
                ):
                    self._size = (ev.width, ev.height)
                    self._border = ev.border_width
                else:
                    self._review = True
                self._drop_pix()

    def _state(self):
        if self._dead or self._conn is None:
            return WindowState.CLOSED
        w = self._window
        attr = w.get_attributes()
        self._events()
        if self._dead:
            return WindowState.CLOSED
        if self._review:
            return WindowState.REVIEW
        if attr.map_state != X.IsViewable or self._hidden:
            if self._pix:
                self._drop_pix()
            return WindowState.MINIMIZED
        if self._pix is None:
            if _owner(w) != self._owner:
                self._dead = True
                return WindowState.CLOSED
            # NameWindowPixmap can race an unmap. BadMatch here is recoverable.
            failed = error.CatchError(error.BadMatch)
            pix = w.composite_name_window_pixmap(onerror=failed)
            self._conn.sync()
            if failed.get_error():
                self._conn.display.free_resource_id(pix.id)
                return WindowState.MINIMIZED
            self._pix = pix
            if self._dead:
                return WindowState.CLOSED
        return WindowState.LIVE

    def probe(self) -> View:
        try:
            state = self._state()
        except _X_ERRORS:
            self._dead = True
            state = WindowState.CLOSED
        if state == WindowState.CLOSED:
            self.close()
        return View(state, self._size, self._generation)

    def read(self, box: Box) -> bytes:
        x, y, w, h = box
        if min(x, y) < 0 or min(w, h) < 1 or x + w > self._size[0] or y + h > self._size[1]:
            raise CaptureError("Crop outside of source.")
        if self._pix is None or self._dead or self._review:
            raise CaptureError("Source unavailable.")
        try:
            im = self._pix.get_image(
                x + self._border, y + self._border, w, h, X.ZPixmap, 0xFFFFFFFF
            )
            if im is None or len(im.data) != w * h * 4:
                raise CaptureError("Short X11 image.")
            return im.data
        except _X_ERRORS as exc:
            raise CaptureError("Capture interrupted.") from exc

    def close(self):
        if self._conn is not None:
            # Disconnect releases both our automatic redirection and all named pixmaps.
            with suppress(*_X_ERRORS):
                self._conn.close()
            self._conn = None
        self._pix = None
        self._dead = True

    def __exit__(self, *args):
        self.close()


class Screen(AbstractContextManager):
    """All displays on the default X root. Never constructed by the window picker."""

    def __init__(self):
        self._conn = None
        self._dead = False
        self._changed = False
        try:
            self._conn = d = display.Display()
            self._root = d.screen().root
            self._root.change_attributes(event_mask=X.StructureNotifyMask)
            g = self._root.get_geometry()
            self.size = (g.width, g.height)
            attr = self._root.get_attributes()
            info = d.display.info
            if (
                max(self.size) > 8192
                or g.width * g.height > 9_000_000
                or info.image_byte_order != X.LSBFirst
                or not any(
                    f.depth == g.depth and f.bits_per_pixel == 32 for f in info.pixmap_formats
                )
                or not any(
                    v.visual_id == attr.visual
                    and (v.red_mask, v.green_mask, v.blue_mask) == (0xFF0000, 0xFF00, 0xFF)
                    for depth in d.screen().allowed_depths
                    for v in depth.visuals
                )
            ):
                raise CaptureError("Unsupported screen size or pixel format. Maximum 9 megapixels.")
        except Exception as exc:
            self.close()
            if isinstance(exc, CaptureError):
                raise
            raise CaptureError("Screen capture unavailable on this X11 display.") from exc

    def probe(self):
        if self._conn is None:
            return View(WindowState.CLOSED, self.size)
        try:
            g = self._root.get_geometry()
            if (g.width, g.height) != self.size:
                self._changed = True
            while self._conn.pending_events():
                event = self._conn.next_event()
                if event.type == X.ConfigureNotify and (event.width, event.height) != self.size:
                    self._changed = True
        except _X_ERRORS:
            self.close()
            return View(WindowState.CLOSED, self.size)
        return View(WindowState.REVIEW if self._changed else WindowState.LIVE, self.size)

    def read(self, box):
        x, y, w, h = box
        if (
            not self._conn
            or self._changed
            or min(x, y) < 0
            or min(w, h) < 1
            or x + w > self.size[0]
            or y + h > self.size[1]
        ):
            raise CaptureError("Invalid screen region.")
        try:
            result = self._root.get_image(x, y, w, h, X.ZPixmap, 0xFFFFFFFF)
            if result is None or len(result.data) != w * h * 4:
                raise CaptureError("Screen read interrupted.")
            return result.data
        except _X_ERRORS as exc:
            raise CaptureError("Screen read interrupted.") from exc

    def close(self):
        if self._conn is not None:
            with suppress(*_X_ERRORS):
                self._conn.close()
            self._conn = None

    def __exit__(self, *args):
        self.close()
