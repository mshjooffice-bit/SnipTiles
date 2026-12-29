"""Select desktop adapters lazily so a demo never loads another OS's libraries."""

import os
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
X11 = sys.platform == "linux"


def profile_path():
    if MACOS:
        return Path.home() / "Library" / "Application Support" / "SnipTiles" / "layout.json"
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SnipTiles" / "layout.json"
    root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return root / "sniptiles" / "layout.json"


def windows():
    if WINDOWS:
        from .wincapture import windows as catalog
    elif X11:
        from .x11 import windows as catalog
    else:
        return []
    return catalog()


def screen():
    if WINDOWS:
        from .wincapture import Screen
    elif X11:
        from .x11 import Screen
    else:
        raise RuntimeError("Screen sharing is unavailable on this platform.")
    return Screen()


def input_device(size):
    if WINDOWS:
        from .wininput import InputDevice
    elif X11:
        from .xinput import InputDevice
    else:
        raise RuntimeError("Remote input is unavailable on this platform.")
    return InputDevice(size)
