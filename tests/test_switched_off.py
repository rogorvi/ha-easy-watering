"""Something else turns an irrigation switch off."""

from datetime import time, timedelta

from logic.models import Phase, Status

from sim import DAY, World, at

ON = "turned_back_on"


def irrigating(**settings):
    world = World()
    zone = world.add("lawn", **settings)
    world.run_to("07:10")
    return world, zone


def test_on_by_default():
    engine = World().engine
    assert engine.keep_on and engine.notify_switch_off


def test_turned_back_on_at_once_and_notified():
    world, _ = irrigating()
    world.flip("lawn", False)
    assert world.switches["lawn"] is True
    assert world.notes == [ON]
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:10", "on"), ("07:30", "off")]
    assert world.delivered("lawn") == 30


def test_device_that_switches_off_every_30_minutes():
    world = World()
    world.add("lawn", duration_min=75)
    for clock in ("07:30", "08:00"):
        world.run_to(clock)
        world.flip("lawn", False)
    world.run_to("10:00")
    assert world.times("lawn")[-1] == ("08:15", "off")
    assert world.delivered("lawn") == 75
    assert world.notes == [ON, ON]


def test_switching_off_just_before_the_end_completes_the_run():
    world, zone = irrigating()
    world.run_to("07:29")
    world.now = at("07:29") + timedelta(seconds=15)
    world.flip("lawn", False)
    world.run_to("09:00")
    assert world.switches["lawn"] is False
    assert zone.state.last_end_reason == "completed"
    assert world.notes == []


def test_not_turned_on_when_the_option_is_off():
    world = World()
    world.engine.keep_on = False
    zone = world.add("lawn")
    world.run_to("07:10")
    world.flip("lawn", False)
    world.run_to("09:00")
    assert world.switches["lawn"] is False
    assert zone.state.last_end_reason == "stopped_at_switch"
    assert world.notes == ["left_off"]


def test_notifications_can_be_turned_off():
    for keep_on in (True, False):
        world = World()
        world.engine.keep_on, world.engine.notify_switch_off = keep_on, False
        world.add("lawn")
        world.run_to("07:10")
        world.flip("lawn", False)
        assert world.switches["lawn"] is keep_on
        assert world.notes == []


def test_second_time_within_a_minute_waits():
    world, zone = irrigating()
    world.flip("lawn", False)
    world.run_to("07:10", step=5)
    world.now = at("07:10") + timedelta(seconds=20)
    world.flip("lawn", False)
    assert world.switches["lawn"] is False
    view = world.view("lawn")
    assert view.status == Status.IRRIGATING
    assert "turned off" in view.text
    world.now = at("07:10") + timedelta(seconds=59)
    world.apply(world.engine.tick(world.now))
    assert world.switches["lawn"] is False
    world.now = at("07:11")
    world.apply(world.engine.tick(world.now))
    assert world.switches["lawn"] is True
    assert zone.state.run.phase == Phase.RUNNING
    assert world.notes == [ON, ON]


def fight(world, times):
    """Turn the switch off five seconds after each time it comes on."""
    for _ in range(times):
        world.now += timedelta(seconds=5)
        world.flip("lawn", False)
        for _ in range(14):
            if world.switches["lawn"]:
                break
            world.now += timedelta(seconds=5)
            world.apply(world.engine.tick(world.now))


def test_switch_that_keeps_turning_off_ends_in_an_error():
    world, zone = irrigating()
    world.engine.notify_switch_off = False
    fight(world, 6)
    assert zone.state.run is None
    assert world.switches["lawn"] is False
    assert world.view("lawn").status == Status.ERROR
    assert "keeps turning off" in world.view("lawn").text
    assert world.notes == ["keeps_off"]  # an error is always notified
    world.run_to("09:00")
    assert world.switches["lawn"] is False


def test_the_count_starts_again_after_a_quiet_minute():
    world, zone = irrigating(duration_min=120)
    for minute in range(11, 31, 2):
        world.run_to(f"07:{minute}", step=5)
        world.flip("lawn", False)
    assert zone.state.run.quick_offs == 0
    assert zone.state.error is None


def waiting_to_turn_on():
    world, zone = irrigating()
    world.flip("lawn", False)
    world.now += timedelta(seconds=10)
    world.flip("lawn", False)
    assert zone.state.run.restart_due
    return world, zone


def test_stop_ends_a_waiting_run():
    world, zone = waiting_to_turn_on()
    world.apply(world.engine.stop("lawn", world.now))
    world.run_to("09:00")
    assert zone.state.run is None and world.switches["lawn"] is False


def test_pause_keeps_the_switch_off():
    world, _ = waiting_to_turn_on()
    world.apply(world.engine.set_zone_pause("lawn", at("12:00"), world.now))
    world.run_to("11:59")
    assert world.switches["lawn"] is False
    world.run_to("13:00")
    assert 30 <= world.delivered("lawn") <= 30.5  # 30 s steps


def test_turning_the_option_off_ends_a_waiting_run():
    world, zone = waiting_to_turn_on()
    world.engine.keep_on = False
    world.run_to("09:00")
    assert zone.state.run is None and world.switches["lawn"] is False
    assert world.notes[-1] == "left_off"


def test_end_by_wins_over_turning_back_on():
    world, _ = irrigating(use_end_by=True, end_by=time(7, 30))
    world.now = at("07:30")
    world.flip("lawn", False)
    world.run_to("09:00")
    assert world.switches["lawn"] is False


def test_restart_while_waiting():
    world, _ = waiting_to_turn_on()
    world.restart("07:15", planned=True)
    world.run_to("09:00")
    assert 30 <= world.delivered("lawn") <= 30.5  # 30 s steps


def test_run_now_is_turned_back_on():
    world = World("12:00")
    world.add("lawn", start_time=time(20, 0))
    world.apply(world.engine.run_now("lawn", world.now)[1])
    world.run_to("12:10")
    world.flip("lawn", False)
    assert world.switches["lawn"] is True


def test_run_started_by_hand_ends_when_turned_off():
    world = World("12:00")
    zone = world.add("lawn", start_time=time(20, 0))
    world.flip("lawn", True)
    world.run_to("12:10")
    world.flip("lawn", False)
    world.run_to("13:00")
    assert world.switches["lawn"] is False and zone.state.run is None
    assert world.notes == []


def test_back_from_unavailable_and_off():
    for keep_on in (True, False):
        world = World()
        world.engine.keep_on = keep_on
        world.add("lawn")
        world.run_to("07:10")
        world.flip("lawn", None)
        world.run_to("07:12")
        world.flip("lawn", False)
        assert world.switches["lawn"] is keep_on
        assert world.notes == [ON if keep_on else "left_off"]


def test_options_are_saved():
    world = World()
    world.engine.keep_on = world.engine.notify_switch_off = False
    world.restart("00:10", day=DAY, planned=True)
    assert not world.engine.keep_on and not world.engine.notify_switch_off
