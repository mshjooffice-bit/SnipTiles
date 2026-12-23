"""Use tools/check-xfce. All processes and controls belong to the test display."""

import os
import subprocess
import time
from pathlib import Path

from Xlib import X, Xatom, display

from sniptiles import x11
from sniptiles.engine import CaptureError, WindowState


def until(fn):
    for _ in range(180):
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for " + fn.__name__)


def check():
    if os.getenv("SNIPTILES_PANEL_TEST") != "isolated" or not Path.home().is_relative_to("/tmp"):
        raise SystemExit("Use tools/check-xfce")
    d = display.Display()
    root = d.screen().root
    children = []

    def start(*args):
        p = subprocess.Popen(args)
        children.append(p)
        return p

    def active_wm():
        return list(x11._property(root, "_NET_SUPPORTING_WM_CHECK", Xatom.WINDOW))

    def panel_id():
        frames = root.query_tree().children
        for w in [*frames, *(w for f in frames for w in f.query_tree().children)]:
            wid = w.id
            if (
                "xfce4-panel" in x11._owner(w)[1].lower()
                and w.get_attributes().map_state == X.IsViewable
            ):
                return wid
        return None

    def terminal():
        return next((c for c in x11.windows() if c.title == "Panel fixture"), None)

    try:
        assert not active_wm() and not panel_id()
        wm = start("xfwm4", "--sm-client-disable", "--compositor=on")
        manager = until(active_wm)
        panel = start("xfce4-panel", "--disable-wm-check")
        dock = until(panel_id)
        assert x11._owner(d.create_resource_object("window", dock))[0] == panel.pid
        start("xterm", "-title", "Panel fixture", "-geometry", "48x8", "-e", "sleep", "90")
        c = until(terminal)
        assert dock in x11._clients(d)
        assert dock not in [c.key for c in x11.windows()]
        try:
            x11.Window(dock)
            raise AssertionError("Dock became a capture target")
        except CaptureError:
            pass
        w = d.create_resource_object("window", c.key)
        assert w.get_attributes().map_state == X.IsViewable
        with c.open() as src:
            for attempt in range(3):
                assert len(src.read((2, 2, 100, 40))) == 16000
                subprocess.run(["xdotool", "windowminimize", str(c.key)], check=True)
                until(lambda: src.probe().state == WindowState.MINIMIZED)
                assert dock == panel_id() and active_wm() == manager
                if attempt == 2:
                    # Click the sole task button in the private test display.
                    time.sleep(0.3)
                    subprocess.run(["xdotool", "mousemove", "45", "15", "click", "1"], check=True)
                else:
                    subprocess.run(["xdotool", "windowactivate", str(c.key)], check=True)
                until(lambda: src.probe().state == WindowState.LIVE)
        assert dock == panel_id() and active_wm() == manager
        assert wm.poll() is None and panel.poll() is None
        assert d.create_resource_object("window", dock).get_attributes().map_state == X.IsViewable
        print(
            "XFCE dock rejected, 3 minimize/restore cycles including a task button click, unchanged live xfwm4 and mapped panel."
        )
    finally:
        for p in reversed(children):
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        d.close()


if __name__ == "__main__":
    check()
