"""Numeric zone settings."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberEntity,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfPrecipitationDepth, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DEFAULT_ZONE
from .controller import Controller
from .entity import (
    IrrigationEntity,
    SettingEntity,
    add_setting_entities,
    add_zone_entities,
)
from .logic.models import (
    MAX_DURATION_MIN,
    MAX_START_OFFSET_MIN,
    SolarSource,
    SpacingMode,
)
from .logic.status import start_text

# key: (setting, minimum, maximum, step, unit)
NUMBERS = {
    "duration": ("duration_min", 1, MAX_DURATION_MIN, 1, UnitOfTime.MINUTES),
    "start_offset": (
        "offset_min", -MAX_START_OFFSET_MIN, MAX_START_OFFSET_MIN, 1, UnitOfTime.MINUTES
    ),
    "every_n_days": ("every_n_days", 1, 90, 1, UnitOfTime.DAYS),
    "solar_threshold": ("solar_threshold", 0.1, 100000, 0.1, None),
    "max_days": ("max_days", 1, 90, 1, UnitOfTime.DAYS),
    "rain_limit": ("rain_limit", 0, 500, 0.5, UnitOfPrecipitationDepth.MILLIMETERS),
}
DECIMALS = ("solar_threshold", "rain_limit")

# Offsets from the default zone. key: (setting, largest offset, step, unit)
OFFSETS = {
    "adjust_start": ("offset_min", MAX_START_OFFSET_MIN, 1, UnitOfTime.MINUTES),
    "adjust_duration": ("duration_min", MAX_DURATION_MIN, 1, UnitOfTime.MINUTES),
    "adjust_rain_limit": (
        "rain_limit", 500, 0.5, UnitOfPrecipitationDepth.MILLIMETERS
    ),
    "adjust_solar_threshold": ("solar_threshold", 100000, 0.1, None),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_setting_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneNumber(controller, zone_id, key) for key in NUMBERS
        ),
    )
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneOffset(controller, zone_id, key)
            for key in OFFSETS
            if zone_id != DEFAULT_ZONE
        ),
        with_default=False,
    )


class ZoneNumber(SettingEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, controller: Controller, zone_id: str, key: str) -> None:
        setting, minimum, maximum, step, unit = NUMBERS[key]
        super().__init__(controller, zone_id, key, setting)
        if key == "solar_threshold":
            irradiance = controller.solar_source == SolarSource.IRRADIANCE
            unit = "kWh/m²" if irradiance else "kWh"
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float | None:
        if self.key == "solar_threshold":
            return self.controller.engine.threshold_of(self.settings)
        return getattr(self.settings, self.setting)

    async def async_set_native_value(self, value: float) -> None:
        if self.key not in DECIMALS:
            value = int(value)
        self.store(value)



class ZoneOffset(IrrigationEntity, NumberEntity):
    """Added to a value of the reference zone, for a zone that uses it."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(self, controller: Controller, zone_id: str, key: str) -> None:
        super().__init__(controller, zone_id, key)
        self.setting, largest, step, unit = OFFSETS[key]
        if self.setting == "solar_threshold":
            irradiance = controller.solar_source == SolarSource.IRRADIANCE
            unit = "kWh/m²" if irradiance else "kWh"
        self._attr_native_min_value = -largest
        self._attr_native_max_value = largest
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit

    @property
    def available(self) -> bool:
        """Only while it has an effect."""
        engine = self.controller.engine
        if not self.zone.use_default:
            return False
        source = engine.reference_settings(self.zone)
        if self.setting == "rain_limit":
            return source.rain_limit > 0
        if self.setting == "solar_threshold":
            return (
                source.spacing_mode == SpacingMode.SOLAR
                and engine.threshold_of(source) is not None
            )
        return True

    @property
    def native_value(self) -> float:
        return getattr(self.zone.offsets, self.setting)

    @property
    def extra_state_attributes(self) -> dict[str, float | str | None]:
        # The value the zone ends up with, shown on the dashboard.
        attributes = {"result": getattr(self.zone.settings, self.setting)}
        if self.setting == "offset_min":
            engine = self.controller.engine
            attributes["start"] = start_text(
                engine, self.zone, dt_util.utcnow(), self.controller.texts
            )
        return attributes

    async def async_set_native_value(self, value: float) -> None:
        if self.setting in ("offset_min", "duration_min"):
            value = int(value)
        self.controller.set_offset(self.zone_id, self.setting, value)
