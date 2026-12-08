"""Whether Skip next is on. The dashboard needs it as a state, not an attribute."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IrrigationEntity, add_zone_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: [SkipNextActive(controller, zone_id)],
    )


class SkipNextActive(IrrigationEntity, BinarySensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller, zone_id: str) -> None:
        super().__init__(controller, zone_id, "skip_next_active")

    @property
    def is_on(self) -> bool:
        return self.view.skip_next
