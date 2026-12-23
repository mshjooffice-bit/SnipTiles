# Three ways to try SnipTiles

## A safe first connection

Run `./run.sh --demo`. The desktop snapshot shows two outlines for source A. Select B to see the remaining outline. Pair a nearby browser on a trusted private network. The viewer should show changing test counts, queue depth and export progress. Tap a tile, pan across its image, choose **Fit**, rotate the device and tap again. Switch away briefly and return to the same tab. The desktop should pause and resume without showing another QR code. Press Esc in the desktop app. The viewer should erase the board and the old invitation should stop working.

## A terminal under an editor

Use a new terminal with no private scrollback. The following command produces simulated build output, runs for about two minutes and accepts Ctrl+C.

```sh
python3 -u -c 'import time
for i in range(1, 121):
    print(f"Build   {i:03d}/120   step completed")
    time.sleep(1)'
```

1. Start `./run.sh`. Choose this terminal as A and drag around just the last two output rows. Pin to the bottom edge and add a tile.
2. Optionally pick a second window with public sample data, such as a queue counter in a local development dashboard, and add a small region from it.
3. Review each outline. Save the layout. Connect a viewer and cover the terminal completely with your editor. The counter should advance.
4. Minimize the terminal. Its tile should clear and display a pause message. Restore it. Resizing it requires fresh review.
5. End the session. Load the saved layout and select your terminal again. The crop uses the same bottom margin if it fits. Check it before sharing.

If the source application pauses its own rendering when covered, SnipTiles can only display its last painted content.

## A local detector for contributors

Run the following from the checkout after setup. No desktop, browser or socket is required.

```sh
.venv/bin/python - <<'PY'
from examples.stillness import Stillness
from sniptiles.events import Monitor

events = []
monitor = Monitor({0: Stillness(4)}, events.append)
sample = bytes(32 * 16 * 4)
for second in (0, 2, 4, 6):
    monitor.feed(0, (32, 16), sample, second)
print(events)
assert len(events) == 1 and events[0].kind == "still"
PY
```

The example emits one event after four seconds of identical samples, then waits for a change. It keeps only a checksum and timing state. A blinking cursor can reset the timer, a frozen program can trigger it and checksums can collide. It cannot determine whether a job succeeded. The stock app has no detectors enabled. See [the tests](../tests/test_extensions.py) for injection into the capture engine.
