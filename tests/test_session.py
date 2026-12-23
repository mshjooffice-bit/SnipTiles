"""Media permission is independent of the LAN listener or the native capture API."""

import time

from sniptiles.engine import Frame, WindowState
from sniptiles.model import Crop, Layout, Tile
from sniptiles.pairing import Phase
from sniptiles.session import Session


class ReviewedBoard:
    layout = Layout((Tile(0, Crop(0, 0, 80, 30)),))
    calls = 0
    available = True

    def ready(self):
        return self.available

    def step(self):
        self.calls += 1
        return [Frame(WindowState.LIVE, b"crop")]

    def refresh(self):
        self.calls = 0


def verify(session):
    now = time.monotonic()
    assert session.gate.claim(session.gate.secret, now)
    return session.gate.challenge(now)


def test_transport_cannot_start_sampling_before_consent():
    board = ReviewedBoard()
    s = Session(board)
    assert not s.packets(time.monotonic())
    code = verify(s)
    assert not s.packets(time.monotonic()) and board.calls == 0
    assert s.approve(code)
    assert s.packets(time.monotonic()) and board.calls == 1
    s.stop()
    assert not s.packets(time.monotonic()) and board.calls == 0


def test_failed_review_at_approval_closes_session():
    board = ReviewedBoard()
    s = Session(board)
    code = verify(s)
    board.available = False
    assert not s.approve(code) and s.gate.phase == Phase.CLOSED
    assert not s.packets(time.monotonic())


def test_only_receipts_keepalive_and_disconnect_have_meaning():
    s = Session(ReviewedBoard())
    assert s.approve(verify(s))
    s._message("alive")
    assert s.gate.phase == Phase.LIVE
    s._message("choose window")
    assert s.gate.phase == Phase.CLOSED


def test_stop_immediately_releases_pending_crops():
    s = Session(ReviewedBoard())
    assert s.approve(verify(s))
    first = s.packets(time.monotonic())
    receipt = next(x[:5] for x in first if isinstance(x, bytes))
    s.packets(time.monotonic())
    s.stop()
    assert not s.flow.ack(receipt)
    assert not s.flow.states
