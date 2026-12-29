"""Exercise the installed macOS CLI and close its synthetic preview after a draw."""

import asyncio
import subprocess
import sys
from pathlib import Path


async def inspect_board(window):
    from sniptiles.demo import Demo

    try:
        # A GTK draw started this task. Require asyncio to make progress as well.
        await asyncio.sleep(0.1)
        assert window.get_mapped() and window.draw.get_mapped()
        assert window.demo_only and window.draw.snapshot is not None
        assert set(window.sources) == {0, 1}
        assert all(isinstance(source, Demo) for source, _ in window.sources.values())
        frames = window.current().step()
        assert len(frames) == 3 and all(frame.png for frame in frames)
        assert not window.pairing and window.session is None and window.surface is None
        for button in (window.share, window.screen, window.whole_window):
            assert not button.get_visible() and not button.is_sensitive()
        return window
    finally:
        window.close()


def demo():
    from gi.repository import GLib

    from sniptiles.__main__ import main

    task = None
    attempts = []

    def guard(event, _args):
        if event in ("socket.bind", "socket.connect"):
            attempts.append(event)
            raise RuntimeError(f"Network operation during the offline demo: {event}")

    def drawn(canvas, _context):
        nonlocal task
        if task is None and canvas.get_mapped() and canvas.snapshot is not None:
            task = asyncio.create_task(inspect_board(canvas.get_toplevel()))
        return False

    def watch():
        from sniptiles.desktop import Desktop, Gtk

        for window in Gtk.Window.list_toplevels():
            if isinstance(window, Desktop) and window.get_mapped():
                window.draw.connect_after("draw", drawn)
                window.draw.queue_draw()
                return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    sys.addaudithook(guard)
    GLib.timeout_add(50, watch)
    result = main()
    assert result == 0 and task is not None, "Demo exited before drawing the preview"
    window = task.result()  # Propagate failures after the application loop exits.
    assert window.finished.is_set() and not window.sources
    assert not attempts
    for module in ("ScreenCaptureKit", "Xlib", "sniptiles.win32", "sniptiles.locks"):
        assert module not in sys.modules, f"Unexpected demo import: {module}"
    print("Offline demo mapped, drew the preview, encoded three tiles and closed cleanly.")


def run(*args, expected=0):
    result = subprocess.run(
        [sys.executable, "-I", "-u", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
    )
    print(result.stdout, end="")
    assert result.returncode == expected, f"{args} exited with {result.returncode}"
    # GTK callback exceptions can otherwise leave the process exit code unchanged.
    assert "Traceback (most recent call last)" not in result.stdout
    return result.stdout


if __name__ == "__main__":
    if sys.platform != "darwin":
        raise SystemExit("This check requires a native macOS desktop.")
    if sys.argv[1:] == ["--demo"]:
        demo()
    else:
        doctor = run("-m", "sniptiles", "--doctor")
        assert "[OK] macOS" in doctor and "] LAN" not in doctor
        refusal = run("-m", "sniptiles", expected=2)
        assert "--demo" in refusal.partition("error:")[2]
        run(str(Path(__file__).resolve()), "--demo")
