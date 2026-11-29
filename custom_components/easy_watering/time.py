"""Clock time zone settings."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import SettingEntity, add_setting_entities

TIMES = ("start_time", "end_by")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_setting_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneTime(controller, zone_id, key) for key in TIMES
        ),
    )


class ZoneTime(SettingEntity, TimeEntity):
    @property
    def native_value(self) -> time:
        return getattr(self.settings, self.key)

    async def async_set_value(self, value: time) -> None:
        self.store(value)
