"""The calculated start shown for zones with offsets."""

from datetime import time

from logic.models import StartMode
from logic.status import start_text

from sim import World


def linked(world, **default):
    zone = world.add("lawn")
    world.engine.set_default(world.now, **default)
    world.engine.set_use_default("lawn", True, world.now)
    return zone


def text(world, zone):
    return start_text(world.engine, zone, world.now)


def test_fixed_start_includes_both_offsets():
    world = World()
    zone = linked(world, start_time=time(7, 0), offset_min=10)
    assert text(world, zone) == "07:10"
    world.engine.set_offset("lawn", "offset_min", -25, world.now)
    assert text(world, zone) == "06:45"


def test_sun_start_shows_todays_time_and_the_total_offset():
    world = World()
    zone = linked(world, start_mode=StartMode.SUNRISE)
    assert text(world, zone) == "07:00 today (sunrise)"
    world.engine.set_offset("lawn", "offset_min", 5, world.now)
    assert text(world, zone) == "07:05 today (sunrise +5 min)"
    world.engine.set_offset("lawn", "offset_min", -90, world.now)
    assert text(world, zone) == "05:30 today (sunrise -90 min)"


def test_start_never_leaves_the_day():
    world = World()
    zone = linked(world, start_time=time(0, 10))
    world.engine.set_offset("lawn", "offset_min", -60, world.now)
    assert text(world, zone) == "00:00"


def test_start_moved_to_finish_by_end_by():
    world = World()
    zone = linked(world, use_end_by=True, end_by=time(7, 30), duration_min=30)
    assert text(world, zone) == "07:00"
    world.engine.set_offset("lawn", "offset_min", 20, world.now)
    assert text(world, zone) == "07:20, moved to 07:00 to finish by 07:30"


def test_start_after_end_by_without_protected_duration():
    world = World()
    zone = linked(world, use_end_by=True, end_by=time(7, 0), protect_duration=False)
    assert text(world, zone) == "07:00, not before end-by 07:00, so it is skipped"


def test_missing_sun_event():
    world = World()
    zone = linked(world, start_mode=StartMode.SUNSET)
    world.engine.sun = lambda event, day: None
    assert text(world, zone) == "no sunset today"
