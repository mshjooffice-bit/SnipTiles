"""Isolated integration benchmark. The sender and verifier are separate processes."""

import asyncio
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.events import GLibEventLoopPolicy
from Xlib import display

from sniptiles import x11
from sniptiles.desktop import Desktop
from sniptiles.model import Crop, Layout, Tile
from sniptiles.pairing import Phase
from tools.measurement import analyze


def rss():
    rows = Path("/proc/self/status").read_text().splitlines()
    return {
        r.split(":")[0]: int(r.split()[1]) * 1024
        for r in rows
        if r.startswith(("VmHWM:", "VmRSS:"))
    }


async def launch(processes, tmp):
    for tag in "AB":
        processes.append(
            subprocess.Popen(
                [
                    "xterm",
                    "-title",
                    "Fixture " + tag,
                    "-geometry",
                    "42x8",
                    "-fa",
                    "DejaVu Sans Mono",
                    "-fs",
                    "13",
                    "-bg",
                    "#102332",
                    "-fg",
                    "white",
                    "-b",
                    "6",
                    "+sb",
                    "-e",
                    sys.executable,
                    "tools/load_term.py",
                    tag,
                ]
            )
        )
    f = tmp / "bench-editor.txt"
    f.write_text("Only test data. Both terminals run entirely behind this editor.")
    processes.append(
        subprocess.Popen(["mousepad", "--disable-server", str(f)], stderr=subprocess.DEVNULL)
    )
    for _ in range(90):
        all_windows = x11.windows()
        terms = sorted(
            (x for x in all_windows if x.title in ("Fixture A", "Fixture B")), key=lambda x: x.title
        )
        editor = next((x for x in all_windows if "bench-editor" in x.title), None)
        if len(terms) == 2 and editor:
            break
        await asyncio.sleep(0.1)
    else:
        raise RuntimeError("Missing X11 fixture")
    for c, geometry in zip(
        [*terms, editor], ["0,210,150,-1,-1", "0,210,370,-1,-1", "0,90,60,870,590"], strict=True
    ):
        subprocess.run(["wmctrl", "-i", "-r", str(c.xid), "-e", geometry], check=True)
    subprocess.run(["wmctrl", "-i", "-a", str(editor.xid)], check=True)
    await asyncio.sleep(0.5)
    return terms, editor


def covered(d, terms, editor):
    root = d.screen().root
    stack = list(x11._clients(d))

    def geo(item):
        w = d.create_resource_object("window", item.xid)
        g = w.get_geometry()
        p = root.translate_coords(w, 0, 0)
        return p.x, p.y, p.x + g.width, p.y + g.height

    x, y, r, b = geo(editor)
    for term in terms:
        left, top, right, bot = geo(term)
        if not (
            x <= left
            and y <= top
            and r >= right
            and b >= bot
            and stack.index(term.xid) < stack.index(editor.xid)
        ):
            return False
    return True


async def trial(seconds, out, tmp, processes):
    ui = Desktop(tmp / "bench.json")
    task = asyncio.create_task(ui.run())
    d = display.Display()
    try:
        terms, editor = await launch(processes, tmp)
        for i, t in enumerate(terms):
            ui.choose(i, t)
        ui.layout = Layout(
            (
                Tile(0, Crop(2, 2, 350, 50)),
                Tile(0, Crop(2, 3, 350, 50, True)),
                Tile(1, Crop(2, 46, 350, 50)),
            )
        )
        ui.render()
        assert ui.current().ready() and covered(d, terms, editor)
        ui.share.clicked()
        ui.trust.set_active(True)
        ui.listen.clicked()
        await ui._start_task
        session = ui.session
        peer = await asyncio.create_subprocess_exec(
            sys.executable,
            "tools/receiver.py",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        peer.stdin.write((session.url + "\n").encode())
        await peer.stdin.drain()
        code = (await asyncio.wait_for(peer.stdout.readline(), 18)).decode().strip()
        assert len(code) == 6
        ui.status()
        ui.pin.set_text(code)
        ui.allow.clicked()
        assert session.gate.phase == Phase.LIVE
        baseline = time.process_time()
        start = time.monotonic()
        print("Measurement started", rss(), flush=True)
        with (out / "sender.csv").open("w", buffering=1) as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "seconds",
                    "cpu_seconds",
                    "rss_bytes",
                    "peak_bytes",
                    "confirmed",
                    "coalesced",
                    "covered",
                ]
            )
            for i in range(seconds + 1):
                await asyncio.sleep(max(0, start + i - time.monotonic()))
                memory = rss()
                ok = covered(d, terms, editor)
                elapsed = time.monotonic() - start
                cpu = time.process_time() - baseline
                writer.writerow(
                    [
                        round(elapsed, 5),
                        round(cpu, 6),
                        memory["VmRSS"],
                        memory["VmHWM"],
                        session.flow.delivered,
                        session.flow.coalesced,
                        int(ok),
                    ]
                )
                if i % 30 == 0:
                    print(i, session.flow.delivered, memory, flush=True)
                assert ok and session.gate.phase == Phase.LIVE, session.reason
        ui.stop.clicked()
        receipt = await asyncio.wait_for(peer.stdout.readline(), 8)
        report = analyze(out / "sender.csv")
        report["receiver"] = json.loads(receipt)
        assert await peer.wait() == 0 and not report["receiver"]["failed"]
        print(report, flush=True)
        (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    finally:
        d.close()
        ui.destroy()
        await task


if __name__ == "__main__":
    if os.getenv("SNIPTILES_XTEST") != "1":
        raise SystemExit("Use tools/test-display")
    duration = int(sys.argv[1])
    folder = Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    children = []
    try:
        with (
            tempfile.TemporaryDirectory() as temp,
            asyncio.Runner(loop_factory=GLibEventLoopPolicy().get_event_loop) as runner,
        ):
            runner.run(trial(duration, folder, Path(temp), children))
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait()
