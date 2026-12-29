"""Platform boundaries, including macOS behavior on the other CI hosts."""

import asyncio
import os
import signal
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sniptiles import __main__, macos, platforms


@pytest.fixture
def darwin(monkeypatch):
    monkeypatch.setattr(platforms, "MACOS", True)
    monkeypatch.setattr(platforms, "X11", False)
    monkeypatch.setattr(platforms, "WINDOWS", False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("GDK_BACKEND", "original")
    monkeypatch.setenv("GDK_GL", "original")


def test_macos_has_no_native_sources_or_input(darwin, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert platforms.profile_path() == (
        Path.home() / "Library" / "Application Support" / "SnipTiles" / "layout.json"
    )
    assert not platforms.windows()
    with pytest.raises(RuntimeError, match="Screen sharing"):
        platforms.screen()
    with pytest.raises(RuntimeError, match="Remote input"):
        platforms.input_device((100, 100))


@pytest.mark.parametrize(
    ("args", "detail"),
    [
        ([], "--demo"),
        (["--demo", "--prefer-ip", "192.168.1.2"], "Network options"),
        (["--demo", "--cert", "missing", "--key", "missing"], "Network options"),
    ],
)
def test_offline_cli_refuses_sharing_before_opening_files(
    darwin, monkeypatch, capsys, args, detail
):
    monkeypatch.setattr(sys, "argv", ["sniptiles", *args])
    with pytest.raises(SystemExit) as exc:
        __main__.main()
    assert exc.value.code == 2 and detail in capsys.readouterr().err
    assert os.environ["GDK_BACKEND"] == "original"


async def test_workspace_notifications_clear_once_and_unregister(monkeypatch):
    observers = {}
    signals = {}
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "add_signal_handler", signals.__setitem__)
    monkeypatch.setattr(loop, "remove_signal_handler", signals.pop)

    class Center:
        def addObserverForName_object_queue_usingBlock_(self, name, obj, queue, callback):
            observers[name] = callback
            return name

        def removeObserver_(self, token):
            del observers[token]

    workspace = SimpleNamespace(notificationCenter=Center)
    appkit = SimpleNamespace(
        NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace),
        NSWorkspaceWillSleepNotification="sleep",
        NSWorkspaceScreensDidSleepNotification="display",
        NSWorkspaceSessionDidResignActiveNotification="switch",
    )
    monkeypatch.setitem(sys.modules, "AppKit", appkit)

    class Editor:
        finished = asyncio.Event()
        locks = 0

        async def run(self):
            assert set(observers) == {"sleep", "display", "switch"}
            for notify in observers.values():
                notify(None)
            await self.finished.wait()

        def on_lock(self):
            self.locks += 1
            signals[signal.SIGTERM]()

        def destroy(self):
            self.finished.set()

    ui = Editor()
    await asyncio.wait_for(macos.run_desktop(ui), 5)
    assert ui.locks == 1 and ui.finished.is_set()
    assert not signals and not observers
