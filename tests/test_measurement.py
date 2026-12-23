import pytest

from tools.measurement import summarize


def timeline():
    return [
        dict(
            seconds=0,
            cpu_seconds=0,
            rss_bytes=70_000_000,
            peak_bytes=80_000_000,
            confirmed=0,
            coalesced=0,
            covered=1,
        ),
        dict(
            seconds=1,
            cpu_seconds=0.04,
            rss_bytes=140_000_000,
            peak_bytes=145_000_000,
            confirmed=6,
            coalesced=0,
            covered=1,
        ),
        dict(
            seconds=2,
            cpu_seconds=0.13,
            rss_bytes=90_000_000,
            peak_bytes=105_000_000,
            confirmed=12,
            coalesced=0,
            covered=1,
        ),
    ]


def test_peak_uses_the_largest_sample_even_if_the_last_high_water_reading_is_lower():
    summary = summarize(timeline())
    assert summary["peak_MB"] == 145
    assert summary["cpu_pct"] == pytest.approx(6.5)
    assert summary["intervals_over_8_pct"] == 1
    assert summary["confirmed"] == 12


def test_reject_uncovered_or_unordered_samples():
    for key in ("covered", "seconds"):
        rows = timeline()
        rows[1][key] = 0
        with pytest.raises(ValueError):
            summarize(rows)
