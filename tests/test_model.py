import gi

gi.require_version("GdkPixbuf", "2.0")
import json
import os

import pytest
from gi.repository import GdkPixbuf

from sniptiles.model import Crop, Layout, Tile, pack_png


def test_bottom_anchor_preserves_height_and_margin():
    c = Crop.from_drag((352, 186), (2, 135), (432, 188), bottom=True)
    assert c.box((432, 188)) == (2, 135, 350, 51)
    assert c.box((432, 254)) == (2, 201, 350, 51)
    assert Crop.from_drag((2, 135), (352, 186), (432, 188)).box((432, 254)) == (2, 135, 350, 51)


@pytest.mark.parametrize(
    "points", [(-1, 1, 100, 100), (4, 4, 4, 4), (0, 0, 500, 500), (0, 0, 35, 1)]
)
def test_invalid_drag_cannot_escape_source(points):
    with pytest.raises(ValueError):
        Crop.from_drag(points[:2], points[2:], (432, 188))


def test_undersized_replacement_requires_redraw():
    with pytest.raises(ValueError):
        Crop(2, 2, 350, 50, True).box((300, 200))


def test_profile_reopens_geometry_but_never_contains_process_or_frame_data(tmp_path):
    path = tmp_path / "profiles" / "board.json"
    saved = Layout(
        (
            Tile(0, Crop(4, 5, 200, 100, True)),
            Tile(1, Crop(0, 5, 200, 100)),
            Tile(0, Crop(32, 30, 84, 90)),
        )
    )
    saved.save(path)
    assert Layout.load(path) == saved
    if os.name == "posix":
        assert os.stat(path).st_mode & 0o077 == 0
    saved.save(path)
    assert Layout.load(path) == saved
    data = json.loads(path.read_text())
    assert set(data) == {"version", "tiles"}
    assert data["tiles"][0] == {"source": 0, "crop": [4, 5, 200, 100, True]}


@pytest.mark.parametrize(
    "entry",
    [
        {"source": 2, "crop": [4, 5, 200, 100, False]},
        {"source": 1, "crop": [4, 5, 200, 100, "no"]},
        {"source": False, "crop": [4, 5, 200, 100, False]},
        {"source": 0, "crop": [-1, 5, 200, 100, True]},
        {"source": 1, "crop": [0, 0, 20000, 90, False]},
        {"source": 0, "crop": [0, 0, 180, 80, True], "id": 332},
        {"source": 0, "crop": []},
        None,
    ],
)
def test_untrusted_layout_is_rejected(tmp_path, entry):
    path = tmp_path / "saved"
    path.write_text(json.dumps({"version": 1, "tiles": [entry]}))
    with pytest.raises(ValueError):
        Layout.load(path)


def test_cannot_exceed_three_tiles():
    with pytest.raises(ValueError):
        Layout((Tile(0, Crop(0, 0, 50, 50)),) * 4)


def test_png_roundtrip_independent_decoder():
    data = pack_png(b"\x11\x22\x33\x00" * 1600, 40, 40)
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(data)
    loader.close()
    rgb = loader.get_pixbuf()
    assert (rgb.get_width(), rgb.get_height()) == (40, 40)
    assert rgb.get_pixels()[:6] == b"\x33\x22\x11" * 2


def test_truncated_bgra_is_rejected():
    with pytest.raises(ValueError):
        pack_png(b"hello", 1, 1)
