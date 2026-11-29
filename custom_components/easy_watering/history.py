"""Copies the sunshine and rain history into Home Assistant's statistics.

Dashboard charts can then show it, whether it comes from Open-Meteo or a sensor.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import logging

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import slugify

from .const import DOMAIN
from .logic.solar import BucketLog, hourly_totals

_LOGGER = logging.getLogger(__name__)


@dataclass
class Series:
    """One kind of history: sunshine or rain."""

    kind: str  # "solar" or "rain"
    name: str  # shown in statistics charts
    log: BucketLog
    source: str  # name of the data source
    sensor: str | None  # the user's sensor, None for Open-Meteo
    unit: str
    unit_class: str | None

    @property
    def statistic_id(self) -> str:
        # Each source has its own history, so that they are never mixed.
        return f"{DOMAIN}:{self.kind}_{slugify(self.sensor or self.source)}"


@callback
def async_export(
    hass: HomeAssistant, series: Series, since: float, now: datetime
) -> None:
    """Write the hours from `since` on. Never gets in the way of irrigation."""
    if "recorder" not in hass.config.components:
        return
    # A sensor is current up to now; Open-Meteo up to its latest complete hour.
    if series.sensor:
        until = now.timestamp()
    elif latest := series.log.latest_end():
        until = latest - 1
    else:
        return
    rows = [
        StatisticData(
            start=datetime.fromtimestamp(start, UTC), state=amount, sum=total
        )
        for start, amount, total in hourly_totals(series.log, since, until)
    ]
    metadata = StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=series.name,
        source=DOMAIN,
        statistic_id=series.statistic_id,
        unit_class=series.unit_class,
        unit_of_measurement=series.unit,
    )
    try:
        async_add_external_statistics(hass, metadata, rows)
    except Exception:  # history is a convenience only
        _LOGGER.exception("Could not store the %s history", series.kind)
