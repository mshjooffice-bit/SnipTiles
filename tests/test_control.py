"""Permissions and wire validation without touching the user's keyboard."""

import asyncio
import json
import sys
import time
from types import SimpleNamespace

import pytest

from sniptiles.control import Control
from sniptiles.lan import LAN, address
from sniptiles.pairing import Phase


class Fake:
    def __init__(self, size=None):
        self.events = []
        self.emergency = False

    def stopped(self):
        return self.emergency

    def pointer(self, *args):
        self.events.append(args)

    def release(self):
        self.events.append(("up",))

    def close(self):
        self.release()
        self.events.append(("closed",))

    def chord(self, keys):
        self.events.append(keys)

    def type_text(self, text):
        self.events.append(("text", text))


def send(c, *args, seq=None, offset=0):
    return c.handle(
        json.dumps([c.token, c.seq + 1 if seq is None else seq, *args]), c.touched + offset
    )


@pytest.mark.parametrize(
    "message",
    [
        ["key", "F8"],
        ["key", "Alt+F2"],
        ["key", "Ctrl+Q"],
        ["text", "a\nb"],
        ["text", "bad\x00paste"],
        ["text", "x" * 513],
        ["move", True, 4],
        ["move", -1, 4],
        ["move", 1.1, 3],
        ["move", 1, 65536],
        ["scroll", 99, 99, 9999],
        ["scroll", 0, 0, 0],
        ["click", 3],
        ["up", 0],
        ["authorize"],
        ["command", "noop"],
    ],
)
def test_out_of_scope_messages_never_act(message):
    c = Control(Fake())
    assert not send(c, *message) and not c.device.events


def test_permission_sequence_and_rate_are_bound_to_one_control_grant():
    c = Control(Fake())
    old = Control(Fake())
    now = c.touched
    assert not c.handle(json.dumps([old.token, 1, "key", "Enter"]), now)
    assert not send(c, "key", "Enter", seq=2)
    assert send(c, "key", "Enter")
    assert not send(c, "key", "Enter", seq=1)
    assert send(c, "text", "مرحبا SnipTiles")
    assert c.device.events == [("Return",), ("text", "مرحبا SnipTiles")]
    assert not all(send(c, "move", 4, 1) for _ in range(35))
    c.close()
    assert not send(c, "key", "Enter", offset=1)


def test_drag_release_emergency_and_idle():
    c = Control(Fake())
    assert send(c, "down", 1234, 4321) and send(c, "move", 40, 80)
    assert c.check(c.touched + 2.01)
    assert c.device.events[-1] == ("up",)
    assert not c.check(c.touched + 120.001)
    c.device.emergency = True
    assert not send(c, "click", 0, 0)


@pytest.mark.parametrize(
    ("tls", "kind"),
    [(tls, kind) for tls in (False, True) for kind in ("screen", "window", "tiles")],
)
async def test_desktop_only_control_invalidates_token_on_pause(monkeypatch, tls, kind):
    if sys.platform == "win32":
        from sniptiles import wininput as xinput
    else:
        from sniptiles import xinput

    monkeypatch.setattr(xinput, "InputDevice", Fake)
    board = SimpleNamespace(
        kind=kind,
        ready=lambda: True,
        initial=SimpleNamespace(size=(100, 100)),
        refresh=lambda: None,
    )
    s = LAN(board, address("192.168.1.22/24"), trust_lan=not tls, tls=object() if tls else None)
    out = []
    s.channel = SimpleNamespace(readyState="open", send=out.append)
    assert not s.allow_control()
    t = time.monotonic()
    assert s.gate.claim(s.gate.secret, t) and s.approve(s.gate.challenge(t))
    s._seen = t
    s._granted = True
    assert not s.allow_control()
    s.flow._states = ("live",)
    s.flow.delivered = 1
    s._input('["request",1,"click",0,0]')
    assert not s.control and not out
    if kind != "screen":
        assert not s.allow_control()
        return
    # Even a paired viewer cannot initiate control or skip the in-channel proof.
    s._proof_due = t + 5
    assert not s.allow_control()
    s._proof_due = 0
    assert s.allow_control()
    d = s.control.device
    payload = json.dumps([s.control.token, 1, "down", 1, 2])
    s._input(payload)
    assert d.events == [("down", 1, 2)]
    s.suspend()
    assert not s.control and s.control_paused and s.gate.phase == Phase.PAUSED
    assert d.events[-1:] == [("up",)]
    s._input(payload)
    assert len(d.events) == 2
    s.stop()
    assert not s.control_paused and d.events[-1] == ("closed",)


def test_screen_control_http_requires_explicit_network_trust():
    iface = address("192.168.1.22/24")
    with pytest.raises(ValueError, match="trusted LAN"):
        LAN(SimpleNamespace(kind="screen"), iface)


class ReturningChannel:
    label = "sniptiles"
    ordered = True
    readyState = "open"
    maxRetransmits = maxPacketLifeTime = None

    def __init__(self):
        self.events = {}
        self.messages = []

    def on(self, name):
        def bind(fn):
            self.events[name] = fn
            return fn

        return bind

    def send(self, data):
        self.messages.append(json.loads(data))


@pytest.fixture
async def authorized(monkeypatch):
    if sys.platform == "win32":
        from sniptiles import wininput as xinput
    else:
        from sniptiles import xinput
    from sniptiles.engine import Frame, WindowState

    monkeypatch.setattr(xinput, "InputDevice", Fake)
    board = SimpleNamespace(
        kind="screen",
        ready=lambda: True,
        initial=SimpleNamespace(size=(100, 100)),
        refresh=lambda: None,
        step=lambda: [Frame(WindowState.LIVE, jpeg=b"screen")],
    )
    s = LAN(board, address("192.168.1.22/24"), trust_lan=True)
    now = time.monotonic()
    assert s.gate.claim(s.gate.secret, now) and s.approve(s.gate.challenge(now))
    s._granted = True
    s.channel = ReturningChannel()
    s._message(s.packets(now)[1][:5])
    assert s.allow_control()
    try:
        yield s
    finally:
        s.stop()


def return_peer(s, proof, new_tab=False):
    s.channel = None
    s._dropping = False
    s._retrying = True
    s._reopening = new_tab
    s._proof_due = time.monotonic() + 10
    ch = ReturningChannel()
    s._opened(ch)
    ch.events["message"]("auth:" + proof)
    return ch.events["message"]


async def test_control_only_returns_after_proof_and_fresh_receipt(authorized):
    s = authorized
    old = s.control
    token = old.token
    s._input(json.dumps([token, 1, "down", 4, 5]))
    s._lost()
    assert old.device.events == [("down", 4, 5), ("up",)]
    assert not old.token and not s.control and s.control_paused
    deadline = s.gate.deadline
    return_peer(s, "incorrect")
    assert s.gate.phase == Phase.PAUSED and s.gate.deadline == deadline
    assert s.control_paused and not s.control
    receive = return_peer(s, s.gate.resume_proof)
    assert s.gate.phase == Phase.LIVE and not s.control
    ack = s.packets(time.monotonic())[1][:5]
    receive(b"\0" * 5)
    receive("alive")
    assert not s.control and not s.allow_control()
    receive(ack)
    assert s.control and s.control.token != token and not s.control_paused
    assert s.channel.messages[-1]["token"] == s.control.token
    receive("input:" + json.dumps([token, 1, "click", 1, 1]))
    assert not s.control and not s.control_paused and ("click", 1, 1) not in old.device.events


@pytest.mark.parametrize(
    "stop", ["local", "viewer", "lost-release", "F8", "deadline", "screen", "idle"]
)
@pytest.mark.parametrize("reopened", [False, True])
async def test_manual_stop_or_lost_authority_cannot_resume(authorized, stop, reopened):
    s = authorized
    device = s.control.device
    if stop == "viewer":
        s._input(json.dumps([s.control.token, 1, "release"]))
    if stop == "idle":
        s.control.touched -= 121
    s.suspend()
    proof = "reopen" if reopened else s.gate.resume_proof
    if stop == "local":
        s.revoke_control()
    if stop == "lost-release":
        proof = "view:" + proof
    if stop == "F8":
        device.emergency = True
    if stop == "deadline":
        s._restore_by = time.monotonic() - 1
    if stop == "screen":
        s.engine.ready = lambda: False
    s._watch_control()
    receive = return_peer(s, proof, reopened)
    s._granted = True
    assert s.gate.phase == Phase.LIVE
    receive(s.packets(time.monotonic())[1][:5])
    assert not s.control and not s.control_paused
    assert device.events[-1] == ("closed",)
    assert not any(m["type"] == "control" and m["token"] for m in s.channel.messages)


def test_fast_commits_are_ordered_and_have_a_separate_text_budget():
    c = Control(Fake())
    words = ["S", "nip", "١٢٣", " !", "مر", "حب", "ا"]
    for word in words:
        assert send(c, "text", word, offset=0.06)
    assert send(c, "key", "Backspace")
    assert send(c, "key", "Enter")
    assert c.device.events == [("text", word) for word in words] + [("BackSpace",), ("Return",)]
    assert send(c, "text", "x" * 480)
    assert not send(c, "text", "x" * 100)


async def test_silent_loss_pauses_but_does_not_keep_accepting_input(authorized):
    s = authorized
    old = s.control
    s._seen -= 4
    s._watch_control()
    assert s.control_paused and not s.control and not old.token
    assert s.gate.phase == Phase.PAUSED and s._dropping
    s.stop()
    assert not s.control_paused and not s._guard


async def test_certificate_return_rotates_credentials_and_waits_for_receipt(authorized):
    s = authorized
    original = s.control
    token, ticket, proof = original.token, s.gate.ticket, s.gate.resume_proof
    s._lost()
    deadline = s._restore_by
    receive = return_peer(s, "reopen", new_tab=True)
    assert s.gate.ticket != ticket and s.gate.resume_proof != proof
    assert not original.token and not s._granted and s._restore_by == deadline
    s._granted = True
    receive("alive")
    assert s.control_paused and not s.control
    receipt = s.packets(time.monotonic())[1][:5]
    receive(receipt)
    assert s.control.device is original.device and s.control.token != token
    assert not s.control_paused


@pytest.mark.parametrize("reason", ["leave", "stop", "expire"])
async def test_ended_session_cannot_return_with_certificate(authorized, reason):
    s = authorized
    s._lost()
    if reason == "leave":
        s._message("bye")
    elif reason == "stop":
        s.stop()
    else:
        s.gate.deadline = time.monotonic() - 1
        assert s.gate.expired(time.monotonic())
        s._watch_control()
    assert s.gate.phase == Phase.CLOSED and not s.gate.ticket
    assert not s.control and not s.control_paused


async def test_stale_packet_racing_guard_is_never_executed(authorized):
    s = authorized
    old = s.control
    s._seen -= 4
    s._input(json.dumps([old.token, 1, "click", 2, 4]))
    assert old.device.events == [("up",)]
    assert s.gate.phase == Phase.PAUSED and s.control_paused and not old.token


async def test_stale_release_still_revokes(authorized):
    s = authorized
    s._seen -= 4
    s._input(json.dumps([s.control.token, 1, "release"]))
    assert not s.control and not s.control_paused


async def test_waiting_for_receipt_keeps_heartbeat_and_wakes_on_ack(authorized):
    s = authorized
    s._lost()
    receive = return_peer(s, s.gate.resume_proof)
    receive(s.packets(time.monotonic())[1][:5])
    s.control.device.position = lambda: [1, 2]
    s.channel.bufferedAmount = 0
    receipt = s.flow.push(s.engine.step(), time.monotonic())[0][:5]
    s.flow._last -= 2
    s._wake.clear()
    task = asyncio.create_task(s._pump())
    try:
        await asyncio.sleep(0)
        assert s.flow.waiting and any(m["type"] == "board" for m in s.channel.messages)
        assert not s._wake.is_set()
        receive(receipt)
        assert s._wake.is_set() and not s.flow.waiting
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class ClipboardFallback(Fake):
    def type_text(self, text):
        super().type_text(text)
        return True


def test_clipboard_burst_preserves_order_and_never_replays_after_pause():
    c = Control(ClipboardFallback())
    t = c.touched
    for char in "مرحبا":
        assert send(c, "text", char)
    assert send(c, "key", "Enter")
    assert c.device.events == [("text", "م")]
    assert c.flush(c._paste_until)
    assert c.device.events == [("text", "م"), ("text", "رحبا")]
    assert c.flush(c._paste_until)
    assert c.device.events[-1] == ("Return",)
    assert send(c, "text", "a", offset=c._paste_until - t)
    assert send(c, "text", "discard")
    c.pause()
    assert not c.flush(t + 0.3)
    assert ("text", "discard") not in c.device.events


def test_delayed_input_is_discarded_instead_of_replaying():
    c = Control(ClipboardFallback())
    assert send(c, "text", "م")
    assert send(c, "key", "Enter")
    assert not c.flush(c.touched + 0.4)
    assert c.device.events == [("text", "م")]
