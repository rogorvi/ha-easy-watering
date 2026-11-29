"""Places pending irrigations on a time line, respecting "run alone" and end-by."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class Occupied:
    """Time already taken by a switch that is on."""

    zone_id: str
    alone: bool
    start: datetime
    end: datetime


@dataclass
class Request:
    zone_id: str
    order: int
    alone: bool
    desired: datetime
    duration: timedelta
    deadline: datetime | None = None
    movable: bool = False  # protect duration is on and there is an end-by
    floor: datetime | None = None  # never move earlier than this
    priority: int = 1  # 0 for runs being resumed
    # filled in by plan()
    start: datetime | None = None
    end: datetime | None = None
    waited_for: str | None = None  # zone that delays this one

    @property
    def feasible(self) -> bool:
        return self.deadline is None or self.start < self.deadline


def _conflicts(a, b) -> bool:
    return a.zone_id == b.zone_id or a.alone or b.alone


def _push_forward(request: Request, start: datetime, placed: list) -> tuple[datetime, str | None]:
    """First moment at or after start that is free of conflicting intervals."""
    waited_for = None
    moved = True
    while moved:
        moved = False
        for other in placed:
            if (
                _conflicts(request, other)
                and other.start < start + request.duration
                and start < other.end
            ):
                start = other.end
                waited_for = other.zone_id
                moved = True
    return start, waited_for


def _finish(request: Request, start: datetime) -> None:
    request.start = start
    end = start + request.duration
    if request.deadline is not None:
        end = max(start, min(end, request.deadline))
    request.end = end


def _forward(requests, occupied, now, starts) -> None:
    placed: list = list(occupied)
    for request in sorted(requests, key=lambda r: (starts[id(r)], r.priority, r.order)):
        start, waited = _push_forward(request, max(starts[id(request)], now), placed)
        _finish(request, start)
        request.waited_for = waited
        if request.end > request.start:
            placed.append(request)


def plan(requests: list[Request], occupied: list[Occupied], now: datetime) -> list[Request]:
    """Set start and end on every request and return them ordered by start."""
    starts = {id(r): r.desired for r in requests}
    _forward(requests, occupied, now, starts)

    overflow = any(r.movable and r.start + r.duration > r.deadline for r in requests)
    if overflow:
        # Move "protect duration" zones earlier, last one first.
        fixed: list = list(occupied) + [r for r in requests if not r.movable]
        movable = sorted(
            (r for r in requests if r.movable),
            key=lambda r: (r.start, r.priority, r.order),
            reverse=True,
        )
        for request in movable:
            latest = min(request.start, request.deadline - request.duration)
            moved = True
            while moved:
                moved = False
                for other in fixed:
                    if (
                        _conflicts(request, other)
                        and other.start < latest + request.duration
                        and latest < other.end
                    ):
                        latest = other.start - request.duration
                        moved = True
            start = max(latest, now)
            if request.floor is not None:
                start = max(start, request.floor)
            starts[id(request)] = start
            request.start, request.end = start, start + request.duration
            fixed.append(request)
        _forward(requests, occupied, now, starts)

    return sorted(requests, key=lambda r: (r.start, r.priority, r.order))
