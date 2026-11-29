"""Offsets of zones that use the default zone."""

from datetime import time

from logic.models import SolarSource, SpacingMode

from sim import TZ, World


def linked(world, zone_id="lawn", **own):
    zone = world.add(zone_id, **own)
    world.engine.set_use_default(zone_id, True, world.now)
    return zone


def offset(world, key, value, zone_id="lawn"):
    world.engine.set_offset(zone_id, key, value, world.now)


def test_offsets_shift_start_and_duration():
    world = World()
    linked(world)
    linked(world, "beds")
    offset(world, "offset_min", 60)
    offset(world, "duration_min", -20)
    world.run_to("10:00")
    assert world.times("beds") == [("07:00", "on"), ("07:30", "off")]
    assert world.times("lawn") == [("08:00", "on"), ("08:10", "off")]


def test_offsets_follow_changes_of_the_default():
    world = World()
    zone = linked(world)
    offset(world, "duration_min", 15)
    offset(world, "offset_min", -30)
    world.engine.set_default(world.now, duration_min=10, start_time=time(9, 0), offset_min=10)
    assert zone.settings.duration_min == 25
    assert zone.settings.offset_min == -20
    world.run_to("10:00")
    assert world.times("lawn") == [("08:40", "on"), ("09:05", "off")]


def test_duration_stays_within_limits():
    world = World()
    zone = linked(world)
    offset(world, "duration_min", -500)
    assert zone.settings.duration_min == 1
    offset(world, "duration_min", 720)
    assert zone.settings.duration_min == 720


def test_rain_limit_offset():
    world = World()
    zone = linked(world)
    offset(world, "rain_limit", 2.0)
    assert world.engine.rain_limit(zone) is None  # the default has none
    world.engine.set_default(world.now, rain_limit=5.0)
    assert world.engine.rain_limit(zone) == 7.0
    offset(world, "rain_limit", -9.0)
    assert world.engine.rain_limit(zone) == 0.5  # never switched off by an offset
    world.engine.set_default(world.now, rain_limit=0.0)
    assert world.engine.rain_limit(zone) is None


def test_solar_threshold_offset():
    world = World()
    zone = linked(world)
    world.engine.set_default(world.now, spacing_mode=SpacingMode.SOLAR)
    offset(world, "solar_threshold", 3.0)
    assert world.engine.threshold(zone) == 15.0  # on top of the built-in 12
    world.engine.set_default(world.now, solar_threshold=20.0)
    assert world.engine.threshold(zone) == 23.0
    offset(world, "solar_threshold", -50.0)
    assert world.engine.threshold(zone) == 0.1


def test_solar_threshold_offset_without_a_pv_threshold():
    world = World(source=SolarSource.PV)
    zone = linked(world)
    offset(world, "solar_threshold", 3.0)
    assert world.engine.threshold(zone) is None
    world.engine.set_default(world.now, solar_threshold=10.0)
    assert world.engine.threshold(zone) == 13.0


def test_offsets_only_count_while_linked_and_are_remembered():
    world = World()
    zone = world.add("lawn", duration_min=45)
    offset(world, "duration_min", 5)
    assert zone.settings.duration_min == 45
    world.engine.set_use_default("lawn", True, world.now)
    assert zone.settings.duration_min == 35
    world.engine.set_use_default("lawn", False, world.now)
    assert zone.settings.duration_min == 45
    world.engine.set_use_default("lawn", True, world.now)
    assert zone.settings.duration_min == 35


def test_zone_without_own_settings_keeps_the_result_when_unlinked():
    world = World()
    zone = world.engine.add_zone("x", "X", "switch.x", 0, world.now, use_default=True)
    offset(world, "duration_min", 5, "x")
    world.engine.set_use_default("x", False, world.now)
    assert zone.settings.duration_min == 35


def test_offset_never_starts_a_passed_run():
    world = World("07:45")
    world.engine.set_default(world.now, start_time=time(9, 0))
    linked(world)
    offset(world, "offset_min", -120)
    world.run_to("11:00")
    assert world.times("lawn") == []


def test_offsets_are_saved_and_solar_one_reset_with_a_new_source():
    world = World()
    linked(world)
    world.engine.set_default(world.now, solar_threshold=10.0)
    offset(world, "duration_min", 5)
    offset(world, "solar_threshold", 2.0)
    data = world.engine.to_dict()
    same = type(world.engine)(TZ, world.engine.sun)
    same.load(data, world.now)
    assert same.to_dict() == data
    other = type(world.engine)(TZ, world.engine.sun, solar_source=SolarSource.PV)
    other.load(data, world.now)
    zone = other.zones["lawn"]
    assert zone.offsets.duration_min == 5 and zone.offsets.solar_threshold == 0
    assert zone.settings.solar_threshold is None
