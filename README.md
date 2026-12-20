# Aivi for Home Assistant

Show your Home Assistant entities in iPhone widgets and Live Activities,
through the [Aivi app](https://apps.apple.com/app/aivi/id6749237387).
Design a widget in the app, choose the entities that feed it in the Aivi
panel in Home Assistant, and it stays up to date. No YAML, no automations.

![An iPhone Lock Screen with Aivi widgets and a Live Activity, next to an iPad Home Screen filled with Aivi widgets, a switchboard of tiles among them](docs/images/devices.webp)

**You need:**

- Home Assistant 2025.4 or newer, with [HACS](https://hacs.xyz)
- The Aivi app on an iPhone (iOS 26 for widgets, iOS 18.4 for Live Activities)
- An Aivi subscription: [$2.99 a month or $23.99 a year](https://getaivi.app/#pricing),
  first week free

The integration itself is free and open source. It needs no Home Assistant
Cloud, remote access or open port.

The [guide](https://docs.getaivi.app/home-assistant/integration/) covers
setup step by step, Live Activities, buttons on your Home Screen,
troubleshooting and removal.

## Install

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=getaivi&repository=home-assistant&category=integration)

1. Open HACS (on Home Assistant 2026.11 and newer: **Settings → Marketplace**),
   search for **Aivi** and download it. The button above opens it in HACS.
2. Restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Aivi** and
   paste your API token from the Aivi app.

If Aivi does not show up in the search, add
`https://github.com/getaivi/home-assistant` as a custom repository of type
*Integration*.

Without HACS: download `aivi.zip` from the
[latest release](https://github.com/getaivi/home-assistant/releases/latest)
and unpack it into `config/custom_components/aivi/`.

## Your first widget

1. Create a widget in the Aivi app and add it to your Home Screen.
2. Open **Aivi** in the Home Assistant sidebar and select the widget.

   ![The Aivi panel listing an account's widgets and Live Activities as cards](docs/images/panel.png)

3. Choose an entity for each field. The preview shows the widget as you go.
   Save, and the widget follows those entities from then on.

   ![Setting up a Battery widget in the Aivi panel: a live preview of the widget above the form that lists its battery sensors](docs/images/editor.png)

## Custom templates

A [custom template](https://docs.getaivi.app/custom-templates/) is a widget
or Live Activity you design yourself, or add from Discover in the Aivi app
(Aivi 3.0 and newer). The integration feeds it like a built-in one:

1. Make a widget or Live Activity from the template in the Aivi app.
2. Open **Aivi** in the Home Assistant sidebar. Its card names the
   template and the version it draws; select it.
3. The form has a field for each of the template's inputs, with the
   template's own descriptions as hints. Feed each from an entity, an
   attribute, a fixed value or a template, check the preview and save.

What the form covers:

- **Every input type a template can declare:** text, numbers, yes or no,
  choices, dates and times, links, icons and formatted values. A choice
  can follow an entity too, such as an `input_select`.
- **Objects and lists, as deep as the template goes.** An object is set
  up property by property, a list item by item with **Add** up to the
  template's limit, and a list inside an item gets its own. Any of them
  can instead take its whole value as JSON from an attribute or a
  template.
- **Checked before it is sent.** Values are checked against what the
  template accepts, and a problem shows under the field it is about.
- **Buttons and toggles.** Presses on the template's actions fire the
  widget's event entity and an `aivi_action` event, with the control's
  data, and the button shows the new state.
- **New versions.** When the widget moves to another version of its
  template, the integration follows it on its own, renamed inputs
  included. If the new version needs inputs nothing feeds yet, updates
  stop and a repair asks you to open the widget in the panel, fill them in
  and save.

Suggest is not offered for custom templates. Designing and releasing
templates happens in the Aivi app and its CLI: see the
[custom templates guide](https://docs.getaivi.app/custom-templates/).

## What it does

- **A form for every template, with a live preview.** Status, Progress,
  Gauge, Countdown, List, Battery, Budget, Trend, Prices, Energy,
  Showcase, Switchboard and Remote widgets, and Progress, Monitor and
  Remote Live Activities, and the [custom templates](#custom-templates)
  you make or add from Discover. Colors, icons and formatting are
  optional.
- **Starts from what Home Assistant already knows.** A Trend draws its line
  from recorded history, Prices reads your price sensor's timeline (Nord
  Pool, ENTSO-e, Octopus Energy and the like), Energy starts wired like
  your Energy dashboard, and a Budget starts in your currency.
- **Buttons and switches on your Home Screen and Lock Screen.** A
  Switchboard turns lights, switches, locks, garage doors, thermostats,
  scenes and scripts into tiles. A Remote puts a few buttons next to a
  picture and a reading, such as a car's lock and climate, as a widget or
  as a Live Activity. Pressing one acts in Home Assistant and the button
  shows the new state. Each widget or Live Activity with buttons also has
  an event entity to automate on, and presses appear in the logbook.
- **Any value.** A field can follow an entity's state, one of its
  attributes, a fixed value or a template. A color can change with a
  reading, such as red below 20, orange up to 50 and green above.
- **Suggest.** With an AI model set up for Home Assistant's AI Task, a
  plain sentence becomes a filled-in form that you can preview, adjust and
  undo. Nothing is saved until you save it.
- **Watch it from Home Assistant.** Each account has a Subscription
  sensor (with when it ends) and a Health sensor that reports a problem
  when a widget stops updating, so an automation can tell you. The panel's Log
  page lists every push to Aivi and every press, with what was sent and
  any error. It starts over when Home Assistant restarts, unless you
  choose to keep it.
- **Your language.** The integration follows your Home Assistant language:
  English, German, French, Spanish, Italian, Polish, Brazilian Portuguese,
  Japanese and Simplified Chinese.
  [Corrections and new languages are welcome](CONTRIBUTING.md#translating).

## What leaves Home Assistant

Only the content of the widgets and Live Activities you set up: the values,
labels, icons and colors you chose, and an ID for each button or tile. It
is sent to Aivi's API, which delivers it to your devices. Presses come back
over a connection Home Assistant opens itself.

Suggest sends your request and the names of your entities to the AI model
you configured in Home Assistant, not to Aivi. Diagnostics downloads have
the API token removed.

## Help

- Setup and troubleshooting: the [guide](https://docs.getaivi.app/home-assistant/integration/)
- A bug in the integration or its panel: [open an issue](https://github.com/getaivi/home-assistant/issues)
- The app, your account or subscription: [Aivi support](https://docs.getaivi.app/support/)

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
This project is not affiliated with Home Assistant or Nabu Casa. iPhone,
iOS and SF Symbols are trademarks of Apple Inc.
