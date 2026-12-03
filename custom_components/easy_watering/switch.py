"""On/off settings. These are not the irrigation switches themselves."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import Controller
from .entity import (
    IrrigationEntity,
    SettingEntity,
    add_setting_entities,
    add_zone_entities,
)

SWITCHES = ("use_end_by", "end_next_day", "protect_duration", "run_alone")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            ShowExplanations(entry.runtime_data, None, "show_explanations"),
            KeepSwitchesOn(entry.runtime_data, None, "keep_switches_on"),
            NotifySwitchOff(entry.runtime_data, None, "notify_switch_off"),
        ]
    )
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: [UseDefault(controller, zone_id, "use_default")],
        with_default=False,
    )
    add_setting_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneSwitch(controller, zone_id, key) for key in SWITCHES
        ),
    )


class ZoneSwitch(SettingEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return getattr(self.settings, self.key)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.store(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.store(False)


class UseDefault(IrrigationEntity, SwitchEntity):
    """On: the zone takes its settings from the default zone."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, controller: Controller, zone_id: str, key: str) -> None:
        super().__init__(controller, zone_id, key)
        # The label names the default zone as the user calls it.
        self._attr_translation_placeholders = {"default_name": controller.default_name}

    @property
    def is_on(self) -> bool:
        return self.zone.use_default

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.set_use_default(self.zone_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.set_use_default(self.zone_id, False)


class ShowExplanations(IrrigationEntity, SwitchEntity):
    """Whether the dashboard shows its explanations."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        return self.controller.show_explanations

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.set_show_explanations(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.set_show_explanations(False)


class KeepSwitchesOn(IrrigationEntity, SwitchEntity):
    """Turn an irrigation switch back on if something else turns it off."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        return self.controller.engine.keep_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.set_keep_on(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.set_keep_on(False)


class NotifySwitchOff(IrrigationEntity, SwitchEntity):
    """Send a notification when something else turns off a switch."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        return self.controller.engine.notify_switch_off

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.set_notify_switch_off(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.set_notify_switch_off(False)
