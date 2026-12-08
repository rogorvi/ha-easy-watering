"""Zones that take their settings from another zone."""

from datetime import time

import pytest
from logic.engine import ReferenceInUse
from logic.models import ZoneSettings

from sim import World


def world_with_zones():
    world = World()
    a = world.add("a", duration_min=20, start_time=time(6, 0))
    b = world.add("b", duration_min=40)
    c = world.add("c")
    return world, a, b, c


def test_default_zone_is_the_default_reference():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    assert c.reference is None
    assert c.settings.duration_min == world.engine.default.duration_min
    world.engine.set_default(world.now, duration_min=33)
    assert c.settings.duration_min == 33


def test_zone_follows_another_zone_and_its_changes():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.set_reference("c", "b", world.now)
    assert c.settings.duration_min == 40
    world.engine.update_settings("b", world.now, duration_min=55)
    assert c.settings.duration_min == 55
    # the default zone no longer matters to it
    world.engine.set_default(world.now, duration_min=10)
    assert c.settings.duration_min == 55


def test_offsets_are_added_to_the_reference():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.set_reference("c", "a", world.now)
    world.engine.set_offset("c", "duration_min", 5, world.now)
    world.engine.set_offset("c", "offset_min", -30, world.now)
    assert c.settings.duration_min == 25
    assert c.settings.offset_min == a.settings.offset_min - 30
    world.engine.update_settings("a", world.now, duration_min=30)
    assert c.settings.duration_min == 35
    world.engine.set_reference("c", None, world.now)
    assert c.settings.duration_min == world.engine.default.duration_min + 5


def test_only_zones_with_their_own_settings_can_be_references():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("b", True, world.now)
    assert [z.zone_id for z in world.engine.possible_references("c")] == ["a"]
    with pytest.raises(ValueError):
        world.engine.set_reference("c", "b", world.now)
    with pytest.raises(ValueError):
        world.engine.set_reference("c", "c", world.now)


def test_a_reference_in_use_cannot_take_settings_itself():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.set_reference("c", "b", world.now)
    with pytest.raises(ReferenceInUse) as error:
        world.engine.set_use_default("b", True, world.now)
    assert error.value.names == ["C"]
    assert not b.use_default
    world.engine.set_reference("c", None, world.now)
    world.engine.set_use_default("b", True, world.now)  # free now
    assert b.use_default


def test_removing_a_reference_sends_followers_back_to_the_default_zone():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.set_reference("c", "b", world.now)
    world.engine.remove_zone("b", world.now)
    assert c.reference is None
    assert c.settings.duration_min == world.engine.default.duration_min


def test_reference_survives_a_restart():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.set_reference("c", "b", world.now)
    data = world.engine.to_dict()
    world.engine.zones.clear()
    world.engine.load(data, world.now)
    loaded = world.engine.zones["c"]
    assert loaded.reference == "b" and loaded.use_default
    assert loaded.settings.duration_min == 40


def test_old_stored_zone_without_a_reference_loads():
    world, a, b, c = world_with_zones()
    data = world.engine.to_dict()
    for zone in data["zones"].values():
        zone.pop("reference", None)
    world.engine.zones.clear()
    world.engine.load(data, world.now)
    assert world.engine.zones["a"].reference is None
    assert isinstance(world.engine.zones["a"].settings, ZoneSettings)


def test_run_alone_stays_the_zones_own_while_following_a_reference():
    world, a, b, c = world_with_zones()
    world.engine.set_use_default("c", True, world.now)
    world.engine.update_settings("c", world.now, run_alone=True)
    world.engine.set_default(world.now, run_alone=False, duration_min=12)
    assert c.settings.duration_min == 12 and c.settings.run_alone
    world.engine.set_reference("c", "b", world.now)
    assert c.settings.run_alone
    world.engine.update_settings("b", world.now, run_alone=True)
    world.engine.update_settings("c", world.now, run_alone=False)
    world.engine.update_settings("b", world.now, run_alone=False)
    world.engine.update_settings("b", world.now, run_alone=True)
    assert not c.settings.run_alone
    # turning the link off keeps it too
    world.engine.update_settings("c", world.now, run_alone=True)
    world.engine.set_use_default("c", False, world.now)
    assert c.settings.run_alone
