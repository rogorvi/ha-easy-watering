"""Choice zone settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import Controller
from .entity import SettingEntity, add_setting_entities
from .logic.models import SpacingMode, StartMode

SELECTS = {"start_mode": StartMode, "spacing_mode": SpacingMode}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_setting_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneSelect(controller, zone_id, key) for key in SELECTS
        ),
    )


class ZoneSelect(SettingEntity, SelectEntity):
    def __init__(self, controller: Controller, zone_id: str, key: str) -> None:
        super().__init__(controller, zone_id, key)
        self.enum = SELECTS[key]
        self._attr_options = [item.value for item in self.enum]

    @property
    def current_option(self) -> str:
        return getattr(self.settings, self.key).value

    async def async_select_option(self, option: str) -> None:
        self.store(self.enum(option))
