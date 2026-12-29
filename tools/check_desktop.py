"""Check pairing, tile delivery and recovery in a disposable browser profile."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import gi

if sys.platform == "darwin":
    raise SystemExit("Phone sharing is unavailable on macOS. Use tools/check_macos_demo.py.")

gi.require_version("Gtk", "3.0")
if sys.platform == "win32":
    from sniptiles.win32 import init_dpi, run_desktop

    init_dpi()
else:
    from gi.events import GLibEventLoopPolicy

from sniptiles.desktop import Desktop, Gdk
from sniptiles.pairing import Phase


def memory():
    if sys.platform == "win32":
        try:
            import psutil
        except ImportError:
            return "memory sampling unavailable"
        return f"{psutil.Process().memory_info().rss / 1_000_000:.1f} MB working set"
    return [
        s
        for s in Path("/proc/self/status").read_text().splitlines()
        if s.startswith(("VmHWM", "VmRSS"))
    ]


async def verify(folder):
    ui = Desktop(folder / "layout.json")

    async def screenshot(name):
        await asyncio.sleep(0.24)
        if not os.environ.get("SHOTS"):
            return
        width, height = ui.get_size()
        pic = Gdk.pixbuf_get_from_window(ui.get_window(), 0, 0, width, height)
        pic.savev(os.path.join(os.environ["SHOTS"], name + ".png"), "png", [], [])

    task = asyncio.create_task(run_desktop(ui) if sys.platform == "win32" else ui.run())
    client = None
    try:
        client = await asyncio.create_subprocess_exec(
            "node",
            "tools/viewer.cjs",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        assert await asyncio.wait_for(client.stdout.readline(), 120) == b"ready\n"
        await screenshot("start")
        ui.sample.clicked()
        await screenshot("sample")
        print("Before sharing", memory())
        ui.share.clicked()
        await screenshot("consent")
        ui.trust.set_active(True)
        ui.listen.clicked()
        await asyncio.wait_for(ui._start_task, 60)
        link = ui.session
        assert link.origin and link.url
        client.stdin.write((link.url + "\n").encode())
        await client.stdin.drain()
        async with asyncio.timeout(145 if os.getenv("SNIPTILES_TEST_90S") == "1" else 85):
            while data := await client.stdout.readline():
                what = json.loads(data)
                if "code" in what:
                    assert link.gate.phase == Phase.VERIFY
                    for _ in range(30):
                        if ui._last_phase == Phase.VERIFY:
                            break
                        await asyncio.sleep(0.04)
                    ui.pin.set_text(what["code"])
                    ui.allow.clicked()
                    assert link.gate.phase == Phase.LIVE
                if "paused" in what:
                    async with asyncio.timeout(10):
                        for _ in range(200):
                            if link.gate.phase == Phase.PAUSED and not link.peer:
                                break
                            await asyncio.sleep(0.04)
                        assert link.gate.phase == Phase.PAUSED and not link.peer
                        assert not link.engine.previous
                        ui.status()
                        await screenshot("recovery")
                if "drop" in what:
                    await link.peer.close()
                if "state" in what:
                    from sniptiles.engine import WindowState

                    ui.sources[1][0].state = WindowState(what["state"])
                if "review" in what:
                    ui.status()
                    assert ui.reviews[0].get_visible()
                    ui.reviews[0].clicked()
                    assert ui.review and ui.review.apply.is_sensitive()
                    await screenshot("review")
                    ui.review.apply.clicked()
                    assert ui.review is None and ui.session is link
                if "resize" in what:
                    ui.sources[0][0].size = (800, 400)
                client.stdin.write(b"ok\n")
                await client.stdin.drain()
            assert await client.wait() == 0, (link.gate.phase, link.reason)
        await asyncio.sleep(0.8)
        print("After sharing", memory())
        assert ui.session is None and link.gate.phase == Phase.CLOSED
        assert not link.gate.ticket and not link.gate.resume_proof and not link.gate.revoke
    finally:
        ui.destroy()
        await task
        if client and client.returncode is None:
            client.terminate()
            await client.wait()


if __name__ == "__main__":
    if sys.platform == "win32":
        with tempfile.TemporaryDirectory() as root:
            asyncio.run(verify(Path(root)))
        raise SystemExit
    if os.environ.get("SNIPTILES_XTEST") != "1":
        raise SystemExit("Use tools/test-display")
    with (
        tempfile.TemporaryDirectory() as root,
        asyncio.Runner(loop_factory=GLibEventLoopPolicy().get_event_loop) as runner,
    ):
        runner.run(verify(Path(root)))
