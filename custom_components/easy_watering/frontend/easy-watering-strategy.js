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

const heading = (text, path) => ({
  type: "heading",
  heading: text,
  ...(path
    ? { tap_action: { action: "navigate", navigation_path: path } }
    : {}),
});

const ICON_HEIGHT = "28px";

const button = (entity, name, icon) =>
  entity && {
    type: "button",
    entity,
    name,
    icon,
    icon_height: ICON_HEIGHT,
    show_state: false,
    tap_action: {
      action: "perform-action",
      perform_action: "button.press",
      target: { entity_id: entity },
    },
  };

const link = (name, icon, path) => ({
  type: "button",
  name,
  icon,
  icon_height: ICON_HEIGHT,
  tap_action: { action: "navigate", navigation_path: path },
});

// Small buttons side by side, across the width of a section.
const buttonRow = (columns, cards) => {
  const shown = cards.filter(Boolean);
  return shown.length
    ? {
        type: "grid",
        columns,
        square: false,
        cards: shown,
        grid_options: { columns: 12 },
      }
    : null;
};

const markdown = (content) => ({ type: "markdown", content });

// A line without a card around it.
const note = (content) => ({ ...markdown(content), text_only: true });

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

const statusText = (ids) =>
  ids.status_text && markdown(`{{ states('${ids.status_text}') }}`);

// State of the irrigation switch. The icon does not toggle it by accident.
const switchTile = (zone) =>
  zone.switch && {
    type: "tile",
    entity: zone.switch,
    icon_tap_action: { action: "none" },
    grid_options: { columns: 12 },
  };

// The buttons of a zone in one row.
const buttons = (ids) =>
  buttonRow(3, [
    button(ids.run_now, t("button_run_now"), "mdi:play"),
    button(ids.stop, t("button_stop"), "mdi:stop"),
    button(ids.skip_next, t("button_skip_next"), "mdi:skip-next"),
  ]);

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

const buttonHelp = () =>
  paragraphs(
    say("help_buttons_run_now"),
    say("help_buttons_stop"),
    say("help_buttons_skip"),
    say("help_buttons_pause_until"),
  );

const useDefault = (name) => t("row_use_default", { name });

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

const offsetsHelp = (name) =>
  markdown(
    paragraphs(
      say("help_offsets", { name }),
      say("help_offsets_shown", { name }),
    ),
  );

// A row that is hidden while its entity has no effect.
const whenAvailable = (entity, name) =>
  entity && {
    type: "conditional",
    conditions: [{ entity, state_not: "unavailable" }],
    row: row(entity, name),
  };

const offsetCards = (i, defaultName, visibility, help) =>
  i.adjust_duration
    ? [
        entities(t("card_offsets", { name: defaultName }), [
          whenAvailable(i.adjust_start, t("row_adjust_start")),
          whenAvailable(i.adjust_duration, t("row_adjust_duration")),
          whenAvailable(i.adjust_rain_limit, t("row_adjust_rain")),
          whenAvailable(i.adjust_solar_threshold, t("row_adjust_solar")),
        ]),
        offsetValues(i),
        help(offsetsHelp(defaultName)),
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
            chart(t("per_hour"), "hour", 3),
            // The graph shown when opening the sensor itself.
            data.source_entity && {
              type: "history-graph",
              title: t("sensor_readings"),
              entities: [{ entity: data.source_entity }],
              hours_to_show: 720,
              grid_options: { columns: "full" },
            },
          ],
        ].map((cards) => ({ type: "grid", cards: cards.filter(Boolean) })),
      },
    };
  }).filter(Boolean);
}

// The settings of a zone or of the default zone: two columns.
function settingSections(i, history, help, visibility) {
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
    entities(t("card_pressure"), [row(i.run_alone, t("row_run_alone"))]),
    help(markdown(say("help_alone"))),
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
      buttonRow(2, [
        link(defaultName, "mdi:content-copy", `${base}/default`),
        link(t("button_setup"), "mdi:cog", SETUP_PATH),
      ]),
      help(markdown(generalHelp(defaultName))),
    ].filter(Boolean),
  };
  const irrigating = defaultZone ? [defaultZone, ...zones] : zones;
  const sections = irrigating.map((zone) => ({
    type: "grid",
    cards: [
      heading(zone.name, `${base}/${zone.path}`),
      {
        type: "tile",
        entity: zone.ids.status,
        name: zone.name,
        tap_action: {
          action: "navigate",
          navigation_path: `${base}/${zone.path}`,
        },
        grid_options: { columns: 12 },
      },
      statusText(zone.ids),
      buttons(zone.ids),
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
  // Braces are removed so that a zone name cannot be read as a template.
  const users = zones
    .filter((zone) => zone.ids.use_default)
    .map(
      (zone) =>
        `{% if is_state('${zone.ids.use_default}', 'on') %}\n- ${zone.name.replace(/[{}]/g, "")}\n{% endif %}`,
    )
    .join("");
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
      markdown(`${t("users")}\n${users}`),
    ],
  };
  return {
    title: defaultName,
    path: "default",
    type: "sections",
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
    switchTile(zone),
    entities(undefined, [
      row(i.status, t("row_status")),
      row(i.next_start, t("row_next_start")),
      row(i.planned_end, t("row_planned_end")),
      row(i.remaining, t("row_remaining")),
      row(i.last_irrigation, t("row_last_irrigation")),
      row(i.last_delivered, t("row_last_delivered")),
      row(i.days_since, t("row_days_since")),
      row(i.rain, t("row_rain_since")),
      // Only has a value for zones that use solar energy.
      i.solar_needed && {
        type: "conditional",
        conditions: [{ entity: i.solar_needed, state_not: "unknown" }],
        row: row(i.solar_needed, t("row_solar_needed")),
      },
    ]),
    buttons(i),
    entities(undefined, [row(i.pause_until, t("row_pause_until"))]),
    help(markdown(buttonHelp())),
  ].filter(Boolean);
}

function zoneView(zone, defaultName, base, history, help) {
  const i = zone.ids;
  const usesDefault = (state) =>
    i.use_default && [{ condition: "state", entity: i.use_default, state }];
  const links = [historyLink(history, "solar"), historyLink(history, "rain")]
    .filter(Boolean)
    .join("\n\n");
  const source = [
    heading(t("heading_settings")),
    entities(undefined, [row(i.use_default, useDefault(defaultName))]),
    i.use_default &&
      help({
        ...markdown(
          say("help_linked", { name: defaultName, url: `${base}/default` }),
        ),
        visibility: usesDefault("on"),
      }),
    // With its own settings, these links sit next to the settings instead.
    i.use_default && links && { ...note(links), visibility: usesDefault("on") },
    ...(i.use_default
      ? offsetCards(i, defaultName, usesDefault("on"), help)
      : []),
  ];
  return {
    title: zone.name,
    path: zone.path,
    type: "sections",
    sections: [
      ...[statusCards(zone, help), source].map((cards) => ({
        type: "grid",
        cards: cards.filter(Boolean),
      })),
      ...settingSections(i, history, help, usesDefault("off")),
    ],
  };
}

class EasyWateringDashboard extends HTMLElement {
  static noEditor = true;

  static async generate(config, hass) {
    t = await loadTexts(hass.locale?.language || hass.language);
    const { controller, defaults, defaultZone, defaultName, zones } =
      collect(hass);
    // Navigation needs the address of the dashboard being shown.
    const base = `/${window.location.pathname.split("/")[1]}`;
    const help = explainer(controller.show_explanations);
    const history = historyPages(hass, controller, base, help);
    return {
      title: t("title"),
      views: [
        overview(controller, zones, defaultZone, defaultName, base, help),
        defaultView(defaults, defaultZone, defaultName, zones, history, help),
        ...zones.map((zone) => zoneView(zone, defaultName, base, history, help)),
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
