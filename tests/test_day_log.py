"""The history of the last days."""

from datetime import timedelta

from logic.models import SpacingMode

from sim import DAY, World, at


def log(world, zone):
    return zone.state.day_log


def test_scheduled_run_is_watered():
    world = World()
    zone = world.add("lawn")
    world.run_to("08:00")
    assert log(world, zone)[DAY.isoformat()] == "watered"


def test_run_by_hand_is_manual():
    world = World("12:00")
    zone = world.add("lawn")
    world.flip("lawn", True)
    world.run_to("12:40")
    assert log(world, zone)[DAY.isoformat()] == "manual"


def test_user_skip():
    world = World()
    zone = world.add("lawn")
    world.apply(world.engine.skip_next("lawn", world.now))
    world.run_to("08:00")
    assert log(world, zone)[DAY.isoformat()] == "user_skip"


def test_waiting_days():
    world = World()
    zone = world.add("lawn", every_n_days=3)
    zone.state.last_counted_day = DAY - timedelta(days=1)
    world.apply(world.engine.tick(world.now))
    world.run_to("08:00")
    assert log(world, zone)[DAY.isoformat()] == "waiting_days"


def test_waiting_sun():
    world = World()
    zone = world.add("lawn", spacing_mode=SpacingMode.SOLAR)
    world.apply(world.engine.tick(world.now))
    assert log(world, zone)[DAY.isoformat()] == "waiting_sun"


def test_paused():
    world = World()
    zone = world.add("lawn")
    world.apply(world.engine.set_zone_pause("lawn", at("00:00", DAY + timedelta(days=2)), world.now))
    world.run_to("08:00")
    assert log(world, zone)[DAY.isoformat()] == "paused"


def test_stronger_event_wins_and_old_days_are_pruned():
    world = World()
    zone = world.add("lawn")
    engine = world.engine
    engine._log(zone, DAY, "paused")
    engine._log(zone, DAY, "watered")
    engine._log(zone, DAY, "rain")
    assert log(world, zone)[DAY.isoformat()] == "watered"
    old = (DAY - timedelta(days=30)).isoformat()
    zone.state.day_log[old] = "watered"
    world.apply(engine.tick(world.now))
    assert old not in zone.state.day_log


def test_survives_a_restart():
    world = World()
    world.add("lawn")
    world.run_to("08:00")
    data = world.engine.to_dict()
    world.engine.zones.clear()
    world.engine.load(data, world.now)
    assert world.engine.zones["lawn"].state.day_log[DAY.isoformat()] == "watered"


def test_a_short_run_by_hand_shows_nothing():
    world = World("12:00")
    zone = world.add("lawn")
    world.flip("lawn", True)
    world.run_to("12:05")  # 5 of 30 minutes
    world.flip("lawn", False)
    world.run_to("12:10")
    assert DAY.isoformat() not in zone.state.day_log
