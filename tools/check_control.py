"""End-to-end control test. Refuse to run against a real X server."""

import asyncio
import base64
import datetime
import hashlib
import json
import os
import ssl
import tempfile
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from gi.events import GLibEventLoopPolicy
from gi.repository import Gdk, Gtk
from Xlib import XK, X, display
from Xlib.ext import xtest

from sniptiles.desktop import Desktop
from sniptiles.lan import networks
from sniptiles.pairing import Phase


def require_test_display():
    name = os.getenv("DISPLAY", "")
    if os.getenv("SNIPTILES_XTEST") != "1" or not name.startswith(":") or not name[1:].isdigit():
        raise SystemExit("Use tools/test-display")
    proc = int(Path(f"/tmp/.X{name[1:]}-lock").read_text())
    if Path(f"/proc/{proc}/exe").resolve().name != "Xvfb":
        raise SystemExit("Refusing to test outside Xvfb")


def temporary_tls(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "SnipTiles test only")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(minutes=8))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(networks()[0].ip)]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    pem = folder / "test.pem"
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    pem.unlink()
    spki = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return context, base64.b64encode(hashlib.sha256(spki).digest()).decode()


def rss():
    return (
        int(
            next(
                x
                for x in Path("/proc/self/status").read_text().splitlines()
                if x.startswith("VmRSS:")
            ).split()[1]
        )
        * 1024
    )


async def wait_for(predicate):
    async with asyncio.timeout(5):
        while not predicate():  # noqa: ASYNC110
            await asyncio.sleep(0.04)


async def verify(folder, context, pin):
    remote = await asyncio.create_subprocess_exec(
        "node",
        "tools/control.cjs",
        pin,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    ui = Desktop(folder / "test.json", context)
    job = asyncio.create_task(ui.run())
    target = Gtk.Window(title="SnipTiles isolated test")
    target.set_default_size(620, 350)
    target.set_decorated(False)
    target.move(330, 200)
    target.set_keep_above(True)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    target.add(outer)
    entry = Gtk.Entry()
    submitted = []
    entry.connect("activate", lambda widget: submitted.append(widget.get_text()))
    entry.set_size_request(620, 70)
    outer.pack_start(entry, False, False, 0)
    area = Gtk.EventBox()
    ticker = Gtk.Label()
    area.add(ticker)
    outer.pack_start(area, True, True, 0)
    area.add_events(
        Gdk.EventMask.BUTTON_PRESS_MASK
        | Gdk.EventMask.BUTTON_RELEASE_MASK
        | Gdk.EventMask.POINTER_MOTION_MASK
        | Gdk.EventMask.SCROLL_MASK
    )
    events = []
    clicks = []

    def record(_widget, ev):
        events.append((ev.type, ev.state, getattr(ev, "button", None)))
        if ev.type == Gdk.EventType.BUTTON_PRESS:
            clicks.append((ev.x_root, ev.y_root, ev.button))
        return False

    for name in (
        "button-press-event",
        "button-release-event",
        "motion-notify-event",
        "scroll-event",
    ):
        area.connect(name, record)
    d = display.Display()
    data = {}

    async def measure(label):
        if not os.getenv("SNIPTILES_MEASURE"):
            return
        total = partials = 0
        original = link.channel.send

        def count(packet):
            nonlocal total, partials
            if isinstance(packet, bytes):
                total += len(packet)
                if packet[5:7] == b"\0\0" and packet[9:11] == b"ST":
                    partials += 1
            original(packet)

        channel = link.channel
        channel.send = count
        cpu = time.process_time()
        memory = [rss()]
        t = time.monotonic()
        frames = link.flow.delivered
        for i in range(100):
            ticker.set_text(f"Generated test data   ·   {i}")
            await asyncio.sleep(max(0, t + (i + 1) * 0.1 - time.monotonic()))
            memory.append(rss())
            assert link.gate.phase == Phase.LIVE and bool(link.control) == (label == "control")
        elapsed = time.monotonic() - t
        channel.send = original
        data[label] = dict(
            image_bytes=total,
            partials=partials,
            seconds=round(elapsed, 3),
            confirmed=link.flow.delivered - frames,
            cpu=round(100 * (time.process_time() - cpu) / elapsed, 2),
            mean_rss_MB=round(sum(memory) / len(memory) / 1e6, 2),
            max_rss_MB=round(max(memory) / 1e6, 2),
        )
        print(label, data[label])
        assert partials > 0 and link.flow.delivered > frames + 5

    async def reply(msg="ok"):
        remote.stdin.write((msg + "\n").encode())
        await remote.stdin.drain()

    try:
        assert await asyncio.wait_for(remote.stdout.readline(), 100) == b"ready\n"
        ui.screen.clicked()
        assert not ui.trust.get_active() and not ui.listen.get_sensitive()
        assert ui.confirm_surface is None
        ui.trust.set_active(True)
        assert ui.listen.get_sensitive()
        ui.listen.clicked()
        await ui._start_task
        link = ui.session
        assert link.url.startswith("https://" if context else "http://")
        await reply(link.url)
        async with asyncio.timeout(110):
            while raw := await remote.stdout.readline():
                msg = json.loads(raw)
                if "code" in msg:
                    ui.status()
                    ui.pin.set_text(msg["code"])
                    ui.allow.clicked()
                    assert link.gate.phase == Phase.LIVE and not link.control
                if "view" in msg:
                    await wait_for(lambda: link.flow.delivered)
                    assert not link.control and not ui.authorize.get_sensitive()
                    assert not ui.consent.get_active()
                    ui.grant_control()
                    assert not link.control
                    assert link.peer.sctp.transport.state == "connected"
                    print(
                        "Verified default view-only, separate desktop approval and connected DTLS."
                    )
                    target.show_all()
                    target.present()
                    await asyncio.sleep(0.3)
                    await measure("view")
                if "enable" in msg:
                    ui.status()
                    assert not link.control
                    ui.consent.set_active(True)
                    ui.authorize.clicked()
                    assert link.control and ui.halt.get_visible(), link.control_note
                    pos = target.get_window().get_origin()
                    await reply(json.dumps([pos[-2] + 310, pos[-1] + 35]))
                    continue
                if "gestures" in msg:
                    await wait_for(lambda: any(t == Gdk.EventType.SCROLL for t, _, _ in events))
                    buttons = [b for t, _, b in events if t == Gdk.EventType.BUTTON_PRESS]
                    assert buttons == [1, 1, 3, 1], buttons
                    assert clicks[0] == clicks[1]
                    assert any(t == Gdk.EventType.DOUBLE_BUTTON_PRESS for t, _, _ in events)
                    assert all(
                        abs(a - b) < 5 for a, b in zip(clicks[0][:2], msg["gestures"], strict=True)
                    ), clicks
                    assert any(
                        t == Gdk.EventType.MOTION_NOTIFY and m & Gdk.ModifierType.BUTTON1_MASK
                        for t, m, _ in events
                    )
                    assert not d.screen().root.query_pointer().mask & X.Button1Mask
                    print("Double click, long press, drag and two-finger scroll verified on X11.")
                if "position" in msg:
                    await wait_for(lambda: len(clicks) == 5)
                    assert all(
                        abs(a - b) < 4 for a, b in zip(clicks[-1][:2], msg["position"], strict=True)
                    ), clicks
                    print("Zoomed and rotated tap landed at the expected pixel.", clicks[-1])
                if "measure" in msg:
                    await measure("control")
                if "text" in msg:
                    await wait_for(lambda: submitted)
                    assert submitted == [msg["text"]], (submitted, entry.get_text())
                    assert entry.get_text() == msg["text"]
                    print(
                        "Live Arabic, English, punctuation, digits, space, Backspace and Enter reached GTK."
                    )
                if "clear" in msg:
                    await wait_for(lambda: not entry.get_text())
                    print("Shortcut menu and Backspace confirmed.")
                if "panic" in msg:
                    code = d.keysym_to_keycode(XK.XK_F8)
                    for kind in (X.KeyPress, X.KeyRelease):
                        xtest.fake_input(d, kind, code)
                    d.sync()
                    await wait_for(lambda: not link.control)
                    assert link.gate.phase == Phase.LIVE
                    print("F8 revoked control with the target in front.")
                if "off" in msg:
                    await wait_for(lambda: not link.control)
                    assert link.gate.phase == Phase.LIVE
                if "stop" in msg:
                    ui.halt.clicked()
                    assert not link.control and link.gate.phase == Phase.LIVE
                if "drag" in msg:
                    await wait_for(lambda: d.screen().root.query_pointer().mask & X.Button1Mask)
                    previous = link.control.token
                if "paused" in msg:
                    await wait_for(lambda: link.gate.phase == Phase.PAUSED)
                    ui.status()
                    assert (
                        not link.control
                        and not d.screen().root.query_pointer().mask & X.Button1Mask
                    )
                    assert link.control_paused == ui.halt.get_visible() == msg["paused"]
                    if msg.get("cancel"):
                        ui.halt.clicked()
                        assert not link.control_paused and not ui.halt.get_visible()
                if "resumed" in msg:
                    await wait_for(lambda: link.flow.delivered and link.gate.phase == Phase.LIVE)
                    assert not link.control_paused
                    assert bool(link.control) == msg["resumed"]
                    if link.control:
                        assert previous != link.control.token
                        print(
                            "Resumed with a new token after releasing the drag and receiving a fresh frame."
                        )
                    else:
                        print("Reconnected in view-only mode after explicit stop.")
                await reply()
        assert await remote.wait() == 0
        await wait_for(lambda: link.gate.phase == Phase.CLOSED)
        assert not link.control and not link.control_paused
        print("Test complete. No control remains after disconnect.")
        if data:
            await asyncio.to_thread(
                Path(os.environ["SNIPTILES_MEASURE"]).write_text, json.dumps(data, indent=2) + "\n"
            )
    finally:
        target.destroy()
        ui.destroy()
        await job
        d.close()
        if remote.returncode is None:
            remote.stdin.close()
            remote.terminate()
            try:
                await asyncio.wait_for(remote.wait(), 3)
            except TimeoutError:
                if remote.returncode is None:
                    remote.kill()


if __name__ == "__main__":
    require_test_display()
    with (
        tempfile.TemporaryDirectory() as tmp,
        asyncio.Runner(loop_factory=GLibEventLoopPolicy().get_event_loop) as runner,
    ):
        root = Path(tmp)
        context, pin = (
            (None, "") if os.environ.get("SNIPTILES_TEST_HTTP") == "1" else temporary_tls(root)
        )
        runner.run(verify(root, context, pin))
