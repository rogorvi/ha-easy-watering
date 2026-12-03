from datetime import time, timedelta

import pytest

from logic.models import SolarSource, SpacingMode, StartMode, Status
from logic.solar import CumulativeMeter, BucketLog

from sim import DAY, TZ, World, at

TOMORROW = DAY + timedelta(days=1)


def hhmm(value):
    return value and f"{value.astimezone(TZ):%H:%M}"


# ---------------------------------------------------------------- spec examples


@pytest.mark.parametrize(
    ("start", "end", "protect", "expected"),
    [
        (time(13, 0), time(13, 30), True, [("12:30", "on"), ("13:30", "off")]),
        (time(13, 0), time(13, 30), False, [("13:00", "on"), ("13:30", "off")]),
        (time(14, 0), time(12, 0), True, [("11:00", "on"), ("12:00", "off")]),
        (time(14, 0), time(12, 0), False, []),
    ],
)
def test_end_by(start, end, protect, expected):
    world = World()
    world.add("lawn", duration_min=60, start_time=start, use_end_by=True, end_by=end,
              protect_duration=protect)
    world.run_to("16:00")
    assert world.times("lawn") == expected


def test_start_after_end_is_reported():
    world = World()
    world.add("lawn", start_time=time(14, 0), use_end_by=True, end_by=time(12, 0),
              protect_duration=False)
    world.run_to("09:00")
    assert world.view("lawn").status == Status.SKIPPED
    assert "after end-by" in world.view("lawn").text


@pytest.mark.parametrize("protect", [True, False])
def test_overnight(protect):
    world = World()
    world.add("lawn", duration_min=60, start_time=time(23, 30), use_end_by=True,
              end_by=time(6, 0), end_next_day=True, protect_duration=protect,
              every_n_days=3)
    world.run_to("02:00", TOMORROW)
    assert world.times("lawn") == [("23:30", "on"), ("00:30", "off")]
    assert world.engine.zones["lawn"].state.last_counted_day == DAY


def test_two_alone_zones_share_end_by():
    world = World()
    for name in ("a", "b"):
        world.add(name, start_time=time(7, 0), use_end_by=True, end_by=time(7, 30),
                  run_alone=True)
    world.run_to("06:00")
    assert hhmm(world.view("a").next_start) == "06:30"
    assert hhmm(world.view("b").next_start) == "07:00"
    world.run_to("09:00")
    assert world.times("a") == [("06:30", "on"), ("07:00", "off")]
    assert world.times("b") == [("07:00", "on"), ("07:30", "off")]


def test_alone_without_protect_is_cut():
    world = World()
    for name in ("a", "b"):
        world.add(name, start_time=time(7, 0), use_end_by=True, end_by=time(7, 45),
                  protect_duration=False, run_alone=True)
    world.run_to("09:00")
    assert world.times("a") == [("07:00", "on"), ("07:30", "off")]
    assert world.times("b") == [("07:30", "on"), ("07:45", "off")]


def test_waiting_zone_with_no_time_left_is_skipped():
    world = World()
    for name in ("a", "b"):
        world.add(name, start_time=time(7, 0), use_end_by=True, end_by=time(7, 30),
                  protect_duration=False, run_alone=True)
    world.run_to("09:00")
    assert world.times("b") == []
    assert world.view("b").status == Status.SKIPPED


def test_zones_not_alone_overlap():
    world = World()
    world.add("a")
    world.add("b")
    world.run_to("09:00")
    assert world.times("a") == world.times("b") == [("07:00", "on"), ("07:30", "off")]


def test_alone_zone_blocks_others_without_end_by():
    world = World()
    world.add("a", run_alone=True)
    world.add("b")
    world.run_to("07:10")
    assert world.view("b").status == Status.QUEUED
    assert "waiting for A" in world.view("b").text
    world.run_to("09:00")
    assert world.times("b") == [("07:30", "on"), ("08:00", "off")]


# ------------------------------------------------------------------ start modes


@pytest.mark.parametrize(
    ("mode", "offset", "expected"),
    [
        (StartMode.SUNRISE, -30, "06:30"),
        (StartMode.SOLAR_NOON, 15, "14:15"),
        (StartMode.SUNSET, 0, "21:30"),
        (StartMode.SOLAR_MIDNIGHT, 0, "02:00"),
        (StartMode.SOLAR_MIDNIGHT, -600, "00:00"),  # clamped to the day
    ],
)
def test_start_modes(mode, offset, expected):
    world = World()
    zone = world.add("lawn", start_mode=mode, offset_min=offset)
    assert hhmm(world.engine.schedule(zone, DAY).desired) == expected


def test_fixed_time_follows_daylight_saving():
    world = World()
    zone = world.add("lawn")
    for day in (DAY.replace(month=3, day=29), DAY.replace(month=10, day=25)):
        assert hhmm(world.engine.schedule(zone, day).desired) == "07:00"


# ---------------------------------------------------------------------- spacing


def test_every_n_days():
    world = World()
    world.add("lawn", every_n_days=3)
    world.run_to("23:00", DAY + timedelta(days=6), step=300)
    state = world.engine.zones["lawn"].state
    assert [k for k, v in state.handled.items() if v == "completed"] == [
        (DAY + timedelta(days=n)).isoformat() for n in (0, 3, 6)
    ]


def test_new_zone_does_not_run_a_passed_time():
    world = World("15:00")
    world.add("lawn", created=at("15:00"))
    zone = world.engine.zones["lawn"]
    zone.state.handled.clear()
    world.engine._suppress_passed(zone, world.now, set())
    world.run_to("18:00")
    assert world.times("lawn") == []
    assert "tomorrow at 07:00" in world.view("lawn").text


def test_moving_start_into_the_past_does_not_run():
    world = World("15:00")
    world.add("lawn", start_time=time(20, 0))
    world.engine.update_settings("lawn", world.now, start_time=time(7, 0))
    world.run_to("23:00")
    assert world.times("lawn") == []


def test_moving_start_later_again_runs():
    world = World("15:00")
    world.add("lawn", start_time=time(20, 0))
    world.engine.update_settings("lawn", world.now, start_time=time(7, 0))
    world.engine.update_settings("lawn", world.now, start_time=time(18, 0))
    world.run_to("23:00")
    assert world.times("lawn") == [("18:00", "on"), ("18:30", "off")]


def feed_sun(world, day, kwh):
    """kwh spread over the hours 10 to 14."""
    for hour in range(11, 15):
        world.engine.solar.set(int(at(f"{hour}:00", day).timestamp()), kwh / 4)


def test_solar_threshold_checked_at_midnight():
    world = World()
    world.add("lawn", spacing_mode=SpacingMode.SOLAR, solar_threshold=10.0, max_days=30,
              created=at("00:00"))
    for n in range(4):
        feed_sun(world, DAY + timedelta(days=n), 6.0)
    world.run_to("06:00", DAY + timedelta(days=1), step=600)
    assert world.view("lawn").solar_needed == 4.0
    world.run_to("23:00", DAY + timedelta(days=3), step=300)
    completed = [k for k, v in world.engine.zones["lawn"].state.handled.items() if v == "completed"]
    # 12 kWh at 00:00 of day 2; after that run, only day 3's sun has been added.
    assert completed == [(DAY + timedelta(days=2)).isoformat()]


def test_solar_counts_from_the_end_of_the_last_irrigation():
    world = World("12:00")
    world.add("lawn", spacing_mode=SpacingMode.SOLAR, solar_threshold=5.0,
              start_time=time(23, 0))
    feed_sun(world, DAY, 8.0)
    code, actions = world.engine.run_now("lawn", world.now)
    world.apply(actions)
    world.run_to("12:40")
    zone = world.engine.zones["lawn"]
    # Sun between 12:30 and 14:00 counts, sun before 12:30 does not.
    midnight = world.engine.midnight(TOMORROW)
    assert world.engine.solar.total(zone.state.last_finished_at, midnight) == pytest.approx(3.0, abs=0.05)
    assert not world.engine.eligible(zone, TOMORROW)


def test_max_days_forces_irrigation():
    world = World()
    world.add("lawn", spacing_mode=SpacingMode.SOLAR, solar_threshold=100.0, max_days=3,
              created=at("00:00"))
    world.run_to("23:00", DAY + timedelta(days=3), step=300)
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]
    assert world.engine.zones["lawn"].state.last_counted_day == DAY + timedelta(days=3)


def test_solar_log_prorates_and_pv_meter_handles_resets():
    log = BucketLog()
    log.set(int(at("12:00").timestamp()), 2.0)
    assert log.total(at("11:30"), at("13:00")) == pytest.approx(1.0)
    meter = CumulativeMeter()
    readings = [10, 12, 0, 12.5, 13, 0, 0.5, 1.5, 0.2]
    assert [round(meter.update(v), 2) for v in readings] == [0, 2, 0, 0.5, 0.5, 0, 0.5, 1.0, 0.2]


def test_pv_threshold_must_be_set():
    world = World(source=SolarSource.PV)
    zone = world.add("lawn", spacing_mode=SpacingMode.SOLAR, created=at("00:00"))
    assert not world.engine.eligible(zone, TOMORROW)
    assert "set a solar threshold" in world.view("lawn").text


# ----------------------------------------------------------------------- pauses


def test_pause_stops_and_resumes_within_the_day():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.apply(world.engine.set_zone_pause("lawn", at("09:00"), world.now))
    assert world.view("lawn").status == Status.PAUSED
    world.run_to("10:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:10", "off"), ("09:00", "on"), ("09:20", "off")]
    assert world.delivered("lawn") == 30


def test_pause_past_end_by_skips_and_leaves_zone_due():
    world = World()
    zone = world.add("lawn", use_end_by=True, end_by=time(8, 0), every_n_days=5)
    world.apply(world.engine.set_global_pause(at("09:00"), world.now))
    world.run_to("10:00")
    assert world.times("lawn") == []
    assert world.view("lawn").status == Status.SKIPPED
    assert world.engine.eligible(zone, TOMORROW)


def test_later_pause_wins():
    world = World()
    world.add("lawn")
    world.engine.set_global_pause(at("08:00"), world.now)
    world.engine.set_zone_pause("lawn", at("10:00"), world.now)
    world.run_to("12:00")
    assert world.times("lawn") == [("10:00", "on"), ("10:30", "off")]


def test_clearing_pause_runs_late():
    world = World()
    world.add("lawn")
    world.engine.set_zone_pause("lawn", at("07:00", TOMORROW), world.now)
    world.run_to("15:00")
    world.apply(world.engine.set_zone_pause("lawn", at("14:59"), world.now))
    world.run_to("16:00")
    assert world.times("lawn") == [("15:00", "on"), ("15:30", "off")]


# --------------------------------------------------------------------- controls


def test_stop_before_half_does_not_count():
    world = World()
    zone = world.add("lawn", every_n_days=5)
    world.run_to("07:10")
    world.apply(world.engine.stop("lawn", world.now))
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:10", "off")]
    assert zone.state.last_counted_day is None
    assert world.engine.eligible(zone, TOMORROW)


def test_half_counts():
    world = World()
    zone = world.add("lawn")
    world.run_to("07:15")
    world.apply(world.engine.stop("lawn", world.now))
    assert zone.state.last_counted_day == DAY


def test_stop_cancels_a_queued_run():
    world = World()
    world.add("a", run_alone=True)
    world.add("b")
    world.run_to("07:10")
    world.apply(world.engine.stop("b", world.now))
    world.run_to("09:00")
    assert [kind for _, kind in world.times("b")] == ["off"]


def test_skip_next():
    world = World()
    world.add("lawn")
    world.apply(world.engine.skip_next("lawn", world.now))
    assert hhmm(world.view("lawn").next_start) == "07:00"
    assert world.view("lawn").next_start.astimezone(TZ).date() == TOMORROW
    world.run_to("09:00", TOMORROW, step=300)
    assert [t for t, _ in world.times("lawn")] == ["07:00", "07:30"]
    assert world.engine.zones["lawn"].state.handled[DAY.isoformat()] == "user_skip"


def test_skip_next_again_cancels_it():
    world = World()
    zone = world.add("lawn")
    world.apply(world.engine.skip_next("lawn", world.now))
    assert zone.state.skip_next
    world.apply(world.engine.skip_next("lawn", world.now))
    assert not zone.state.skip_next
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]

def test_run_now_ignores_end_by_and_counts():
    world = World("12:00")
    zone = world.add("lawn", use_end_by=True, end_by=time(8, 0))
    code, actions = world.engine.run_now("lawn", world.now)
    world.apply(actions)
    world.run_to("13:00")
    assert code is None
    assert world.times("lawn") == [("12:00", "on"), ("12:30", "off")]
    assert zone.state.last_counted_day == DAY


def test_run_now_refused_while_paused():
    world = World()
    world.add("lawn")
    world.engine.set_global_pause(at("09:00"), world.now)
    assert world.engine.run_now("lawn", world.now)[0] == "paused"


def test_run_now_waits_for_alone_zone():
    world = World("07:00")
    world.add("a", run_alone=True)
    world.add("b", every_n_days=2)
    world.engine.zones["b"].state.handled[DAY.isoformat()] = "user_skip"
    world.run_to("07:05")
    world.apply(world.engine.run_now("b", world.now)[1])
    assert world.view("b").status == Status.QUEUED
    world.run_to("09:00")
    assert world.times("b") == [("07:30", "on"), ("08:00", "off")]


# ------------------------------------------------------------------- manual use


def test_hand_on_is_switched_off_after_duration():
    world = World("12:00")
    zone = world.add("lawn", start_time=time(20, 0))
    world.flip("lawn", True)
    world.run_to("13:00")
    assert world.times("lawn") == [("12:30", "off")]
    assert zone.state.last_counted_day == DAY


def test_hand_off_ends_the_run_if_not_turning_back_on():
    world = World()
    world.engine.keep_on = False
    world.add("lawn")
    world.run_to("07:10")
    world.flip("lawn", False)
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on")]
    assert world.delivered("lawn") == 10


def test_scheduled_alone_zone_waits_for_hand_use():
    world = World("06:50")
    world.add("a", run_alone=True)
    world.add("b", start_time=time(20, 0))
    world.flip("b", True)
    world.run_to("09:00")
    assert world.times("a") == [("07:20", "on"), ("07:50", "off")]


# --------------------------------------------------------------------- failures


def test_switch_that_does_not_turn_on():
    world = World()
    world.add("lawn")
    world.broken.add("lawn")
    world.run_to("07:10")
    assert [k for _, k in world.times("lawn")][:3] == ["on", "on", "on"]
    assert world.view("lawn").status == Status.ERROR
    assert len(world.notes) == 1
    assert world.engine.zones["lawn"].state.last_counted_day is None


def test_switch_that_does_not_turn_off_is_retried_forever():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.broken.add("lawn")
    world.run_to("08:00")
    offs = [t for t, k in world.times("lawn") if k == "off"]
    assert len(offs) > 20
    assert world.view("lawn").status == Status.ERROR
    assert len(world.notes) == 1
    world.broken.clear()
    world.run_to("08:05")
    assert world.switches["lawn"] is False
    assert world.view("lawn").status != Status.ERROR


def test_unavailable_switch_at_start_waits_then_runs():
    world = World()
    world.add("lawn", switch=None)
    world.run_to("07:10")
    assert world.view("lawn").status == Status.ERROR
    world.flip("lawn", False)
    world.run_to("08:00")
    assert world.times("lawn") == [("07:10", "on"), ("07:40", "off")]


def test_switch_lost_during_run():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.flip("lawn", None)
    world.run_to("07:20")
    assert world.view("lawn").status == Status.ERROR
    assert world.delivered("lawn") == 10
    world.flip("lawn", True)
    assert world.engine.zones["lawn"].state.run is None or world.switches["lawn"] is False
    world.run_to("07:25")
    assert world.switches["lawn"] is False


def test_short_dropout_continues():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.flip("lawn", None)
    world.run_to("07:12")
    world.flip("lawn", False)
    world.run_to("08:00")
    assert world.delivered("lawn") == 30
    assert world.times("lawn")[-1] == ("07:32", "off")


# --------------------------------------------------------------------- restarts


def test_crash_with_switch_still_on_counts_downtime():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("07:20")
    world.run_to("08:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:30", "off")]
    assert world.delivered("lawn") == 30


def test_crash_longer_than_duration_switches_off():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("09:00")
    assert world.times("lawn")[-1] == ("09:00", "off")
    assert world.engine.zones["lawn"].state.run is None


def test_crash_with_switch_off_resumes_remainder():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("07:40", switches={"lawn": False})
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:40", "on"), ("08:00", "off")]


def test_planned_restart_switches_off_and_resumes():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("07:15", planned=True)
    world.run_to("09:00")
    assert world.times("lawn") == [("07:00", "on"), ("07:10", "off"), ("07:15", "on"), ("07:35", "off")]


def test_resume_is_cut_at_end_by():
    world = World()
    world.add("lawn", use_end_by=True, end_by=time(7, 40))
    world.run_to("07:15")
    world.restart("07:30", planned=True)
    world.run_to("09:00")
    assert world.times("lawn")[-1] == ("07:40", "off")
    assert world.delivered("lawn") == 25


def test_no_resume_next_day_without_end_by():
    world = World()
    world.add("lawn", every_n_days=5)
    world.run_to("07:10")
    world.restart("05:00", TOMORROW, planned=True)
    world.run_to("06:00")
    assert [k for _, k in world.times("lawn")] == ["on", "off"]
    assert world.engine.zones["lawn"].state.run is None


def test_missed_start_runs_late():
    world = World("06:00")
    world.add("lawn")
    world.restart("11:00")
    world.run_to("12:00")
    assert world.times("lawn") == [("11:00", "on"), ("11:30", "off")]


def test_missed_start_runs_what_fits():
    world = World("06:00")
    world.add("lawn", use_end_by=True, end_by=time(8, 0))
    world.restart("07:50")
    world.run_to("09:00")
    assert world.times("lawn") == [("07:50", "on"), ("08:00", "off")]


def test_unavailable_switch_after_restart():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("07:12", switches={"lawn": None})
    assert world.view("lawn").status == Status.IRRIGATING
    world.run_to("07:14")
    world.flip("lawn", False)
    world.run_to("09:00")
    assert world.delivered("lawn") == 30


def test_pending_off_survives_restart():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.broken.add("lawn")
    world.run_to("07:31")
    world.broken.clear()
    world.restart("07:32")
    assert world.switches["lawn"] is False
    assert world.engine.zones["lawn"].state.run is None


def test_removing_nothing_state_round_trip():
    world = World()
    world.add("lawn", pause_until=at("09:00"), start_mode=StartMode.SUNSET)
    world.run_to("07:10")
    world.flip("lawn", True)
    data = world.engine.to_dict()
    world.restart("07:11")
    assert world.engine.to_dict()["zones"]["lawn"]["settings"] == data["zones"]["lawn"]["settings"]


# --------------------------------------------------------------- slow switches


def send_without_reply(world, actions):
    """Record commands but let the switch report nothing yet."""
    return [a.kind for a in actions]


@pytest.mark.parametrize("restart", [False, True])
def test_late_on_after_stop_is_not_treated_as_manual(restart):
    world = World()
    world.add("lawn")
    world.run_to("06:59")
    world.now = at("07:00")
    assert send_without_reply(world, world.engine.tick(world.now)) == ["turn_on"]
    world.now += timedelta(seconds=2)
    assert send_without_reply(world, world.engine.stop("lawn", world.now)) == ["turn_off"]
    if restart:
        data = world.engine.to_dict()
        world.engine = type(world.engine)(TZ, world.engine.sun)
        world.engine.load(data, world.now)
        world.engine.observe("lawn", False, world.now)
    world.now += timedelta(seconds=2)
    world.switches["lawn"] = True
    world.engine.observe("lawn", True, world.now)  # the late "on"
    assert world.engine.zones["lawn"].state.run is None
    world.run_to("07:05", step=5)
    assert world.switches["lawn"] is False
    assert world.engine.zones["lawn"].state.command is None


def test_run_now_right_after_such_a_stop_waits_for_the_switch():
    world = World("12:00")
    world.add("lawn", start_time=time(20, 0))
    send_without_reply(world, world.engine.run_now("lawn", world.now)[1])
    world.engine.stop("lawn", world.now)
    code, actions = world.engine.run_now("lawn", world.now)
    assert "turn_on" not in [a.kind for a in actions]
    world.run_to("12:02", step=5)
    assert world.switches["lawn"] is True


def test_unreachable_switch_after_restart_raises_an_error():
    world = World()
    world.add("lawn")
    world.run_to("07:10")
    world.restart("07:12", switches={"lawn": None})
    world.run_to("07:20")
    assert world.view("lawn").status == Status.ERROR
    assert len(world.notes) == 1
