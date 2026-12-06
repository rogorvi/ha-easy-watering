"""Connects the scheduling logic to Home Assistant."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import date, datetime
from functools import lru_cache
import logging

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util, slugify

from .const import (
    CONF_DEFAULT_SWITCH,
    CONF_NOTIFY_TARGETS,
    CONF_PV_SENSOR,
    CONF_RAIN_SENSOR,
    CONF_RAIN_SOURCE,
    CONF_SOLAR_SOURCE,
    CONF_SWITCH,
    CONF_USE_DEFAULT,
    DEFAULT_ZONE,
    DOMAIN,
    HISTORY_INTERVAL,
    HISTORY_TAIL,
    NAME,
    SAVE_INTERVAL,
    SHUTDOWN_WAIT,
    STORAGE_VERSION,
    SUBENTRY_ZONE,
    TICK_INTERVAL,
)
from .history import Series, async_export
from .logic.engine import Engine
from .logic.models import Action, Phase, RainSource, SolarSource
from .logic.solar import HOUR, PV_BUCKET, RAIN_BUCKET, BucketLog
from .logic.status import ZoneView, snapshot
from .logic.texts import Texts, load as load_texts
from .names import default_zone_name
from .weather import (
    ENERGY_TO_KWH,
    IRRADIANCE,
    PRECIPITATION,
    RAIN_TO_MM,
    OpenMeteoProvider,
    SensorProvider,
)

_LOGGER = logging.getLogger(__name__)

# Messages about a switch that something else turned off.
SWITCH_OFF_NOTICES = ("turned_back_on", "left_off")


def _stores(hass: HomeAssistant, entry_id: str) -> tuple[Store, Store]:
    key = f"{DOMAIN}.{entry_id}"
    return (
        Store(hass, STORAGE_VERSION, key),
        Store(hass, STORAGE_VERSION, f"{key}.solar"),
    )


async def async_remove_storage(hass: HomeAssistant, entry_id: str) -> None:
    for store in _stores(hass, entry_id):
        await store.async_remove()


def _switch_state(state: State | None) -> bool | None:
    if state is None or state.state not in ("on", "off"):
        return None
    return state.state == "on"


def _error(key: str) -> HomeAssistantError:
    """An error shown in the language of the user."""
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


class Controller:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.texts: Texts  # in the language of Home Assistant
        self.default_name: str
        self.solar_source = SolarSource(entry.data[CONF_SOLAR_SOURCE])
        self.pv_sensor: str | None = entry.data.get(CONF_PV_SENSOR)
        self.rain_source = RainSource(
            entry.data.get(CONF_RAIN_SOURCE, RainSource.OPEN_METEO)
        )
        self.rain_sensor: str | None = entry.data.get(CONF_RAIN_SENSOR)
        self.notify_targets: list[str] = entry.data.get(CONF_NOTIFY_TARGETS, [])
        self.engine: Engine
        self.views: dict[str, ZoneView] = {}
        self.show_explanations = True  # on the dashboard
        self._store, self._solar_store = _stores(hass, entry.entry_id)
        self._listeners: list[Callable[[], None]] = []
        self._unsubscribe: list[Callable[[], None]] = []
        self._orphans: set[str] = set()
        self._started = False
        self._stopped = False
        self._saved_shape: dict | None = None
        self._saved_at: datetime | None = None
        self._providers: list[OpenMeteoProvider | SensorProvider] = []
        self._solar_meter: SensorProvider | None = None
        self._rain_meter: SensorProvider | None = None
        self._weather_save_pending = False

    # ----------------------------------------------------------------- setup

    async def async_load(self) -> None:
        self.texts = await self.hass.async_add_executor_job(
            load_texts, self.hass.config.language
        )
        self.default_name = default_zone_name(
            self.hass, self.entry, self.texts("default_zone")
        )
        data = await self._store.async_load() or {}
        stored = await self._solar_store.async_load() or {}
        solar_data = stored
        same_source = solar_data.get("source") == self.solar_source and (
            self.solar_source != SolarSource.PV
            or solar_data.get("pv_sensor") == self.pv_sensor
        )
        if not same_source:
            solar_data = {}
        width = PV_BUCKET if self.solar_source == SolarSource.PV else HOUR
        log = BucketLog.from_json(solar_data.get("log"), width)

        rain_data = stored.get("rain", {})
        if rain_data.get("source") != self.rain_source or (
            self.rain_source == RainSource.SENSOR
            and rain_data.get("sensor") != self.rain_sensor
        ):
            rain_data = {}
        rain_width = RAIN_BUCKET if self.rain_source == RainSource.SENSOR else HOUR
        rain = BucketLog.from_json(rain_data.get("log"), rain_width)

        @lru_cache(maxsize=2048)
        def sun(event: str, day: date) -> datetime | None:
            return get_astral_event_date(self.hass, event, day)

        self.engine = Engine(
            dt_util.get_default_time_zone(), sun, log, self.solar_source, rain
        )
        now = dt_util.utcnow()
        self.engine.load(data, now)
        self.show_explanations = data.get("show_explanations", True)
        self._sync_zones(now)

        wanted: dict[str, tuple[BucketLog, str]] = {}
        if self.solar_source == SolarSource.PV:
            self._solar_meter = SensorProvider(
                self, self.pv_sensor, solar_data.get("meter"), log,
                "solar_ok", ENERGY_TO_KWH,
            )
            self._providers.append(self._solar_meter)
        else:
            wanted[IRRADIANCE] = (log, "solar_ok")
        if self.rain_source == RainSource.SENSOR:
            self._rain_meter = SensorProvider(
                self, self.rain_sensor, rain_data.get("meter"), rain,
                "rain_ok", RAIN_TO_MM,
            )
            self._providers.append(self._rain_meter)
        else:
            wanted[PRECIPITATION] = (rain, "rain_ok")
        if wanted:
            self._providers.append(OpenMeteoProvider(self, wanted))
        self.views = snapshot(self.engine, now, self.texts)

    def _sync_zones(self, now: datetime) -> None:
        """Match the stored zones with the zones configured by the user."""
        subentries = [
            sub for sub in self.entry.subentries.values()
            if sub.subentry_type == SUBENTRY_ZONE
        ]
        # (zone id, name, switch, data of the zone setup)
        configured = [
            (sub.subentry_id, sub.title, sub.data[CONF_SWITCH], sub.data)
            for sub in subentries
        ]
        if switch := self.entry.data.get(CONF_DEFAULT_SWITCH):
            # The default zone waters its own switch, with the default settings.
            configured.insert(
                0, (DEFAULT_ZONE, self.default_name, switch, {CONF_USE_DEFAULT: True})
            )
        wanted = {zone_id for zone_id, *_ in configured}
        for zone_id in list(self.engine.zones):
            if zone_id not in wanted:
                zone = self.engine.remove_zone(zone_id, now)
                if zone.state.run or zone.state.command:
                    self._orphans.add(zone.switch)
        for order, (zone_id, name, switch, data) in enumerate(configured):
            zone = self.engine.zones.get(zone_id)
            if zone is None:
                # Its settings start as a copy of the default zone.
                self.engine.add_zone(
                    zone_id, name, switch, order, now,
                    use_default=data.get(CONF_USE_DEFAULT, False),
                )
                continue
            if zone.switch != switch:
                if zone.state.command:
                    self._orphans.add(zone.switch)
                    zone.state.command = None
                zone.switch = switch
                zone.state.error = None
            zone.name = name
            zone.order = order
        self.engine.repair_references(now)
        # A switch that is in use again must not be treated as left over.
        self._orphans -= {zone.switch for zone in self.engine.zones.values()}

    async def async_start(self, hass: HomeAssistant) -> None:
        """Begin controlling switches, once Home Assistant is fully running."""
        if self._stopped:
            return
        for switch in self._orphans:
            await self._async_switch("turn_off", switch)
        # Weather data first: it can decide whether a late run is still needed.
        for provider in self._providers:
            await provider.async_start()
        if self._stopped:
            return
        self._started = True
        by_switch = {zone.switch: zone.zone_id for zone in self.engine.zones.values()}

        @callback
        def switch_changed(event: Event) -> None:
            zone_id = by_switch[event.data["entity_id"]]
            on = _switch_state(event.data["new_state"])
            self._process(self.engine.observe(zone_id, on, dt_util.utcnow()))

        if by_switch:
            self._unsubscribe.append(
                async_track_state_change_event(hass, list(by_switch), switch_changed)
            )
        for switch, zone_id in by_switch.items():
            on = _switch_state(hass.states.get(switch))
            self._process(self.engine.observe(zone_id, on, dt_util.utcnow()))
        self._unsubscribe.append(
            async_track_time_interval(hass, self._tick, TICK_INTERVAL)
        )
        self._unsubscribe.append(
            async_track_time_interval(hass, self._export_tail, HISTORY_INTERVAL)
        )
        self.export_history(full=True)
        self._tick()

    async def async_shutdown(self) -> None:
        """Switch off, save progress and stop."""
        if self._stopped:
            return
        self._stopped = True
        while self._unsubscribe:
            self._unsubscribe.pop()()
        for provider in self._providers:
            provider.stop()

        if self._started:
            actions = self.engine.shutdown(dt_util.utcnow())
            switches = [
                self.engine.zones[a.zone_id].switch
                for a in actions if a.kind == "turn_off"
            ]
            try:
                async with asyncio.timeout(SHUTDOWN_WAIT):
                    await asyncio.gather(
                        *(self._async_switch("turn_off", s) for s in switches)
                    )
                    # Wait for the new state, so that a reload does not see "on".
                    while any(
                        _switch_state(self.hass.states.get(s)) for s in switches
                    ):
                        await asyncio.sleep(0.2)
            except TimeoutError:
                _LOGGER.warning("Some switches did not confirm they are off: %s", switches)
        await self._store.async_save(self._data())
        await self._solar_store.async_save(self._weather_data())

    # --------------------------------------------------------------- running

    @callback
    def _tick(self, _now: datetime | None = None) -> None:
        if not self._stopped:
            self._process(self.engine.tick(dt_util.utcnow()))

    @callback
    def _process(self, actions: list[Action]) -> None:
        """Carry out actions, save and refresh the entities."""
        for action in actions:
            zone = self.engine.zones[action.zone_id]
            if action.kind == "notify":
                message = self.texts(f"notify.{action.message}", zone=zone.name)
                _LOGGER.warning(message)
                notification_id = f"{DOMAIN}_{action.zone_id}"
                if action.message in SWITCH_OFF_NOTICES:
                    notification_id += "_switch_off"  # must not replace an error
                self.hass.async_create_task(self._async_deliver(message, notification_id))
            else:
                # Not eager: state changes must not re-enter this loop.
                self.hass.async_create_task(
                    self._async_switch(action.kind, zone.switch), eager_start=False
                )
        self._save_if_needed()
        self.refresh()

    async def _async_switch(self, service: str, entity_id: str) -> None:
        try:
            await self.hass.services.async_call(
                "switch", service, {"entity_id": entity_id}, blocking=True
            )
        except Exception:  # the engine notices the missing change and retries
            _LOGGER.exception("Calling switch.%s for %s failed", service, entity_id)

    async def _async_dashboard_path(self) -> str | None:
        """Where the Easy watering dashboard is, if the user has created one."""
        try:
            lovelace = self.hass.data.get("lovelace")
            for url_path, dashboard in list(getattr(lovelace, "dashboards", {}).items()):
                try:
                    config = await dashboard.async_load(False)
                except Exception:  # not stored yet, or a broken file
                    continue
                if (config.get("strategy") or {}).get("type") == "custom:easy-watering":
                    return f"/{url_path}" if url_path else "/lovelace"
        except Exception:
            _LOGGER.debug("Looking for the dashboard failed", exc_info=True)
        return None

    async def _async_deliver(self, message: str, notification_id: str) -> None:
        """Show the notification in Home Assistant and send it to the phones."""
        path = await self._async_dashboard_path()
        shown = message
        if path:
            shown = f"{message}\n\n[{self.texts('notify.open_dashboard')}]({path})"
        persistent_notification.async_create(
            self.hass, shown, title=NAME, notification_id=notification_id
        )
        # One task each: a slow phone must not delay the others.
        for target in self.notify_targets:
            self.hass.async_create_task(self._async_notify(target, message, path))

    def _legacy_service(self, entity_id: str) -> str | None:
        """The notify service of a phone, which can carry a link to open."""
        entry = er.async_get(self.hass).async_get(entity_id)
        phone = entry and entry.config_entry_id
        phone = phone and self.hass.config_entries.async_get_entry(phone)
        name = phone and phone.data.get("device_name")
        if name and self.hass.services.has_service("notify", f"mobile_app_{slugify(name)}"):
            return f"mobile_app_{slugify(name)}"
        return None

    async def _async_notify(
        self, entity_id: str, message: str, path: str | None = None
    ) -> None:
        try:
            service = self._legacy_service(entity_id) if path else None
            if service:
                # Tapping the notification opens the dashboard.
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {
                        "title": NAME,
                        "message": message,
                        "data": {"url": path, "clickAction": path},
                    },
                    blocking=True,
                )
                return
            await self.hass.services.async_call(
                "notify",
                "send_message",
                {"entity_id": entity_id, "title": NAME, "message": message},
                blocking=True,
            )
        except Exception:  # the notification in Home Assistant is already there
            _LOGGER.exception("Sending a notification to %s failed", entity_id)

    def _data(self) -> dict:
        """Everything kept in the main store."""
        return self.engine.to_dict() | {"show_explanations": self.show_explanations}

    @callback
    def _save_if_needed(self) -> None:
        """Save on every change of state, and every minute while irrigating."""
        data = self._data()
        shape = deepcopy(data)
        running = False
        for zone in shape["zones"].values():
            if run := zone["state"]["run"]:
                running = running or run["phase"] == Phase.RUNNING
                for key in ("delivered_s", "last_update", "last_water_at"):
                    run.pop(key)
        now = dt_util.utcnow()
        if shape != self._saved_shape or (
            running and (self._saved_at is None or now - self._saved_at >= SAVE_INTERVAL)
        ):
            self._saved_shape = shape
            self._saved_at = now
            self.hass.async_create_task(self._store.async_save(data))

    def _weather_data(self) -> dict:
        self._weather_save_pending = False
        solar_meter, rain_meter = self._solar_meter, self._rain_meter
        return {
            "source": self.solar_source,
            "pv_sensor": self.pv_sensor,
            "log": self.engine.solar.to_json(),
            "meter": solar_meter.meter.to_json() if solar_meter else None,
            "rain": {
                "source": self.rain_source,
                "sensor": self.rain_sensor,
                "log": self.engine.rain.to_json(),
                "meter": rain_meter.meter.to_json() if rain_meter else None,
            },
        }

    @callback
    def save_weather(self) -> None:
        """Save within a minute; repeated calls must not keep postponing it."""
        if not self._weather_save_pending:
            self._weather_save_pending = True
            self._solar_store.async_delay_save(self._weather_data, 60)

    # --------------------------------------------------------------- history

    def series(self, kind: str) -> Series:
        """Describes the "solar" or "rain" history."""
        name = self.texts(f"statistic.{kind}")
        if kind == "solar":
            pv = self.solar_source == SolarSource.PV
            return Series(
                kind, name, self.engine.solar, self.solar_source,
                self.pv_sensor if pv else None,
                "kWh" if pv else "kWh/m²", "energy" if pv else None,
            )
        own = self.rain_source == RainSource.SENSOR
        return Series(
            kind, name, self.engine.rain, self.rain_source,
            self.rain_sensor if own else None, "mm", "distance",
        )

    def today(self, kind: str) -> float:
        """Sunshine energy or rain since 00:00."""
        now = dt_util.utcnow()
        midnight = self.engine.midnight(self.engine.local_day(now))
        return self.series(kind).log.total(midnight, now)

    @callback
    def export_history(self, full: bool = False) -> None:
        if not self._started or self._stopped:
            return
        now = dt_util.utcnow()
        since = 0 if full else (now - HISTORY_TAIL).timestamp()
        for kind in ("solar", "rain"):
            async_export(self.hass, self.series(kind), since, now)

    @callback
    def _export_tail(self, _now: datetime | None = None) -> None:
        self.export_history()

    # -------------------------------------------------------------- entities

    @callback
    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    @callback
    def refresh(self) -> None:
        self.views = snapshot(self.engine, dt_util.utcnow(), self.texts)
        for listener in list(self._listeners):
            listener()

    @callback
    def set_setting(self, zone_id: str, key: str, value) -> None:
        if zone_id == DEFAULT_ZONE:
            self.engine.set_default(dt_util.utcnow(), **{key: value})
        else:
            self.engine.update_settings(zone_id, dt_util.utcnow(), **{key: value})
        self._after_change()

    @callback
    def set_offset(self, zone_id: str, key: str, value) -> None:
        self.engine.set_offset(zone_id, key, value, dt_util.utcnow())
        self._after_change()

    @callback
    def set_use_default(self, zone_id: str, on: bool) -> None:
        self.engine.set_use_default(zone_id, on, dt_util.utcnow())
        self._after_change()

    @callback
    def set_reference(self, zone_id: str, label: str) -> None:
        """Choose, by the name shown to the user, the zone to take settings from."""
        reference = next(
            (zid for zid, name in self.reference_labels(zone_id).items() if name == label),
            None,
        )
        self.engine.set_reference(zone_id, reference, dt_util.utcnow())
        self._after_change()

    def reference_labels(self, zone_id: str) -> dict[str | None, str]:
        """Zone id (None is the default zone) -> the name shown in the choice."""
        labels: dict[str | None, str] = {None: self.default_name}
        for zone in self.engine.possible_references(zone_id):
            label, number = zone.name, 1
            while label in labels.values():
                number += 1
                label = f"{zone.name} ({number})"
            labels[zone.zone_id] = label
        return labels

    @callback
    def set_show_explanations(self, show: bool) -> None:
        self.show_explanations = show
        self._save_if_needed()
        self.refresh()

    @callback
    def set_keep_on(self, on: bool) -> None:
        """Turn switches back on if something else turns them off."""
        self.engine.keep_on = on
        self._after_change()

    @callback
    def set_notify_switch_off(self, on: bool) -> None:
        self.engine.notify_switch_off = on
        self._after_change()

    @callback
    def set_pause(self, zone_id: str | None, until: datetime | None) -> None:
        """Set a pause. A zone_id of None means all zones."""
        now = dt_util.utcnow()
        if until:
            until = dt_util.as_utc(until)
        if not self._started:
            if zone_id is None:
                self.engine.global_pause_until = until
            else:
                self.engine.zones[zone_id].settings.pause_until = until
            self._after_change()
        elif zone_id is None:
            self._process(self.engine.set_global_pause(until, now))
        else:
            self._process(self.engine.set_zone_pause(zone_id, until, now))

    @callback
    def command(self, zone_id: str, name: str) -> None:
        """Run a button of a zone."""
        if not self._started or self._stopped:
            raise _error("not_ready")
        now = dt_util.utcnow()
        if name == "run_now":
            refusal, actions = self.engine.run_now(zone_id, now)
            if refusal == "paused":
                raise _error("paused")
            if refusal == "busy":
                raise _error("busy")
        else:
            actions = getattr(self.engine, name)(zone_id, now)
        self._process(actions)

    @callback
    def _after_change(self) -> None:
        if self._started and not self._stopped:
            self._tick()
        else:
            self._save_if_needed()
            self.refresh()
