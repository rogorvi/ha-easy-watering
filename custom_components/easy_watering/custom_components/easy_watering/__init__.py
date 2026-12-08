"""Easy watering integration."""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HassJob, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DEFAULT_SWITCH,
    DEFAULT_ZONE,
    DOMAIN,
    FRONTEND_URL,
    PLATFORMS,
    TEXTS_URL,
    VERSION,
)
from .controller import Controller, async_remove_storage
from .logic.texts import TEXTS_DIR

# Note: do not import names such as "datetime" or "time" here. Platform modules
# with those names would overwrite them in this package.

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Sensors of earlier versions: days since irrigation, solar energy still needed.
OBSOLETE_SENSORS = ("_days_since", "_solar_needed")

type EasyWateringEntry = ConfigEntry[Controller]


def _digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:10]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve and load the dashboard strategy and its texts."""
    script = Path(__file__).parent / "frontend" / "easy-watering-strategy.js"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(FRONTEND_URL, str(script), False),
            StaticPathConfig(TEXTS_URL, str(TEXTS_DIR), False),
        ]
    )
    # The address changes whenever the script changes, so that browsers and the
    # phone app never keep an old copy (the version alone is not enough while a
    # version is being developed).
    digest = await hass.async_add_executor_job(_digest, script)
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={VERSION}-{digest}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EasyWateringEntry) -> bool:
    controller = Controller(hass, entry)
    await controller.async_load()
    entry.runtime_data = controller
    _async_remove_unused_entities(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_reload))
    entry.async_on_unload(
        hass.async_add_shutdown_job(HassJob(controller.async_shutdown))
    )
    entry.async_on_unload(async_at_started(hass, controller.async_start))
    return True


def _async_remove_unused_entities(
    hass: HomeAssistant, entry: EasyWateringEntry
) -> None:
    """Remove entities that no longer exist, and the default zone's status and
    buttons if it has no switch."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain == "sensor" and entity.unique_id.endswith(
            OBSOLETE_SENSORS
        ):
            registry.async_remove(entity.entity_id)
    if entry.data.get(CONF_DEFAULT_SWITCH):
        return
    prefix = f"{entry.entry_id}_{DEFAULT_ZONE}_"
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        # Its settings are numbers, selects, switches and times: those stay.
        if entity.unique_id.startswith(prefix) and entity.domain in (
            "binary_sensor", "button", "datetime", "sensor",
        ):
            registry.async_remove(entity.entity_id)


async def _async_reload(hass: HomeAssistant, entry: EasyWateringEntry) -> None:
    """Zones or settings of the integration changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EasyWateringEntry) -> bool:
    # Switch everything off first. A reload resumes where it stopped.
    await entry.runtime_data.async_shutdown()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: EasyWateringEntry) -> None:
    await async_remove_storage(hass, entry.entry_id)
