"""What to show for each zone: status, explanation and timestamps."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import math

from .engine import Engine
from .models import Phase, RunKind, SolarSource, SpacingMode, StartMode, Status, Zone
from .planner import plan
from .texts import Texts, load

MAX_TEXT = 255
SEARCH_DAYS = 400

_ERRORS = ("on_failed", "off_failed", "unavailable", "keeps_off")
# Reasons a scheduled run did not happen, and a run ended early.
_SKIPPED = (
    "user_skip", "user_stop", "paused", "missed", "start_after_end",
    "switch_error", "end_by", "stopped_at_switch", "rain",
)
_ENDED_EARLY = (
    "user_stop", "stopped_at_switch", "end_by", "paused", "switch_error", "missed",
)


@dataclass
class ZoneView:
    status: Status
    text: str
    next_start: datetime | None = None
    planned_end: datetime | None = None
    remaining_min: int | None = None
    last_end: datetime | None = None
    last_delivered_min: float | None = None
    solar_needed: float | None = None
    days_since: int | None = None
    rain_mm: float | None = None
    skip_next: bool = False


class _Formatter:
    def __init__(self, engine: Engine, now: datetime, texts: Texts) -> None:
        self.tz = engine.tz
        self.t = texts
        self.today = engine.local_day(now)

    def day(self, day: date) -> str:
        if day == self.today:
            return self.t("status.today")
        if day == self.today + timedelta(days=1):
            return self.t("status.tomorrow")
        return self.t.date(day)

    def clock(self, when: datetime) -> str:
        return f"{when.astimezone(self.tz):%H:%M}"

    def moment(self, when: datetime) -> str:
        local = when.astimezone(self.tz)
        return self.t("status.moment", day=self.day(local.date()), time=self.clock(when))


def start_text(
    engine: Engine, zone: Zone, now: datetime, texts: Texts | None = None
) -> str:
    """The clock time a zone's start settings give.

    Sun events move every day, so for those it is today's time. Waiting for
    other zones and pauses is left to the status text.
    """
    s = zone.settings
    t = texts or load()
    fmt = _Formatter(engine, now, t)
    schedule = engine.schedule(zone, fmt.today)
    if schedule is None:
        return t("start.no_event", event=t(f"event.{s.start_mode}"))
    text = fmt.clock(schedule.nominal)
    if s.start_mode != StartMode.FIXED:
        event = t(f"event.{s.start_mode}")
        if s.offset_min:
            offset = f"{s.offset_min:+d}"
            text = t("start.sun_offset", time=text, event=event, offset=offset)
        else:
            text = t("start.sun", time=text, event=event)
    deadline = schedule.deadline
    if deadline is None:
        return text
    if not schedule.protect and schedule.nominal >= deadline:
        return t("start.after_end", start=text, end=fmt.clock(deadline))
    if schedule.desired < schedule.nominal:
        return t(
            "start.moved", start=text,
            desired=fmt.clock(schedule.desired), end=fmt.clock(deadline),
        )
    return text


def upcoming(
    engine: Engine, zone: Zone, now: datetime, ignore_rain: bool = False
) -> datetime | None:
    """The next start that can be predicted today."""
    s, state = zone.settings, zone.state
    today = engine.local_day(now)
    pause = engine.pause_end(zone, now)
    rain_skip = not ignore_rain and zone.state.run is None and engine.rain_blocks(zone, now)
    rained_on: date | None = None
    assumed_last = state.last_counted_day
    run = state.run
    first = 0
    if run is not None:  # assume the current run completes
        assumed_last = run.day
        first = max(0, (run.day - today).days + 1)
    to_skip = 1 if state.skip_next else 0
    threshold = engine.threshold(zone)
    reached = (
        s.spacing_mode == SpacingMode.SOLAR
        and run is None
        and threshold is not None
        and engine.solar.total(engine.cycle_start(zone), now) >= threshold
    )
    for offset in range(first, SEARCH_DAYS):
        day = today + timedelta(days=offset)
        if day.isoformat() in state.handled:
            continue
        if s.spacing_mode == SpacingMode.DAYS:
            ok = assumed_last is None or (day - assumed_last).days >= s.every_n_days
        elif run is not None or rained_on:
            ok = day >= (rained_on or run.day) + timedelta(days=s.max_days)
        elif day == today:
            ok = engine.eligible(zone, day)
        else:
            ok = reached or day >= engine.forced_day(zone)
        if not ok:
            continue
        schedule = engine.schedule(zone, day)
        if schedule is None:
            continue
        start = max(schedule.desired, pause or schedule.desired)
        if offset == 0:
            start = max(start, now)
        if schedule.deadline:
            if start >= schedule.deadline:
                continue
        elif engine.local_day(start) > day:
            continue
        if rain_skip:  # this run is lost to the rain; counting starts again
            rain_skip, rained_on, assumed_last = False, day, day
            continue
        if to_skip:
            to_skip -= 1
            continue
        return start
    return None


def snapshot(
    engine: Engine, now: datetime, texts: Texts | None = None
) -> dict[str, ZoneView]:
    texts = texts or load()
    pairs = engine.requests(now)
    schedules = {r.zone_id: s for r, s in pairs}
    planned = {
        r.zone_id: r for r in plan([r for r, _ in pairs], engine.occupied(now), now)
    }
    return {
        zone_id: _view(
            engine, zone, now, planned.get(zone_id), schedules.get(zone_id), texts
        )
        for zone_id, zone in engine.zones.items()
    }


def _view(engine, zone, now, request, schedule, t: Texts) -> ZoneView:
    s, state, run = zone.settings, zone.state, zone.state.run
    fmt = _Formatter(engine, now, t)
    today = fmt.today
    pause = engine.pause_end(zone, now)
    next_start = upcoming(engine, zone, now)
    view = ZoneView(
        Status.WAITING, "", next_start=next_start, last_end=state.last_end_at,
        skip_next=state.skip_next,
    )
    if state.last_delivered_s is not None:
        view.last_delivered_min = round(state.last_delivered_s / 60, 1)
    irrigated = state.last_irrigated_day or (
        state.last_finished_at and engine.local_day(state.last_finished_at)
    )
    if irrigated:
        view.days_since = (today - irrigated).days
    rain = engine.rain_since(zone, now)
    view.rain_mm = round(rain, 1)
    limit = engine.rain_limit(zone)
    rain_blocks = run is None and engine.rain_blocks(zone, now)
    rain_amount = (
        t("status.rain_amount", rain=t.number(view.rain_mm), limit=t.number(limit))
        if limit else ""
    )
    rain_note = ""
    if rain_blocks:
        lost = upcoming(engine, zone, now, ignore_rain=True)
        rain_note = (
            t("status.run_will_be_skipped", when=fmt.moment(lost), amount=rain_amount)
            if lost else t("status.next_run_will_be_skipped", amount=rain_amount)
        )
    threshold = engine.threshold(zone)
    if s.spacing_mode == SpacingMode.SOLAR and threshold is not None:
        have = engine.solar.total(engine.cycle_start(zone), now)
        view.solar_needed = round(max(0.0, threshold - have), 2)

    def next_note() -> str:
        return t("status.next_run", when=fmt.moment(next_start)) if next_start else ""

    def done(status: Status, *parts: str) -> ZoneView:
        view.status = status
        if s.spacing_mode == SpacingMode.SOLAR and not engine.solar_ok:
            parts = (*parts, t("status.solar_missing"))
        if limit and not engine.rain_ok:
            parts = (*parts, t("status.rain_missing"))
        view.text = t.join(parts)[:MAX_TEXT]
        return view

    active = run is not None and run.phase != Phase.QUEUED
    if active:
        left = max(0.0, run.target_s - run.delivered_s)
        end = now + timedelta(seconds=left)
        cut = bool(run.deadline and end > run.deadline)
        if cut:
            end = run.deadline
            left = max(0.0, (end - now).total_seconds())
        view.planned_end = end
        view.remaining_min = math.ceil(left / 60)

    if state.error:
        key = f"error_{state.error}" if state.error in _ERRORS else "error"
        return done(Status.ERROR, t(f"status.{key}"))

    if active:
        if run.phase == Phase.STARTING:
            key = "status.switched_off" if run.restart_due else "status.starting"
            return done(Status.IRRIGATING, t(key))
        if run.phase == Phase.RECOVERING:
            return done(Status.IRRIGATING, t("status.recovering"))
        how = {RunKind.MANUAL: "_manual", RunKind.RUN_NOW: "_run_now"}
        return done(
            Status.IRRIGATING,
            t(
                f"status.irrigating{how.get(run.kind, '')}",
                minutes=view.remaining_min, time=fmt.clock(view.planned_end),
            ),
            t("status.cut_short") if cut else "",
        )

    left_min = math.ceil((run.target_s - run.delivered_s) / 60) if run else 0

    if pause:
        zone_paused = bool(s.pause_until and s.pause_until > now)
        global_paused = bool(
            engine.global_pause_until and engine.global_pause_until > now
        )
        who = t(
            "status.who_both" if zone_paused and global_paused
            else "status.who_global" if global_paused else "status.who_zone"
        )
        return done(
            Status.PAUSED,
            t("status.paused_until", who=who, when=fmt.moment(pause)),
            t("status.resumes", minutes=left_min) if run else next_note(),
            rain_note,
        )

    unavailable = engine.actual.get(zone.zone_id) is None
    due_unavailable = unavailable and any(x.desired <= now for x in engine.pending(zone, now))
    if run or due_unavailable or (
        request and schedule and schedule.desired <= now and request.start > now and request.feasible
    ):
        if unavailable:
            return done(Status.QUEUED, t("status.queued_unavailable"))
        view.next_start = request.start if request else None
        view.planned_end = request.end if request else None
        waiting = request.waited_for if request else None
        other = waiting if waiting != zone.zone_id else None
        key = "status.queued_zone" if other else "status.queued_switch"
        values = {"zone": engine.zones[other].name} if other else {}
        if request:
            key += "_at"
            values["time"] = fmt.clock(request.start)
        return done(Status.QUEUED, t(key, **values))

    if rain_blocks:
        due = next((x for x in engine.pending(zone, now) if x.day <= today), None)
        if due:
            return done(
                Status.SKIPPED,
                t(
                    "status.run_will_be_skipped",
                    when=fmt.moment(due.desired), amount=rain_amount,
                ),
                next_note(),
            )

    if request and schedule:
        if not request.feasible:
            reason = (
                t(
                    "status.reason_after_end",
                    start=fmt.clock(schedule.nominal), end=fmt.clock(schedule.deadline),
                )
                if not schedule.protect and schedule.nominal >= schedule.deadline
                else t("status.reason_no_time")
            )
            return done(
                Status.SKIPPED,
                t("status.skipped_day", day=fmt.day(schedule.day), reason=reason),
            )
        view.next_start, view.planned_end = request.start, request.end
        notes = []
        if request.start < schedule.nominal - timedelta(seconds=1):
            notes.append(
                t(
                    "status.moved",
                    start=fmt.clock(schedule.nominal), end=fmt.clock(schedule.deadline),
                )
            )
        elif request.waited_for and request.waited_for != zone.zone_id:
            notes.append(t("status.after_zone", zone=engine.zones[request.waited_for].name))
        length = request.end - request.start
        if length < schedule.duration - timedelta(seconds=1):
            notes.append(
                t(
                    "status.only",
                    minutes=math.ceil(length.total_seconds() / 60),
                    end=fmt.clock(schedule.deadline),
                )
            )
        if state.skip_next:
            notes.append(t("status.skip_this"))
            view.next_start, view.planned_end = next_start, None
        return done(
            Status.SCHEDULED,
            t("status.scheduled", when=fmt.moment(request.start)),
            *notes,
        )

    skip_note = t("status.skip_next_on") if state.skip_next else ""
    reason = state.handled.get(today.isoformat())
    ran_today = state.last_end_at and engine.local_day(state.last_end_at) == today
    if ran_today:
        values = {
            "time": fmt.clock(state.last_end_at),
            "delivered": round(state.last_delivered_s / 60),
            "target": round(state.last_target_s / 60),
        }
        key = "status.done"
        if state.last_end_reason in _ENDED_EARLY:
            key = "status.done_extra"
            values["extra"] = t(f"status.ended_{state.last_end_reason}")
        counted = state.last_finished_at == state.last_end_at
        return done(
            Status.DONE,
            t(key, **values),
            "" if counted else t("status.not_counted"),
            rain_note,
            next_note(),
            skip_note,
        )
    if reason in _SKIPPED:
        if reason == "rain":
            why = t("status.why_rain", rain=t.number(state.rain_skip_mm))
        else:
            why = t(f"status.why_{reason}")
        return done(
            Status.SKIPPED,
            t("status.skipped_today", why=why),
            rain_note, next_note(), skip_note,
        )

    if s.spacing_mode == SpacingMode.SOLAR:
        latest_day = max(engine.forced_day(zone), today + timedelta(days=1))
        latest = t("status.at_latest", day=fmt.day(latest_day))
        if threshold is None:
            return done(
                Status.WAITING, t("status.set_threshold"), rain_note, latest, skip_note
            )
        if view.solar_needed:
            pv = engine.solar_source != SolarSource.IRRADIANCE
            return done(
                Status.WAITING,
                t(
                    "status.need_solar",
                    amount=t.number(view.solar_needed),
                    unit=t("unit.pv" if pv else "unit.irradiance"),
                ),
                rain_note,
                next_note() or latest,
                skip_note,
            )
        return done(
            Status.WAITING, t("status.solar_reached"), rain_note, next_note(), skip_note
        )
    return done(
        Status.WAITING,
        rain_note,
        next_note() or t("status.no_plan"),
        skip_note,
    )
