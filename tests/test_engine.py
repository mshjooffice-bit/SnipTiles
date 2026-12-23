from sniptiles.demo import Demo
from sniptiles.engine import Engine, WindowState
from sniptiles.model import Crop, Layout, Tile


def source():
    src = Demo(0)
    view = src.probe()
    group = Layout((Tile(0, Crop(0, 0, 80, 40)), Tile(0, Crop(0, 0, 80, 40, True))))
    return src, Engine(group, {0: (src, view.size)})


def test_unbound_sources_cannot_be_shared():
    engine = Engine(Layout((Tile(1, Crop(0, 0, 80, 40)),)), {})
    assert engine.step()[0].status == "missing"
    assert not engine.ready()


def test_deduplicates_unchanged_pixels_but_replays_to_new_viewer():
    _src, e = source()
    assert all(t.png for t in e.step())
    assert all(t.png is None for t in e.step())
    e.refresh()
    assert all(t.png for t in e.step())


def test_minimize_blanks_pixels_and_remap_repopulates():
    src, e = source()
    e.step()
    src.state = WindowState.MINIMIZED
    assert [(t.status, t.png) for t in e.step()] == [("minimized", None)] * 2
    src.state = WindowState.LIVE
    assert all(t.png for t in e.step())


def test_resizing_latches_review_even_when_size_changes_back():
    src, e = source()
    e.step()
    size = src.size
    src.size = (800, 400)
    assert not e.ready()
    assert e.step()[0].status == "review"
    src.size = size
    assert all(t.status == "review" and t.png is None for t in e.step())


def test_destroyed_sources_remain_closed():
    src, e = source()
    src.state = WindowState.CLOSED
    assert e.step()[0].status == "closed"
    src.state = WindowState.LIVE
    assert all(t.status == "closed" for t in e.step())


def test_previewed_bounds_required_to_start():
    src = Demo(1)
    engine = Engine(Layout((Tile(1, Crop(0, 0, 80, 40)),)), {1: (src, (500, 300))})
    assert not engine.ready()


def test_minimize_in_middle_of_read_is_recoverable():
    from sniptiles.engine import CaptureError

    src, e = source()
    read = src.read

    def race(box):
        src.state = WindowState.MINIMIZED
        raise CaptureError

    src.read = race
    assert all(f.status == WindowState.MINIMIZED and not f.png for f in e.step())
    src.read = read
    src.state = WindowState.LIVE
    assert all(f.png for f in e.step())
