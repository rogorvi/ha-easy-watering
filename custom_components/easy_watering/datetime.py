"""Pause until: for each zone and for all zones."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import IrrigationEntity, add_zone_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([PauseUntil(entry.runtime_data, None, "global_pause_until")])
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: [PauseUntil(controller, zone_id, "pause_until")],
    )


class PauseUntil(IrrigationEntity, DateTimeEntity):
    """Empty when there is no active pause."""

    @property
    def native_value(self) -> datetime | None:
        value = (
            self.controller.engine.global_pause_until
            if self.zone_id is None
            else self.zone.settings.pause_until
        )
        return value if value and value > dt_util.utcnow() else None

    async def async_set_value(self, value: datetime) -> None:
        self.controller.set_pause(self.zone_id, value)
