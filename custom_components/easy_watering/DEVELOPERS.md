# Easy watering: guide for developers and forks

This guide tells you where things are calculated, stored and shown, and how the
code flows, so you can change or fork the integration with confidence. Read
`SPEC.md` for *what* the integration does (the rules, with examples); this file
is about *where* and *how*.

- [Big picture](#big-picture)
- [Folder map](#folder-map)
- [Core ideas](#core-ideas)
- [The code flow](#the-code-flow)
- [Where each thing is calculated](#where-each-thing-is-calculated)
- [Where data is stored](#where-data-is-stored)
- [How things are shown](#how-things-are-shown)
- [Texts and languages](#texts-and-languages)
- [Common changes: where to edit](#common-changes-where-to-edit)
- [Tests and checks](#tests-and-checks)
- [Release checklist](#release-checklist)
- [Traps](#traps)

## Big picture

Two layers:

1. **`logic/`: a plain Python package, no Home Assistant imports.** It decides
   when to start and stop each zone. Everything is a function of "the stored
   state plus the current time". It is tested without Home Assistant.
2. **The Home Assistant layer (everything else in `custom_components/easy_watering/`).**
   It reads switches and sensors, calls the logic, carries out the actions the
   logic returns (turn a switch on or off, notify), saves the state, and exposes
   entities and a dashboard.

The logic never touches Home Assistant. It receives events (`observe`, `tick`,
setting changes) and returns `Action` objects. The host does the real work.

```
 HA switch states ─┐                     ┌─► turn_on / turn_off / notify actions
 5 s timer ────────┼─► Controller ─► Engine (logic/) ─┤
 entity changes ───┘        │                     └─► state (Zone, ZoneState, Run)
                            ├─► snapshot() → ZoneView → sensors / status text
                            ├─► Store (JSON on disk)
                            └─► weather providers → BucketLog (rain, sunshine)
```

## Folder map

```
custom_components/easy_watering/
  __init__.py          setup/unload of the config entry, static files, cleanup of old entities
  const.py             domain, VERSION, config keys, intervals, platform list
  config_flow.py       the setup screen, reconfigure, and the zone subentry flow
  controller.py        one per config entry: owns the Engine, timers, storage, notifications
  entity.py            base entity classes, SettingEntity, add_zone_entities()
  sensor.py number.py select.py switch.py time.py datetime.py button.py binary_sensor.py
                       the entity platforms; thin wrappers around the controller/engine
  weather.py           Open-Meteo and sensor providers that fill the rain/sunshine history
  history.py           exports the history as Home Assistant statistics (for the charts)
  names.py             the (renameable) name of the Default zone
  icons.json           icons per entity key
  manifest.json        version, requirements (keep in step with const.VERSION)
  translations/*.json  Home Assistant's own translations (entity names, setup screens, errors)
  i18n/*.json          the integration's own texts (status texts, notifications, dashboard)
  frontend/easy-watering-strategy.js   the dashboard (a custom strategy)
  logic/
    models.py          dataclasses: ZoneSettings, Zone, ZoneState, Run, Action, enums, to_json/from_json
    engine.py          the scheduler: all decisions
    planner.py         places runs on a timeline (run alone, end-by, protect duration)
    solar.py           BucketLog (hourly sums), CumulativeMeter (turns a growing sensor into amounts)
    status.py          ZoneView and snapshot(): builds the status and its text for each zone
    texts.py           loads i18n/*.json
tests/                 pytest; sim.py is a small simulated world
SPEC.md                the rules
README.md              for users
```

## Core ideas

- **Zone vs area.** The user-facing word is "zone". A zone is a config *subentry*
  of the single integration entry. The **Default zone** is not a subentry. Its
  settings are `Engine.default` (a `ZoneSettings`). If the user gives it a
  switch it also exists as a normal zone with id `DEFAULT_ZONE` (`"default"`).
- **Irrigation day** = the local calendar day (`Engine.local_day`). Eligibility
  (every N days, enough sunshine) is decided as of 00:00 of that day.
- **Schedule vs run.** A `Schedule` (engine.py) is the *plan* for one zone on one
  day (nominal start, desired start after "protect duration", deadline,
  duration). A `Run` (models.py) is an irrigation that has started or is queued.
  `RunKind.SCHEDULED` comes from a schedule, `RunKind.MANUAL` is anything started
  by the user (button or switch turned on by hand).
- **`ZoneState.handled`** maps an ISO day to what happened to that day's
  scheduled run (`started`, `completed`, `rain`, `user_skip`, `paused`, `missed`,
  `already_passed`, ...). `pending()` ignores handled days, so every schedule is
  looked at once.
- **Cycle.** Sunshine and rain are summed from `cycle_start` (the end of the
  last counted irrigation, or the start of the day after a rain day, or zone
  creation). A *counted* irrigation delivered at least 50% of its duration.
- **Reference zones.** A zone with `use_default=True` takes `INHERITED` settings
  (models.py) from its reference: `Zone.reference` is `None` (the Default zone)
  or the id of another zone that has its own settings (`use_default=False`).
  Offsets (`Zone.offsets`) are added on top. `Engine.reference_settings()`,
  `from_default()`, `update_settings()` (propagates to followers),
  `set_reference()`, `repair_references()` hold the logic. Only standalone zones
  can be references, so there are no chains or loops.
- **Time.** The engine takes `now` as an argument everywhere (always UTC
  `datetime`). Never call `datetime.now()` inside `logic/`. Tests rely on this.

## The code flow

### Startup

1. `async_setup_entry` (`__init__.py`) creates a `Controller`, calls
   `async_load()`, stores it in `entry.runtime_data`, removes obsolete entities
   (`_async_remove_unused_entities`), then forwards the platforms.
2. `Controller.async_load()` loads the texts, the stored state (`Store`), the
   rain and sunshine history, builds the `Engine`, calls `engine.load()` and
   `_sync_zones()` (matches stored zones with the subentries; new zones are
   added with `add_zone`, removed ones with `remove_zone`; references are
   repaired).
3. When Home Assistant has fully started, `Controller.async_start()` switches
   off leftover switches, starts the weather providers, subscribes to switch
   state changes, calls `engine.observe()` for every switch, and starts the 5 s
   timer.

### Every 5 seconds

`Controller._tick` → `Engine.tick(now)` → the list of actions → `_process`.
`tick` runs, in this order:

1. For each zone: `_supervise` (progress of a running irrigation, completion,
   pauses, unavailable switch, restarts), `_check_command` (retry/confirm
   commands), `_expire` (mark days whose chance has passed), `_log_days` (history).
2. `_apply_rain`: rain limit reached → today counts as irrigated.
3. `_start_due`: ask `requests()` which zones want to start, let
   `planner.plan()` order them (run alone, end-by), start those whose time has
   come.
4. `_watch_unavailable`: error when a needed switch stays unavailable.

### A switch changes state

HA state change → `Controller` listener → `Engine.observe(zone_id, on, now)`.
That is how the engine learns that the switch really turned on or off, that
something else turned it off (`_switched_off`, `_turn_back_on`, `_leave_off`),
or that the user turned it on by hand (`_manual_on`).

### An action is carried out

`Controller._process(actions)`: `turn_on`/`turn_off` become service calls
(`_async_switch`), `notify` becomes a persistent notification plus a message to
the chosen phones (`_async_deliver`, `_async_notify`). It then saves if needed and
calls `refresh()`, which recomputes every `ZoneView` (`snapshot`) and tells the
entities to update.

### A setting changes

Entity (`number`, `select`, `switch`, `time`) → `Controller.set_setting` /
`set_offset` / `set_use_default` / `set_reference` → `Engine.update_settings` /
`set_default` / … → `_after_change` (save + refresh). Settings that change the
schedule go through `_suppress_passed` so that a run whose time has already
passed is never started late by the change itself.

### Shutdown and restart

`Controller.async_shutdown` → `Engine.shutdown`: switches off, progress saved.
After a restart, `Engine.load` puts running zones in `Phase.RECOVERING` and
`_recover` decides whether to resume (see SPEC section 8).

## Where each thing is calculated

| What | Where |
|---|---|
| Start time of a day (mode, offset, clamp) | `Engine._mode_time`, `Engine.schedule` |
| Protect duration / end-by | `Engine.schedule` |
| Queue, "run alone", moving earlier | `logic/planner.py` (`plan`), called from `Engine._start_due` and `requests` |
| Eligibility: every N days, solar threshold, max days | `Engine.eligible`, `forced_day` |
| Solar/rain sums | `BucketLog.total` (`logic/solar.py`), `Engine.rain_since`, `cycle_start` |
| Rain limit rule | `Engine._apply_rain`, `rain_blocks`, `rain_limit` |
| Pause (global or per zone) | `Engine.pause_end`, `_apply_pause` |
| Counted irrigation, last-run info | `Engine._finalize` |
| Switch turned off by something else | `Engine._switched_off`, `_turn_back_on`, `_leave_off` |
| Restart recovery | `Engine.load`, `_recover` |
| Settings inherited from a reference zone | `Engine.reference_settings`, `from_default`, `update_settings` |
| Last-days history | `Engine._log`, `_log_days` (priority list `DAY_CODES`), hooks in `_finalize`, `_apply_rain`, `_start_due` |
| Status (state value and sentence) | `logic/status.py` (`_view`, `snapshot`) |
| "Next start" prediction | `logic/status.py` (`upcoming`, `start_text`) |
| Sunshine/rain from Open-Meteo | `weather.py` (`OpenMeteoProvider`) |
| Sunshine/rain from a sensor | `weather.py` (`SensorProvider`) and `CumulativeMeter` |
| Statistics for the charts | `history.py` (`async_export`) |

## Where data is stored

| Data | Storage | Notes |
|---|---|---|
| Global settings (solar/rain source, sensors, phones, default zone name and switch) | the config entry (`entry.data`) | set in `config_flow.py` |
| Zones (name, switch, whether to use the Default zone) | config subentries | created by `ZoneSubentryFlow` |
| Everything the engine knows: default settings, zone settings, offsets, reference, state, runs, history log, pause | `Store` key `easy_watering.<entry_id>` | `Engine.to_dict()` / `load()`; written at most every 60 s and on changes (`_save_if_needed`) |
| Sunshine and rain history | `Store` key `easy_watering.<entry_id>.solar` | `BucketLog.to_json()`; also the source data of the chart statistics |
| "Show explanations", "Turn switches back on", "Notify about switch-offs" | inside the main Store (`Controller._data`) | the switches in `switch.py` read and write the controller |
| Chart data | Home Assistant long-term statistics (external statistics) | `history.py` |

`to_json` / `from_json` (models.py) serialise the dataclasses generically. To add
a persisted field to `ZoneSettings`, `ZoneState`, `Zone` or `Run`, just add the
field **with a default value**: older stored data loads (missing keys use the
default) and unknown keys are ignored. No migration is needed for that.
`STORAGE_VERSION` only changes for structural changes you migrate by hand.

## How things are shown

- **Entities.** Each platform file defines what a zone exposes. `entity.py` has
  `IrrigationEntity` (device, unique id `<owner>_<key>`, listener to the
  controller) and `SettingEntity` (a setting that is unavailable when it has no
  effect). Per-zone entities are added with `add_zone_entities`, one set under
  each zone subentry. The status sensor is `sensor.py` (`SENSORS`), fed by
  `ZoneView`. A hidden sensor, `HistorySensor`, carries the last-days list.
- **Entity names** come from `translations/<lang>.json` under `entity.<platform>.<key>.name`,
  and icons from `icons.json`. Adding an entity means adding both.
- **Status text.** `logic/status.py` builds a `ZoneView` per zone every refresh;
  sentences come from `i18n/<lang>.json` (`status.*`).
- **Notifications.** Messages are keys under `notify.*` in the i18n files.
  Delivery is `Controller._async_deliver` (persistent notification plus phones).
- **Dashboard.** `frontend/easy-watering-strategy.js` is a *dashboard strategy*:
  Home Assistant runs it in the browser and it returns a full dashboard
  configuration. It finds the integration's entities by `translation_key`
  (`collect()`), then builds pages: `overview()`, `defaultView()`, `zoneView()`
  per zone, and history pages. It uses only built-in cards. Dynamic text uses
  markdown cards with Jinja (`state_attr(...)`). Because markdown strips most
  HTML, the last-days icons use `<font color>` around `<ha-icon>`.
  The strategy loads its texts from `/easy_watering_static/i18n/<lang>.json`
  (see `TEXTS_URL`); `help()` hides explanation cards when the "Show
  explanations" switch is off.
- **Reference zones on the dashboard.** The select `reference` carries the
  attribute `reference_id` (`"default"` or a zone id). The status sensor carries
  `zone_id`. The strategy uses both to build links and "zones using it" lists.

## Texts and languages

Two separate sets, both in 10 languages (en, es, ca, de, fr, ru, zh-Hans, ja, hi, ar):

- `translations/<lang>.json`: Home Assistant reads these (entity names, state
  names, setup screens, exceptions). The structure follows Home Assistant's rules.
  English is the source.
- `i18n/<lang>.json`: read by `logic/texts.py` (status, notifications, formats) and
  by the dashboard JS (`dashboard.*`). Many `dashboard.row_*` texts are copied from
  the entity names by the build step.

`tests/test_translations.py` checks that every language has the same keys and
placeholders as English and that status sentences fit in 255 characters. When you
add or change a text, change English first, then every other language file.
Keep placeholders such as `{name}` unchanged.

(The maintainer generated these files with a private script from short
key=value lists; you do not need it. Edit the JSON files directly.)

## Common changes: where to edit

**Add a per-zone setting** (for example a "minimum rain delay"):
1. `models.py`: add the field to `ZoneSettings` (with default). Add its name to
   `INHERITED` if it can be taken from a reference zone.
2. `engine.py`: use it in the decision; if it changes the schedule add it to
   `_SCHEDULE_FIELDS`.
3. The entity: add a row in `NUMBERS` (`number.py`) or similar; add the name to
   `translations/*.json`.
4. `frontend/easy-watering-strategy.js`: add a row in `settingSections` (and
   `ids` come from the translation key).
5. Tests in `tests/`, `README.md`, `SPEC.md`.

**Add a sensor to each zone:** a `ZoneSensorDescription` in `sensor.py`, a field
in `ZoneView` (`status.py`) filled in `_view`, the name in `translations`, an
icon in `icons.json`, a row in `statusCards` (JS).

**Change a status sentence:** the key in `status.py` and the text in every
`i18n/*.json`.

**Add a notification:** an `Action("notify", zone_id, key)` from the engine, the
text under `notify.<key>` in every i18n file.

**Add a language:** add `translations/<code>.json` and `i18n/<code>.json` copied
from English, translate, add the code to the README; tests pick it up by
the folder content.

**Add an icon state in the last-days row:** `DAY_CODES` (engine.py, strongest
first), the hook that calls `_log`, the `DAYS` table in the JS (icon, colour),
a `dashboard.day_<code>` text in every language.

## Tests and checks

```
python3 -m pytest -q -p no:cacheprovider
ruff check --select F,E9,B custom_components tests
```

- `tests/sim.py` has `World`: an engine plus simulated switches and a clock.
  `world.add("lawn", duration_min=30, ...)` adds a zone, `world.run_to("08:00")`
  advances time in steps (30 s by default; use `step=300` for long spans),
  `world.times("lawn")` lists the on/off times, `world.view("lawn")` is the status.
  Use `world.flip(...)` to simulate something else turning a switch on or off.
- Most behaviour is tested in `test_engine.py` and the files next to it (rain,
  pause, default zone, switched off, restarts, last days, reference zones).
- The tests do not run Home Assistant. Entity, config flow and dashboard code is
  checked by running it against small stand-ins for Home Assistant (the maintainer
  keeps those outside the repository), and finally by hand in a real instance.
  If you change the Home Assistant layer, test it in a real instance.
- Python 3.13, Home Assistant 2026.11 or later. Keep `logic/` free of
  Home Assistant imports.

## Release checklist

1. Change `VERSION` in `const.py` and `version` in `manifest.json` (same number).
2. Update `README.md` and `SPEC.md` (version and date at the top of SPEC).
3. Run the tests and ruff.
4. Create a GitHub release tagged `vX.Y.Z` (HACS installs releases).

## Traps

- **Do not import names such as `datetime` or `time` as module names inside the
  package**: platform files called `datetime.py` and `time.py` would shadow them.
- **Files use UTF-8.** Always pass `encoding="utf-8"` when reading or writing
  text files (Windows defaults differ).
- **Unique ids are permanent.** Renaming an entity key creates a new entity and
  leaves the old one behind. Add the old suffix to `OBSOLETE_SENSORS`
  (`__init__.py`) or remove it another way.
- **Hidden-by-default sensors** (`_attr_entity_registry_visible_default = False`)
  still work in dashboards; the strategy finds them by `translation_key`.
- **Engine time**: the engine only works with the `now` it is given. Do not use
  the system clock inside `logic/`.
- **Browser cache.** The dashboard script is registered with `?v=<VERSION>-<hash of
  the file>` (`__init__.py`), so a changed script is always fetched again. The
  texts in `i18n/` are fetched with `cache: "no-cache"`.
- **Reload.** Changing zones or global settings reloads the config entry; the
  engine state is saved and restored, and a running irrigation resumes
  (see SPEC section 8).
- **Status text length.** Home Assistant limits a state to 255 characters; the
  translations test enforces this for every language.
