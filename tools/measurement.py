"""Aggregate the complete sender trace, including peaks before the last sample."""

import csv
import json
import sys
from itertools import pairwise
from pathlib import Path
from statistics import fmean, quantiles


def summarize(rows):
    if len(rows) < 2 or not all(int(r["covered"]) == 1 for r in rows):
        raise ValueError("Require continuous coverage and at least two samples.")
    intervals = []
    for a, b in pairwise(rows):
        delta = float(b["seconds"]) - float(a["seconds"])
        if delta <= 0:
            raise ValueError("Monotonic clock required.")
        intervals.append(100 * (float(b["cpu_seconds"]) - float(a["cpu_seconds"])) / delta)
    last = rows[-1]
    return dict(
        seconds=float(last["seconds"]),
        confirmed=int(last["confirmed"]),
        coalesced=int(last["coalesced"]),
        cpu_pct=100 * float(last["cpu_seconds"]) / float(last["seconds"]),
        cpu_max_pct=max(intervals),
        cpu_p95_pct=quantiles(intervals, n=100, method="inclusive")[94]
        if len(intervals) > 1
        else intervals[0],
        intervals_over_8_pct=sum(v > 8 for v in intervals),
        samples=len(rows),
        mean_MB=fmean(int(r["rss_bytes"]) for r in rows) / 1e6,
        peak_MB=max(int(r["peak_bytes"]) for r in rows) / 1e6,
    )


def analyze(path):
    with Path(path).open(newline="") as f:
        return summarize(list(csv.DictReader(f)))


if __name__ == "__main__":
    print(json.dumps(analyze(sys.argv[1]), indent=2))
