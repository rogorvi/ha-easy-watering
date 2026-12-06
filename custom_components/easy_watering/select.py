"""Choice zone settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import Controller
from .entity import IrrigationEntity, SettingEntity, add_setting_entities, add_zone_entities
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
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: [ReferenceSelect(controller, zone_id, "reference")],
        with_default=False,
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


class ReferenceSelect(IrrigationEntity, SelectEntity):
    """The zone whose settings this zone takes while it uses a reference."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return self.zone.use_default

    @property
    def options(self) -> list[str]:
        return list(self.controller.reference_labels(self.zone_id).values())

    @property
    def current_option(self) -> str | None:
        labels = self.controller.reference_labels(self.zone_id)
        return labels.get(self.zone.reference, labels[None])

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        # "default" or the id of the zone; the dashboard compares with it.
        return {"reference_id": self.zone.reference or "default"}

    async def async_select_option(self, option: str) -> None:
        self.controller.set_reference(self.zone_id, option)
