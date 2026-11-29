"""Names that the user can change."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DEFAULT_ZONE, DOMAIN


def default_zone_name(hass: HomeAssistant, entry_id: str, fallback: str) -> str:
    """The name of the default zone's device, which the user may have changed."""
    identifier = (DOMAIN, f"{entry_id}_{DEFAULT_ZONE}")
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry_id):
        if identifier in device.identifiers:
            return device.name_by_user or device.name or fallback
    return fallback
