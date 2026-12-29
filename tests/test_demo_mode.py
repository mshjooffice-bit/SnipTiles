"""Exercise the offline macOS editor on a test desktop, including simulated Macs."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from sniptiles import platforms
from sniptiles.demo import Demo

pytestmark = pytest.mark.skipif(
    not any(
        os.getenv(name) == "1"
        for name in ("SNIPTILES_XTEST", "SNIPTILES_WINTEST", "SNIPTILES_MACTEST")
    ),
    reason="Requires a GTK test desktop",
)


@pytest.fixture
def panel(monkeypatch, tmp_path):
    from sniptiles import desktop

    if sys.platform != "darwin":
        monkeypatch.setattr(platforms, "MACOS", True)
        monkeypatch.setattr(platforms, "WINDOWS", False)
        monkeypatch.setattr(platforms, "X11", False)
    forbidden = Mock(side_effect=AssertionError("The offline editor requested a native service"))
    monkeypatch.setattr(platforms, "windows", forbidden)
    monkeypatch.setattr(platforms, "screen", forbidden)
    monkeypatch.setattr(desktop, "networks", forbidden)
    monkeypatch.setattr(desktop, "LAN", forbidden)
    ui = desktop.Desktop(tmp_path / "layout.json")
    try:
        assert ui.demo_only
        ui.examples()
        yield ui
    finally:
        ui.destroy()
        forbidden.assert_not_called()


def test_samples_can_be_reselected_and_edited_offline(panel):
    original = panel.layout
    assert len(original.tiles) == 3
    panel.save.clicked()
    panel.clear.clicked()
    assert not panel.sources and not panel.layout.tiles
    panel.pick[1].clicked()
    assert isinstance(panel.sources[1][0], Demo)
    panel.draw.select((20, 20), (120, 100))
    panel.add.clicked()
    assert len(panel.layout.tiles) == 1 and panel.layout.tiles[0].source == 1
    panel.load.clicked()
    assert panel.layout == original and not panel.sources
    panel.first.clicked()
    panel.pick[1].clicked()
    assert panel._picker is None
    assert [panel.sources[i][0].index for i in (0, 1)] == [0, 1]
    assert panel.current().ready()
    assert not panel.share.get_sensitive()


async def test_offline_demo_blocks_native_sources_and_sharing(panel):
    assert panel.badge.get_text() == "Offline demo"
    for widget in (panel.screen, panel.whole_window, panel.share):
        assert not widget.get_visible() and not widget.get_sensitive()
    item = SimpleNamespace(key="native", open=Mock())
    panel.choose(0, item)
    item.open.assert_not_called()
    assert isinstance(panel.sources[0][0], Demo)
    panel.whole("screen")
    panel.whole("window")
    panel.prepare()
    panel.begin(0)
    session = SimpleNamespace(start=AsyncMock())
    await panel._start(session)
    session.start.assert_not_awaited()
    assert panel.session is panel.surface is None
    assert not panel.pairing and not panel.starting
    assert panel.stack.get_visible_child_name() == "edit"
