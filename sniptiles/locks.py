"""Best-effort lock/suspend notifications. Some window managers have no lock bus."""

from contextlib import contextmanager

from gi.repository import Gio, GLib


@contextmanager
def lock_signals(callback):
    watches = []

    def receive(_bus, _sender, _path, _interface, member, args):
        if member == "Lock" or (args.unpack() and args.unpack()[0] is True):
            callback()

    for kind, signals in (
        (
            Gio.BusType.SESSION,
            (
                ("org.freedesktop.ScreenSaver", "ActiveChanged"),
                ("org.gnome.ScreenSaver", "ActiveChanged"),
                ("org.xfce.ScreenSaver", "ActiveChanged"),
                ("org.cinnamon.ScreenSaver", "ActiveChanged"),
            ),
        ),
        (
            Gio.BusType.SYSTEM,
            (
                ("org.freedesktop.login1.Session", "Lock"),
                ("org.freedesktop.login1.Manager", "PrepareForSleep"),
            ),
        ),
    ):
        try:
            conn = Gio.bus_get_sync(kind, None)
        except GLib.Error:
            continue
        for interface, member in signals:
            sid = conn.signal_subscribe(
                None, interface, member, None, None, Gio.DBusSignalFlags.NONE, receive
            )
            watches.append((conn, sid))
    try:
        yield
    finally:
        for bus, watch in watches:
            bus.signal_unsubscribe(watch)
