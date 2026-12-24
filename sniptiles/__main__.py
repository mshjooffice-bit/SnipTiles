"""Entry point for the desktop application."""

import argparse
import asyncio
import os
import signal
import ssl
import sys
from pathlib import Path

from . import __version__

WINDOWS = sys.platform == "win32"


def doctor():
    from .lan import networks

    results = []

    def report(name, passed, detail):
        print(f"[{'OK' if passed else '!!'}] {name}  {detail}")
        results.append(passed)

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        import cairo
        from gi.repository import Gtk

        if not WINDOWS:
            from gi.events import GLibEventLoopPolicy
        report(
            "GTK 3",
            Gtk.init_check()[0] if WINDOWS else bool(GLibEventLoopPolicy),
            f"{gi.__version__} PyGObject, {cairo.version} Pycairo, GTK {Gtk.get_major_version()}",
        )
    except (ValueError, ImportError):
        report(
            "GTK 3",
            False,
            "Run setup.cmd." if WINDOWS else "Install PyGObject 3.50+, GTK 3 and python3-gi-cairo.",
        )
    if WINDOWS:
        from .win32 import geometry, interactive

        w, h = geometry()[2:]
        report("Windows desktop", interactive(), f"{w} x {h} pixels")
    else:
        check_x11(report)
    adapters = networks()
    report("LAN", bool(adapters), f"{len(adapters)} eligible private IPv4 adapter(s)")
    print("This check opens no listener and reads no window pixels.")
    return 0 if all(results) else 1


def check_x11(report):
    from Xlib import display

    try:
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            raise RuntimeError
        d = display.Display()
        ok = d.has_extension("Composite") and d.intern_atom(
            "_NET_CLIENT_LIST_STACKING", only_if_exists=True
        )
        report(
            "X11",
            bool(ok),
            "XComposite and EWMH" if ok else "Check the compositor and window manager.",
        )
        d.close()
    except Exception:
        report("X11", False, "Sign in to a Linux X11 session with an EWMH window manager.")


async def run(profile, tls, preferred, demo):
    from .desktop import Desktop

    ui = Desktop(profile, tls, preferred)
    if demo:
        ui.examples()
    if WINDOWS:
        from .win32 import run_desktop

        return await run_desktop(ui)
    from .locks import lock_signals

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, ui.destroy)
    with lock_signals(ui.on_lock):
        await ui.run()


def main():
    parser = argparse.ArgumentParser(
        description="Share regions, a window or a desktop with one nearby browser."
    )
    parser.add_argument("--version", action="version", version=f"SnipTiles {__version__}")
    parser.add_argument(
        "--doctor", action="store_true", help="check dependencies, desktop and LAN availability"
    )
    parser.add_argument("--demo", action="store_true", help="open a board with synthetic data only")
    parser.add_argument(
        "--cert", type=Path, help="trusted TLS PEM certificate chain for the selected IP"
    )
    parser.add_argument("--key", type=Path, help="private key for --cert")
    parser.add_argument("--prefer-ip", help="preselect a local interface by private IPv4 address")
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error("Supply both --cert and --key.")
    # GTK only draws 2D widgets here. Avoid loading a software OpenGL stack on small machines.
    os.environ.setdefault("GDK_GL", "disable")
    if WINDOWS:
        from .win32 import init_dpi

        init_dpi()
    if args.doctor:
        return doctor()
    if not WINDOWS and (
        not os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland"
    ):
        parser.error("This version requires a Linux X11 desktop. Run --doctor for details.")
    tls = None
    if args.cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            tls.load_cert_chain(args.cert, args.key)
        except (OSError, ValueError) as err:
            parser.error(f"Cannot load TLS credentials: {err}")
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        if not WINDOWS:
            from gi.events import GLibEventLoopPolicy
        from gi.repository import Gtk
    except (ImportError, ValueError):
        parser.error(
            "GTK 3 unavailable. Run setup.cmd."
            if WINDOWS
            else "GTK 3 and PyGObject 3.50+ are required. Run --doctor."
        )
    if not Gtk.init_check()[0]:
        parser.error("Cannot open display.")
    if WINDOWS:
        profile = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SnipTiles" / "layout.json"
        try:
            asyncio.run(run(profile, tls, args.prefer_ip, args.demo))
        except KeyboardInterrupt:
            return 130
        return 0
    profile = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "sniptiles"
        / "layout.json"
    )
    try:
        with asyncio.Runner(loop_factory=GLibEventLoopPolicy().get_event_loop) as runner:
            runner.run(run(profile, tls, args.prefer_ip, args.demo))
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
