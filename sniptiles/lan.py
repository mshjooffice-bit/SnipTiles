"""An explicit, one-viewer LAN session. No signaling service outside the host."""

import asyncio
import importlib
import ipaddress as ip
import json
import secrets
import ssl
import time
from pathlib import Path

import ifaddr

from . import platforms
from .control import Control
from .pairing import Phase
from .session import Board, Session

PRIVATE = tuple(ip.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
WEB = Path(__file__).with_name("web")
HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(),microphone=(),geolocation=(),display-capture=()",
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' blob:; media-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
}


def load_transport():
    # Importing the native codecs can take seconds on a cold Windows HDD.
    # Normal imports also wait for an in-progress background import to finish.
    from aiohttp import web

    importlib.import_module("aiortc")
    return web


def address(value: str) -> ip.IPv4Interface:
    iface = ip.ip_interface(value)
    if (
        iface.version != 4
        or not any(iface.network.subnet_of(n) for n in PRIVATE)
        or iface.ip in {iface.network.broadcast_address, iface.network.network_address}
    ):
        raise ValueError("Use an address on a private IPv4 subnet.")
    return iface


def networks() -> list[ip.IPv4Interface]:
    choices = []
    for adapter in ifaddr.get_adapters():
        for entry in adapter.ips:
            if not entry.is_IPv4:
                continue
            try:
                choices.append(address(f"{entry.ip}/{entry.network_prefix}"))
            except ValueError:
                continue
    return sorted(set(choices), key=lambda i: (not str(i.ip).startswith("192.168."), i))


def offer_sdp(sdp: str, remote: str) -> str:
    """Only a data channel. Never resolve or dial third-party ICE candidates."""
    lines = sdp.splitlines()
    m = [s for s in lines if s.startswith("m=")]
    if len(m) != 1 or not m[0].startswith("m=application ") or "\0" in sdp:
        raise ValueError("One data channel required.")
    clean = []
    for line in lines:
        if line.startswith("a=candidate:"):
            a = line.split()
            if (
                len(a) < 8
                or a[1] != "1"
                or a[4] != remote
                or a[2].lower() != "udp"
                or a[6:8] != ["typ", "host"]
            ):
                continue
            line = " ".join(a[:8])
        if line.startswith("a=end-of-candidates"):
            continue
        clean.append(line)
    return "\r\n".join(clean) + "\r\n"


def _answer(sdp, host):
    out = []
    found = False
    for line in sdp.splitlines():
        if line.startswith("a=candidate:"):
            if line.split()[4] != host:
                continue
            found = True
        if line.startswith("c=IN "):
            line = "c=IN IP4 " + host
        out.append(line)
    if not found:
        raise ValueError("No local WebRTC address.")
    return "\r\n".join(out) + "\r\n"


def certificate_id(sdp):
    """Pin the same fingerprint aiortc verifies during the DTLS handshake."""
    from aiortc.sdp import SessionDescription

    desc = SessionDescription.parse(sdp)
    if len(desc.media) != 1 or desc.media[0].dtls is None:
        return ""
    values = [
        f.value.upper() for f in desc.media[0].dtls.fingerprints if f.algorithm.lower() == "sha-256"
    ]
    return values[0] if len(values) == 1 and len(values[0]) == 95 and values[0].isascii() else ""


class LAN(Session):
    def __init__(
        self,
        engine: Board,
        iface: ip.IPv4Interface,
        *,
        trust_lan=False,
        tls: ssl.SSLContext | None = None,
    ):
        self.interface = address(str(iface))
        self._trusted_lan = trust_lan is True
        if tls is None and not self._trusted_lan:
            raise ValueError("Confirm a trusted LAN or supply a trusted TLS certificate.")
        super().__init__(engine)
        self.tls = tls
        self.host = str(iface.ip)
        self.peer = None
        self.channel = None
        self._runner = None
        self._timer = None
        self._closing = asyncio.Lock()
        self.origin = ""
        self.remote = ""
        self._negotiating = False
        self._retrying = False
        self._proof_due = 0.0
        self._dropping = False
        self._granted = False
        self._peer_lock = asyncio.Lock()
        self._reopening = False
        self._pinned = ""
        self.label = secrets.token_urlsafe(16)  # public session label, never a bearer secret
        self.control = None
        self._paused_device = None
        self._restore_by = 0.0
        self.control_note = ""
        self._wake = asyncio.Event()
        self._guard = None
        self._capture_due = False
        self._cursor = None

    @property
    def url(self):
        if self.gate.phase != Phase.WAITING:
            return ""
        return self.origin + "/#" + self.gate.secret + self.gate.proof

    async def start(self):
        # Serialize startup with shutdown. Consent can still be revoked synchronously
        # while the event loop is waiting for the kernel to bind the port.
        async with self._closing:
            if (
                self._runner
                or self.gate.expired(time.monotonic())
                or self.gate.phase != Phase.WAITING
            ):
                raise ValueError("This invitation is no longer available.")
            if not self.engine.ready():
                raise ValueError("Review each source before sharing.")
            if self.interface not in networks():
                raise ValueError("The selected network is unavailable.")
            # On a cold disk importing the codecs can exceed the phone's
            # connection timeout. Prepare them before showing the invitation.
            web = await asyncio.to_thread(load_transport)
            if self.gate.expired(time.monotonic()):
                raise ValueError("Invitation cancelled.")
            app = web.Application(client_max_size=24 * 1024)
            app.router.add_route("*", "/{asset:.*}", self._request)
            runner = web.AppRunner(
                app, access_log=None, shutdown_timeout=1, handler_cancellation=True
            )
            try:
                await runner.setup()
                site = web.TCPSite(runner, self.host, 0, ssl_context=self.tls)
                await site.start()
                if self.gate.expired(time.monotonic()):
                    raise ValueError("Invitation cancelled.")
                port = runner.addresses[0][1]
                self.origin = f"{'https' if self.tls else 'http'}://{self.host}:{port}"
                self.gate.deadline = time.monotonic() + 120
                self._runner = runner
                self._timer = asyncio.create_task(self._pump())
            except BaseException:
                self.stop()
                await runner.cleanup()
                raise

    async def _request(self, req):
        from aiohttp import web

        if (
            not self.origin
            or not req.remote
            or ip.ip_address(req.remote) not in self.interface.network
            or len(req.headers.getall("Host", [])) != 1
            or req.headers.get("Host") != self.origin.split("//", 1)[1]
            or self.gate.expired(time.monotonic())
        ):
            raise web.HTTPForbidden()
        asset = req.match_info["asset"]
        if req.method in ("GET", "HEAD"):
            if asset == "status":
                # No PIN, other device details, fingerprints or bearer credentials.
                return web.json_response(
                    {
                        "busy": self.gate.phase != Phase.WAITING,
                        "label": self.label,
                    },
                    headers=HEADERS,
                )
            if asset not in (
                "",
                "viewer.js",
                "tiles.js",
                "return.js",
                "control.js",
                "touch.js",
                "keyboard.js",
                "style.css",
                "mark.svg",
                "awake.mp4",
            ):
                raise web.HTTPNotFound()
            return web.FileResponse(WEB / (asset or "index.html"), headers=HEADERS)
        if req.method != "POST" or asset not in ("offer", "resume", "return", "leave"):
            raise web.HTTPNotFound()
        auth = req.headers.get("Authorization", "")
        if (
            req.headers.getall("Origin", []) != [self.origin]
            or len(req.headers.getall("Authorization", [])) != 1
            or req.content_type != "application/json"
            or req.headers.get("Content-Encoding", "identity") != "identity"
            or not auth.startswith("Bearer ")
        ):
            raise web.HTTPForbidden()
        key = auth[7:]
        now = time.monotonic()
        if asset == "leave":
            if self.remote != req.remote or not self.gate.matches(key, self.gate.revoke):
                raise web.HTTPForbidden()
            self.stop("Session ended.")
            return web.Response(status=204, headers=HEADERS)
        reopen = asset == "return"
        retry = asset in ("resume", "return")
        if reopen:
            if (
                self.remote != req.remote
                or not self.gate.matches(key, self.label)
                or not self._pinned
                or not self._granted
            ):
                raise web.HTTPForbidden()
            if self.gate.phase != Phase.PAUSED or self._negotiating or self.peer:
                raise web.HTTPConflict()
        elif retry:
            if self.remote != req.remote or not self.gate.matches(key, self.gate.ticket):
                raise web.HTTPForbidden()
            if not self.gate.can_resume(key, now) or self._negotiating or self.peer:
                raise web.HTTPConflict()
        else:
            if self.gate.phase != Phase.WAITING and self.remote != req.remote:
                return web.json_response({"busy": True}, status=409, headers=HEADERS)
            if not self.gate.claim(key, now):
                raise web.HTTPForbidden()
            self.remote = req.remote
        self._negotiating = True
        try:
            async with asyncio.timeout(10):
                data = await req.json()
                if not isinstance(data, dict) or not isinstance(data.get("sdp"), str):
                    raise ValueError
                sdp = offer_sdp(data["sdp"], req.remote)
                if self.gate.expired(time.monotonic()):
                    raise ValueError
                from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

                if not retry:
                    self._pinned = certificate_id(sdp)
                if reopen and not self.gate.matches(certificate_id(sdp), self._pinned):
                    raise web.HTTPForbidden()
                if retry and self.gate.phase != Phase.PAUSED:
                    raise web.HTTPConflict()
                peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
                self.peer = peer
                self._retrying = retry
                self._reopening = reopen
                self._proof_due = time.monotonic() + 12

                @peer.on("datachannel")
                def incoming(channel):
                    if self.peer is peer and not self._dropping:
                        self._opened(channel)
                    else:
                        channel.close()

                @peer.on("connectionstatechange")
                def state():
                    if self.peer is peer and peer.connectionState in ("closed", "failed"):
                        self._lost()

                await peer.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
                await peer.setLocalDescription(await peer.createAnswer())
                if self.peer is not peer or self.gate.expired(time.monotonic()):
                    raise ValueError
                answer = _answer(peer.localDescription.sdp, self.host)
                return web.json_response(dict(type="answer", sdp=answer), headers=HEADERS)
        except web.HTTPException:
            raise
        except asyncio.CancelledError:
            self._lost()
            raise
        except Exception as exc:
            self._lost()
            raise web.HTTPBadRequest(text="Invalid or expired offer.") from exc
        finally:
            self._negotiating = False

    def _lost(self):
        if self.gate.phase == Phase.LIVE and self._granted:
            self.suspend()
        elif self.gate.phase != Phase.PAUSED:
            self.stop("Pairing interrupted. Create a new QR code.")
        self._dropping = True

    async def _drop_peer(self):
        # Detach first so events from the old transport cannot touch the new one.
        async with self._peer_lock:
            old = self.peer
            if old is not None:
                self.channel = None
                self._dropping = True
                try:
                    await old.close()
                finally:
                    self.peer = None
            self._proof_due = 0.0
            self._dropping = False

    def _opened(self, ch):
        expected = Phase.PAUSED if self._retrying else Phase.CONNECTING
        if (
            self.channel is not None
            or ch.label != "sniptiles"
            or not ch.ordered
            or ch.maxRetransmits is not None
            or ch.maxPacketLifeTime is not None
            or self.gate.phase != expected
        ):
            ch.close()
            self._lost()
            return
        self.channel = ch
        self._seen = time.monotonic()

        @ch.on("close")
        def closed():
            if self.channel is ch:
                self._lost()

        @ch.on("message")
        def receive(data):
            if self.channel is not ch or self._dropping:
                return
            if self._proof_due:
                proof = data[5:] if isinstance(data, str) and data.startswith("auth:") else ""
                now = time.monotonic()
                if now >= self._proof_due or self.gate.expired(now):
                    self._lost()
                    return
                if self._reopening:
                    # This callback runs only after aiortc has verified the
                    # returning certificate against the pinned SDP fingerprint.
                    if proof not in ("reopen", "view:reopen") or self.gate.phase != Phase.PAUSED:
                        self._lost()
                        return
                    # Keep only a still-pending desktop grant, never the old
                    # input token. _restore_control waits for a fresh receipt.
                    if proof == "view:reopen":
                        self.revoke_control()
                    self.gate.issue_grant()
                    self._granted = False
                elif self._retrying:
                    view_only = proof.startswith("view:")
                    if not self.gate.resume(proof.removeprefix("view:"), now):
                        self._lost()
                        return
                    if view_only:
                        self.revoke_control()
                else:
                    if not self.gate.matches(proof, self.gate.proof):
                        self._lost()
                        return
                    code = self.gate.challenge(now)
                    ch.send(json.dumps({"type": "verify", "code": code}))
                self._seen = now
                self._proof_due = 0.0
            elif isinstance(data, str) and data.startswith("input:"):
                self._input(data[6:])
            elif data == "pause" and self.gate.phase == Phase.LIVE:
                self._lost()
            else:
                self._message(data)
                if self._capture_due and self.control and not self.flow.waiting:
                    self._wake.set()
                # The previous Flow was discarded on pause. Only a receipt for
                # this channel's first decoded screen can restore input.
                if self._paused_device and self.flow.delivered:
                    self._restore_control()

        ch.send('{"type":"authenticate"}')

    async def _pump(self):
        try:
            while not self.gate.expired(time.monotonic()):
                now = time.monotonic()
                ch = self.channel
                if (self._proof_due and now >= self._proof_due) or (
                    ch
                    and (
                        ch.readyState != "open" or now - self._seen > 4.5 or self.flow.stalled(now)
                    )
                ):
                    self._lost()
                if self._dropping:
                    if not self._negotiating:
                        await self._drop_peer()
                elif self.gate.phase == Phase.LIVE:
                    if not ch or ch.bufferedAmount > 4_000_000:
                        self._lost()
                    else:
                        if not self._granted:
                            ch.send(
                                json.dumps(
                                    dict(
                                        type="grant",
                                        ticket=self.gate.ticket,
                                        proof=self.gate.resume_proof,
                                        revoke=self.gate.revoke,
                                    )
                                )
                            )
                            self._granted = True
                        self._capture_due = self.kind != "tiles" and self.flow.waiting
                        if self._capture_due:
                            # An outstanding JPEG gates capture, not liveness.
                            for msg in self.flow.heartbeat(now, self.kind):
                                ch.send(msg)
                        else:
                            for msg in self.packets(now):
                                ch.send(msg)
                        if self.control:
                            if not self.engine.ready():
                                self.revoke_control("Display changed. Control stopped.")
                            else:
                                xy = self.control.device.position()
                                if xy != self._cursor:
                                    self._cursor = xy
                                    ch.send(json.dumps(dict(type="cursor", xy=xy)))
                period = 0.5
                if self.control:
                    period = 0.11 if now - self.control.touched < 2 else 0.32
                try:
                    async with asyncio.timeout(
                        max(0.01, period - (time.monotonic() - now)) if self.control else period
                    ):
                        await self._wake.wait()
                except TimeoutError:
                    pass
                self._wake.clear()
            if not self.reason:
                self.reason = "Session expired. Create a new QR code."
        except Exception:
            self.stop("Sharing interrupted. Review your windows and pair again.")
        finally:
            if self._timer is asyncio.current_task():
                await self.close()

    @property
    def supports_control(self):
        # HTTP(S) serves the viewer and signalling. Input only travels over
        # the authenticated WebRTC channel after a separate local approval.
        return self.kind == "screen" and (self._trusted_lan or self.tls is not None)

    def _can_control(self):
        return (
            self.supports_control
            and self.gate.phase == Phase.LIVE
            and self.channel
            and self.channel.readyState == "open"
            and self._granted
            and not self._dropping
            and not self._proof_due
            and self.flow.delivered
            and self.flow.states == ("live",)
            and time.monotonic() - self._seen < 3.5
            and self.engine.ready()
        )

    @property
    def control_paused(self):
        return self._paused_device is not None

    def allow_control(self):
        """Only the desktop can create new permission."""
        if self.control or self.control_paused or not self._can_control():
            return False
        try:
            device = platforms.input_device(self.engine.initial.size)
        except Exception:
            if platforms.WINDOWS:
                self.control_note = (
                    "Control unavailable. Check the active desktop and that F8 is free."
                )
            elif platforms.X11:
                self.control_note = "Control unavailable. Check XTEST and that F8 is free."
            else:
                self.control_note = "Remote input is unavailable on this platform."
            return False
        return self._activate(device)

    def _activate(self, device):
        try:
            self.control = Control(device)
            self._cursor = None
            self.control_note = ""
            self.channel.send(json.dumps(dict(type="control", token=self.control.token)))
            self._watch_control()
            self._wake.set()
            return self.control is not None
        except Exception:
            if not self.control:
                device.close()
            self.revoke_control("Could not start control. Try again.")
            return False

    def _restore_control(self):
        try:
            if (
                time.monotonic() < self._restore_by
                and self._can_control()
                and not self._paused_device.stopped()
            ):
                device, self._paused_device = self._paused_device, None
                self._restore_by = 0.0
                self._activate(device)
                return
        except Exception:
            pass
        self.revoke_control("Control stopped. Viewer can still watch.")

    def _watch_control(self):
        if self._guard:
            self._guard.cancel()
            self._guard = None
        now = time.monotonic()
        try:
            if self._paused_device:
                if (
                    self.gate.phase in (Phase.PAUSED, Phase.LIVE)
                    and now < self._restore_by
                    and not self._paused_device.stopped()
                    and self.engine.ready()
                ):
                    self._guard = asyncio.get_running_loop().call_later(0.1, self._watch_control)
                    return
            elif self.control and self.control.check(now):
                if not self.channel or self.channel.readyState != "open" or now - self._seen >= 3.5:
                    self._lost()
                    return
                if self._can_control() and self.control.flush(now):
                    self._guard = asyncio.get_running_loop().call_later(0.05, self._watch_control)
                    return
        except Exception:
            pass
        self.revoke_control("Control stopped. Viewer can still watch.")

    def _input(self, payload):
        if not self.control:
            return
        try:
            now = time.monotonic()
            immediate = now - self.control.touched > 0.45
            # The first packet after a stall can race the watchdog. Validate
            # it, but never execute or replay input from a stale channel.
            if now - self._seen >= 3.5:
                if self.control.handle(payload, now, dispatch=False):
                    self._lost()
                    return
            elif self._can_control() and self.control.handle(payload, now):
                self._seen = now
                if immediate:
                    self._wake.set()
                return
        except Exception:
            pass
        self.revoke_control("Control ended. Check the screen before approving again.")

    def revoke_control(self, note=""):
        control, self.control = self.control, None
        device, self._paused_device = self._paused_device, None
        self._restore_by = 0.0
        if self._guard:
            self._guard.cancel()
            self._guard = None
        if control or device:
            self.control_note = note
            try:
                if device:
                    device.close()
                if control:
                    control.close()
                    if self.channel and self.channel.readyState == "open":
                        self.channel.send('{"type":"control","token":""}')
            except Exception:
                pass

    def suspend(self):
        self._capture_due = False
        super().suspend()
        if not self.control:
            return
        try:
            if self.gate.phase == Phase.PAUSED and self.control.check(time.monotonic()):
                # Retain the local F8 grab, never a usable token or a held button.
                self._paused_device = self.control.pause()
                self.control = None
                self._restore_by = self.gate.deadline
                self._watch_control()
                return
        except Exception:
            pass
        self.revoke_control("Control stopped.")

    def stop(self, reason="Sharing stopped."):
        self.revoke_control()
        self._pinned = ""
        ch = self.channel
        if ch and ch.readyState == "open" and self.gate.phase != Phase.CLOSED:
            try:
                ch.send('{"type":"ended"}')
            except Exception:
                pass
        super().stop(reason)

    async def close(self):
        self.stop()
        async with self._closing:
            task, self._timer = self._timer, None
            if task and task is not asyncio.current_task():
                if not self._peer_lock.locked():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if self._runner:
                await self._runner.cleanup()
                self._runner = None
            await self._drop_peer()
