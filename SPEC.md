# Easy watering: specification

Version 1.2.0. Date: 2026-12-03. Requires Home Assistant 2026.11 or later. Domain `easy_watering`, repository `rogorvi/ha-easy-watering`, MIT license.

## 1. Goal
A simple, configurable, UI-only Home Assistant custom integration (HACS) that schedules plant irrigation per zone and drives the irrigation switches itself. It aims to simulate the decisions a person takes when watering plants.

## 2. Structure
- One integration entry holds global settings. Each irrigation zone is a config subentry with its own device and entities.
- "Zone" is used instead of "area" to avoid confusion with Home Assistant areas.

## 3. Global inputs
| Input | Notes |
|---|---|
| Pause until | datetime; a past value means not paused |
| Rain sensor | optional cumulative rain sensor (mm, cm, in); empty = Open-Meteo precipitation; applies to all zones |
| Default zone | present from installation; holds zone settings |
| Default zone irrigation switch | optional; set in the integration setup |
| Solar energy sensor | optional cumulative PV energy sensor (kWh); empty = built-in irradiance (Open-Meteo, kWh/m2) |
| Default zone name | text in the setup, prefilled with the translated "Default zone"; a rename on the device page wins until the setup name is changed |
| Show dashboard explanations | switch, on by default; kept across restarts |
| Turn switches back on | switch, on by default; see section 9 |
| Notify about switch-offs | switch, on by default; see section 9 |
| Phones to notify | optional, any number of Home Assistant Companion app notify entities; see section 9 |

## 4. Zone inputs
| Input | Default | Notes |
|---|---|---|
| Irrigation switch | required | HA switch entity; on = irrigating. Several switches: use a Home Assistant switch group with "All entities" on |
| Use default zone settings | on for new zones | takes all settings below except the switch, Run alone and pauses from its reference zone (Run alone is always the zone's own) |
| Rain limit | 0 (off) | mm |
| Offsets (start time, duration, rain limit, solar threshold) | 0 | only for zones using the default settings; see 7b |
| Duration | 30 min | required |
| Start mode | fixed, 07:00 | fixed time, sunrise, sunset, solar noon, solar midnight |
| Start offset | 0 min | positive or negative, all start modes |
| End-by | none | optional clock time, plus "ends next day" toggle |
| Protect duration | on | on: start earlier to fit. off: keep start, cut at end-by |
| Spacing mode | every N days, N = 1 | every N days or solar threshold |
| Solar threshold | required in solar mode | unit follows solar source. Suggested start for irradiance: 12 kWh/m2 (estimate to tune) |
| Max days without irrigation | 7 | solar mode only |
| Run alone | off | on: no other zone runs at the same time |
| Pause until | not paused | as global |

## 5. Scheduling rules
1. The irrigation day is the local calendar day. Eligibility is decided at 00:00.
2. Start = mode time + offset, clamped so it is not before 00:00 of that day. Solar midnight means the one that opens the day.
3. End-by is a hard stop for scheduled runs. Same day unless "ends next day" is on.
4. If start + duration > end-by: protect duration on, start = end-by - duration (not before 00:00; any shortfall is cut at end-by); off, run from start to end-by; if start >= end-by, skip and report why.
5. Late start (restart, pause ended): run whatever still fits before end-by, otherwise skip. Without end-by, run if still the same day.

### Run alone and queue
- A "run alone" zone never overlaps another zone. Zones with it off may overlap each other.
- Conflicts are ordered by planned start, then zone order.
- Protect duration on: zones may be moved earlier so all finish by end-by. Off: the waiting zone starts when the other finishes and is cut at end-by.
- A waiting zone that cannot get any time before end-by is skipped.

### Acceptance examples (duration 60 min)
| Start | End-by | Protect | Result |
|---|---|---|---|
| 13:00 | 13:30 | on | 12:30 to 13:30 |
| 13:00 | 13:30 | off | 13:00 to 13:30 |
| 14:00 | 12:00 | on | 11:00 to 12:00 |
| 14:00 | 12:00 | off | skipped |
| 23:30 | 06:00 next day | either | 23:30 to 00:30 |

Two run-alone zones, 30 min each, start 07:00, end-by 07:30, protect on: first 06:30 to 07:00, second 07:00 to 07:30.

## 6. Spacing
- Every N days: counted from the irrigation day of the last counted run. A new zone is eligible at once. Overdue zones run on the first available day.
- Solar: energy is summed from the moment the last counted irrigation finished. The day is valid only if the sum at 00:00 is >= threshold, or max days is reached.
- Max days = 7: after irrigating on a Monday, the zone is forced no later than the next Monday, unless paused.
- A run still active at 00:00 makes the new day not eligible in solar mode.
- New solar zone: summing starts when the zone is created.
- Counted run: at least 50% of the duration delivered. Otherwise counters are not reset.
- Counters continue during pauses.
- Missing solar data adds no energy; max days still applies; status shows a warning.

## 7. Pause
- Effective pause = later of global and zone pause. A pause is always a date and time; setting a past one ends it.
- Pausing stops a running irrigation. If the pause ends in time, rule 5 applies to the remainder.

## 7a. Rain
- A zone has one limit: its reference zone's if it uses a reference, otherwise only its own. 0 = off.
- Rain is summed from the start of the current cycle: the last counted irrigation, or the day after the last rain day, or zone creation.
- As soon as the sum reaches the limit (no run in progress), today counts as the zone's last irrigation day: today's scheduled run, if not yet started, is skipped (status "skipped: rain"); "every N days" and "max days" count from today; the rain and sunshine sums restart at 00:00 of the next day (rain falling later today is not counted).
- A run in progress is not stopped; the rain is looked at again when it ends. Rain does not affect Run now or hand use.
- A rain day does not use up Skip next.
- Rain during a pause counts the same way.
- History: the day shows "rain limit reached".

## 7b. Default zone and reference zones
- A zone with "Use reference zone settings" on takes its settings from its reference zone: the default zone unless "Take settings from" names another. Only a zone with settings of its own (option off) can be a reference; a zone that others follow cannot turn the option on (error naming them). A removed or no longer valid reference falls back to the default zone.
- Changes apply at once to every zone that follows the zone they were made on.
- "Run alone" is not taken from the reference zone: every zone has its own, also while it follows one. On a zone page it stays editable (and visible) with the option on.
- Turning the option on keeps the zone's own settings; turning it off restores them. A zone that never had its own keeps a copy of the current ones.
- A new zone with the option off starts with a copy of the default zone.
- With a switch, the default zone also irrigates like any zone, using the default settings, with its own status, buttons and pause. Its pause affects only itself.
- Pauses are never taken from the default zone. The all-zones pause applies to every zone, linked or not.
- A switch belongs to at most one zone.
- A linked zone may add offsets to four values: start time (added to the default start offset; end-by unchanged), duration (result 1 to 720 min), rain limit (only if the default limit is above 0; result at least 0.5 mm), solar threshold (on the default or built-in threshold; result at least 0.1).
- Offsets are ignored while unlinked and kept. A zone with no earlier own settings keeps the resulting values when unlinked. A solar source change resets the solar offset.

## 8. Restarts
- Delivered irrigation is saved every minute and on every state change. Counters, solar sums, queue and skip flags are also persisted.
- Planned shutdown or restart: switch off, save progress, resume after start.
- Unexpected stop: wait for the switch to be available. If it is still on, count the downtime as delivered. If off, count only the saved minutes.
- Resume the remaining minutes if before end-by (cut at it). Without end-by: same irrigation day, or interrupted under 60 min ago. Otherwise close the switch and record a partial run.
- Paused or nothing remaining: close the switch.

## 9. Valve failures and manual use
- Confirm the switch changed state; retry; on failure set error status and notify. Always retry switching off.
- Switched off by something else during a scheduled or Run now irrigation: with "Turn switches back on", turn it on again and continue with the time left; without it, end the irrigation. The same applies to a switch that returns from unavailable in the off state.
- Irrigation started by hand ends when the switch is turned off. Returning from unavailable follows the rule above.
- Never turned back on when paused, stopped, past end-by, or with at most 60 s (and at most 5% of the duration) left: the run then counts as complete.
- At most one turn-on per 60 s. Going off again within 60 s of being turned back on, 5 times in a row, ends the run with an error and always notifies.
- "Notify about switch-offs": notify when a switch is turned back on, or left off because that setting is off. Same channels as errors. It does not replace an error notification.
- Manual on outside a run: switched off after the zone duration. It counts as irrigation under the 50% rule. Scheduled run-alone zones wait for it.
- Errors: switch does not turn on, does not turn off, becomes unavailable while irrigating, or is unavailable for 5 minutes when irrigation is due.
- Each notification links to the Easy watering dashboard (found by its strategy; no link if none exists): a Markdown link in Home Assistant, and for phones the notify service of that phone with `url` and `clickAction` (fallback: `notify.send_message`, without a link).
- Each error creates a notification in Home Assistant and sends the same message to every selected phone (action `notify.send_message`). A phone that cannot be reached is logged and does not delay the others.

## 10. Outputs per zone
- Status (fixed values, highest priority first): error, irrigating, paused, queued, scheduled, skipped, done, waiting.
- Status text (under 255 characters): pause source, minutes left, start override, next start, finish time, solar energy still needed.
- Sensors: latest next start (the latest it can start: an earlier start is possible when solar energy reaches the threshold), planned end, time remaining, last irrigation end, last delivered minutes, solar since last cycle (solar mode only), rain since last cycle.
- Buttons: run now, stop, skip next (pressing it again cancels it). Diagnostic binary sensor: skip next active.
- Run now: ignores spacing and end-by, respects run alone, refused while paused.

## 11. Dashboard
Custom dashboard strategy shipped with the integration, built-in cards only: overview page plus one page per zone, default zone page, regenerated when zones change. Irrelevant inputs are hidden (and shown as unavailable on the device pages). Short explanations follow the chosen options. Zone pages (and the default zone page) show no irrigation switch. Their badges at the top of the view are icon-only, in Home Assistant's own state colours: Run now, Stop, Skip next, Pause until (shows its date only while one is set; opens its dialog) and Show explanations (toggle). The icons are repeated in the help text that explains the buttons. Skip next is the badge of the diagnostic binary sensor "Skip next active", so its colour follows on/off (visibility conditions and badge colours cannot read attributes); tapping it presses the Skip next button. The page body: status text, last days table, help texts, and at the end the entities card (status, latest next start, planned end, and so on). The overview has a text link "Go to integration setup" (no buttons to the setup or to the default zone page; that page is a tab). The option row is labelled "Use reference zone settings", followed by "Take settings from". A zone page lists the zones that follow it.
- Text links next to the solar threshold and the rain limit open history pages: per day (30 days) of the data in use, whatever its source. Stored as Home Assistant external statistics (needs the recorder).
- "Show explanations" is a tile on the overview and the history pages, and a badge on zone pages; it hides every explanation text. Statuses, values, history links and the Open-Meteo credit stay.
- A zone using offsets lists the resulting values. Start is a clock time (today's, for sun-based modes), noting when end-by moves or skips it.
- "Last days" (7 days): per zone, a centred markdown table (weekday names above, one mdi icon per day, in the zone's page and its overview section). Source: hidden sensor `history` with attribute `days` (date, weekday, code, today). The engine keeps `day_log` (date -> code, 10 days, saved). The strongest code of a day wins: error > watered > manual > user_skip > rain > waiting_sun > waiting_days > paused; no code shows a small dot. Watered = scheduled run with water delivered; manual = run now or switch turned on by hand, and only if it delivered at least 50% of the duration (a shorter one shows nothing). Colours: blue #44739E for all, red for error, yellow for paused, grey for today,  and nothing due. The switch tile uses the same blue. Waiting and paused days are logged from the day's eligibility, which is decided at 00:00. Today is always grey. History begins at the update.
- Adding a zone: no button; a help text on the overview points to the setup link (a dashboard cannot start the add-zone dialog).
- Every card that only shows text is a markdown card with `text_only: true` (no card background).
- The overview's general section also explains the four zone badges (same text as on the zone pages), as a hideable explanation.
- Overview section per zone: heading (opens the zone page) with Run now, Stop, Skip next and Pause until as round icon badges (button badges have no state, so the state colours are set by hand: Run now blue and Stop red as before; for the others inactive grey, active amber; Skip next and Pause until come in pairs of which one is visible; the pause shows no date there), then the status text and the last days.
- Integration icon: watering can. Entity default icon for status: mdi:watering-can.

## 12. Languages
- English, Spanish, Catalan, German, French, Russian, Chinese (Simplified), Japanese, Hindi (Devanagari), Arabic. Fallback: English; a regional variant uses its base language.
- `translations/<language>.json`: setup screens, entity names, state values and error messages (translated by Home Assistant).
- `i18n/<language>.json`: status texts, notifications, history names, device names and dashboard texts.
- Status texts, notifications, device and history names follow the system language. Dashboard texts follow the user's language. The description in the dashboard picker is English.
- Tests check that every language has the same keys and placeholders as English.

## 13. Further rules
- Adding a zone or changing a schedule setting never starts a run whose time has already passed.
- A start can't fall after 23:59 of its irrigation day, whatever the offset.
- "Run now" or hand use that reaches 50% replaces that day's scheduled run.
- Stop also cancels a run that is waiting in the queue.
- A switch that is unavailable for 5 minutes when needed raises an error and a notification.
- After an interruption, a run started by hand resumes like any other.
- Changing the solar source (adding or removing the sensor) clears solar history and thresholds.

## 14. Not included
Real solar peak start, general skip conditions other than rain, rain forecast, weather adjustment, protection while Home Assistant is down, pump or master valve, flow meter, cycle and soak, separate zone enable toggle.

## 15. Release
- Installation (README, lead with it): search in the Home Assistant Marketplace (2026.11+); custom repository ("Add from link") as fallback; by hand. The install section sits between `ha-marketplace:exclude` markers, since the Marketplace shows the README below its install button.
- HACS: repository with README, license, `hacs.json`, brand icon, description, topics and issues enabled; HACS and hassfest checks passing; a GitHub release per version.
