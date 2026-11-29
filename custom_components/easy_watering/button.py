"""Run now, Stop and Skip next."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IrrigationEntity, add_zone_entities

BUTTONS = ("run_now", "stop", "skip_next")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneButton(controller, zone_id, key) for key in BUTTONS
        ),
    )


class ZoneButton(IrrigationEntity, ButtonEntity):
    async def async_press(self) -> None:
        self.controller.command(self.zone_id, self.key)
