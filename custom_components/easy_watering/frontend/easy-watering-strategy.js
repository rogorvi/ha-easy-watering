// Dashboard strategy for Easy watering. Uses built-in cards only.
//
// Create an empty dashboard and put this in its raw configuration editor:
//   strategy:
//     type: custom:easy-watering

const PLATFORM = "easy_watering";
const SETUP_PATH = "/config/integrations/integration/easy_watering";
const TEXTS_URL = "/easy_watering_static/i18n";
// One file for each of these in the i18n folder.
const LANGUAGES = [
  "ar", "ca", "de", "en", "es", "fr", "hi", "ja", "ru", "zh-Hans",
];

// Returns the text for a key, with {placeholders} filled in. Set before the
// dashboard is built.
let t;
// Language of the dashboard, for the names of the weekdays.
let language = "en";

const resolveLanguage = (language = "en") => {
  const wanted = language.toLowerCase();
  const find = (code) => LANGUAGES.find((item) => item.toLowerCase() === code);
  return find(wanted) || find(wanted.split("-")[0]) || "en";
};

async function loadTexts(language) {
  const read = async (code) => {
    try {
      const url = `${TEXTS_URL}/${code}.json`;
      const response = await fetch(url, { cache: "no-cache" });
      return response.ok ? (await response.json()).dashboard : {};
    } catch (error) {
      console.error(`Easy watering: no texts for ${code}`, error);
      return {};
    }
  };
  const code = resolveLanguage(language);
  const [english, own] = await Promise.all([
    read("en"),
    code === "en" ? {} : read(code),
  ]);
  const texts = { ...english, ...own };
  return (key, values = {}) =>
    (texts[key] ?? key).replace(
      /\{(\w+)\}/g,
      (match, name) => values[name] ?? match,
    );
}

function collect(hass) {
  const devices = new Map();
  for (const entry of Object.values(hass.entities)) {
    if (entry.platform !== PLATFORM || !entry.device_id) continue;
    if (!devices.has(entry.device_id)) devices.set(entry.device_id, {});
    devices.get(entry.device_id)[entry.translation_key] = entry.entity_id;
  }
  let controller = {};
  let defaults = {};
  let defaultZone = null; // set if the default zone has its own switch
  let defaultName = t("default_zone");
  const zones = [];
  for (const [deviceId, ids] of devices) {
    const device = hass.devices[deviceId] || {};
    const zone = {
      deviceId,
      name: device.name_by_user || device.name || t("zone"),
      // The irrigation switch itself, as chosen in the setup.
      switch: hass.states[ids.status]?.attributes.switch,
      id: hass.states[ids.status]?.attributes.zone_id,
      ids,
    };
    // Only the default zone has settings but no "use default" option.
    if (ids.start_mode && !ids.use_default) {
      defaults = ids;
      // Characters that would break a template or a link are dropped.
      defaultName = zone.name.replace(/[{}\[\]]/g, "");
      if (ids.status) defaultZone = { ...zone, path: "default" };
    } else if (ids.status) {
      zones.push(zone);
    } else {
      controller = { ...controller, ...ids };
    }
  }
  zones.sort((a, b) => a.name.localeCompare(b.name));
  zones.forEach((zone) => {
    zone.path = `zone-${zone.deviceId.toLowerCase()}`;
  });
  return { controller, defaults, defaultZone, defaultName, zones };
}

const row = (entity, name) => (entity ? { entity, name } : null);

const when = (entity, state, content) =>
  entity && content
    ? {
        type: "conditional",
        conditions: [{ entity, state }],
        row: content,
      }
    : null;

const entities = (title, rows) => ({
  type: "entities",
  title,
  show_header_toggle: false,
  entities: rows.filter(Boolean),
});

const heading = (text, path, badges) => ({
  type: "heading",
  heading: text,
  ...(path
    ? { tap_action: { action: "navigate", navigation_path: path } }
    : {}),
  ...(badges?.length ? { badges } : {}),
});

const ICON_HEIGHT = "28px";

const link = (name, icon, path) => ({
  type: "button",
  name,
  icon,
  icon_height: ICON_HEIGHT,
  tap_action: { action: "navigate", navigation_path: path },
});

const markdown = (content) => ({ type: "markdown", content, text_only: true });

// The green of the integration's icon (brand/icon.png): the colour of the
// dashboard's accents.
const THEME_COLOR = "#44739E";

// What a day of the history can show: icon, colour, and the text key.
const DAYS = {
  error: ["mdi:alert-circle-outline", "#9e4444"],
  watered: ["mdi:water-pump", THEME_COLOR],
  manual: ["mdi:hand-water", THEME_COLOR],
  user_skip: ["mdi:skip-next-circle-outline", THEME_COLOR],
  rain: ["mdi:weather-pouring", THEME_COLOR],
  waiting_sun: ["mdi:sun-clock-outline", THEME_COLOR],
  waiting_days: ["mdi:calendar-clock", THEME_COLOR],
  paused: ["mdi:pause-circle-outline", "#9c9d43"],
  none: ["mdi:circle-small", "#707070"],
};
const TODAY_COLOR = "#707070";

// Short names of the weekdays, Monday first.
const weekdayNames = () => {
  const format = new Intl.DateTimeFormat(language, { weekday: "short" });
  return Array.from({ length: 7 }, (_, n) =>
    format.format(new Date(2024, 0, 1 + n)).replace(/['"{}|]/g, ""),
  );
};

// The last days of a zone as one row of icons. Today is grey: it may change.
const lastDays = (ids) => {
  if (!ids.history) return null;
  const icons = Object.fromEntries(
    Object.entries(DAYS).map(([code, [icon]]) => [code, icon]),
  );
  const colors = Object.fromEntries(
    Object.entries(DAYS).map(([code, [, color]]) => [code, color]),
  );
  // <center> centres the table; it needs blank lines around it.
  return markdown(`{% set days = state_attr('${ids.history}', 'days') or [] %}
{% set names = ${JSON.stringify(weekdayNames())} %}
{% set icons = ${JSON.stringify(icons)} %}
{% set colors = ${JSON.stringify(colors)} %}
<center>

|{% for d in days %} {{ names[d.weekday] }} |{% endfor %}
|{% for d in days %}:-:|{% endfor %}
|{% for d in days %} <font color="{{ '${TODAY_COLOR}' if d.today else colors[d.code] }}"><ha-icon icon="{{ icons[d.code] }}"></ha-icon></font> |{% endfor %}

</center>`);
};

// What the icons mean.
const lastDaysHelp = () =>
  markdown(
    [
      t("help_last_days"),
      ...Object.entries(DAYS)
        .filter(([code]) => code !== "none")
        .map(
          ([code, [icon, color]]) =>
            `<font color="${color}"><ha-icon icon="${icon}"></ha-icon></font> ${t(`day_${code}`)}`,
        ),
    ].join("\n\n"),
  );

// A line without a card around it.
const note = (content) => markdown(content);

// Adds a condition to a card, keeping those it already has.
const visibleIf = (card, condition) => ({
  ...card,
  visibility: [...(card.visibility || []), condition],
});

// Returns a function for explanation cards: they follow the global switch.
const explainer = (toggle) => (card) =>
  card && toggle
    ? visibleIf(card, { condition: "state", entity: toggle, state_not: "off" })
    : card;

// The "Show explanations" switch, repeated on every page.
let explainToggle;
const toggleCard = () =>
  explainToggle &&
  entities(undefined, [row(explainToggle, t("show_explanations"))]);

const statusText = (ids) =>
  ids.status_text && markdown(`{{ states('${ids.status_text}') }}`);

// Icons of the badges, also used in the help text that explains them.
const ICONS = {
  run_now: "mdi:play",
  stop: "mdi:stop",
  skip_next: "mdi:skip-next",
  pause_until: "mdi:pause-circle-outline",
};

// Badges at the top of a zone page and on its heading in the overview. They
// only show icons and use Home Assistant's own state colours; what each one
// does is explained under the status. Skip next is the badge of "Skip next
// active" (so its colour follows on/off) and presses the Skip next button.
const pageBadges = (ids) => {
  const press = (entity) => ({
    action: "perform-action",
    perform_action: "button.press",
    target: { entity_id: entity },
  });
  const badge = (entity, icon, extra = {}) =>
    entity && {
      type: "entity",
      entity,
      icon,
      show_name: false,
      show_state: false,
      ...extra,
    };
  // The date of the pause is only shown while there is one.
  const pause = (set) => ({
    visibility: [
      set
        ? { condition: "state", entity: ids.pause_until, state_not: "unknown" }
        : { condition: "state", entity: ids.pause_until, state: "unknown" },
    ],
  });
  return [
    badge(ids.run_now, ICONS.run_now, { tap_action: press(ids.run_now) }),
    badge(ids.stop, ICONS.stop, { tap_action: press(ids.stop) }),
    ids.skip_next &&
      badge(ids.skip_next_active || ids.skip_next, ICONS.skip_next, {
        tap_action: press(ids.skip_next),
      }),
    badge(ids.pause_until, ICONS.pause_until, {
      tap_action: { action: "more-info" },
      ...pause(false),
    }),
    badge(ids.pause_until, ICONS.pause_until, {
      show_state: true,
      tap_action: { action: "more-info" },
      ...pause(true),
    }),
    badge(explainToggle, "mdi:help-circle-outline", {
        tap_action: { action: "toggle" },
      }),
  ].filter(Boolean);
};

// The same actions as bigger round badges on a zone's heading in the overview.
// A button badge has no state of its own, so the colours Home Assistant uses
// for states are set here, and the badges that depend on a state come in pairs
// of which only one is visible.
const INACTIVE = "var(--state-inactive-color)";
const ACTIVE = "var(--state-active-color)";

const headingBadges = (ids) => {
  const badge = (icon, color, tap_action, entity, test) => ({
    type: "button",
    icon,
    color,
    tap_action,
    ...(entity
      ? { visibility: [{ condition: "state", entity, ...test }] }
      : {}),
  });
  const press = (entity) => ({
    action: "perform-action",
    perform_action: "button.press",
    target: { entity_id: entity },
  });
  const pauseInfo = { action: "more-info", entity: ids.pause_until };
  const skip = ids.skip_next && press(ids.skip_next);
  const twin = ids.skip_next_active;
  const pause = ids.pause_until;
  return [
    ids.run_now && badge(ICONS.run_now, THEME_COLOR, press(ids.run_now)),
    ids.stop && badge(ICONS.stop, DAYS.error[1], press(ids.stop)),
    skip && badge(ICONS.skip_next, INACTIVE, skip, twin, { state: "off" }),
    skip && twin && badge(ICONS.skip_next, ACTIVE, skip, twin, { state: "on" }),
    pause &&
      badge(ICONS.pause_until, INACTIVE, pauseInfo, pause, { state: "unknown" }),
    pause &&
      badge(ICONS.pause_until, ACTIVE, pauseInfo, pause, { state_not: "unknown" }),
  ].filter(Boolean);
};

// Explanations. Those with conditions are templates, so only what applies is
// shown. Names of buttons and settings come from the same texts as their labels.

// The names that explanations refer to.
const names = () => ({
  run_now: t("button_run_now"),
  stop: t("button_stop"),
  skip_next: t("button_skip_next"),
  pause_until: t("row_pause_until"),
  pause_all_until: t("row_pause_all_until"),
  start_mode: t("row_start_mode"),
  start_time: t("row_start_time"),
  duration: t("row_duration"),
  end_by: t("row_end_by"),
  use_end_by: t("row_use_end_by"),
  end_next_day: t("row_end_next_day"),
  protect: t("row_protect_duration"),
  max_days: t("row_max_days"),
  run_alone: t("row_run_alone"),
  keep_on: t("row_keep_switches_on"),
  notify: t("row_notify_switch_off"),
});

const say = (key, values = {}) => t(key, { ...names(), ...values });

const paragraphs = (...parts) => parts.filter(Boolean).join("\n\n");

const withIcon = (icon, text) => `<ha-icon icon="${icon}"></ha-icon> ${text}`;

const buttonHelp = () =>
  paragraphs(
    withIcon(ICONS.run_now, say("help_buttons_run_now")),
    withIcon(ICONS.stop, say("help_buttons_stop")),
    withIcon(ICONS.skip_next, say("help_buttons_skip")),
    withIcon(ICONS.pause_until, say("help_buttons_pause_until")),
  );

const useDefault = () => t("row_use_default");

// Jinja that lists the zones taking their settings from a reference: the
// default zone (id "default") or another zone. Empty when there are none.
const followersList = (zones, referenceId) => {
  const clean = (name) => name.replace(/['"{}\\]/g, "");
  const found = zones
    .filter((zone) => zone.ids.use_default && zone.ids.reference)
    .map(
      (zone) =>
        `{% if is_state('${zone.ids.use_default}', 'on') and state_attr('${zone.ids.reference}', 'reference_id') == '${referenceId}' %}{% set ns.names = ns.names + ['${clean(zone.name)}'] %}{% endif %}`,
    )
    .join("");
  return `{% set ns = namespace(names=[]) %}${found}{% if ns.names %}${t("users")}\n{% for name in ns.names %}- {{ name }}\n{% endfor %}{% endif %}`;
};

// Jinja for a link to the reference zone this zone takes its settings from.
const referenceLink = (zone, defaultName, zones, base) => {
  const clean = (name) => name.replace(/['"{}\\\[\]]/g, "");
  const choices = [
    { id: "default", name: defaultName, url: `${base}/default` },
    ...zones
      .filter((other) => other.id && other.id !== zone.id)
      .map((other) => ({ id: other.id, name: other.name, url: `${base}/${other.path}` })),
  ];
  const cases = choices
    .map(
      (c, n) =>
        `{% ${n ? "elif" : "if"} r == '${c.id}' %}[${clean(c.name)}](${c.url})`,
    )
    .join("");
  return `{% set r = state_attr('${zone.ids.reference}', 'reference_id') %}${cases}{% endif %}`;
};

const generalHelp = (name) =>
  paragraphs(
    say("help_general_pause"),
    say("help_general_keep_on"),
    say("help_general_notify"),
    say("help_general_default", { name, use: useDefault(name) }),
  );

const startHelp = (i) =>
  markdown(`{% set mode = states('${i.start_mode}') %}
${say("help_start_mode")}
{% if mode == 'fixed' %}${say("help_start_fixed")}
{% elif mode == 'sunrise' %}${say("help_start_sunrise")}
{% elif mode == 'sunset' %}${say("help_start_sunset")}
{% elif mode == 'solar_noon' %}${say("help_start_solar_noon")}
{% elif mode == 'solar_midnight' %}${say("help_start_solar_midnight")}
{% endif %}

${say("help_start_offset")}

${say("help_start_duration")}`);

const endHelp = (i) =>
  markdown(`{% if is_state('${i.use_end_by}', 'on') %}
${say("help_end_by")}

{% if is_state('${i.protect_duration}', 'on') %}${say("help_end_protect_on")}
{% else %}${say("help_end_protect_off")}
{% endif %}
${say("help_end_manual")}
{% else %}
${say("help_end_off")}
{% endif %}`);

const spacingHelp = (i) =>
  markdown(`{% if is_state('${i.spacing_mode}', 'solar') %}
${say("help_spacing_solar")}

${say("help_spacing_max")}
{% else %}
${say("help_spacing_days")}
{% endif %}`);

// Offsets of a zone that uses the default zone: the resulting values.
const offsetValues = (i) => {
  const attribute = (entity, name) => `{{ state_attr('${entity}', '${name}') }}`;
  const line = (key, entity, name = "result", extra = {}) =>
    `- ${t(key, { value: attribute(entity, name), ...extra })}`;
  const solar = line("values_solar", i.adjust_solar_threshold, "result", {
    unit: attribute(i.adjust_solar_threshold, "unit_of_measurement"),
  });
  return markdown(`**${t("values_title")}**
${line("values_start", i.adjust_start, "start")}
${line("values_duration", i.adjust_duration)}
{% if state_attr('${i.adjust_rain_limit}', 'result') is not none %}${line("values_rain", i.adjust_rain_limit)}
{% endif %}{% if state_attr('${i.adjust_solar_threshold}', 'result') is not none %}${solar}
{% endif %}`);
};

const offsetsHelp = () =>
  markdown(paragraphs(say("help_offsets"), say("help_offsets_shown")));

// A row that is hidden while its entity has no effect.
const whenAvailable = (entity, name) =>
  entity && {
    type: "conditional",
    conditions: [{ entity, state_not: "unavailable" }],
    row: row(entity, name),
  };

const offsetCards = (i, visibility, help) =>
  i.adjust_duration
    ? [
        entities(t("card_offsets"), [
          whenAvailable(i.adjust_start, t("row_adjust_start")),
          whenAvailable(i.adjust_duration, t("row_adjust_duration")),
          whenAvailable(i.adjust_rain_limit, t("row_adjust_rain")),
          whenAvailable(i.adjust_solar_threshold, t("row_adjust_solar")),
        ]),
        offsetValues(i),
        help(offsetsHelp()),
      ].map((card) => ({ ...card, visibility: [...visibility, ...(card.visibility || [])] }))
    : [];

const HISTORY = ["solar", "rain"];

// A line of text that opens a history page, if that page exists.
const historyLink = (history, kind) => {
  const page = history.find((item) => item.kind === kind);
  return page ? `[${t(`${kind}_link`)}](${page.path})` : "";
};


// Pages with charts of the sunshine and rain data, whatever its source.
function historyPages(hass, controller, base, help) {
  return HISTORY.map((kind) => {
    const entity = controller[`${kind}_today`];
    const data = hass.states[entity]?.attributes;
    if (!data?.statistic_id) return null;
    const title = t(`${kind}_title`);
    const chart = (name, period, days) => ({
      type: "statistics-graph",
      title: name,
      entities: [{ entity: data.statistic_id, name: t(`${kind}_series`) }],
      stat_types: ["change"],
      chart_type: "bar",
      period,
      days_to_show: days,
      grid_options: { columns: "full" },
    });
    const source = t(data.source_entity ? "source_sensor" : "source_open_meteo");
    return {
      kind,
      path: `${base}/${kind}-history`,
      view: {
        title,
        path: `${kind}-history`,
        subview: true,
        type: "sections",
        max_columns: 2,
        sections: [
          [
            heading(title),
            toggleCard(),
            help(markdown(`${source} ${t("delay")}`)),
            // The credit stays when explanations are hidden.
            !data.source_entity && note(t("credit")),
            { type: "tile", entity, name: t("today"), grid_options: { columns: 12 } },
            data.source_entity && {
              type: "tile",
              entity: data.source_entity,
              grid_options: { columns: 12 },
            },
          ],
          [
            chart(t("per_day"), "day", 30),
          ],
        ].map((cards) => ({ type: "grid", cards: cards.filter(Boolean) })),
      },
    };
  }).filter(Boolean);
}

// The settings of a zone or of the default zone: two columns.
// "Run alone" is always the zone's own, so on a zone page it is outside the
// settings that are hidden while the zone follows a reference zone.
const runAloneCards = (i, help) => [
  entities(t("card_pressure"), [row(i.run_alone, t("row_run_alone"))]),
  help(markdown(say("help_alone"))),
];

function settingSections(i, history, help, visibility, withRunAlone = true) {
  const timing = [
    heading(t("heading_when")),
    entities(t("card_start"), [
      row(i.start_mode, t("row_start_mode")),
      when(i.start_mode, "fixed", row(i.start_time, t("row_start_time"))),
      row(i.start_offset, t("row_offset")),
      row(i.duration, t("row_duration")),
    ]),
    help(startHelp(i)),
    entities(t("card_end"), [
      row(i.use_end_by, t("row_use_end_by")),
      when(i.use_end_by, "on", row(i.end_by, t("row_end_by"))),
      when(i.use_end_by, "on", row(i.end_next_day, t("row_end_next_day"))),
      when(i.use_end_by, "on", row(i.protect_duration, t("row_protect_duration"))),
    ]),
    help(endHelp(i)),
  ];
  const solarLink = historyLink(history, "solar");
  const rainLink = historyLink(history, "rain");
  const spacing = [
    heading(t("heading_often")),
    entities(undefined, [
      row(i.spacing_mode, t("row_spacing")),
      when(i.spacing_mode, "days", row(i.every_n_days, t("row_every"))),
      when(i.spacing_mode, "solar", row(i.solar_threshold, t("row_solar_threshold"))),
      when(i.spacing_mode, "solar", row(i.max_days, t("row_max_days"))),
    ]),
    solarLink &&
      visibleIf(note(solarLink), {
        condition: "state",
        entity: i.spacing_mode,
        state: "solar",
      }),
    help(spacingHelp(i)),
    entities(t("card_rain"), [row(i.rain_limit, t("row_rain_limit"))]),
    rainLink && note(rainLink),
    help(markdown(say("help_rain"))),
    ...(withRunAlone ? runAloneCards(i, help) : []),
  ];
  return [timing, spacing].map((cards) => ({
    type: "grid",
    cards: cards.filter(Boolean),
    ...(visibility ? { visibility } : {}),
  }));
}

function overview(controller, zones, defaultZone, defaultName, base, help) {
  const general = {
    type: "grid",
    cards: [
      heading(t("all_zones")),
      entities(undefined, [
        row(controller.global_pause_until, t("row_pause_all_until")),
        row(controller.keep_switches_on, t("row_keep_switches_on")),
        row(controller.notify_switch_off, t("row_notify_switch_off")),
        row(controller.show_explanations, t("show_explanations")),
      ]),
      markdown(t("go_to_setup", { url: SETUP_PATH })),
      help(markdown(t("help_add_zone", { add: t("add_zone") }))),
      help(markdown(generalHelp(defaultName))),
      // The badges of the zone sections below.
      (defaultZone || zones.length) && help(markdown(buttonHelp())),
    ].filter(Boolean),
  };
  const irrigating = defaultZone ? [defaultZone, ...zones] : zones;
  const sections = irrigating.map((zone) => ({
    type: "grid",
    cards: [
      heading(zone.name, `${base}/${zone.path}`, headingBadges(zone.ids)),
      statusText(zone.ids),
      lastDays(zone.ids),
    ].filter(Boolean),
  }));
  if (!irrigating.length) {
    sections.push({
      type: "grid",
      cards: [
        markdown(t("no_zones", { url: SETUP_PATH, add: t("add_zone") })),
      ],
    });
  }
  return {
    title: t("overview"),
    path: "overview",
    type: "sections",
    sections: [general, ...sections],
  };
}

function defaultView(ids, defaultZone, defaultName, zones, history, help) {
  const users = followersList(zones, "default");
  const intro = {
    type: "grid",
    cards: [
      heading(defaultName),
      help(
        markdown(
          [
            t("help_default", { use: useDefault(defaultName) }),
            defaultZone
              ? t("help_default_switch", { name: defaultName })
              : t("help_default_no_switch", {
                  name: defaultName,
                  url: SETUP_PATH,
                }),
          ].join(" "),
        ),
      ),
      markdown(users),
    ],
  };
  return {
    title: defaultName,
    path: "default",
    type: "sections",
    badges: pageBadges(defaultZone ? ids : {}),
    sections: [
      intro,
      ...(defaultZone
        ? [{ type: "grid", cards: statusCards(defaultZone, help) }]
        : []),
      ...settingSections(ids, history, help),
    ],
  };
}

// State and controls of one irrigating zone.
function statusCards(zone, help) {
  const i = zone.ids;
  return [
    heading(t("heading_status")),
    statusText(i),
    lastDays(i),
    help(lastDaysHelp()),
    help(markdown(buttonHelp())),
    entities(undefined, [
      row(i.status, t("row_status")),
      row(i.next_start, t("row_next_start")),
      row(i.planned_end, t("row_planned_end")),
      row(i.remaining, t("row_remaining")),
      row(i.last_irrigation, t("row_last_irrigation")),
      row(i.last_delivered, t("row_last_delivered")),
      row(i.rain, t("row_rain_since")),
      // Only has a value for zones that use solar energy.
      i.solar_since && {
        type: "conditional",
        conditions: [{ entity: i.solar_since, state_not: "unknown" }],
        row: row(i.solar_since, t("row_solar_since")),
      },
    ]),
  ].filter(Boolean);
}

function zoneView(zone, defaultName, base, history, help, allZones) {
  const i = zone.ids;
  const usesDefault = (state) =>
    i.use_default && [{ condition: "state", entity: i.use_default, state }];
  const links = [historyLink(history, "solar"), historyLink(history, "rain")]
    .filter(Boolean)
    .join("\n\n");
  const source = [
    heading(t("heading_settings")),
    entities(undefined, [
      row(i.use_default, useDefault()),
      i.reference && {
        type: "conditional",
        conditions: [{ entity: i.reference, state_not: "unavailable" }],
        row: row(i.reference, t("row_reference")),
      },
    ]),
    i.use_default &&
      help({
        ...markdown(
          say("help_linked", {
            ref: referenceLink(zone, defaultName, allZones, base),
          }),
        ),
        visibility: usesDefault("on"),
      }),
    // A zone with its own settings can be the reference of others.
    i.use_default && {
      ...markdown(followersList(allZones.filter((z) => z !== zone), zone.id)),
      visibility: usesDefault("off"),
    },
    // With its own settings, these links sit next to the settings instead.
    i.use_default && links && { ...note(links), visibility: usesDefault("on") },
    ...(i.use_default
      ? offsetCards(i, usesDefault("on"), help)
      : []),
    ...runAloneCards(i, help),
  ];
  return {
    title: zone.name,
    path: zone.path,
    type: "sections",
    badges: pageBadges(i),
    sections: [
      ...[statusCards(zone, help), source].map((cards) => ({
        type: "grid",
        cards: cards.filter(Boolean),
      })),
      ...settingSections(i, history, help, usesDefault("off"), false),
    ],
  };
}

class EasyWateringDashboard extends HTMLElement {
  static noEditor = true;

  static async generate(config, hass) {
    language = hass.locale?.language || hass.language || "en";
    t = await loadTexts(language);
    const { controller, defaults, defaultZone, defaultName, zones } =
      collect(hass);
    // Navigation needs the address of the dashboard being shown.
    const base = `/${window.location.pathname.split("/")[1]}`;
    explainToggle = controller.show_explanations;
    const help = explainer(controller.show_explanations);
    const history = historyPages(hass, controller, base, help);
    return {
      title: t("title"),
      views: [
        overview(controller, zones, defaultZone, defaultName, base, help),
        defaultView(defaults, defaultZone, defaultName, zones, history, help),
        ...zones.map((zone) =>
          zoneView(zone, defaultName, base, history, help, zones),
        ),
        ...history.map((page) => page.view),
      ],
    };
  }
}

const TAG = "ll-strategy-dashboard-easy-watering";
if (!customElements.get(TAG)) {
  customElements.define(TAG, EasyWateringDashboard);
  window.customStrategies = window.customStrategies || [];
  window.customStrategies.push({
    type: "easy-watering",
    strategyType: "dashboard",
    name: "Easy watering",
    description: "Overview of all irrigation zones and a settings page per zone.",
  });
}
