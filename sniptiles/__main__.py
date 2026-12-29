"""Entry point for the desktop application."""

import argparse
import asyncio
import os
import signal
import ssl
import sys
from pathlib import Path

from . import __version__, platforms


def doctor():
    results = []

    def report(name, passed, detail):
        print(f"[{'OK' if passed else '!!'}] {name}  {detail}")
        results.append(passed)

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        import cairo
        from gi.repository import Gtk

        if platforms.X11:
            from gi.events import GLibEventLoopPolicy
        report(
            "GTK 3",
            bool(GLibEventLoopPolicy) if platforms.X11 else Gtk.init_check()[0],
            f"{gi.__version__} PyGObject, {cairo.version} Pycairo, GTK {Gtk.get_major_version()}",
        )
    except (ValueError, ImportError, OSError):
        report("GTK 3", False, gtk_help())
    if platforms.MACOS:
        from .macos import check_desktop

        check_desktop(report)
        print("Offline demo only. Run with --demo. Capture, sharing and control are disabled.")
    elif platforms.WINDOWS:
        from .win32 import geometry, interactive

        w, h = geometry()[2:]
        report("Windows desktop", interactive(), f"{w} x {h} pixels")
    elif platforms.X11:
        check_x11(report)
    if not platforms.MACOS:
        from .lan import networks

        adapters = networks()
        report("LAN", bool(adapters), f"{len(adapters)} eligible private IPv4 adapter(s)")
    print("This check opens no listener and reads no window pixels.")
    return 0 if all(results) else 1


def gtk_help():
    if platforms.MACOS:
        return "Use the macOS demo environment described in docs/macos.md."
    if platforms.WINDOWS:
        return "Run setup.cmd."
    return "Install PyGObject 3.50+, GTK 3 and python3-gi-cairo."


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
    if platforms.WINDOWS:
        from .win32 import run_desktop

        return await run_desktop(ui)
    if platforms.MACOS:
        from .macos import run_desktop

        return await run_desktop(ui)
    from .locks import lock_signals

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, ui.destroy)
    with lock_signals(ui.on_lock):
        await ui.run()


def main():
    parser = argparse.ArgumentParser(
        description="Try the offline editor with --demo. Sharing is unavailable on macOS."
        if platforms.MACOS
        else "Share regions, a window or a desktop with one nearby browser."
    )
    parser.add_argument("--version", action="version", version=f"SnipTiles {__version__}")
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="check the offline demo environment"
        if platforms.MACOS
        else "check dependencies, desktop and LAN availability",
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
    if platforms.MACOS and not args.doctor:
        if not args.demo:
            parser.error("macOS currently supports only the offline demo. Use --demo.")
        if args.cert or args.prefer_ip is not None:
            parser.error("Network options are unavailable in the offline macOS demo.")
    # GTK only draws 2D widgets here. Avoid loading a software OpenGL stack on small machines.
    os.environ.setdefault("GDK_GL", "disable")
    if platforms.WINDOWS:
        from .win32 import init_dpi

        init_dpi()
    elif platforms.MACOS:
        os.environ["GDK_BACKEND"] = "quartz"
    elif not platforms.X11:
        parser.error("Unsupported desktop platform.")
    if args.doctor:
        return doctor()
    if platforms.X11 and (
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
        if platforms.X11:
            from gi.events import GLibEventLoopPolicy
        from gi.repository import Gtk
    except (ImportError, ValueError, OSError):
        parser.error("GTK 3 unavailable. " + gtk_help())
    if not Gtk.init_check()[0]:
        parser.error("Cannot open display.")
    if platforms.MACOS:
        from .macos import check_desktop

        def require(name, passed, detail):
            if not passed:
                parser.error(f"{name}: {detail}")

        check_desktop(require)
    profile = platforms.profile_path()
    try:
        if platforms.X11:
            with asyncio.Runner(loop_factory=GLibEventLoopPolicy().get_event_loop) as runner:
                runner.run(run(profile, tls, args.prefer_ip, args.demo))
        else:
            asyncio.run(run(profile, tls, args.prefer_ip, args.demo))
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
