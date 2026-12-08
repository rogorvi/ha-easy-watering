"""Data model and JSON serialisation. All datetimes are timezone aware (UTC)."""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime, time
from enum import StrEnum
import types
from typing import Any, Union, get_args, get_origin, get_type_hints


class StartMode(StrEnum):
    FIXED = "fixed"
    SUNRISE = "sunrise"
    SUNSET = "sunset"
    SOLAR_NOON = "solar_noon"
    SOLAR_MIDNIGHT = "solar_midnight"


class SpacingMode(StrEnum):
    DAYS = "days"
    SOLAR = "solar"


class SolarSource(StrEnum):
    IRRADIANCE = "irradiance"
    PV = "pv"


class RainSource(StrEnum):
    OPEN_METEO = "open_meteo"
    SENSOR = "sensor"


class RunKind(StrEnum):
    SCHEDULED = "scheduled"
    RUN_NOW = "run_now"
    MANUAL = "manual"


class Phase(StrEnum):
    QUEUED = "queued"  # waiting to start, or interrupted and waiting to resume
    STARTING = "starting"  # "on" sent, not yet confirmed
    RUNNING = "running"
    RECOVERING = "recovering"  # after a restart, until the switch state is known


class Status(StrEnum):
    """Listed from highest to lowest priority."""

    ERROR = "error"
    IRRIGATING = "irrigating"
    PAUSED = "paused"
    QUEUED = "queued"
    SCHEDULED = "scheduled"
    SKIPPED = "skipped"
    DONE = "done"
    WAITING = "waiting"


@dataclass
class ZoneSettings:
    duration_min: int = 30
    start_mode: StartMode = StartMode.FIXED
    start_time: time = time(7, 0)
    offset_min: int = 0
    use_end_by: bool = False
    end_by: time = time(10, 0)
    end_next_day: bool = False
    protect_duration: bool = True
    spacing_mode: SpacingMode = SpacingMode.DAYS
    every_n_days: int = 1
    solar_threshold: float | None = None
    max_days: int = 7
    run_alone: bool = False
    rain_limit: float = 0.0  # mm since the last cycle that skip a run; 0 = off
    pause_until: datetime | None = None


# Settings a zone can take from its reference zone. Pauses and "run alone" are
# always the zone's own.
INHERITED = (
    "duration_min", "start_mode", "start_time", "offset_min", "use_end_by",
    "end_by", "end_next_day", "protect_duration", "spacing_mode",
    "every_n_days", "solar_threshold", "max_days", "rain_limit",
)


MAX_DURATION_MIN = 720
MAX_START_OFFSET_MIN = 720
MIN_RAIN_LIMIT = 0.5  # mm; an offset never turns a rain limit off
MIN_SOLAR_THRESHOLD = 0.1


@dataclass
class Offsets:
    """Added to the default zone's values while a zone uses them."""

    offset_min: int = 0  # start time
    duration_min: int = 0
    rain_limit: float = 0.0
    solar_threshold: float = 0.0


def applies(settings: ZoneSettings, key: str) -> bool:
    """Does a setting have any effect with the other choices made?"""
    if key == "start_time":
        return settings.start_mode == StartMode.FIXED
    if key in ("end_by", "end_next_day", "protect_duration"):
        return settings.use_end_by
    if key == "every_n_days":
        return settings.spacing_mode == SpacingMode.DAYS
    if key in ("solar_threshold", "max_days"):
        return settings.spacing_mode == SpacingMode.SOLAR
    return True


@dataclass
class Run:
    kind: RunKind
    day: date  # irrigation day the run belongs to
    target_s: float
    phase: Phase
    created_at: datetime
    deadline: datetime | None = None
    delivered_s: float = 0.0
    started_at: datetime | None = None
    last_update: datetime | None = None
    last_water_at: datetime | None = None
    interrupted_at: datetime | None = None
    recovery_since: datetime | None = None
    unavailable_since: datetime | None = None
    # A switch that was turned off during the run, and is being turned on again.
    restart_due: datetime | None = None  # waiting until then
    restarted_at: datetime | None = None  # the last time it was turned back on
    quick_offs: int = 0  # times in a row it went off again straight away


@dataclass
class Command:
    """A switch command that has not been confirmed yet."""

    want_on: bool
    sent_at: datetime
    attempts: int = 1
    gave_up: bool = False
    # An "off" that overtook an unconfirmed "on" is not trusted before this time.
    settle_until: datetime | None = None


@dataclass
class ZoneState:
    created_at: datetime
    last_counted_day: date | None = None
    last_finished_at: datetime | None = None
    last_end_at: datetime | None = None
    last_delivered_s: float | None = None
    last_target_s: float | None = None
    last_end_reason: str | None = None
    skip_next: bool = False
    blocked_day: date | None = None
    # Sunshine and rain are summed from here: last irrigation or rain skip.
    cycle_start: datetime | None = None
    last_irrigated_day: date | None = None
    rain_skip_mm: float | None = None
    # ISO date -> what happened to that day's scheduled run
    handled: dict[str, str] = field(default_factory=dict)
    # ISO date -> the strongest thing that happened that day (for the history)
    day_log: dict[str, str] = field(default_factory=dict)
    run: Run | None = None
    command: Command | None = None
    error: str | None = None


@dataclass
class Zone:
    zone_id: str
    name: str
    switch: str
    order: int
    settings: ZoneSettings  # the settings in effect
    state: ZoneState
    use_default: bool = False  # take the settings from a reference zone
    # The zone whose settings it takes: None is the default zone. Only a zone
    # with settings of its own can be a reference.
    reference: str | None = None
    own: ZoneSettings | None = None  # kept while another zone's settings are in use
    offsets: Offsets = field(default_factory=Offsets)


@dataclass(frozen=True)
class Action:
    """Something the host has to do. kind: turn_on, turn_off or notify.

    The message of a notification is the key of its text.
    """

    kind: str
    zone_id: str
    message: str = ""


def to_json(value: Any) -> Any:
    if is_dataclass(value):
        return {f.name: to_json(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    return value


def from_json(cls: Any, value: Any) -> Any:
    if value is None:
        return None
    origin = get_origin(cls)
    if origin in (Union, types.UnionType):
        inner = next(a for a in get_args(cls) if a is not type(None))
        return from_json(inner, value)
    if origin is dict:
        return dict(value)
    if is_dataclass(cls):
        hints = get_type_hints(cls)
        return cls(
            **{
                f.name: from_json(hints[f.name], value[f.name])
                for f in fields(cls)
                if f.name in value
            }
        )
    if cls in (datetime, date, time):
        return cls.fromisoformat(value)
    if isinstance(cls, type) and issubclass(cls, StrEnum):
        return cls(value)
    return value
