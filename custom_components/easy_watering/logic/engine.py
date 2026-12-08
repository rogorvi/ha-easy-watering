"""The irrigation state machine.

The host (Home Assistant, or a test) feeds it the time, switch states and user
requests, and carries out the returned actions. Time arithmetic is done in UTC.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from .models import (
    INHERITED,
    MAX_DURATION_MIN,
    MAX_START_OFFSET_MIN,
    MIN_RAIN_LIMIT,
    MIN_SOLAR_THRESHOLD,
    Action,
    Command,
    Phase,
    Run,
    RunKind,
    SolarSource,
    SpacingMode,
    StartMode,
    Zone,
    ZoneSettings,
    ZoneState,
    from_json,
    to_json,
)
from .planner import Occupied, Request, plan
from .solar import BucketLog

CONFIRM_TIMEOUT = timedelta(seconds=30)
OFF_RETRY_INTERVAL = timedelta(seconds=60)
MAX_ATTEMPTS = 3
UNAVAILABLE_TIMEOUT = timedelta(minutes=5)
RESUME_GRACE = timedelta(minutes=60)
COUNTED_FRACTION = 0.5
# Turning a switch back on: at most once in this time.
RESTART_INTERVAL = timedelta(seconds=60)
# Going off again within RESTART_INTERVAL this many times in a row is an error.
MAX_QUICK_OFFS = 5
# A run with less than this left (and 5% at most) is complete when switched off.
ALMOST_DONE_S = 60.0
DEFAULT_IRRADIANCE_THRESHOLD = 12.0
HANDLED_KEEP_DAYS = 10
# What a day in the history can show, strongest first.
DAY_CODES = (
    "error", "watered", "manual", "user_skip", "rain",
    "waiting_sun", "waiting_days", "paused",
)
TOLERANCE_S = 1.0

SunProvider = Callable[[str, date], "datetime | None"]

_SUN_EVENTS = {
    StartMode.SUNRISE: "sunrise",
    StartMode.SUNSET: "sunset",
    StartMode.SOLAR_NOON: "noon",
    StartMode.SOLAR_MIDNIGHT: "midnight",
}

# Settings that change when or whether a zone runs.
_SCHEDULE_FIELDS = {
    "duration_min", "start_mode", "start_time", "offset_min", "use_end_by",
    "end_by", "end_next_day", "protect_duration", "spacing_mode",
    "every_n_days", "solar_threshold", "max_days",
}


@dataclass
class Schedule:
    """The scheduled run of one zone on one irrigation day, before queueing."""

    day: date
    nominal: datetime  # mode time + offset
    desired: datetime  # after "protect duration" moved it earlier
    deadline: datetime | None
    duration: timedelta
    protect: bool


class ReferenceInUse(ValueError):
    """A zone that other zones take their settings from cannot take another's."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names = names


class Engine:
    def __init__(
        self,
        tz: tzinfo,
        sun: SunProvider,
        solar: BucketLog | None = None,
        solar_source: SolarSource = SolarSource.IRRADIANCE,
        rain: BucketLog | None = None,
    ) -> None:
        self.tz = tz
        self.sun = sun
        self.solar = solar or BucketLog()
        self.solar_source = solar_source
        self.solar_ok = True
        self.rain = rain or BucketLog()
        self.rain_ok = True
        self.default = ZoneSettings()
        self.keep_on = True  # turn switches back on during irrigation
        self.notify_switch_off = True
        self.zones: dict[str, Zone] = {}
        self.actual: dict[str, bool | None] = {}
        self.global_pause_until: datetime | None = None
        self._unavailable_due: dict[str, datetime] = {}

    # ------------------------------------------------------------------ time

    def local_day(self, when: datetime) -> date:
        return when.astimezone(self.tz).date()

    def at(self, day: date, clock: time) -> datetime:
        return datetime.combine(day, clock, tzinfo=self.tz).astimezone(UTC)

    def midnight(self, day: date) -> datetime:
        return self.at(day, time(0, 0))

    def _mode_time(self, settings: ZoneSettings, day: date) -> datetime | None:
        if settings.start_mode == StartMode.FIXED:
            return self.at(day, settings.start_time)
        event = _SUN_EVENTS[settings.start_mode]
        found = [
            value.astimezone(UTC)
            for delta in (-1, 0, 1)
            if (value := self.sun(event, day + timedelta(days=delta))) is not None
        ]
        if settings.start_mode == StartMode.SOLAR_MIDNIGHT:
            # The solar midnight that opens the day.
            start = self.midnight(day)
            near = [v for v in found if abs(v - start) <= timedelta(hours=14)]
            return min(near, key=lambda v: abs(v - start), default=None)
        return next((v for v in found if self.local_day(v) == day), None)

    def schedule(self, zone: Zone, day: date) -> Schedule | None:
        s = zone.settings
        base = self._mode_time(s, day)
        if base is None:
            return None
        first = self.midnight(day)
        last = self.midnight(day + timedelta(days=1)) - timedelta(minutes=1)
        nominal = min(max(base + timedelta(minutes=s.offset_min), first), last)
        duration = timedelta(minutes=s.duration_min)
        deadline = None
        if s.use_end_by:
            end_day = day + timedelta(days=1 if s.end_next_day else 0)
            deadline = self.at(end_day, s.end_by)
        desired = nominal
        if deadline and s.protect_duration and nominal + duration > deadline:
            desired = max(deadline - duration, first)
        return Schedule(day, nominal, desired, deadline, duration, s.protect_duration)

    # ----------------------------------------------------------------- rules

    def pause_end(self, zone: Zone, now: datetime) -> datetime | None:
        ends = [p for p in (self.global_pause_until, zone.settings.pause_until) if p and p > now]
        return max(ends, default=None)

    def threshold(self, zone: Zone) -> float | None:
        return self.threshold_of(zone.settings)

    def threshold_of(self, settings: ZoneSettings) -> float | None:
        if settings.solar_threshold:
            return settings.solar_threshold
        if self.solar_source == SolarSource.IRRADIANCE:
            return DEFAULT_IRRADIANCE_THRESHOLD
        return None

    def cycle_start(self, zone: Zone) -> datetime:
        state = zone.state
        return state.cycle_start or state.last_finished_at or state.created_at

    def rain_limit(self, zone: Zone) -> float | None:
        """The limit in effect: the default zone's if the zone uses it, else its own."""
        return zone.settings.rain_limit or None

    def rain_since(self, zone: Zone, now: datetime) -> float:
        return self.rain.total(self.cycle_start(zone), now)

    def rain_blocks(self, zone: Zone, now: datetime) -> bool:
        """Has enough rain fallen to skip the next scheduled run?"""
        limit = self.rain_limit(zone)
        return limit is not None and self.rain_since(zone, now) >= limit - 1e-6

    def forced_day(self, zone: Zone) -> date:
        ref = zone.state.last_counted_day or self.local_day(zone.state.created_at)
        return ref + timedelta(days=zone.settings.max_days)

    def eligible(self, zone: Zone, day: date) -> bool:
        """Day spacing, decided as of 00:00 of that day."""
        s, state = zone.settings, zone.state
        if s.spacing_mode == SpacingMode.DAYS:
            if state.last_counted_day is None:
                return True
            return (day - state.last_counted_day).days >= s.every_n_days
        if state.blocked_day == day:
            return False
        if day >= self.forced_day(zone):
            return True
        threshold = self.threshold(zone)
        if threshold is None:
            return False
        anchor = self.cycle_start(zone)
        midnight = self.midnight(day)
        return anchor < midnight and self.solar.total(anchor, midnight) >= threshold

    def _log(self, zone: Zone, day: date, code: str) -> None:
        """Remember what happened on a day; a stronger event replaces a weaker."""
        log = zone.state.day_log
        old = log.get(day.isoformat())
        if old in DAY_CODES and DAY_CODES.index(old) <= DAY_CODES.index(code):
            return
        log[day.isoformat()] = code

    def _log_days(self, zone: Zone, now: datetime) -> None:
        """Waiting, paused and error days, which no single event marks."""
        state = zone.state
        today = self.local_day(now)
        created = self.local_day(state.created_at)
        for day in (today - timedelta(days=1), today):
            if day < created:
                continue
            if day == today and state.error:
                self._log(zone, day, "error")
            if not self.eligible(zone, day):
                solar = zone.settings.spacing_mode == SpacingMode.SOLAR
                self._log(zone, day, "waiting_sun" if solar else "waiting_days")
            elif self.pause_end(zone, self.midnight(day) if day != today else now):
                self._log(zone, day, "paused")
        oldest = (today - timedelta(days=HANDLED_KEEP_DAYS)).isoformat()
        for key in [k for k in state.day_log if k < oldest]:
            del state.day_log[key]

    def _valid(self, schedule: Schedule, now: datetime) -> bool:
        """May this scheduled run still start (now or later)?"""
        if schedule.deadline:
            return now < schedule.deadline
        return self.local_day(now) <= schedule.day or now - schedule.desired < RESUME_GRACE

    def _run_valid(self, run: Run, now: datetime) -> bool:
        """May this interrupted or queued run still continue?"""
        if run.deadline:
            return now < run.deadline
        since = run.interrupted_at or run.created_at
        return self.local_day(now) == run.day or now - since < RESUME_GRACE

    def pending(self, zone: Zone, now: datetime) -> list[Schedule]:
        """Yesterday's and today's scheduled runs that have not been dealt with."""
        today = self.local_day(now)
        created = self.local_day(zone.state.created_at)
        result = []
        for day in (today - timedelta(days=1), today):
            if day < created or day.isoformat() in zone.state.handled:
                continue
            if not self.eligible(zone, day):
                continue
            schedule = self.schedule(zone, day)
            if schedule and self._valid(schedule, now):
                result.append(schedule)
        return result

    def _request(self, zone: Zone, schedule: Schedule) -> Request:
        return Request(
            zone.zone_id, zone.order, zone.settings.run_alone, schedule.desired,
            schedule.duration, schedule.deadline,
            movable=schedule.protect and schedule.deadline is not None,
            floor=self.midnight(schedule.day),
        )

    @staticmethod
    def _settling(zone: Zone, now: datetime) -> bool:
        """An earlier "on" may still arrive for a switch we have told to turn off."""
        command = zone.state.command
        return bool(command and command.settle_until and now < command.settle_until)

    def occupied(self, now: datetime) -> list[Occupied]:
        result = []
        for zone in self.zones.values():
            run = zone.state.run
            active = run is not None and (
                run.phase in (Phase.STARTING, Phase.RUNNING)
                or (
                    run.phase == Phase.RECOVERING
                    and now - run.recovery_since < UNAVAILABLE_TIMEOUT
                )
            )
            if active:
                end = now + timedelta(seconds=max(1.0, run.target_s - run.delivered_s))
                if run.deadline:
                    end = max(now + timedelta(seconds=1), min(end, run.deadline))
            elif self.actual.get(zone.zone_id) is True or self._settling(zone, now):
                end = now + OFF_RETRY_INTERVAL  # still on although it should not be
            else:
                continue
            result.append(Occupied(zone.zone_id, zone.settings.run_alone, now, end))
        return result

    def requests(self, now: datetime) -> list[tuple[Request, Schedule | None]]:
        """Everything waiting to start. A schedule of None means a queued run."""
        result: list[tuple[Request, Schedule | None]] = []
        for zone in self.zones.values():
            if self.pause_end(zone, now):
                continue
            run = zone.state.run
            if run is None:
                if self.rain_blocks(zone, now):
                    continue
                pending = self.pending(zone, now)
                due_but_gone = self.actual.get(zone.zone_id) is None
                for schedule in pending:
                    if due_but_gone and schedule.desired <= now:
                        continue
                    result.append((self._request(zone, schedule), schedule))
                    break
            elif run.phase == Phase.QUEUED and self.actual.get(zone.zone_id) is not None:
                result.append(
                    (
                        Request(
                            zone.zone_id, zone.order, zone.settings.run_alone, run.created_at,
                            timedelta(seconds=max(1.0, run.target_s - run.delivered_s)),
                            run.deadline, priority=0 if run.delivered_s else 1,
                        ),
                        None,
                    )
                )
        return result

    # -------------------------------------------------------------- commands

    def _send(self, zone: Zone, on: bool, now: datetime, actions: list[Action]) -> None:
        previous = zone.state.command
        settle = None
        if not on and previous:
            if previous.want_on and self.actual.get(zone.zone_id) is not True:
                settle = now + CONFIRM_TIMEOUT
            elif not previous.want_on:
                settle = previous.settle_until
        zone.state.command = Command(on, now, settle_until=settle)
        actions.append(Action("turn_on" if on else "turn_off", zone.zone_id))

    def _check_command(self, zone: Zone, now: datetime, actions: list[Action]) -> None:
        command = zone.state.command
        if command is None:
            return
        if self.actual.get(zone.zone_id) is command.want_on and not self._settling(zone, now):
            zone.state.command = None
            if not command.want_on and zone.state.error == "off_failed":
                zone.state.error = None
            return
        wait = OFF_RETRY_INTERVAL if command.gave_up else CONFIRM_TIMEOUT
        if now - command.sent_at < wait:
            return
        if command.gave_up or command.attempts < MAX_ATTEMPTS:
            command.sent_at = now
            command.attempts += 1
            actions.append(Action("turn_on" if command.want_on else "turn_off", zone.zone_id))
            return
        if command.want_on:
            self._finalize(zone, "switch_error", now)
            zone.state.error = "on_failed"
            actions.append(Action("notify", zone.zone_id, "on_failed"))
            self._send(zone, False, now, actions)
        else:
            command.gave_up = True
            command.sent_at = now
            zone.state.error = "off_failed"
            actions.append(Action("notify", zone.zone_id, "off_failed"))

    # ------------------------------------------------------------------ runs

    def _accrue(self, zone: Zone, now: datetime) -> None:
        run = zone.state.run
        if run is None or run.phase != Phase.RUNNING:
            return
        if self.actual.get(zone.zone_id) is True and run.last_update:
            run.delivered_s += max(0.0, (now - run.last_update).total_seconds())
            run.last_water_at = now
        run.last_update = now

    def _finalize(self, zone: Zone, reason: str, now: datetime) -> None:
        run, state = zone.state.run, zone.state
        if run is None:
            return
        state.run = None
        if run.delivered_s > 0:
            ended = run.last_water_at or now
            state.last_end_at = ended
            state.last_delivered_s = run.delivered_s
            state.last_target_s = run.target_s
            state.last_end_reason = reason
            counted = run.delivered_s >= run.target_s * COUNTED_FRACTION - TOLERANCE_S
            if counted:
                state.last_counted_day = max(run.day, state.last_counted_day or run.day)
                state.last_finished_at = ended
                state.cycle_start = max(ended, state.cycle_start or ended)
                state.last_irrigated_day = max(run.day, state.last_irrigated_day or run.day)
            # A run by hand that was too short to count shows nothing.
            if run.kind == RunKind.SCHEDULED or counted:
                day = self.local_day(ended)
                scheduled = run.kind == RunKind.SCHEDULED
                self._log(zone, day, "watered" if scheduled else "manual")
        if run.kind == RunKind.SCHEDULED:
            state.handled[run.day.isoformat()] = reason

    def _check_complete(self, zone: Zone, now: datetime, actions: list[Action]) -> bool:
        run = zone.state.run
        if run.delivered_s >= run.target_s - TOLERANCE_S:
            reason = "completed"
        elif run.deadline and now >= run.deadline:
            reason = "end_by"
        else:
            return False
        self._finalize(zone, reason, now)
        self._send(zone, False, now, actions)
        return True

    def _recover(self, zone: Zone, now: datetime, actions: list[Action]) -> None:
        """Pick up a run after a restart, once the switch state is known."""
        run = zone.state.run
        on = self.actual.get(zone.zone_id)
        if on is None:
            if not self._run_valid(run, now):
                self._finalize(zone, "missed", now)
                self._send(zone, False, now, actions)
            return
        zone.state.command = None
        if not on:
            if not self._check_complete(zone, now, actions):
                run.phase = Phase.QUEUED
                run.last_update = None
            return
        # Still on: the time since the last save counts as irrigation.
        gap = max(0.0, (now - run.last_update).total_seconds())
        gap = min(gap, max(0.0, run.target_s - run.delivered_s))
        if gap:
            run.delivered_s += gap
            run.last_water_at = run.last_update + timedelta(seconds=gap)
        run.last_update = now
        if self._check_complete(zone, now, actions):
            return
        if not self._run_valid(run, now):
            self._finalize(zone, "missed", now)
            self._send(zone, False, now, actions)
        elif run.kind != RunKind.MANUAL and self.pause_end(zone, now):
            run.phase = Phase.QUEUED
            run.interrupted_at = now
            self._send(zone, False, now, actions)
        else:
            run.phase = Phase.RUNNING

    def _supervise(self, zone: Zone, now: datetime, actions: list[Action]) -> None:
        run = zone.state.run
        if run is None:
            return
        today = self.local_day(now)
        if run.started_at and run.started_at < self.midnight(today):
            zone.state.blocked_day = today  # still active at 00:00
        if run.phase == Phase.RECOVERING:
            self._recover(zone, now, actions)
            return
        actual = self.actual.get(zone.zone_id)
        if run.phase == Phase.STARTING and actual is True:
            self._confirm_start(zone, now)
        if run.phase == Phase.RUNNING:
            self._accrue(zone, now)
            if actual is None:
                run.unavailable_since = run.unavailable_since or now
                if now - run.unavailable_since >= UNAVAILABLE_TIMEOUT:
                    self._finalize(zone, "switch_error", now)
                    zone.state.error = "unavailable"
                    actions.append(Action("notify", zone.zone_id, "unavailable"))
                    self._send(zone, False, now, actions)
                    return
            if self._check_complete(zone, now, actions):
                return
        if run.phase in (Phase.STARTING, Phase.RUNNING):
            if run.kind != RunKind.MANUAL and self.pause_end(zone, now):
                run.phase = Phase.QUEUED
                run.interrupted_at = now
                run.last_update = None
                run.restart_due = None
                self._send(zone, False, now, actions)
            elif run.deadline and now >= run.deadline:
                self._finalize(zone, "end_by", now)
                self._send(zone, False, now, actions)
            elif run.restart_due:
                if not self.keep_on:
                    self._leave_off(zone, now, actions)
                elif now >= run.restart_due:
                    self._turn_back_on(zone, now, actions)

    def _switched_off(
        self, zone: Zone, was_on: bool, now: datetime, actions: list[Action]
    ) -> None:
        """Something else turned the switch off during a run.

        was_on is False if the switch was unavailable just before.
        """
        run = zone.state.run
        almost_done = min(ALMOST_DONE_S, run.target_s * 0.05)
        if run.deadline and now >= run.deadline:
            self._finalize(zone, "end_by", now)
        elif run.target_s - run.delivered_s <= almost_done:
            self._finalize(zone, "completed", now)
        elif run.kind == RunKind.MANUAL and was_on:
            # Started by hand, so turning it off ends it.
            self._finalize(zone, "stopped_at_switch", now)
        elif not self.keep_on:
            self._leave_off(zone, now, actions)
            return
        else:
            quick = run.restarted_at and now - run.restarted_at < RESTART_INTERVAL
            run.quick_offs = run.quick_offs + 1 if quick else 0
            if run.quick_offs >= MAX_QUICK_OFFS:
                self._finalize(zone, "switch_error", now)
                zone.state.error = "keeps_off"
                actions.append(Action("notify", zone.zone_id, "keeps_off"))
                self._send(zone, False, now, actions)
                return
            run.phase = Phase.STARTING
            run.last_update = None
            run.unavailable_since = None
            zone.state.command = None
            due = now
            if run.restarted_at:
                due = max(now, run.restarted_at + RESTART_INTERVAL)
            if due > now:
                run.restart_due = due
            else:
                self._turn_back_on(zone, now, actions)
            return
        zone.state.command = None

    def _turn_back_on(self, zone: Zone, now: datetime, actions: list[Action]) -> None:
        run = zone.state.run
        run.restart_due = None
        run.restarted_at = now
        self._send(zone, True, now, actions)
        if self.notify_switch_off:
            actions.append(Action("notify", zone.zone_id, "turned_back_on"))

    def _leave_off(self, zone: Zone, now: datetime, actions: list[Action]) -> None:
        self._finalize(zone, "stopped_at_switch", now)
        zone.state.command = None
        if self.notify_switch_off:
            actions.append(Action("notify", zone.zone_id, "left_off"))

    def _confirm_start(self, zone: Zone, now: datetime) -> None:
        run = zone.state.run
        run.phase = Phase.RUNNING
        run.started_at = run.started_at or now
        run.last_update = now
        run.unavailable_since = None
        run.restart_due = None
        zone.state.command = None
        if zone.state.error in ("on_failed", "unavailable", "keeps_off"):
            zone.state.error = None

    def _expire(self, zone: Zone, now: datetime) -> None:
        run, state = zone.state.run, zone.state
        paused = self.pause_end(zone, now)
        if run and run.phase == Phase.QUEUED and not self._run_valid(run, now):
            self._finalize(zone, "paused" if paused else "missed", now)
        today = self.local_day(now)
        created = self.local_day(state.created_at)
        for day in (today - timedelta(days=1), today):
            key = day.isoformat()
            if day < created or key in state.handled or not self.eligible(zone, day):
                continue
            schedule = self.schedule(zone, day)
            if schedule is None or self._valid(schedule, now):
                continue
            if schedule.deadline and not schedule.protect and schedule.nominal >= schedule.deadline:
                state.handled[key] = "start_after_end"
            elif paused:
                state.handled[key] = "paused"
            else:
                state.handled[key] = "missed"
        oldest = (today - timedelta(days=HANDLED_KEEP_DAYS)).isoformat()
        for key in [k for k in state.handled if k < oldest]:
            del state.handled[key]

    def _apply_rain(self, now: datetime) -> None:
        """Enough rain makes today count as an irrigation day, at once.

        Spacing counts from today, and the rain and sunshine sums start again
        at midnight, so tomorrow's sums begin at zero. A run in progress is
        left alone; the rain is looked at again when it ends.
        """
        for zone in self.zones.values():
            if zone.state.run or not self.rain_blocks(zone, now):
                continue
            state = zone.state
            today = self.local_day(now)
            state.rain_skip_mm = round(self.rain_since(zone, now), 1)
            state.handled.setdefault(today.isoformat(), "rain")
            self._log(zone, today, "rain")
            state.last_counted_day = max(today, state.last_counted_day or today)
            state.cycle_start = self.midnight(today + timedelta(days=1))

    def _start_due(self, now: datetime, actions: list[Action]) -> None:
        while True:
            pairs = self.requests(now)
            schedules = {id(r): s for r, s in pairs}
            ordered = plan([r for r, _ in pairs], self.occupied(now), now)
            for request in ordered:
                if request.start > now or not request.feasible:
                    continue
                zone = self.zones[request.zone_id]
                schedule = schedules[id(request)]
                if schedule is not None:
                    if zone.state.skip_next:
                        zone.state.skip_next = False
                        zone.state.handled[schedule.day.isoformat()] = "user_skip"
                        self._log(zone, schedule.day, "user_skip")
                        break  # plan again without it
                    zone.state.handled[schedule.day.isoformat()] = "started"
                    zone.state.run = Run(
                        RunKind.SCHEDULED, schedule.day, schedule.duration.total_seconds(),
                        Phase.STARTING, now, schedule.deadline,
                    )
                else:
                    zone.state.run.phase = Phase.STARTING
                self._send(zone, True, now, actions)
            else:
                return

    def _watch_unavailable(self, now: datetime, actions: list[Action]) -> None:
        """Warn when a zone is due but its switch cannot be reached."""
        for zone in self.zones.values():
            zone_id = zone.zone_id
            run = zone.state.run
            recovering = run is not None and run.phase == Phase.RECOVERING
            waiting = not self.pause_end(zone, now) and (
                (run is not None and run.phase == Phase.QUEUED)
                or (run is None and any(s.desired <= now for s in self.pending(zone, now)))
            )
            due = self.actual.get(zone_id) is None and (recovering or waiting)
            if not due:
                self._unavailable_due.pop(zone_id, None)
                if zone.state.error == "unavailable" and self.actual.get(zone_id) is not None:
                    zone.state.error = None
                continue
            since = self._unavailable_due.setdefault(zone_id, now)
            if now - since >= UNAVAILABLE_TIMEOUT and zone.state.error is None:
                zone.state.error = "unavailable"
                actions.append(Action("notify", zone_id, "due_unavailable"))

    # ------------------------------------------------------------ public API

    def tick(self, now: datetime) -> list[Action]:
        actions: list[Action] = []
        for zone in list(self.zones.values()):
            self._supervise(zone, now, actions)
            self._check_command(zone, now, actions)
            self._expire(zone, now)
            self._log_days(zone, now)
        self._apply_rain(now)
        self._start_due(now, actions)
        self._watch_unavailable(now, actions)
        return actions

    def observe(self, zone_id: str, on: bool | None, now: datetime) -> list[Action]:
        """A switch changed state. on is None when unavailable or unknown."""
        actions: list[Action] = []
        zone = self.zones[zone_id]
        previous = self.actual.get(zone_id)
        run = zone.state.run
        if run and run.phase == Phase.RUNNING and previous is True:
            self._accrue(zone, now)
        self.actual[zone_id] = on
        command = zone.state.command
        if run and run.phase == Phase.RECOVERING:
            if on is not None:
                self._recover(zone, now, actions)
        elif on is True:
            if run and run.phase == Phase.STARTING:
                self._confirm_start(zone, now)
            elif run and run.phase == Phase.RUNNING:
                if previous is not True:
                    run.last_update = now
                    run.unavailable_since = None
            elif command and not command.want_on:
                pass  # waiting for our own "off" to take effect
            elif previous is not True:
                self._manual_on(zone, now)
        elif on is False:
            if run and run.phase == Phase.RUNNING:
                self._switched_off(zone, previous is True, now, actions)
        self._check_command(zone, now, actions)
        return actions

    def _manual_on(self, zone: Zone, now: datetime) -> None:
        run = zone.state.run
        if run and run.phase == Phase.QUEUED:
            if not self.pause_end(zone, now):
                self._confirm_start(zone, now)  # the user started it for us
                return
            self._finalize(zone, "paused", now)
        zone.state.run = Run(
            RunKind.MANUAL, self.local_day(now), zone.settings.duration_min * 60.0,
            Phase.RUNNING, now, started_at=now, last_update=now,
        )
        zone.state.command = None

    def add_zone(
        self, zone_id: str, name: str, switch: str, order: int, now: datetime,
        settings: ZoneSettings | None = None, use_default: bool = False,
    ) -> Zone:
        if use_default or settings is None:
            settings = replace(self.default, pause_until=None)
        zone = Zone(zone_id, name, switch, order, settings, ZoneState(now), use_default)
        self.zones[zone_id] = zone
        self._suppress_passed(zone, now, set())
        return zone

    def _suppress_passed(self, zone: Zone, now: datetime, already_due: set[date]) -> None:
        """A new zone or a changed setting never starts a run in the past."""
        today = self.local_day(now)
        for day in (today - timedelta(days=1), today):
            if day in already_due or day.isoformat() in zone.state.handled:
                continue
            schedule = self.schedule(zone, day)
            if schedule and schedule.desired < now and self.eligible(zone, day):
                zone.state.handled[day.isoformat()] = "already_passed"

    def update_settings(self, zone_id: str, now: datetime, **changes) -> None:
        zone = self.zones[zone_id]
        already_due = {s.day for s in self.pending(zone, now) if s.desired <= now}
        # A day marked as passed gets another chance if the new time is later.
        today = self.local_day(now).isoformat()
        for key, value in changes.items():
            setattr(zone.settings, key, value)
        if _SCHEDULE_FIELDS & changes.keys():
            if zone.state.handled.get(today) in ("already_passed", "start_after_end"):
                del zone.state.handled[today]
            self._suppress_passed(zone, now, already_due)
        moved = [key for key in changes if key in INHERITED]
        if moved and not zone.use_default:  # zones that follow this one
            for follower in self.dependents(zone_id):
                self.update_settings(
                    follower.zone_id, now,
                    **{key: self.from_default(follower, key) for key in moved},
                )

    def reference_settings(self, zone: Zone) -> ZoneSettings:
        """The settings a zone takes: its reference zone's, or the default zone's."""
        ref = self.zones.get(zone.reference) if zone.reference else None
        if ref is not None and ref is not zone and not ref.use_default:
            return ref.settings
        return self.default

    def dependents(self, zone_id: str) -> list[Zone]:
        """Zones that take their settings from this zone."""
        return [
            z for z in self.zones.values() if z.use_default and z.reference == zone_id
        ]

    def possible_references(self, zone_id: str) -> list[Zone]:
        """Zones that can be the reference of a zone: those with their own settings."""
        return [
            z for z in self.zones.values() if z.zone_id != zone_id and not z.use_default
        ]

    def from_default(self, zone: Zone, key: str):
        """The value of a setting for a zone that uses a reference zone."""
        source = self.reference_settings(zone)
        value = getattr(source, key)
        extra = getattr(zone.offsets, key, 0)
        if not extra:
            return value
        if key == "duration_min":
            return min(max(value + extra, 1), MAX_DURATION_MIN)
        if key == "offset_min":
            return min(max(value + extra, -MAX_START_OFFSET_MIN), MAX_START_OFFSET_MIN)
        if key == "rain_limit":
            # No limit in the default zone: nothing to add to.
            return max(round(value + extra, 2), MIN_RAIN_LIMIT) if value > 0 else 0.0
        base = self.threshold_of(source)  # the solar threshold
        if base is None:
            return None
        return max(round(base + extra, 3), MIN_SOLAR_THRESHOLD)

    def set_offset(self, zone_id: str, key: str, value, now: datetime) -> None:
        zone = self.zones[zone_id]
        setattr(zone.offsets, key, value)
        if zone.use_default:
            self.update_settings(zone_id, now, **{key: self.from_default(zone, key)})

    def set_default(self, now: datetime, **changes) -> None:
        """Change the default zone, and every zone that uses it."""
        for key, value in changes.items():
            setattr(self.default, key, value)
        for zone in self.zones.values():
            if zone.use_default and self.reference_settings(zone) is self.default:
                effective = {
                    key: self.from_default(zone, key)
                    for key in changes
                    if key in INHERITED
                }
                if effective:
                    self.update_settings(zone.zone_id, now, **effective)

    def set_use_default(self, zone_id: str, on: bool, now: datetime) -> None:
        zone = self.zones[zone_id]
        if on == zone.use_default:
            return
        if on and (followers := self.dependents(zone_id)):
            raise ReferenceInUse([z.name for z in followers])
        if on:
            self.repair_references(now)
        zone.use_default = on
        if on:
            zone.own = replace(zone.settings)
            values = {k: self.from_default(zone, k) for k in INHERITED}
        elif zone.own:
            values = {k: getattr(zone.own, k) for k in INHERITED}
            zone.own = None
        else:
            return  # without earlier settings of its own, it keeps the current ones
        self.update_settings(zone_id, now, **values)

    def set_reference(self, zone_id: str, reference: str | None, now: datetime) -> None:
        """Choose the zone whose settings a zone takes. None is the default zone."""
        zone = self.zones[zone_id]
        if reference is not None and reference not in {
            z.zone_id for z in self.possible_references(zone_id)
        }:
            raise ValueError(f"{reference} cannot be a reference")
        zone.reference = reference
        if zone.use_default:
            self.update_settings(
                zone_id, now, **{k: self.from_default(zone, k) for k in INHERITED}
            )

    def remove_zone(self, zone_id: str, now: datetime) -> Zone:
        """Remove a zone; zones that followed it go back to the default zone."""
        zone = self.zones.pop(zone_id)
        self.repair_references(now)
        return zone

    def repair_references(self, now: datetime) -> None:
        """A zone whose reference is gone or no longer valid follows the default zone."""
        for zone in self.zones.values():
            if zone.reference is not None and zone.reference not in {
                z.zone_id for z in self.possible_references(zone.zone_id)
            }:
                self.set_reference(zone.zone_id, None, now)

    def set_zone_pause(self, zone_id: str, until: datetime | None, now: datetime) -> list[Action]:
        zone = self.zones[zone_id]
        zone.settings.pause_until = until
        return self._apply_pause([zone], until, now)

    def set_global_pause(self, until: datetime | None, now: datetime) -> list[Action]:
        self.global_pause_until = until
        return self._apply_pause(list(self.zones.values()), until, now)

    def _apply_pause(self, zones: list[Zone], until: datetime | None, now: datetime) -> list[Action]:
        """A newly set pause also stops irrigation that was started by hand."""
        actions: list[Action] = []
        if until and until > now:
            for zone in zones:
                run = zone.state.run
                if run and run.kind == RunKind.MANUAL:
                    self._accrue(zone, now)
                    self._finalize(zone, "paused", now)
                    self._send(zone, False, now, actions)
        return actions + self.tick(now)

    def run_now(self, zone_id: str, now: datetime) -> tuple[str | None, list[Action]]:
        """Return (refusal reason or None, actions)."""
        zone = self.zones[zone_id]
        if self.pause_end(zone, now):
            return "paused", []
        if zone.state.run:
            return "busy", []
        if zone.state.error != "off_failed":
            zone.state.error = None
        zone.state.run = Run(
            RunKind.RUN_NOW, self.local_day(now), zone.settings.duration_min * 60.0,
            Phase.QUEUED, now,
        )
        return None, self.tick(now)

    def stop(self, zone_id: str, now: datetime) -> list[Action]:
        zone = self.zones[zone_id]
        actions: list[Action] = []
        due = [s for s in self.pending(zone, now) if s.desired <= now]
        if zone.state.error != "off_failed":
            zone.state.error = None
        if zone.state.run:
            self._accrue(zone, now)
            self._finalize(zone, "user_stop", now)
        for schedule in due:  # also cancel a run that was waiting its turn
            zone.state.handled[schedule.day.isoformat()] = "user_stop"
        self._send(zone, False, now, actions)
        self._check_command(zone, now, actions)
        return actions + self.tick(now)

    def skip_next(self, zone_id: str, now: datetime) -> list[Action]:
        """Skip the next scheduled run. Asking again cancels that."""
        state = self.zones[zone_id].state
        state.skip_next = not state.skip_next
        return self.tick(now)

    def shutdown(self, now: datetime) -> list[Action]:
        """Switch everything off, keeping enough to continue later."""
        actions: list[Action] = []
        for zone in self.zones.values():
            run = zone.state.run
            busy = self.actual.get(zone.zone_id) is True
            if run and run.phase != Phase.QUEUED:
                self._accrue(zone, now)
                if run.phase == Phase.STARTING:
                    run.phase = Phase.QUEUED
                    run.interrupted_at = now
                    run.restart_due = None
                elif run.phase == Phase.RUNNING:
                    run.phase = Phase.RECOVERING
                    run.last_update = now
                    run.interrupted_at = now
                    run.recovery_since = now
                busy = True
            if busy:
                self._send(zone, False, now, actions)
        return actions

    # ----------------------------------------------------------- persistence

    def to_dict(self) -> dict:
        return {
            "global_pause_until": to_json(self.global_pause_until),
            "keep_on": self.keep_on,
            "notify_switch_off": self.notify_switch_off,
            "default": to_json(self.default),
            "solar_source": self.solar_source.value,
            "zones": {zone_id: to_json(zone) for zone_id, zone in self.zones.items()},
        }

    def load(self, data: dict, now: datetime) -> None:
        self.global_pause_until = from_json(datetime, data.get("global_pause_until"))
        self.keep_on = data.get("keep_on", True)
        self.notify_switch_off = data.get("notify_switch_off", True)
        self.default = from_json(ZoneSettings, data.get("default", {}))
        source_changed = data.get("solar_source", self.solar_source) != self.solar_source
        if source_changed:
            self.default.solar_threshold = None
        for zone_id, raw in data.get("zones", {}).items():
            zone = from_json(Zone, raw)
            if source_changed:
                zone.settings.solar_threshold = None  # the unit changed
                zone.offsets.solar_threshold = 0.0
                if zone.own:
                    zone.own.solar_threshold = None
            run = zone.state.run
            command = zone.state.command
            zone.state.command = None
            if command and not command.want_on and (not run or run.phase == Phase.QUEUED):
                # Keep retrying an unconfirmed "off" straight away.
                zone.state.command = Command(
                    False, now - OFF_RETRY_INTERVAL, settle_until=command.settle_until
                )
            if run:
                if run.phase != Phase.QUEUED:
                    run.interrupted_at = (
                        run.last_update or run.interrupted_at or run.started_at or run.created_at
                    )
                    run.last_update = run.interrupted_at
                    run.recovery_since = now
                    run.phase = Phase.RECOVERING
                run.unavailable_since = None
                run.restart_due = None
            self.zones[zone_id] = zone
