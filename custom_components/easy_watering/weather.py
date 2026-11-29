"""Fills the sunshine and rain history from Open-Meteo or from sensors."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING

from aiohttp import ClientError, ClientTimeout

from homeassistant.core import Event, State, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import OPEN_METEO_INTERVAL
from .logic.solar import BucketLog, CumulativeMeter

if TYPE_CHECKING:
    from .controller import Controller

_LOGGER = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
ATTRIBUTION = "Weather data by Open-Meteo.com"
HISTORY_DAYS = 92  # the most the API offers
KEEP = timedelta(days=100)
STALE_AFTER = timedelta(hours=6)
FIRST_FETCH_WAIT = 10  # seconds that start-up waits for fresh data
ENERGY_TO_KWH = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
RAIN_TO_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4}

# Open-Meteo variable: factor to our unit (kWh/m² or mm per hour)
IRRADIANCE = "shortwave_radiation"  # mean W/m² of the preceding hour
PRECIPITATION = "precipitation"  # mm in the preceding hour
FACTORS = {IRRADIANCE: 0.001, PRECIPITATION: 1.0}


class OpenMeteoProvider:
    """Hourly irradiance and/or precipitation for the home location."""

    def __init__(
        self, controller: Controller, wanted: dict[str, tuple[BucketLog, str]]
    ) -> None:
        """wanted: variable -> (history to fill, name of the engine's ok flag)."""
        self.controller = controller
        self.wanted = wanted
        self._unsubscribe = None
        self._last_success: dict[str, datetime] = {}

    async def async_start(self) -> None:
        hass = self.controller.hass
        self._unsubscribe = async_track_time_interval(
            hass, self._async_fetch, OPEN_METEO_INTERVAL
        )
        first = self.controller.entry.async_create_background_task(
            hass, self._async_fetch(), "easy_watering_open_meteo"
        )
        # So that a late start after a restart already knows about recent rain.
        await asyncio.wait([first], timeout=FIRST_FETCH_WAIT)

    def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None

    async def _async_fetch(self, _now: datetime | None = None) -> None:
        hass = self.controller.hass
        engine = self.controller.engine
        now = dt_util.utcnow()
        latest = [log.latest_end() for log, _ in self.wanted.values()]
        recent = all(end and now.timestamp() - end < 2 * 86400 for end in latest)
        params = {
            "latitude": hass.config.latitude,
            "longitude": hass.config.longitude,
            "hourly": ",".join(self.wanted),
            "past_days": 3 if recent else HISTORY_DAYS,
            "forecast_days": 1,
            "timeformat": "unixtime",
        }
        try:
            async with async_get_clientsession(hass).get(
                OPEN_METEO_URL, params=params, timeout=ClientTimeout(total=30)
            ) as response:
                response.raise_for_status()
                hourly = (await response.json())["hourly"]
            values = {
                name: list(zip(hourly["time"], hourly[name], strict=True))
                for name in self.wanted
            }
        except (ClientError, TimeoutError, KeyError, ValueError, TypeError) as err:
            _LOGGER.warning("Could not get weather data from Open-Meteo: %s", err)
        else:
            for name, (log, _) in self.wanted.items():
                for end_ts, value in values[name]:
                    # Each value describes the hour that ends at end_ts.
                    if value is not None and end_ts <= now.timestamp():
                        log.set(end_ts, value * FACTORS[name])
                log.prune(now - KEEP)
                self._last_success[name] = now
            self.controller.save_weather()
            # After a long gap much of the history is new.
            self.controller.export_history(full=not recent)
        for name, (_, flag) in self.wanted.items():
            success = self._last_success.get(name)
            setattr(engine, flag, success is not None and now - success < STALE_AFTER)
        self.controller.refresh()


class SensorProvider:
    """Energy or rain from a sensor that shows a growing total."""

    def __init__(
        self,
        controller: Controller,
        entity_id: str,
        saved: dict | None,
        log: BucketLog,
        flag: str,
        units: dict[str, float],
    ) -> None:
        self.controller = controller
        self.entity_id = entity_id
        self.meter = CumulativeMeter(**(saved or {}))
        self.log = log
        self.flag = flag
        self.units = units
        self._unsubscribe = None

    async def async_start(self) -> None:
        hass = self.controller.hass

        @callback
        def changed(event: Event) -> None:
            self._read(event.data["new_state"])

        self._unsubscribe = async_track_state_change_event(
            hass, [self.entity_id], changed
        )
        self._read(hass.states.get(self.entity_id))

    def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None

    @callback
    def _read(self, state: State | None) -> None:
        engine = self.controller.engine
        try:
            factor = self.units[state.attributes["unit_of_measurement"]]
            value = float(state.state) * factor
        except (AttributeError, KeyError, ValueError):
            setattr(engine, self.flag, False)
            return
        setattr(engine, self.flag, True)
        now = dt_util.utcnow()
        if delta := self.meter.update(value):
            self.log.add(now, delta)
            self.log.prune(now - KEEP)
        self.controller.save_weather()
