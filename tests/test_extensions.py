from dataclasses import fields

from sniptiles.engine import Engine, View, WindowState
from sniptiles.model import Crop, Layout, Tile


class ExternalSource:
    """No Xlib imports or GTK types. A plausible future static remote surface."""

    state = WindowState.LIVE
    color = bytes([3, 2, 1, 0])

    def probe(self):
        return View(self.state, (500, 500))

    def read(self, box):
        _x, _y, w, h = box
        return self.color * (w * h)

    def close(self):
        self.state = WindowState.CLOSED


def engine(source, monitor):
    return Engine(
        Layout((Tile(0, Crop(100, 50, 40, 16)),)), {0: (source, (500, 500))}, monitor=monitor
    )


def test_detector_receives_crops_only_and_sink_gets_no_pixels():
    from examples.stillness import Stillness
    from sniptiles.events import Monitor

    notices = []
    monitor = Monitor({0: Stillness(4)}, notices.append)
    src = ExternalSource()
    e = engine(src, monitor)
    e.step(now=1)
    assert not e.step(now=3)[0].png
    assert notices == []
    e.step(now=5)
    e.step(now=20)
    assert len(notices) == 1 and notices[0].slot == 0
    assert {k.name for k in fields(notices[0])} == {"slot", "kind", "when"}
    src.color = b"0123"
    assert e.step(now=21)[0].png
    e.step(now=25)
    assert len(notices) == 2


def test_pause_and_disconnect_reset_stillness_without_alerting():
    from examples.stillness import Stillness
    from sniptiles.events import Monitor

    notices = []
    src = ExternalSource()
    e = engine(src, Monitor({0: Stillness(4)}, notices.append))
    e.step(now=1)
    src.state = WindowState.MINIMIZED
    e.step(now=6)
    src.state = WindowState.LIVE
    e.step(now=9)
    e.refresh()
    e.step(now=15)
    assert notices == []
    e.step(now=19)
    assert len(notices) == 1


def test_changed_source_during_capture_is_discarded_before_observation():
    class Disappearing(ExternalSource):
        def read(self, box):
            self.state = WindowState.CLOSED
            return super().read(box)

    class Recorder:
        def __init__(self):
            self.observed = []

        def feed(self, slot, size, bgra, now):
            self.observed.append(size)

        def reset(self, slot):
            pass

    recorder = Recorder()
    e = engine(Disappearing(), recorder)
    out = e.step(now=0)
    assert out[0].png is None and not recorder.observed


def test_crop_bounds_are_enforced_at_detector_boundary():
    class Recorder:
        def __init__(self):
            self.observed = []

        def feed(self, slot, size, bgra, now):
            self.observed.append((slot, size, len(bgra), bgra[:4]))

        def reset(self, slot):
            pass

    r = Recorder()
    engine(ExternalSource(), r).step(now=7)
    assert r.observed == [(0, (40, 16), 2560, b"\3\2\1\0")]


def test_extension_failure_disables_only_the_failing_slot():
    from sniptiles.events import Monitor

    class Defect:
        calls = 0

        def sample(self, *args):
            self.calls += 1
            raise RuntimeError("bad observer")

        def reset(self):
            pass

    detector = Defect()
    e = engine(ExternalSource(), Monitor({0: detector}, lambda _notice: None))
    assert e.step()[0].png
    assert e.step()[0].status == WindowState.LIVE
    assert detector.calls == 1
