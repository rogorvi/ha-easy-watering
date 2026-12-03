"""Names that the user can change."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import CONF_DEFAULT_NAME, DEFAULT_ZONE, DOMAIN


def default_zone_name(hass: HomeAssistant, entry: ConfigEntry, fallback: str) -> str:
    """The name of the default zone: from the setup, or renamed on its device."""
    identifier = (DOMAIN, f"{entry.entry_id}_{DEFAULT_ZONE}")
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if identifier in device.identifiers and device.name_by_user:
            return device.name_by_user
    return entry.data.get(CONF_DEFAULT_NAME) or fallback


def clear_device_rename(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Forget a rename made on the device page, so the setup name is used."""
    identifier = (DOMAIN, f"{entry.entry_id}_{DEFAULT_ZONE}")
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if identifier in device.identifiers and device.name_by_user:
            registry.async_update_device(device.id, name_by_user=None)
