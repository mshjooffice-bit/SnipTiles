"""Main-thread GTK integration for the macOS demo."""

import asyncio
import signal
import threading
from contextlib import ExitStack
from importlib.resources import files


def check_desktop(report):
    """Check only the offline editor's libraries and display, without TCC prompts."""
    try:
        import gi
        from AppKit import NSWorkspace

        gi.require_version("Gdk", "3.0")
        gi.require_foreign("cairo")
        from gi.repository import Gdk, GdkPixbuf, GLib
    except (ImportError, ValueError, OSError):
        report("macOS", False, "Install PyObjC Cocoa and GTK with Cairo. See docs/macos.md.")
        return
    display = Gdk.Display.get_default()
    if not display or "Quartz" not in display.__gtype__.name:
        report("macOS", False, "Open the demo in a graphical session with the GTK Quartz backend.")
        return
    try:
        GdkPixbuf.Pixbuf.new_from_file(str(files("sniptiles").joinpath("web/mark.svg")))
    except GLib.Error:
        report("macOS", False, "Check the SVG loader and GDK_PIXBUF_MODULE_FILE in docs/macos.md.")
        return
    report("macOS", bool(NSWorkspace), "Quartz display, Cocoa and SVG loader")


async def run_desktop(ui):
    """Run the editor with asyncio's native socket loop and GTK's Quartz backend."""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("The macOS desktop must run on the main thread.")

    from AppKit import (
        NSWorkspace,
        NSWorkspaceScreensDidSleepNotification,
        NSWorkspaceSessionDidResignActiveNotification,
        NSWorkspaceWillSleepNotification,
    )
    from gi.repository import GLib

    loop = asyncio.get_running_loop()
    context = GLib.MainContext.default()
    center = NSWorkspace.sharedWorkspace().notificationCenter()
    inactive = threading.Event()

    def notify(_notification):
        # Cocoa can notify on the posting thread or during GTK event dispatch.
        # Defer widget changes until the main thread is outside that dispatch.
        inactive.set()

    task = asyncio.create_task(ui.run())
    try:
        with ExitStack() as cleanup:
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, ui.destroy)
                cleanup.callback(loop.remove_signal_handler, sig)
            for name in (
                NSWorkspaceWillSleepNotification,
                NSWorkspaceScreensDidSleepNotification,
                NSWorkspaceSessionDidResignActiveNotification,
            ):
                token = center.addObserverForName_object_queue_usingBlock_(name, None, None, notify)
                cleanup.callback(center.removeObserver_, token)

            while not task.done() and not ui.finished.is_set():
                # GDK Quartz polls Cocoa itself. Bound each pass so continuous
                # drawing still leaves time for asyncio timers and shutdown.
                for _ in range(32):
                    if inactive.is_set() or ui.finished.is_set() or not context.iteration(False):
                        break
                if inactive.is_set() and not ui.finished.is_set():
                    inactive.clear()
                    ui.on_lock()
                await asyncio.sleep(0.016)
    finally:
        if not ui.finished.is_set():
            ui.destroy()
        await task
