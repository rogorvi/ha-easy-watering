"""Base entity."""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEFAULT_ZONE, DOMAIN, NAME
from .controller import Controller
from .logic.models import Zone, ZoneSettings, applies
from .logic.status import ZoneView


class IrrigationEntity(Entity):
    """An entity of a zone, of the default zone, or of the whole integration.

    zone_id is a zone id, DEFAULT_ZONE, or None for the whole integration.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, controller: Controller, zone_id: str | None, key: str) -> None:
        self.controller = controller
        self.zone_id = zone_id
        self.key = key
        self._attr_translation_key = key
        if zone_id is None:
            owner, name, model = controller.entry.entry_id, NAME, "controller"
        elif zone_id == DEFAULT_ZONE:
            owner = f"{controller.entry.entry_id}_{DEFAULT_ZONE}"
            name, model = controller.default_name, "default"
        else:
            owner, model = zone_id, "zone"
            name = controller.engine.zones[zone_id].name
        self._attr_unique_id = f"{owner}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, owner)},
            name=name,
            manufacturer=NAME,
            model=controller.texts(f"model.{model}"),
        )

    @property
    def zone(self) -> Zone:
        return self.controller.engine.zones[self.zone_id]

    @property
    def view(self) -> ZoneView:
        return self.controller.views[self.zone_id]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.controller.add_listener(self.async_write_ha_state))


def add_zone_entities(
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    build,
    with_default: bool = True,
) -> None:
    """Add the entities of every irrigating zone under that zone's configuration.

    The default zone is one of them if it has a switch.
    """
    controller: Controller = entry.runtime_data
    for zone_id in controller.engine.zones:
        if zone_id == DEFAULT_ZONE:
            if with_default:
                async_add_entities(list(build(controller, zone_id)))
            continue
        entities: Iterable[Entity] = build(controller, zone_id)
        async_add_entities(list(entities), config_subentry_id=zone_id)


class SettingEntity(IrrigationEntity):
    """A setting of a zone or of the default zone.

    Shown as unavailable while it has no effect: the zone uses the default
    zone, or another choice makes the setting irrelevant.
    """

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, controller: Controller, zone_id: str, key: str, setting: str | None = None
    ) -> None:
        super().__init__(controller, zone_id, key)
        self.setting = setting or key

    @property
    def settings(self) -> ZoneSettings:
        if self.zone_id == DEFAULT_ZONE:
            return self.controller.engine.default
        return self.zone.settings

    @property
    def available(self) -> bool:
        # "Run alone" is the zone's own even when it follows a reference zone.
        if (
            self.zone_id != DEFAULT_ZONE
            and self.zone.use_default
            and self.setting != "run_alone"
        ):
            return False
        return applies(self.settings, self.setting)

    @callback
    def store(self, value) -> None:
        self.controller.set_setting(self.zone_id, self.setting, value)


def add_setting_entities(
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    build,
) -> None:
    """Add setting entities for the default zone and for every zone."""
    async_add_entities(list(build(entry.runtime_data, DEFAULT_ZONE)))
    add_zone_entities(entry, async_add_entities, build, with_default=False)
