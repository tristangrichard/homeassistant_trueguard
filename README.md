# Trueguard Home Assistant Integration

Custom integration for connecting Climax-based alarm panels, such as Trueguard, to Home Assistant.
Other brands sell the same panels under their own name, see
[Supported panels](#supported-panels). If something does not work on yours,
[tell us what the panel answers](#reporting-a-problem-or-a-new-panel).

It started as a fork of Home Assistant's Egardia integration and has since been
rewritten; the small parts that remain are listed in
[THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES).

## What's included
- Alarm control panel entity: arm away, arm home, disarm, and on SMARTHOME
  panels arm night and arm custom bypass. Partial arm 1, 2, and 3
  (`Deltilkobling 1` / `2` / `3`) show as **armed home**, **armed night**, and
  **armed custom bypass**.
- A second alarm control panel, **area 2**, on SMARTHOME panels with at least one
  device in area 2.
- The alarm's `changed_by` attribute shows who armed or disarmed when the panel
  reports it: a remote's name, or the user's number, such as `User 1`. User
  names are not read, because the panel only gives them together with the
  users' PIN codes. It is empty when the panel does not report who did it.
- Binary sensors for door, motion, smoke and related device types.
- Per-sensor health/diagnostic values as attributes on the main sensor entity,
  such as `battery_ok` and `tamper_ok`. They are not kept in Home Assistant's
  history. Signal strength is not an attribute: it changed on almost every
  poll, and each change wrote a new state to the history. Use the zone's
  **signal** sensor instead.
- Per-zone **battery**, **tamper**, and **fault** diagnostic sensors (on =
  problem; fault is the panel's "Tilstand" column), and a per-zone **signal**
  sensor (disabled by default; enable it per zone).
- Panel status sensors when the panel reports them: **Panel battery**,
  **Panel tamper**, **Radio interference**, **230 V power**, **GSM problem**,
  and **GSM signal**.
- **Faults** sensor (on = problem) with the panel's own list of active faults
  in its `faults` attribute, read at the same times as the report list.
- Per-zone **bypass** switch, like the panel's Bypass button: on leaves the
  zone out when the panel is armed. Disabled by default; enable it for the
  zones you want to bypass from Home Assistant.
- **Reporting** sensor (on = problem) when the panel has a report list: on
  when the panel could not deliver its newest report to TrueConnect, a
  monitoring centre, or Home Assistant. The attributes show the report and the
  panel's delivery status.
- Alarms from the panel's report list, also without the push receiver (see
  below).
- Optional push receiver: the panel reports alarms, arming, and faults to Home
  Assistant as they happen (SIA DC-09 / Contact ID). The alarm shows
  **triggered** with the cause, zone, and time, and every report fires a
  `trueguard_report` event.
- Discovery of Climax-based panels on the network (DHCP), and following the
  panel when its IP address changes.
- Diagnostics download with credentials, MAC, and account redacted.
- State-aware icons for alarm and sensor entities.
- Device registry linking so entities appear under the integration device overview.
- Config Flow support (UI setup in Home Assistant).
- Local integration branding assets via `custom_components/trueguard/brand/`.

## Installation
[![Open your Home Assistant instance and open this repository.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tristangrichard&repository=homeassistant_trueguard&category=integration)

Trueguard is in the HACS / Marketplace catalog, so there is no need to add it
as a custom repository. The button above opens it in HACS or the Marketplace.

### Home Assistant 2026.11 or newer: Marketplace
HACS is built into Home Assistant as **Settings -> Marketplace**.

1. Use the button above, or search for **Trueguard** in the Marketplace.
2. Download **Trueguard** and restart Home Assistant.

If you already installed Trueguard with HACS, there is nothing to do: it moves
to the Marketplace when you upgrade and keeps getting updates.

### Home Assistant 2026.10 or older: HACS
1. Use the button above, or search for **Trueguard** in HACS.
2. Download **Trueguard** and restart Home Assistant.

### Manual
Copy `custom_components/trueguard` to `/config/custom_components/` and restart
Home Assistant.

## Setup
### Preferred: UI setup
1. Go to `Settings -> Devices & Services`.
2. Click `Add Integration`.
3. Search for `Trueguard`.
4. Fill in host, port, username, password, and panel version.

### Changing settings after setup
`Settings -> Devices & Services -> Trueguard`:

- **Configure**
  - **Polling interval** (1–3600 seconds, default 5). Each poll makes two
    requests to the panel (alarm state and sensor list). A shorter interval
    updates sensors faster but puts more load on the panel's small web server;
    raise it if the panel starts timing out. Applied from the next poll,
    without a restart.
  - **Receive reports from the panel** and **Report server port**. Changing
    these restarts the integration once.
- **Reconfigure** (in the integration's ⋮ menu): change the panel's host/IP,
  port, panel version, username, or password. The new details are checked
  against the panel before they are saved. The device and all entity IDs stay
  the same, so automations and dashboards keep working.
- If the panel rejects the saved password, Home Assistant asks you to sign in
  again.

### Alarms from the panel's report list
The integration also reads the panel's report list (**Rapport hændelser**,
the Contact ID events the panel reports), so alarms show up without push
reports. It is read once a minute, and at once whenever the alarm mode, a
zone, or a panel fault changes (not on signal strength changes). Each new row is handled like a pushed report (see below), except
arm and disarm rows, which only set `changed_by`: the polled mode already
shows the rest. Rows already in the
list when Home Assistant starts are not handled, so an alarm that happened
while Home Assistant was off does not show. A panel without a report list is
asked again once a minute and otherwise works as before.

### Push reports from the panel
Push reports arrive at once instead of on the next poll. The panel's own alarm reporting (the feature it uses for TrueConnect
or a monitoring centre) can also send every alarm, arm/disarm, and fault
report straight to Home Assistant.

1. In Home Assistant: **Configure**, turn on **Receive reports from the
   panel**, keep port `52010` (or pick another free port), and optionally enter
   an account number.
2. On the panel, under **Rapport indst.**, pick a **free** row and set it to

   ```
   ip://1234@HOME-ASSISTANT-IP:52010/CID_SIA
   ```

   where `1234` is the account number. Then save.
3. The panel only reports arming and disarming where that is turned on. For the
   keypad, tick **Til/frakoblings rapport** for the user under **Bruger kode**.
   For a remote, tick **Regel rapport** in the remote's own settings. Set
   **Hændelser** for the Home Assistant row to **Alle hændelser**. Other rows,
   such as a monitoring centre's, may then get these reports too.
4. To test it, listen for `trueguard_report` in Home Assistant under
   **Tools -> Events** (**Developer Tools** before 2026.8), then arm and disarm
   from the keypad or a remote. An event with `format` `ADM-CID`, `SIA-DCS`, or
   `CID` was pushed by the panel. `LIST` means it was read from the report list,
   which can happen first even when push works, so try again if you only see
   that. The panel's own **Test** button does not work on every panel.

Never change a row that is already in use (for example the TrueConnect row or
a monitoring centre): that would stop their alarms. `/SIA` and `/CID` also
work; encrypted reporting (`/SES`) is not supported. Only connections from
the panel's own IP address are accepted, and the traffic is not encrypted, so
keep the panel and Home Assistant on a trusted network. In Docker, publish the
port or use host networking.

How reports affect the alarm entity:
- **Burglary** alarms show **triggered** until the panel is armed or disarmed
  again.
- **Fire, water, panic, and other 24-hour alarms** show **triggered** until the
  zone restores.
- A reported alarm clears after the panel's siren time at the latest (the
  alarm's `siren_time` attribute, in seconds, read from the panel's area
  settings once an hour), or after one hour if the panel does not tell. It survives a restart
  of Home Assistant, unless the panel was armed or disarmed in the meantime.
- **Duress**, **silent panic**, and **panel tamper** only fire the event,
  never show triggered.
- **Arm/disarm reports** update the alarm at once.
- Every report also makes the integration read the panel straight away.
- A report only affects the alarm of its own area.
- The same report pushed twice within 2 seconds is handled once.

Every report, pushed or read from the report list, fires a `trueguard_report`
event with `format` (`LIST` for the report list), `account`, `cid`,
`qualifier`, `code`, `description`, `sia_code`, `group`, `zone`, and
`zone_name`. In arm and disarm reports by a user (codes 401, 407, 441, and
456), `zone` is the user's number, so `zone_name` is empty unless the panel
names the device. A pushed partial arm (441 and 456) can also come from a
remote: if there is a remote in the zone with that number, it is taken to be
the remote. A report that is both pushed and in the list is fired once, from
whichever arrives first, so do not limit an automation to one `format`. For example:

```yaml
trigger:
  - trigger: event
    event_type: trueguard_report
    event_data:
      cid: "1111"   # smoke alarm
```

### YAML setup (removed)
YAML setup was removed in 2.6.0. If your `configuration.yaml` still has a
`trueguard:` block, it is imported into the UI setup once (host, login, panel
version, polling interval, and report server settings are kept), and Home
Assistant shows a notice under **Settings -> Repairs** asking you to remove the
block. `report_server_codes` is no longer used: the push receiver understands
the panel's SIA / Contact ID reports by itself.

## Supported panels
Choose the panel version during setup:

| Version | Panels | Status |
| --- | --- | --- |
| `SMARTHOME` | Trueguard, and other Climax panels with the same web interface | In use on a Danish Trueguard panel and a French Climax-based panel |
| `WV-1716`, `GATE-01`, `GATE-02`, `GATE-03` | Egardia / Woonveilig | Based on Home Assistant's Egardia integration, not tested by us |

- Some `GATE-02` panels run the `GATE-03` software. If the alarm state does not
  update with `GATE-02`, try `GATE-03`.
- Other Climax-based panels may work if they have the same local web interface.
  Try `SMARTHOME` first, and please report how it goes.
- The panel answers in its own language. Danish, English, and the French texts
  reported so far are known; others need to be added.

## Reporting a problem or a new panel
Reports from other panels and languages are very welcome: French support came
from one. [Open an issue](https://github.com/tristangrichard/homeassistant_trueguard/issues)
with as much of this as you can:

1. **Versions:** the integration, Home Assistant, the panel version you chose,
   and the panel's brand, model, and language.
2. **What is wrong:** what Home Assistant shows, and what the panel shows.
3. **Log lines** from `custom_components.trueguard`. A mode the integration
   does not know is logged once as "reports a mode that is not recognised".
4. **Diagnostics:** `Settings -> Devices & Services -> Trueguard -> ⋮ ->
   Download diagnostics`. This has the alarm mode and all sensors.
5. **The panel's own answers**, if the setup fails or something is missing.
   Open these in a browser and sign in with the panel's login:

   | Address | Shows |
   | --- | --- |
   | `http://PANEL-IP/action/panelCondGet` | Alarm mode and panel status |
   | `http://PANEL-IP/action/deviceListGet` | Sensors (`sensorListGet` on `WV-1716` and `GATE-01`) |
   | `http://PANEL-IP/action/panelFaultGet` | Active faults |

   For the report list, sign in to the panel's own page, open the browser
   console (F12), and run this. It only reads the list:

   ```js
   fetch('/action/reportEventListGet', {method: 'POST', body: new URLSearchParams({max_count: '50'})}).then(r => r.text()).then(console.log)
   ```

Most useful are the exact texts, in the panel's language, for:

- each alarm mode: disarmed, fully armed, and every partial arm
- a door that is open, and the same door closed
- a motion detector while it sees motion
- the `new_event`, `cid_event`, `message`, and `status` values in the report list

There is no need to set off an alarm for this.

**Issues are public, so remove private details first:** zone and user names,
device IDs (`RF:...`, `ZB:...`), IP addresses, account numbers, and the dates and
times of arming and alarms. The diagnostics file hides your login, MAC address,
and account number, but not the rest. Never post your password.

## Release notes
See [GitHub releases](https://github.com/tristangrichard/homeassistant_trueguard/releases)
for what changed in each version, and [CHANGELOG.md](CHANGELOG.md) for 2.6.0 and
earlier.

## License
MIT, see [LICENSE](LICENSE). Parts from other projects are listed in
[THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES).

## HACS notes
- Repository includes `hacs.json` and is in the default HACS / Marketplace catalog.
- For release detection, keep `custom_components/trueguard/manifest.json` `version` aligned with git tags.
