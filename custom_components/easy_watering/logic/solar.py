"""Sunshine and rain history, kept as fixed-width time buckets."""

from __future__ import annotations

from datetime import datetime

HOUR = 3600
PV_BUCKET = 900
RAIN_BUCKET = 1  # seconds, so that rain from a sensor counts at once


class BucketLog:
    """An amount (energy or rain) per bucket. A bucket is keyed by the epoch second at which it ends."""

    def __init__(self, width: int = HOUR) -> None:
        self.width = width
        self.buckets: dict[int, float] = {}
        self.pruned = 0.0  # everything dropped so far, for running totals

    def set(self, end_ts: int, value: float) -> None:
        self.buckets[int(end_ts)] = max(0.0, float(value))

    def add(self, when: datetime, amount: float) -> None:
        ts = when.timestamp()
        end = int(-(-ts // self.width)) * self.width
        self.buckets[end] = self.buckets.get(end, 0.0) + max(0.0, amount)

    def total(self, start: datetime, end: datetime) -> float:
        """Amount between two moments; partly covered buckets are pro-rated."""
        a, b = start.timestamp(), end.timestamp()
        total = 0.0
        for bucket_end, value in self.buckets.items():
            overlap = min(b, bucket_end) - max(a, bucket_end - self.width)
            if overlap > 0:
                total += value * min(1.0, overlap / self.width)
        return total

    def latest_end(self) -> int | None:
        return max(self.buckets) if self.buckets else None

    def prune(self, before: datetime) -> None:
        limit = before.timestamp()
        self.pruned += sum(v for k, v in self.buckets.items() if k <= limit)
        self.buckets = {k: v for k, v in self.buckets.items() if k > limit}

    def to_json(self) -> dict:
        return {
            "width": self.width,
            "buckets": {str(k): v for k, v in self.buckets.items()},
            "pruned": self.pruned,
        }

    @classmethod
    def from_json(cls, data: dict | None, width: int) -> BucketLog:
        log = cls(width)
        if data and data.get("width") == width:
            log.buckets = {int(k): v for k, v in data.get("buckets", {}).items()}
            log.pruned = data.get("pruned", 0.0)
        return log


def hourly_totals(
    log: BucketLog, since: float, until: float
) -> list[tuple[int, float, float]]:
    """History by hour: (start of the hour, amount in it, running total).

    Covers every hour from the first stored one to the one containing `until`,
    including hours without anything. Hours before `since` are left out.
    """
    hours: dict[int, float] = {}
    for end, value in log.buckets.items():
        start = (end - 1) // HOUR * HOUR
        hours[start] = hours.get(start, 0.0) + value
    last = int(until) // HOUR * HOUR
    total = log.pruned
    rows = []
    for start in range(min(hours, default=last), last + 1, HOUR):
        amount = hours.get(start, 0.0)
        total += amount
        if start + HOUR > since:
            rows.append((start, amount, total))
    return rows


class CumulativeMeter:
    """Turns readings of a cumulative sensor (energy, rain) into increments.

    Handles sensors that reset (for example daily) and a single spurious zero.
    """

    def __init__(self, last: float | None = None, zero_seen: bool = False) -> None:
        self.last = last
        self.zero_seen = zero_seen

    def update(self, value: float) -> float:
        if value < 0:
            return 0.0
        if self.last is None:
            self.last = value
            return 0.0
        if value == 0 and self.last > 0:
            # Either a reset or a glitch: decide on the next reading.
            self.zero_seen = True
            return 0.0
        if self.zero_seen:
            self.zero_seen = False
            delta = value - self.last if value >= self.last * 0.9 else value
        elif value >= self.last:
            delta = value - self.last
        elif value >= self.last * 0.9:
            return 0.0  # small downward correction: keep the higher baseline
        else:
            delta = value  # reset
        self.last = value
        return max(0.0, delta)

    def to_json(self) -> dict:
        return {"last": self.last, "zero_seen": self.zero_seen}
