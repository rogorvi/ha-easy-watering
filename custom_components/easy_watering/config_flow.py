"""Setup screens: one for the integration and one per irrigation zone."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, selector

from .const import (
    CONF_DEFAULT_SWITCH,
    CONF_NOTIFY_TARGETS,
    CONF_PV_SENSOR,
    CONF_RAIN_SENSOR,
    CONF_RAIN_SOURCE,
    CONF_SOLAR_SOURCE,
    CONF_SWITCH,
    CONF_USE_DEFAULT,
    DOMAIN,
    GROUP_URL,
    NAME,
    SUBENTRY_ZONE,
)
from .logic.models import RainSource, SolarSource
from .logic.texts import load as load_texts
from .names import default_zone_name

CONF_NAME = "name"


def _setup_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_SOLAR_SOURCE, default=SolarSource.IRRADIANCE.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[source.value for source in SolarSource],
                    translation_key=CONF_SOLAR_SOURCE,
                )
            ),
            vol.Optional(CONF_PV_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    filter={"domain": "sensor", "device_class": "energy"}
                )
            ),
            vol.Required(
                CONF_RAIN_SOURCE, default=RainSource.OPEN_METEO.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[source.value for source in RainSource],
                    translation_key=CONF_RAIN_SOURCE,
                )
            ),
            vol.Optional(CONF_RAIN_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    filter={"domain": "sensor", "device_class": "precipitation"}
                )
            ),
            vol.Optional(CONF_DEFAULT_SWITCH): selector.EntitySelector(
                selector.EntitySelectorConfig(filter={"domain": "switch"})
            ),
            # Phones with the Home Assistant app that accept notifications.
            vol.Optional(CONF_NOTIFY_TARGETS): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    filter={"domain": "notify", "integration": "mobile_app"},
                    multiple=True,
                )
            ),
        }
    )


def _is_own_switch(hass: HomeAssistant, entity_id: str) -> bool:
    """Is this one of the setting switches of this integration?"""
    registered = er.async_get(hass).async_get(entity_id)
    return bool(registered and registered.platform == DOMAIN)


def _setup_errors(
    hass: HomeAssistant, data: dict[str, Any], entry: ConfigEntry | None = None
) -> dict[str, str]:
    errors = {}
    if switch := data.get(CONF_DEFAULT_SWITCH):
        if _is_own_switch(hass, switch):
            errors[CONF_DEFAULT_SWITCH] = "own_switch"
        elif entry and any(
            sub.data.get(CONF_SWITCH) == switch for sub in entry.subentries.values()
        ):
            errors[CONF_DEFAULT_SWITCH] = "switch_in_use"
    if data[CONF_SOLAR_SOURCE] == SolarSource.PV and not data.get(CONF_PV_SENSOR):
        errors[CONF_PV_SENSOR] = "pv_sensor_required"
    if data[CONF_RAIN_SOURCE] == RainSource.SENSOR and not data.get(CONF_RAIN_SENSOR):
        errors[CONF_RAIN_SENSOR] = "rain_sensor_required"
    return errors


class EasyWateringConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (
            errors := _setup_errors(self.hass, user_input)
        ):
            return self.async_create_entry(title=NAME, data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_setup_schema(), user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None and not (
            errors := _setup_errors(self.hass, user_input, entry)
        ):
            # The update listener reloads the integration.
            self.hass.config_entries.async_update_entry(entry, data=user_input)
            return self.async_abort(reason="reconfigure_successful")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _setup_schema(), user_input or dict(entry.data)
            ),
            errors=errors,
        )


class ZoneSubentryFlow(ConfigSubentryFlow):
    """Add or change an irrigation zone."""

    def _errors(self, data: dict[str, Any], own_id: str | None) -> dict[str, str]:
        errors = {}
        if not data[CONF_NAME].strip():
            errors[CONF_NAME] = "name_required"
        if _is_own_switch(self.hass, data[CONF_SWITCH]):
            errors[CONF_SWITCH] = "own_switch"
        if self._get_entry().data.get(CONF_DEFAULT_SWITCH) == data[CONF_SWITCH]:
            errors[CONF_SWITCH] = "switch_in_use"
        for sub in self._get_entry().subentries.values():
            if sub.subentry_id != own_id and sub.data.get(CONF_SWITCH) == data[CONF_SWITCH]:
                errors[CONF_SWITCH] = "switch_in_use"
        return errors

    async def _async_placeholders(self) -> dict[str, str]:
        entry_id = self._get_entry().entry_id
        texts = await self.hass.async_add_executor_job(
            load_texts, self.hass.config.language
        )
        return {
            "group_url": GROUP_URL,
            "default_name": default_zone_name(
                self.hass, entry_id, texts("default_zone")
            ),
        }

    def _schema(self, new_zone: bool) -> vol.Schema:
        fields: dict = {
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_SWITCH): selector.EntitySelector(
                selector.EntitySelectorConfig(filter={"domain": "switch"})
            ),
        }
        if new_zone:
            fields[vol.Required(CONF_USE_DEFAULT, default=True)] = (
                selector.BooleanSelector()
            )
        return vol.Schema(fields)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := self._errors(user_input, None)):
            return self.async_create_entry(
                title=user_input[CONF_NAME].strip(),
                data={
                    CONF_SWITCH: user_input[CONF_SWITCH],
                    CONF_USE_DEFAULT: user_input[CONF_USE_DEFAULT],
                },
            )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(self._schema(True), user_input),
            errors=errors,
            description_placeholders=await self._async_placeholders(),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None and not (
            errors := self._errors(user_input, sub.subentry_id)
        ):
            return self.async_update_and_abort(
                self._get_entry(),
                sub,
                title=user_input[CONF_NAME].strip(),
                data_updates={CONF_SWITCH: user_input[CONF_SWITCH]},
            )
        current = user_input or {CONF_NAME: sub.title, CONF_SWITCH: sub.data[CONF_SWITCH]}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(self._schema(False), current),
            errors=errors,
            description_placeholders=await self._async_placeholders(),
        )
