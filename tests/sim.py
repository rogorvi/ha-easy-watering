"""A tiny simulated world: a clock, switches and the engine."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from logic.engine import Engine
from logic.models import SolarSource, ZoneSettings
from logic.status import snapshot

TZ = ZoneInfo("Europe/Madrid")
DAY = date(2026, 6, 10)


def sun(event: str, day: date) -> datetime:
    clock = {"sunrise": time(7, 0), "noon": time(14, 0), "sunset": time(21, 30), "midnight": time(2, 0)}
    return datetime.combine(day, clock[event], tzinfo=TZ).astimezone(UTC)


def at(clock: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(clock), tzinfo=TZ).astimezone(UTC)


class World:
    def __init__(self, start: str = "00:00", day: date = DAY, source=SolarSource.IRRADIANCE):
        self.now = at(start, day)
        self.engine = Engine(TZ, sun, solar_source=source)
        self.switches: dict[str, bool | None] = {}
        self.broken: set[str] = set()  # switches that ignore commands
        self.log: list[tuple[str, str, str]] = []
        self.notes: list[str] = []

    def add(self, zone_id: str, switch=False, created: datetime | None = None, **settings):
        created = created or at("00:00", self.now.astimezone(TZ).date() - timedelta(days=1))
        zone = self.engine.add_zone(
            zone_id, zone_id.title(), f"switch.{zone_id}", len(self.engine.zones),
            created, ZoneSettings(**settings),
        )
        # By default behave like a zone whose earlier days are already dealt with.
        zone.state.handled.pop(self.now.astimezone(TZ).date().isoformat(), None)
        yesterday = self.now.astimezone(TZ).date() - timedelta(days=1)
        zone.state.handled[yesterday.isoformat()] = "missed"
        self.switches[zone_id] = switch
        self.apply(self.engine.observe(zone_id, switch, self.now))
        return zone

    def apply(self, actions):
        queue = list(actions)
        while queue:
            action = queue.pop(0)
            if action.kind == "notify":
                self.notes.append(action.message)
                continue
            self.log.append((f"{self.now.astimezone(TZ):%H:%M}", action.kind, action.zone_id))
            zone_id = action.zone_id
            if zone_id in self.broken or self.switches[zone_id] is None:
                continue
            wanted = action.kind == "turn_on"
            if self.switches[zone_id] != wanted:
                self.switches[zone_id] = wanted
                queue += self.engine.observe(zone_id, wanted, self.now)

    def flip(self, zone_id: str, state: bool | None):
        """Someone (not us) changes a switch."""
        self.switches[zone_id] = state
        self.apply(self.engine.observe(zone_id, state, self.now))

    def run_to(self, clock: str, day: date | None = None, step: int = 30):
        target = at(clock, day or self.now.astimezone(TZ).date())
        self.apply(self.engine.tick(self.now))
        while self.now < target:
            self.now = min(target, self.now + timedelta(seconds=step))
            self.apply(self.engine.tick(self.now))

    def restart(self, down_until: str, day: date | None = None, planned=False, switches=None):
        """Stop (cleanly or not), stay down, then start with fresh switch states."""
        if planned:
            self.apply(self.engine.shutdown(self.now))
        data = self.engine.to_dict()
        self.now = at(down_until, day or self.now.astimezone(TZ).date())
        old = self.engine
        self.engine = Engine(TZ, sun, old.solar, old.solar_source)
        self.engine.load(data, self.now)
        self.switches.update(switches or {})
        for zone_id, state in self.switches.items():
            self.apply(self.engine.observe(zone_id, state, self.now))
        self.apply(self.engine.tick(self.now))

    def view(self, zone_id: str):
        return snapshot(self.engine, self.now)[zone_id]

    def times(self, zone_id: str) -> list[tuple[str, str]]:
        return [(t, kind[5:]) for t, kind, z in self.log if z == zone_id]

    def delivered(self, zone_id: str) -> float:
        state = self.engine.zones[zone_id].state
        return round(state.last_delivered_s / 60, 1) if state.last_delivered_s else 0
