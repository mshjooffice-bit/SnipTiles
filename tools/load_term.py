"""No terminal prompt or external commands. Draw synthetic output at 2 Hz."""

import sys
import time

start = time.monotonic()
for i in range(5000):
    print(
        f"\033[?25l\033[H\033[96mBuild {sys.argv[1]}   test run  #{i:05d}\033[0m"
        f"\033[2;1H\033[92mPASS     42/42    {time.strftime('%H:%M:%S')}\033[0m"
        f"\033[3;1H\033[95mWorker     {i:05d}    status OK\033[0m"
        f"\033[4;1HQueue      {i % 15:03d} items"
        f"\033[7;1H\033[93mExport     {i % 101:3d}%   {i:05d}\033[0m"
        f"\033[8;1H[{'=' * (i % 30):.<30}]",
        end="",
        flush=True,
    )
    time.sleep(max(0.001, start + (i + 1) * 0.5 - time.monotonic()))
