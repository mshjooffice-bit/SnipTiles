import json
import struct

from sniptiles.engine import Frame
from sniptiles.engine import WindowState as S
from sniptiles.stream import Flow


def test_newest_image_wins_on_slow_link():
    f = Flow()
    p = f.push([Frame(S.LIVE, b"one")], 0)
    packet = next(x for x in p if isinstance(x, bytes))
    assert packet[9:] == b"one"
    assert not any(isinstance(v, bytes) for v in f.push([Frame(S.LIVE, b"two")], 0.5))
    assert not any(isinstance(v, bytes) for v in f.push([Frame(S.LIVE, b"three")], 1))
    assert not f.ack(b"xxxxx")
    assert f.ack(packet[:5])
    assert not f.ack(packet[:5])
    nexts = f.push([Frame(S.LIVE)], 1.5)
    assert [v[9:] for v in nexts if isinstance(v, bytes)] == [b"three"]


def test_fragment_order_and_roundtrip_for_large_png():
    payload = b"abcdef" * 60000
    parts = [v for v in Flow().push([Frame(S.LIVE, payload)], 0) if isinstance(v, bytes)]
    assert len(parts) > 20
    assert all(len(p) < 16384 for p in parts)
    assert [struct.unpack("!IBHH", p[:9])[2:] for p in parts] == [
        (i, len(parts)) for i in range(len(parts))
    ]
    assert b"".join(p[9:] for p in parts) == payload


def test_source_pause_erases_the_deferred_frame_and_resets_ack():
    f = Flow()
    p = f.push([Frame(S.LIVE, b"old")], 1)
    token = next(x[:5] for x in p if isinstance(x, bytes))
    f.push([Frame(S.LIVE, b"old2")], 1.5)
    clear = f.push([Frame(S.MINIMIZED)], 2)
    assert json.loads(clear[0])["states"] == ["minimized"]
    assert not f.ack(token)
    assert not any(isinstance(x, bytes) for x in f.push([Frame(S.LIVE)], 3))


def test_heartbeat_even_if_no_changes():
    f = Flow()
    f.push([Frame(S.LIVE, b"test")], 0)
    assert any(isinstance(x, str) for x in f.push([Frame(S.LIVE)], 2))
    assert f.stalled(10)
