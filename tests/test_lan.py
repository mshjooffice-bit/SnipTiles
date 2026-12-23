import asyncio
import json

import pytest
from aiohttp import ClientSession
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

from sniptiles.demo import Demo
from sniptiles.engine import Engine
from sniptiles.lan import LAN, address, networks, offer_sdp
from sniptiles.model import Crop, Layout, Tile
from sniptiles.pairing import Gate, Phase


def test_token_is_short_lived_consumed_and_locked_to_one_approval():
    g = Gate(0)
    secret = g.secret
    assert not g.claim("incorrect", 1)
    assert g.claim(secret, 2) and not g.claim(secret, 3)
    code = g.challenge(4)
    assert code.isascii() and code.isdigit() and len(code) == 6
    assert g.phase == Phase.VERIFY
    assert not g.approve("wrong", 5)
    assert g.approve(code, 6)
    assert g.phase == Phase.LIVE
    g.stop()
    assert g.phase == Phase.CLOSED and not g.approve(code, 7)
    assert not g.claim(secret, 8)


def test_time_limits_and_bad_attempts():
    g = Gate(2)
    assert not g.claim(g.secret, 130)
    g = Gate(10)
    g.claim(g.secret, 11)
    code = g.challenge(13)
    assert not g.approve(code, 100)
    g = Gate(0)
    g.claim(g.secret, 1)
    code = g.challenge(2)
    for _ in range(3):
        assert not g.approve("bad", 3)
    assert g.phase == Phase.CLOSED
    assert not g.approve(code, 5)


@pytest.mark.parametrize(
    "invalid",
    [
        "0.0.0.0/0",
        "8.8.8.8/24",
        "127.0.0.1/8",
        "192.168.1.8/0",
        "::1/64",
        "169.254.3.2/24",
        "192.168.1.255/24",
    ],
)
def test_no_public_wildcard_loopback_or_broadcast_listeners(invalid):
    with pytest.raises(ValueError):
        address(invalid)


def test_strip_public_ice_and_non_peer_candidates():
    sdp = "v=0\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"
    for host in ("10.2.1.30", "10.2.1.31", "8.8.8.8", "mycomputer.local"):
        sdp += f"a=candidate:1 1 udp 21 {host} 32000 typ host\r\n"
    safe = offer_sdp(sdp, "10.2.1.30")
    assert "10.2.1.30" in safe
    assert all(k not in safe for k in ("10.2.1.31", "8.8.8.8", "mycomputer.local"))
    with pytest.raises(ValueError):
        offer_sdp(sdp + "m=video 9 RTP/SAVPF 96\r\n", "10.2.1.30")


def board():
    src = Demo(0)
    return Engine(Layout((Tile(0, Crop(0, 0, 500, 100)),)), {0: (src, src.size)})


def interface():
    if not networks():
        pytest.skip("A private IPv4 adapter is required for the LAN integration test")
    return networks()[0]


@pytest.fixture
async def link():
    server = LAN(board(), interface(), trust_lan=True)
    await server.start()
    try:
        yield server
    finally:
        await server.close()


def test_untrusted_network_needs_a_certificate():
    with pytest.raises(ValueError):
        LAN(board(), address("192.168.10.11/24"))


async def test_http_routes_are_private_and_pair_code_is_not_in_the_page(link):
    async with ClientSession() as client:
        resp = await client.get(link.origin)
        assert resp.status == 200
        assert "no-store" in resp.headers["Cache-Control"]
        assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]
        assert link.gate.secret not in await resp.text()
        assert link.url.startswith(link.origin + "/#")
        assert (await client.get(link.origin, headers={"Host": "other.test"})).status == 403
        assert (await client.get(link.origin + "/etc/passwd")).status == 404
        for origin, secret in [("https://evil.invalid", link.gate.secret), (link.origin, "wrong")]:
            r = await client.post(
                link.origin + "/offer",
                headers={"Origin": origin, "Authorization": "Bearer " + secret},
                json={"sdp": "bad"},
            )
            assert r.status == 403
        assert link.gate.phase == Phase.WAITING


async def test_real_webrtc_no_pixels_or_window_labels_until_approved(link):
    client = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    channel = client.createDataChannel("sniptiles")
    inbox = asyncio.Queue()
    channel.on("message", inbox.put_nowait)
    try:
        await client.setLocalDescription(await client.createOffer())
        headers = {"Origin": link.origin, "Authorization": "Bearer " + link.gate.secret}
        async with ClientSession() as session:
            resp = await session.post(
                link.origin + "/offer", headers=headers, json={"sdp": client.localDescription.sdp}
            )
            assert resp.status == 200
            answer = await resp.json()
            assert (
                await session.post(link.origin + "/offer", headers=headers, json={})
            ).status == 403
        await client.setRemoteDescription(RTCSessionDescription(**answer))
        assert json.loads(await asyncio.wait_for(inbox.get(), 6))["type"] == "authenticate"
        channel.send("auth:" + link.gate.proof)
        challenge = json.loads(await asyncio.wait_for(inbox.get(), 6))
        assert set(challenge) == {"type", "code"}
        await asyncio.sleep(0.65)
        assert inbox.empty()
        assert link.approve(challenge["code"])
        assert json.loads(await asyncio.wait_for(inbox.get(), 3))["type"] == "grant"
        status = json.loads(await asyncio.wait_for(inbox.get(), 3))
        assert status["states"] == ["live"]
        part = await asyncio.wait_for(inbox.get(), 2)
        assert part[9:17] == b"\x89PNG\r\n\x1a\n"
        channel.send(part[:5])
        channel.send("bye")
        for _ in range(40):
            if link.gate.phase == Phase.CLOSED:
                break
            await asyncio.sleep(0.05)
        assert link.gate.phase == Phase.CLOSED
    finally:
        await client.close()


async def test_delayed_ack_after_minimize_does_not_end_session(link):
    from sniptiles.engine import Frame
    from sniptiles.engine import WindowState as State

    binding = link.gate
    binding.claim(binding.secret, 0)
    assert binding.approve(binding.challenge(1), 2)
    items = link.flow.push([Frame(State.LIVE, b"data")], 10)
    packet = next(x for x in items if isinstance(x, bytes))
    link.flow.push([Frame(State.MINIMIZED)], 10.5)
    link._message(packet[:5])
    assert binding.phase == Phase.LIVE and link.flow.delivered == 0


async def test_cancel_and_cleanup_also_end_invalid_offers(link):
    from aiohttp import ClientConnectionError

    async with ClientSession() as c:
        url = link.origin
        auth = {"Origin": url, "Authorization": "Bearer " + link.gate.secret}
        reply = await c.post(url + "/offer", json={"sdp": "invalid"}, headers=auth)
        assert reply.status == 400
        assert link.gate.phase == Phase.CLOSED
        await link.close()
        with pytest.raises(ClientConnectionError):
            await c.get(url)


async def test_cancelled_invite_cannot_open_or_reopen_a_listener():
    s = LAN(board(), interface(), trust_lan=True)
    try:
        s.stop()
        with pytest.raises(ValueError):
            await s.start()
        assert s._runner is None and not s.origin
    finally:
        await s.close()


async def test_closed_session_cannot_reopen_after_cleanup(link):
    await link.close()
    with pytest.raises(ValueError):
        await link.start()
    assert link._runner is None and not link.url


async def test_cancel_during_bind_releases_socket_before_publishing_url(monkeypatch):
    from aiohttp import web

    opened = asyncio.Event()
    release = asyncio.Event()
    original = web.TCPSite.start

    async def slow_start(site):
        await original(site)
        opened.set()
        await release.wait()

    monkeypatch.setattr(web.TCPSite, "start", slow_start)
    s = LAN(board(), interface(), trust_lan=True)
    task = asyncio.create_task(s.start())
    try:
        await asyncio.wait_for(opened.wait(), 3)
        s.stop()
        release.set()
        with pytest.raises(ValueError):
            await task
        assert not s.origin and s._runner is None
    finally:
        release.set()
        await s.close()
