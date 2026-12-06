"""Default zone, rain and pauses."""

from datetime import time, timedelta

from logic.models import SpacingMode, StartMode, Status, applies

from sim import DAY, TZ, World, at

TOMORROW = DAY + timedelta(days=1)


def rain(world, clock, mm, day=DAY):
    """mm fallen in the hour that ends at clock."""
    world.engine.rain.set(int(at(clock, day).timestamp()), mm)


def completed(world, zone_id):
    handled = world.engine.zones[zone_id].state.handled
    return [k for k, v in handled.items() if v == "completed"]


# ------------------------------------------------------------------------ rain


def test_rain_limit_counts_the_day_as_irrigated_at_once():
    world = World()
    zone = world.add("lawn", rain_limit=5.0)
    rain(world, "05:00", 3.0)
    rain(world, "06:00", 3.0)
    world.run_to("05:00")
    assert zone.state.last_counted_day is None  # 3 mm: not yet
    world.run_to("06:30")
    view = world.view("lawn")
    assert view.status == Status.SKIPPED
    assert "mm of rain" in view.text
    assert zone.state.last_counted_day == DAY
    assert zone.state.cycle_start == at("00:00", TOMORROW)
    assert view.rain_mm == 0
    assert view.next_start == at("07:00", TOMORROW)
    world.run_to("08:00")
    assert world.times("lawn") == []
    assert zone.state.handled[DAY.isoformat()] == "rain"
    assert zone.state.day_log[DAY.isoformat()] == "rain"
    world.run_to("09:00", TOMORROW, step=300)
    assert completed(world, "lawn") == [TOMORROW.isoformat()]


def test_rain_after_the_run_also_counts_the_day():
    world = World()
    zone = world.add("lawn", rain_limit=5.0, every_n_days=2)
    world.run_to("09:00")
    rain(world, "12:00", 3.0)
    rain(world, "13:00", 2.0, TOMORROW)
    world.run_to("20:00", TOMORROW, step=600)
    # 5 mm since the irrigation, reached tomorrow: tomorrow counts as irrigated
    assert zone.state.handled[TOMORROW.isoformat()] == "rain"
    assert world.view("lawn").rain_mm == 0
    world.run_to("09:00", DAY + timedelta(days=3), step=600)
    # every 2 days, counted from the rainy day
    assert completed(world, "lawn") == [DAY.isoformat(), (DAY + timedelta(days=3)).isoformat()]


def test_rain_below_limit_does_nothing():
    world = World()
    world.add("lawn", rain_limit=5.0)
    rain(world, "05:00", 4.9)
    world.run_to("09:00")
    assert world.times("lawn")[0] == ("07:00", "on")
    assert "rain" not in world.view("lawn").text


def test_rain_before_an_irrigation_is_forgotten():
    world = World()
    world.add("lawn", rain_limit=5.0, every_n_days=2)
    rain(world, "04:00", 4.0)
    world.run_to("09:00")
    assert completed(world, "lawn") == [DAY.isoformat()]
    assert world.view("lawn").rain_mm == 0


def test_zone_with_own_settings_ignores_default_rain_limit():
    world = World()
    world.engine.set_default(world.now, rain_limit=1.0)
    zone = world.add("lawn", rain_limit=10.0)
    rain(world, "05:00", 2.5)
    world.run_to("09:00")
    assert world.engine.rain_limit(zone) == 10.0
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]


def test_zone_using_default_takes_its_rain_limit():
    world = World()
    world.engine.set_default(world.now, rain_limit=1.0)
    zone = world.add("lawn", rain_limit=10.0)
    world.engine.set_use_default("lawn", True, world.now)
    rain(world, "05:00", 2.5)
    world.run_to("09:00")
    assert world.engine.rain_limit(zone) == 1.0
    assert world.times("lawn") == []


def test_own_limit_of_zero_means_off_even_if_default_has_one():
    world = World()
    world.engine.set_default(world.now, rain_limit=1.0)
    zone = world.add("lawn")
    assert world.engine.rain_limit(zone) is None


def test_run_now_ignores_rain():
    world = World("12:00")
    world.add("lawn", rain_limit=1.0, start_time=time(20, 0))
    rain(world, "10:00", 8.0)
    world.apply(world.engine.run_now("lawn", world.now)[1])
    world.run_to("13:00")
    assert world.times("lawn") == [("12:00", "on"), ("12:30", "off")]
    assert world.view("lawn").rain_mm == 0


def test_rain_skip_does_not_use_up_skip_next():
    world = World()
    zone = world.add("lawn", rain_limit=1.0)
    rain(world, "05:00", 2.0)
    world.run_to("06:00")
    world.apply(world.engine.skip_next("lawn", world.now))
    assert world.view("lawn").next_start == at("07:00", DAY + timedelta(days=2))
    world.run_to("09:00")
    assert zone.state.skip_next


def test_rain_skip_restarts_the_sunshine_sum():
    world = World()
    zone = world.add("lawn", rain_limit=1.0, spacing_mode=SpacingMode.SOLAR,
                     solar_threshold=5.0, max_days=30)
    zone.state.created_at = at("00:00", DAY - timedelta(days=2))
    world.engine.solar.set(int(at("12:00", DAY - timedelta(days=1)).timestamp()), 6.0)
    rain(world, "05:00", 2.0)
    world.run_to("09:00")
    assert zone.state.handled[DAY.isoformat()] == "rain"
    assert world.view("lawn").solar_needed == 5.0
    assert not world.engine.eligible(zone, TOMORROW)


def test_rained_off_zone_does_not_delay_others():
    world = World()
    world.add("a", rain_limit=1.0, run_alone=True)
    world.add("b", run_alone=True)
    world.engine.zones["a"].settings.rain_limit = 1.0
    rain(world, "05:00", 2.0)
    world.run_to("09:00")
    assert world.times("b") == [("07:00", "on"), ("07:30", "off")]


# ----------------------------------------------------------------------- pause


def test_pause_without_a_near_end():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.apply(world.engine.set_zone_pause("lawn", at("07:00", DAY + timedelta(days=500)), world.now))
    assert world.view("lawn").status == Status.PAUSED
    assert world.view("lawn").next_start is None
    world.run_to("06:00", DAY + timedelta(days=3), step=600)
    assert [k for _, k in world.times("lawn")] == ["on", "off"]
    # A time that has passed ends the pause.
    world.apply(world.engine.set_zone_pause("lawn", world.now - timedelta(minutes=1), world.now))
    world.run_to("09:00", step=300)
    assert [k for _, k in world.times("lawn")] == ["on", "off", "on", "off"]


def test_ending_global_pause_keeps_zone_pause():
    world = World()
    world.add("a")
    world.add("b")
    later = at("12:00")
    world.apply(world.engine.set_zone_pause("a", later, world.now))
    world.apply(world.engine.set_global_pause(later, world.now))
    world.apply(world.engine.set_global_pause(world.now - timedelta(minutes=1), world.now))
    world.run_to("09:00")
    assert world.times("a") == []
    assert world.times("b") == [("07:00", "on"), ("07:30", "off")]


def test_setting_a_pause_stops_hand_use():
    world = World("12:00")
    world.add("lawn", start_time=time(20, 0))
    world.flip("lawn", True)
    world.apply(world.engine.set_zone_pause("lawn", at("13:00"), world.now))
    assert world.switches["lawn"] is False


# ---------------------------------------------------------------- default zone


def test_zone_using_default_follows_it():
    world = World()
    engine = world.engine
    engine.set_default(world.now, duration_min=10, start_time=time(8, 0))
    zone = engine.add_zone("lawn", "Lawn", "switch.lawn", 0, world.now, use_default=True)
    world.switches["lawn"] = False
    engine.observe("lawn", False, world.now)
    engine.set_default(world.now, start_time=time(9, 0))
    world.run_to("10:00")
    assert zone.settings.duration_min == 10
    assert world.times("lawn") == [("09:00", "on"), ("09:10", "off")]


def test_toggle_keeps_own_settings():
    world = World()
    zone = world.add("lawn", duration_min=45)
    world.engine.set_use_default("lawn", True, world.now)
    assert zone.settings.duration_min == 30
    world.engine.set_use_default("lawn", False, world.now)
    assert zone.settings.duration_min == 45


def test_new_default_zone_keeps_values_when_switched_off():
    world = World()
    world.engine.set_default(world.now, duration_min=12)
    zone = world.engine.add_zone("x", "X", "switch.x", 0, world.now, use_default=True)
    world.engine.set_use_default("x", False, world.now)
    world.engine.set_default(world.now, duration_min=20)
    assert zone.settings.duration_min == 12


def test_default_does_not_copy_pause_or_touch_it():
    world = World()
    zone = world.add("lawn")
    world.engine.set_zone_pause("lawn", at("09:00"), world.now)
    world.engine.set_use_default("lawn", True, world.now)
    assert zone.settings.pause_until == at("09:00")


def test_changing_default_never_starts_a_passed_run():
    world = World("15:00")
    zone = world.add("lawn", start_time=time(20, 0))
    world.engine.set_default(world.now, start_time=time(7, 0))
    world.engine.set_use_default("lawn", True, world.now)
    world.run_to("23:00")
    assert world.times("lawn") == []
    assert zone.settings.start_time == time(7, 0)


def test_state_round_trip():
    world = World()
    world.add("lawn", rain_limit=3.0)
    world.engine.set_global_pause(at("09:00"), world.now)
    world.engine.set_default(world.now, duration_min=11, rain_limit=2.0)
    world.engine.set_use_default("lawn", True, world.now)
    data = world.engine.to_dict()
    other = type(world.engine)(TZ, world.engine.sun)
    other.load(data, world.now)
    assert other.to_dict() == data


def test_which_settings_apply():
    world = World()
    s = world.add("lawn", start_mode=StartMode.SOLAR_NOON).settings
    assert not applies(s, "start_time") and not applies(s, "end_by")
    assert applies(s, "every_n_days") and not applies(s, "max_days")


def test_rain_during_a_run_does_not_stop_it():
    world = World()
    zone = world.add("lawn", rain_limit=1.0)
    world.run_to("07:10")
    rain(world, "07:20", 5.0)
    world.run_to("07:25")
    assert zone.state.run is not None  # still watering
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]
