<img src="custom_components/easy_watering/brand/icon.png" alt="" width="96">

# Easy watering

A simple Home Assistant integration for watering plants. It decides when each
irrigation zone runs and turns its switch on and off. Everything is set up on
screen, with no YAML.

My goal with this integration is to simulate the decisions I take when watering
my plants: how long to water, at what time of day, whether it is already time to
water again, and whether the rain has done the job.

> **Related projects.** [Smart Irrigation](https://github.com/altmenorg/HAsmartirrigation)
> and [Irrigation Unlimited](https://github.com/rgc99/irrigation_unlimited) are
> great integrations, and worth a look. The reason to build this one was to seek
> simplicity and visual configuration instead of YAML.

## Features

- Any number of irrigation zones, each driving a Home Assistant switch.
- Start at a fixed time, or relative to sunrise, sunset, solar noon or solar
  midnight.
- Optional latest end time, with the choice of what matters more: the full
  duration or the start time.
- Water every N days, or when enough sunshine has accumulated since the last
  time.
- Skip a watering after enough rain.
- A **Default zone** whose settings other zones can share, with per-zone offsets.
- Queue zones that cannot water at the same time because of water pressure.
- Pause one zone or all of them until a date and time.
- Turn a switch back on if something else turns it off while it should be
  watering.
- A status in plain words for every zone, a row of icons showing the last
  days, and a dashboard that builds itself.
- Notifications in Home Assistant and, optionally, on your phone.
- Sunshine and rain from [Open-Meteo](https://open-meteo.com/), or from your own
  sensors.

## Screenshots
### Dashboard overview

<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/01-Dashboard-overview.png" alt="Dashboard overview with all zones, their status and the last days" width="240"></td>
  </tr>
</table>

### Area configuration

<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/03-Dashboard-area_config.png" alt="A zone's page with its status and last days" width="240"></td>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/04-Dashboard-area_config.png" alt="Zone settings: when to irrigate and how often" width="240"></td>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/05-Dashboard-area_config.png" alt="Zone settings: rain limit and water pressure" width="240"></td>
  </tr>
  <tr>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/06-Dashboard-area_config.png" alt="A zone using another zone's settings, with offsets" width="240"></td>
  </tr>
</table>

### Solar and rain history

<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/09-Dashboard-solar_helper.png" alt="Solar energy history, per day for the last 30 days" width="240"></td>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/10-Dashboard-rain_helper.png" alt="Rain history, per day for the last 30 days" width="240"></td>
  </tr>
</table>

### Integration setup

<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/12-Integration-setup.png" alt="Integration setup form with the optional sensors and switch" width="240"></td>
  </tr>
</table>

## Before you rely on it

- **While Home Assistant is down, nothing can turn a switch off.** If your valve
  or controller has its own maximum run time, use it as a safety net.
- **Easy watering turns switches back on.** While a zone should be watering, it
  overrides anything else that turns the switch off, including a leak or
  dry-pump protection. If you rely on such a protection, have it also pause the
  zone, or turn **Turn switches back on** off.
- Try your setup first with the water closed, or with a test switch.

## Requirements

- Home Assistant 2026.11 or later.
- A switch entity for each irrigation zone.
- An internet connection if you use Open-Meteo for sunshine or rain.

## Installation

<!-- ha-marketplace:exclude-start -->

Easy watering is installed from the **Marketplace**, which is built into Home
Assistant 2026.11 and later as the successor of HACS.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=rogorvi&repository=ha-easy-watering&category=integration)

### Search the Marketplace

1. Go to **Settings → Marketplace**. The first time, accept the warning.
2. Search for **Easy watering** and open it.
3. Select **Install**, check the version, and confirm.
4. Restart Home Assistant if it asks you to, then continue with
   [Setup](#setup).

The button above takes you straight to step 3.

### As a custom repository

Only needed if the search does not find it:

1. Go to **Settings → Marketplace** and select **Add from link**.
2. Enter `https://github.com/rogorvi/ha-easy-watering` and select **Add**. If
   asked for the type, choose **Integration**. You may be asked to connect
   GitHub first.
3. Open the repository in the list and select **Install**.

### By hand

1. Download the latest release.
2. Copy the folder `custom_components/easy_watering` into the
   `custom_components` folder of your Home Assistant configuration.
3. Restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

## Setup

1. Go to **Settings → Devices & services → Add integration → Easy watering**.
2. Optionally, choose your solar energy sensor and your rain sensor (leave them
   empty to use Open-Meteo data), rename the Default zone, and choose a switch for
   it and the phones to notify.
3. Check the settings of the **Default zone** (30 minutes at 07:00 every day).
4. On the integration page, choose **Add irrigation zone**: name, switch, and
   whether to use the default zone settings.
5. Create the dashboard: **Settings → Dashboards → Add dashboard**, then pick
   *Easy watering* under community dashboards (scroll down to find it).

   <img src="https://raw.githubusercontent.com/rogorvi/ha-easy-watering/main/screenshots/14-Dashboard-add.png" alt="Adding the dashboard" width="240">

   If it is not listed, If it is not listed, reload the
   browser page, or create an empty dashboard and enter this in its raw
   configuration editor:

   ```yaml
   strategy:
     type: custom:easy-watering
   ```

To change the sensors, the Default zone name or switch, or the phones later, choose
**Reconfigure** on the integration page.

## Zones

### Several switches in one zone

A zone has one switch. To water with several, make a
[switch group](https://www.home-assistant.io/integrations/group): **Settings →
Devices & services → Helpers → Create helper → Group → Switch group**, then
select the group as the zone's switch. Turn **All entities** on: the group then
counts as on only while every member is on, so a single member that turns off or
fails to switch on is noticed. The integration sees only the group, so with this
option an unavailable member stops the whole zone and is reported. With it off, a
single member that turns off or fails goes unnoticed.

### Zone settings

| Setting | Default | Meaning |
|---|---|---|
| Irrigation duration | 30 min | Minutes of watering each time |
| Start mode | Fixed time | What the start is based on (below) |
| Start time | 07:00 | Only for *Fixed time* |
| Start offset | 0 min | Added to the start; -30 is half an hour earlier |
| Use end-by time | off | Sets a latest time by which scheduled watering must be over |
| End by | 10:00 | That latest time |
| End-by is on the next day | off | For a window across midnight, such as 23:00 to 05:00 |
| Protect duration | on | What gives way if the duration does not fit before end-by (below) |
| Day spacing | Every N days | How the irrigation days are chosen: by days or by solar energy |
| Irrigate every | 1 day | 1 is daily, 2 every other day |
| Solar energy threshold | 12 kWh/m² | Sunshine needed since the last irrigation. No default with a PV sensor; tune it |
| Maximum days without irrigation | 7 | Solar mode: water after this many days even if the threshold is not reached |
| Rain limit | 0 (off) | Rain, in mm, after which the day counts as irrigated (below) |
| Run alone | off | No other zone waters at the same time |
| Pause until | empty | No irrigation before this date and time |

**Start modes.** *Fixed time* uses the start time. *Sunrise* and *sunset* follow
the sun through the year. *Solar noon* is when the sun is highest. *Solar
midnight* is the middle of the night at the beginning of the day.

**Protect duration**, with a 60 minute duration, start 07:30 and end by 08:00:

- on: the full duration matters most, so watering starts at 07:00;
- off: the start matters most, so it waters from 07:30 to 08:00 only. A start at
  or after end-by is skipped.

**Run alone** is for water pressure that is too low to share. A zone with it on
waits for the others to finish, and the others wait for it. Zones with it off
may water together.

**Rain limit.** Rain is added up since the zone's last irrigation. As soon as it
reaches the limit, that day counts as the zone's last irrigation day: a scheduled
irrigation still to come that day is skipped, the day count starts from that
day, and the rain and solar energy sums start again from zero the next day. A
zone using a reference zone takes that zone's limit; any other zone uses only
its own. Run now, hand use and an irrigation in progress ignore rain (the rain is
looked at again when the irrigation ends). Only rain that has already fallen
counts, not forecasts.

**Settings that do not apply** (for example Start time with Solar noon) are
hidden on the dashboard and shown as unavailable on the device pages. While
unavailable, automations cannot change them.

### The Default zone

The **Default zone** appears when you install the integration. A zone with **Use
reference zone settings** on takes duration, start, end, frequency, rain limit and
Run alone from its **reference zone**, and follows every change. By default the
reference zone is the Default zone. Turning the option off brings back the zone's
own earlier settings, or keeps the current values if it had none.

You can rename the Default zone on its device page. Reload the dashboard page to
see the new name there; the device pages and status texts follow after Home
Assistant restarts.

#### Another zone as the reference

Choose **Take settings from** (shown while the option is on) to use any other zone
as the reference instead of the Default zone. Only zones with settings of their
own can be a reference, so there are no chains or loops: a zone that uses a
reference cannot be chosen, and a zone that other zones follow cannot start using
a reference itself until those zones are changed. If a reference zone is removed,
the zones that followed it go back to the Default zone. A zone's dashboard page
lists the zones that follow it.

By default it only provides settings. To let it water too, choose **Reconfigure**
on the integration page and select its irrigation switch (or a switch group). It
then behaves like any zone, with its own status, buttons and pause, using the
default settings. Those buttons and that pause apply to its own switch only. A switch
can belong to one zone. Removing the switch stops and removes that watering part.

Pauses are not taken from the Default zone: each zone has its own, and **Pause
all zones until** applies to every zone, whether it uses the default settings or
not.

### Offsets

A zone using a reference zone can adjust four of its settings. Each offset is added
to the reference zone's value, follows its changes, and starts at 0.

| Offset | Effect | Limits on the result |
|---|---|---|
| Start time | Minutes later (negative is earlier) than the reference zone's start, in any start mode. End-by is not shifted | The start stays on the same day |
| Duration | Minutes more or less | 1 to 720 minutes |
| Rain limit | mm more or less. Only while the reference zone has a rain limit | At least 0.5 mm: an offset cannot turn the limit off |
| Solar threshold | Energy more or less. Only while the reference zone uses solar energy and has a threshold | At least 0.1 |

Offsets are ignored while the zone uses its own settings, and kept for when it
is switched back. Turning the default settings off restores the zone's own
earlier settings; a zone that never had any keeps the values including offsets.
Changing the solar energy sensor resets the solar threshold offset.

The zone's dashboard page lists the resulting values. The start is shown as a
clock time; for the sun-based start modes it is today's time. If end-by moves or
skips that start, the line says so.

## Buttons

| Button | Effect |
|---|---|
| Run now | Water for the zone's duration, even after rain. Refused while paused |
| Stop | End the current or waiting irrigation |
| Skip next | Cancel the next scheduled irrigation. Press again to undo |

## Pausing

Set **Pause until** on a zone, or **Pause all zones until** for every zone, to
stop irrigation until that date and time. A running irrigation stops at once. If
both apply, the later one counts.

To end a pause early, set a date and time that has already passed. Ending the
pause of all zones does not change the pause of a single zone.

## Switches turned off by something else

Some devices switch themselves off after a fixed time, and a person or another
automation can turn a switch off too. Two settings for all zones, under *All
zones* on the dashboard, decide what happens. Both are on by default.

| Setting | When on |
|---|---|
| Turn switches back on | A switch that is turned off while its zone should be watering is turned on again, and the irrigation continues for the time left |
| Notify about switch-offs | You get a notification when that happens, saying whether the switch is being turned back on |

- To stop an irrigation, use **Stop** or **Pause until**. Turning the switch off
  is not enough while **Turn switches back on** is on.
- With it off, turning the switch off ends the irrigation.
- Irrigation that you started by hand at the switch ends when the switch is
  turned off, whatever the setting.
- A switch is turned back on at once, but at most once a minute. If it goes off
  again within a minute 5 times in a row, the irrigation stops with an error.
- With less than a minute left (or less than 5% of a short run), the irrigation
  counts as complete and the switch stays off.
- Nothing is turned on in a paused zone, after **Stop**, or past the end-by time.

## Dashboard

The dashboard has an overview page and one page per zone. It follows the zones you
add or remove (reload the page after a change). The overview shows each zone's
status and buttons. A zone's page has the same actions as badges at the top (icons only: Run now, Stop, Skip next, which changes colour while it is on, Pause until, and Show explanations).

Every zone has a **Last days** row (the last 7 days), on its own page and in its section of the
overview: one icon per day with the weekday under it. Today is grey until the day
is over; past days are coloured. When several things happen on one day, the
strongest is shown, in this order:

| Icon | Meaning |
| --- | --- |
| red alert circle | error |
| blue water pump | irrigated by schedule |
| blue hand and water | irrigated by hand (Run now, or the switch turned on) for at least half of the duration |
| blue skip arrow | skipped by you |
| blue pouring rain | rain limit reached: counted as an irrigation day |
| blue sun clock | waiting for enough sunshine |
| blue calendar clock | waiting for the next irrigation day |
| yellow pause circle | paused |
| small grey dot | nothing was due |

The history starts when you update to this version and keeps 10 days. It comes
from a sensor that is hidden by default (*Last days*, under the zone's device).

To add a zone, use the **Go to integration setup** link on the overview. It opens
the Easy watering setup page, where **Add irrigation zone** is. (Home Assistant
cannot open that dialog from a dashboard.) The Default zone's page is among the
dashboard's pages (the tabs at the top).

**Show explanations**, shown at the top of every page, shows or hides the
explanation texts on every page. It is on by default, is the same for all users
and devices, and is also available as the switch *Show dashboard explanations*.
Statuses, values, history links and the weather data credit stay visible.

### History charts

Links next to the solar threshold and the rain limit (**Show solar energy
history** and **Show rain history**) open charts of the data in use: per day for
30 days, from Open-Meteo or from your sensor. The
integration stores them in Home Assistant's long-term statistics, so the
*Recorder* integration must be enabled (it is by default). With your own sensor
the bar charts start when you choose it. The page also shows the sensor's own
readings for the last 30 days. For a sensor without long-term statistics, that
graph only goes back as far as Recorder keeps data (10 days unless you changed
it). New data can take a few minutes to appear. Changing the source starts a
separate history.

## Notifications

A notification appears in Home Assistant when:

- a switch does not turn on;
- a switch does not turn off;
- a switch becomes unavailable while irrigating;
- irrigation is due but the switch has been unavailable for 5 minutes;
- a switch keeps turning off, so its irrigation was stopped;
- something else turned a switch off during irrigation (this one can be turned
  off with **Notify about switch-offs**).

To receive the same messages on your phone, select it under **Phones to notify**
in the integration setup (or through **Reconfigure**). You can select more than
one. A phone is listed when the
[Home Assistant Companion app](https://companion.home-assistant.io/) is
installed on it, connected to your Home Assistant, and allowed to send
notifications. If you rename the phone's notification entity, select it again.

Tapping a notification on the phone opens your Easy watering dashboard, and the
notification in Home Assistant has a link to it. This needs the dashboard to be
created (see Setup).

## How scheduling decides

- Whether a day gets irrigation is decided at 00:00. Start times always fall
  inside that day.
- An irrigation counts when at least half of its duration was delivered. That
  includes **Run now** and turning the switch on by hand, so either one can
  replace the same day's scheduled run.
- Adding a zone or changing a setting never starts a run whose time has passed.
  Restarts and ended pauses do run late, if there is still time.
- Without an end-by time, an interrupted irrigation resumes on the same day, or
  within 60 minutes of the interruption.
- A switch turned on by hand is turned off after the zone's duration. Turning it
  off by hand ends that irrigation.
- Progress is saved every minute. On a normal restart the switches are turned off
  and irrigation resumes afterwards. After a crash, if a switch is still on, the
  time away counts as irrigation.
- Adding, changing or removing a zone reloads the integration: running zones
  switch off briefly and resume.
- If a switch does not respond, the integration tries three times, then shows an
  error and a notification. It keeps retrying to switch **off**.

## Sunshine and rain data

In the integration setup, a sensor for sunshine and a sensor for rain are
optional. They apply to all zones. For each one you leave empty, Open-Meteo is
used.

- *Open-Meteo* ([open-meteo.com](https://open-meteo.com/)) supplies sunshine and
  rain for your Home Assistant location. These are weather model estimates, not
  measurements (free for non-commercial use, CC BY 4.0). Each hour counts once it
  is over, and data is fetched every 30 minutes. The two are independent: you can
  use a rain sensor with Open-Meteo sunshine, or solar panels with Open-Meteo rain.
- *Solar energy sensor* adds up the increases of a cumulative energy sensor of your solar
  panels.
- *Rain sensor* adds up the increases of a sensor with a growing rain total
  (device class precipitation; mm, cm or in). Daily-resetting totals work. Rain
  rate sensors do not. History starts when you set it up.

## Languages

English, Spanish, Catalan, German, French, Russian, Chinese (Simplified),
Japanese, Hindi and Arabic. Other languages fall back to English.

- Setup screens, dashboard texts and state values such as *Irrigating* follow the
  language of the user.
- Entity names, status details, notifications and history names follow the system
  language of Home Assistant (**Settings → System → General**).
- The entry in the list of community dashboards is in English.

The translations other than English were written with AI and corrections from
native speakers are welcome. Each language has two files, in
`custom_components/easy_watering`: `translations/<language>.json` (setup screens
and entity names) and `i18n/<language>.json` (status texts, notifications and
dashboard). A new language also needs its code in the `LANGUAGES` list of
`frontend/easy-watering-strategy.js`.

## Development

Thinking of forking or changing it? [DEVELOPERS.md](DEVELOPERS.md) explains where
things are calculated, stored and shown, and how the code flows.

The scheduling logic is plain Python, separate from Home Assistant, and has
automated tests:

```bash
pip install pytest
python -m pytest
```

Bug reports and ideas go to the
[issue tracker](https://github.com/rogorvi/ha-easy-watering/issues).

## How AI was used

This integration was built using AI extensively. Without AI it would have been
much worse, because I'm not a great developer.

So, thanks to all the community, especially the open source one, for making a lot
of valuable knowledge available. We should force all the AI companies that used 
that free knowledge, and now make a profit out of it, to repay the community.

## Credits

- Weather data by [Open-Meteo](https://open-meteo.com/).
- The icon is "watering can" from
  [Material Design Icons](https://pictogrammers.com/library/mdi/) (Apache 2.0).

## License

[MIT](LICENSE)
