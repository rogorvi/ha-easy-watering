"""Constants for Easy watering."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "easy_watering"
NAME = "Easy watering"
VERSION = "1.2.0"

SUBENTRY_ZONE = "zone"
CONF_SOLAR_SOURCE = "solar_source"
CONF_PV_SENSOR = "pv_sensor"
CONF_DEFAULT_NAME = "default_name"
CONF_SWITCH = "switch"
CONF_USE_DEFAULT = "use_default"
CONF_RAIN_SOURCE = "rain_source"
CONF_RAIN_SENSOR = "rain_sensor"
CONF_DEFAULT_SWITCH = "default_switch"
CONF_NOTIFY_TARGETS = "notify_targets"

# Used instead of a zone id for the settings of the default zone.
DEFAULT_ZONE = "default"
GROUP_URL = "https://www.home-assistant.io/integrations/group"

TICK_INTERVAL = timedelta(seconds=5)
SAVE_INTERVAL = timedelta(seconds=60)
OPEN_METEO_INTERVAL = timedelta(minutes=30)
HISTORY_INTERVAL = timedelta(minutes=10)
HISTORY_TAIL = timedelta(days=4)  # rewritten each time; older hours do not change
SHUTDOWN_WAIT = 10  # seconds to wait for switches to report "off"

FRONTEND_URL = "/easy_watering_static/easy-watering-strategy.js"
TEXTS_URL = "/easy_watering_static/i18n"  # also used by the dashboard script
STORAGE_VERSION = 1

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DATETIME,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]
