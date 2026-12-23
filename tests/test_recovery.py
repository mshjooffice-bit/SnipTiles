"""Synthetic credentials, real WebRTC, no system network changes."""

import asyncio
import gc
import json
import time
import weakref
from contextlib import asynccontextmanager

import pytest
from aiohttp import ClientSession
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

from sniptiles.demo import Demo
from sniptiles.engine import Engine
from sniptiles.lan import LAN, networks
from sniptiles.model import Crop, Layout, Tile
from sniptiles.pairing import Gate, Phase


def approved():
    gate = Gate(0)
    assert gate.claim(gate.secret, 1)
    assert gate.approve(gate.challenge(2), 3)
    return gate


def test_resume_grace_is_bounded_and_unrelated_to_the_invite():
    g = Gate(0)
    original = g.secret
    assert not g.suspend(1)
    g = approved()
    ticket, proof = g.ticket, g.resume_proof
    assert ticket and proof and ticket != proof
    assert g.suspend(4) and g.phase == Phase.PAUSED
    expiry = g.deadline
    assert not g.suspend(80) and g.deadline == expiry
    assert not g.can_resume(original, 5)
    assert g.can_resume(ticket, 5)
    assert not g.resume("wrong", 6) and g.phase == Phase.PAUSED
    assert g.resume(proof, 7) and g.phase == Phase.LIVE
    assert not g.can_resume(ticket, 8)
    g.suspend(10)
    assert not g.resume(proof, 131)
    assert not g.ticket and not g.resume_proof and g.phase == Phase.CLOSED


@pytest.fixture
async def server():
    if not networks():
        pytest.skip("private test adapter required")
    fixture = Demo(0)
    fixture.reads = 0
    read = fixture.read

    def count(box):
        fixture.reads += 1
        return read(box)

    fixture.read = count
    e = Engine(Layout((Tile(0, Crop(0, 0, 140, 60)),)), {0: (fixture, fixture.size)})
    link = LAN(e, networks()[0], trust_lan=True)
    await link.start()
    try:
        yield link, fixture
    finally:
        await link.close()


async def post(s, path, token, data):
    async with ClientSession() as client:
        headers = {"Authorization": "Bearer " + token, "Origin": s.origin}
        async with client.post(s.origin + path, json=data, headers=headers) as r:
            if r.status == 200:
                return await r.json()
            return r.status


@asynccontextmanager
async def peer(s, credential, *, resume=False):
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    ch = pc.createDataChannel("sniptiles")
    q = asyncio.Queue()
    ch.on("message", q.put_nowait)
    try:
        await pc.setLocalDescription(await pc.createOffer())
        desc = await post(
            s, "/resume" if resume else "/offer", credential, {"sdp": pc.localDescription.sdp}
        )
        assert isinstance(desc, dict), desc
        await pc.setRemoteDescription(RTCSessionDescription(**desc))
        assert json.loads(await asyncio.wait_for(q.get(), 5)) == {"type": "authenticate"}
        yield ch, q
    finally:
        await pc.close()


async def wait_until(predicate):
    async with asyncio.timeout(4):
        while not predicate():  # noqa: ASYNC110 - poll the real peer lifecycle
            await asyncio.sleep(0.025)


async def begin(s, ch, q):
    ch.send("auth:" + s.gate.proof)
    challenge = json.loads(await asyncio.wait_for(q.get(), 4))
    assert s.approve(challenge["code"])
    grant = json.loads(await asyncio.wait_for(q.get(), 4))
    assert grant["type"] == "grant"
    assert json.loads(await asyncio.wait_for(q.get(), 4))["states"] == ["live"]
    packet = await asyncio.wait_for(q.get(), 4)
    assert packet[9:17] == b"\x89PNG\r\n\x1a\n"
    ch.send(packet[:5])
    return grant


async def test_background_and_network_loss_reauthorize_only_over_the_new_channel(server):
    s, src = server
    old_peers = []
    original = s.gate.secret
    async with peer(s, original) as (ch, q):
        assert q.empty() and not src.reads
        old_peers.append(weakref.ref(s.peer))
        grant = await begin(s, ch, q)
        ch.send("pause")
        await wait_until(lambda: s.gate.phase == Phase.PAUSED and s.peer is None)
    delivered = src.reads
    assert not s.engine.previous and not s.flow.states
    assert await post(s, "/offer", original, {}) == 403
    assert await post(s, "/resume", original, {}) == 403
    assert await post(s, "/leave", grant["ticket"], {}) == 403
    remote = s.remote
    s.remote = "192.0.2.1"
    assert await post(s, "/resume", grant["ticket"], {}) == 403
    s.remote = remote
    async with peer(s, grant["ticket"], resume=True) as (ch, q):
        assert q.empty() and src.reads == delivered
        ch.send("auth:" + original)
        await wait_until(lambda: s.peer is None)
    assert s.gate.phase == Phase.PAUSED and src.reads == delivered
    for i in range(2):
        async with peer(s, grant["ticket"], resume=True) as (ch, q):
            old_peers.append(weakref.ref(s.peer))
            ch.send("auth:" + grant["proof"])
            assert json.loads(await asyncio.wait_for(q.get(), 4))["type"] == "board"
            payload = await asyncio.wait_for(q.get(), 3)
            assert payload[9:17] == b"\x89PNG\r\n\x1a\n"
            ch.send(payload[:5])
            if i:
                ch.send("bye")
            else:
                ch.close()
            await wait_until(lambda: s.gate.phase != Phase.LIVE and s.peer is None)
    assert s.gate.phase == Phase.CLOSED and not s.gate.ticket and not s.gate.revoke
    await s.close()
    await asyncio.sleep(0)
    gc.collect()
    assert len(old_peers) == 3 and all(ref() is None for ref in old_peers)


async def test_leave_while_paused_revokes_all_access(server):
    s, _ = server
    async with peer(s, s.gate.secret) as (ch, q):
        grant = await begin(s, ch, q)
        ch.send("pause")
        await wait_until(lambda: s.gate.phase == Phase.PAUSED)
    assert await post(s, "/leave", grant["revoke"], {}) == 204
    assert not s.gate.resume(grant["proof"], time.monotonic()) and not s.gate.ticket


async def test_header_alone_cannot_reach_desktop_confirmation(server):
    s, src = server
    async with peer(s, s.gate.secret) as (ch, q):
        assert s.gate.phase == Phase.CONNECTING and q.empty()
        ch.send("auth:" + ("Z" * 32))
        await wait_until(lambda: s.gate.phase == Phase.CLOSED)
        assert src.reads == 0 and not s.gate.proof


async def test_public_label_and_different_browser_certificate_cannot_reopen(server):
    s, src = server
    async with peer(s, s.gate.secret) as (ch, q):
        grant = await begin(s, ch, q)
        assert s._pinned
        async with ClientSession() as c:
            status = await c.get(s.origin + "/status")
            assert await status.json() == {"busy": True, "label": s.label}
        assert await post(s, "/return", s.label, {}) == 409
        ch.send("pause")
        await wait_until(lambda: s.gate.phase == Phase.PAUSED and s.peer is None)
    deadline = s.gate.deadline
    reads = src.reads
    stranger = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    try:
        stranger.createDataChannel("sniptiles")
        await stranger.setLocalDescription(await stranger.createOffer())
        data = {"sdp": stranger.localDescription.sdp}
        assert await post(s, "/return", grant["ticket"], data) == 403
        assert await post(s, "/return", s.label, data) == 403
        assert s.peer is None and src.reads == reads and s.gate.deadline == deadline
        assert await post(s, "/leave", grant["revoke"], {}) == 204
        assert not s._pinned and s.gate.phase == Phase.CLOSED
    finally:
        await stranger.close()
