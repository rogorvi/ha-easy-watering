"""The default zone with its own switch, and the history by hour."""

from datetime import time

from logic.models import Status
from logic.solar import HOUR, BucketLog, hourly_totals

from sim import World, at


def default_with_switch(world, **settings):
    world.engine.set_default(world.now, **settings)
    zone = world.engine.add_zone(
        "default", "Default zone", "switch.default", -1, world.now, use_default=True
    )
    world.switches["default"] = False
    world.engine.observe("default", False, world.now)
    return zone


def test_default_zone_waters_with_default_settings():
    world = World()
    default_with_switch(world, duration_min=10)
    world.engine.set_default(world.now, start_time=time(8, 0))
    world.run_to("09:00")
    assert world.times("default") == [("08:00", "on"), ("08:10", "off")]


def test_pausing_default_zone_does_not_pause_linked_zones():
    world = World()
    default_with_switch(world)
    linked = world.add("lawn")
    world.engine.set_use_default("lawn", True, world.now)
    world.apply(world.engine.set_zone_pause("default", at("09:00"), world.now))
    assert world.engine.pause_end(linked, world.now) is None
    assert world.engine.pause_end(world.engine.zones["default"], world.now) == at("09:00")
    world.run_to("08:59")
    assert world.times("default") == []
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]


def test_default_zone_run_alone_queues():
    world = World()
    default_with_switch(world, run_alone=True)
    world.add("lawn")
    world.run_to("07:10")
    assert world.view("lawn").status == Status.QUEUED
    assert "Default zone" in world.view("lawn").text
    world.run_to("09:00")
    assert world.times("lawn")[0] == ("07:30", "on")


def stamp(clock):
    return int(at(clock).timestamp())


def test_hourly_totals_fill_gaps_and_add_up():
    log = BucketLog(1)
    log.add(at("05:20"), 1.0)
    log.add(at("05:40"), 0.5)
    log.add(at("08:00"), 2.0)  # exactly on the hour: belongs to 07:00 to 08:00
    rows = hourly_totals(log, 0, at("09:30").timestamp())
    assert [(r[0], r[1], r[2]) for r in rows] == [
        (stamp("05:00"), 1.5, 1.5),
        (stamp("06:00"), 0.0, 1.5),
        (stamp("07:00"), 2.0, 3.5),
        (stamp("08:00"), 0.0, 3.5),
        (stamp("09:00"), 0.0, 3.5),
    ]


def test_hourly_running_total_survives_pruning_and_saving():
    log = BucketLog(HOUR)
    for clock, value in (("05:00", 1.0), ("06:00", 2.0), ("07:00", 4.0)):
        log.set(stamp(clock), value)
    full = hourly_totals(log, 0, stamp("07:00") - 1)
    log.prune(at("05:30"))
    log = BucketLog.from_json(log.to_json(), HOUR)
    assert hourly_totals(log, 0, stamp("07:00") - 1) == full[1:]
    assert hourly_totals(log, stamp("06:00"), stamp("07:00") - 1) == full[2:]


def test_hourly_totals_without_data():
    rows = hourly_totals(BucketLog(1), 0, at("09:30").timestamp())
    assert rows == [(stamp("09:00"), 0.0, 0.0)]
