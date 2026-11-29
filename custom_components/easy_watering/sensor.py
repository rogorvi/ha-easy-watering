"""Status and information sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPrecipitationDepth, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import Controller
from .entity import IrrigationEntity, add_zone_entities
from .logic.models import RainSource, SolarSource, Status
from .logic.status import ZoneView
from .weather import ATTRIBUTION


@dataclass(frozen=True, kw_only=True)
class ZoneSensorDescription(SensorEntityDescription):
    value: Callable[[ZoneView], Any]


SENSORS = (
    ZoneSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=[status.value for status in Status],
        value=lambda v: v.status.value,
    ),
    ZoneSensorDescription(key="status_text", value=lambda v: v.text),
    ZoneSensorDescription(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda v: v.next_start,
    ),
    ZoneSensorDescription(
        key="planned_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda v: v.planned_end,
    ),
    ZoneSensorDescription(
        key="remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda v: v.remaining_min,
    ),
    ZoneSensorDescription(
        key="last_irrigation",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda v: v.last_end,
    ),
    ZoneSensorDescription(
        key="last_delivered",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda v: v.last_delivered_min,
    ),
    ZoneSensorDescription(key="solar_needed", value=lambda v: v.solar_needed),
    ZoneSensorDescription(
        key="rain",
        device_class=SensorDeviceClass.PRECIPITATION,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value=lambda v: v.rain_mm,
    ),
    ZoneSensorDescription(
        key="days_since",
        native_unit_of_measurement=UnitOfTime.DAYS,
        value=lambda v: v.days_since,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [DataSensor(entry.runtime_data, kind) for kind in ("solar", "rain")]
    )
    add_zone_entities(
        entry,
        async_add_entities,
        lambda controller, zone_id: (
            ZoneSensor(controller, zone_id, description) for description in SENSORS
        ),
    )


class ZoneSensor(IrrigationEntity, SensorEntity):
    entity_description: ZoneSensorDescription

    def __init__(
        self, controller: Controller, zone_id: str, description: ZoneSensorDescription
    ) -> None:
        super().__init__(controller, zone_id, description.key)
        self.entity_description = description
        if description.key == "solar_needed":
            irradiance = controller.solar_source == SolarSource.IRRADIANCE
            self._attr_native_unit_of_measurement = "kWh/m²" if irradiance else "kWh"
            if irradiance:
                self._attr_attribution = ATTRIBUTION
        if description.key == "rain" and controller.rain_source == RainSource.OPEN_METEO:
            self._attr_attribution = ATTRIBUTION

    @property
    def native_value(self):
        return self.entity_description.value(self.view)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.key != "status":
            return None
        return {"skip_next": self.view.skip_next, "switch": self.zone.switch}


class DataSensor(IrrigationEntity, SensorEntity):
    """Sunshine energy or rain counted today, and where it comes from."""

    def __init__(self, controller: Controller, kind: str) -> None:
        super().__init__(controller, None, f"{kind}_today")
        self.kind = kind
        series = controller.series(kind)
        self._attr_native_unit_of_measurement = series.unit
        if series.sensor is None:
            self._attr_attribution = ATTRIBUTION

    @property
    def native_value(self) -> float:
        return round(self.controller.today(self.kind), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        series = self.controller.series(self.kind)
        # Used by the dashboard to draw the history.
        return {"statistic_id": series.statistic_id, "source_entity": series.sensor}
