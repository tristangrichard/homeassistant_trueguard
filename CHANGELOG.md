# Older release notes

Notes for 2.6.0 and earlier. Newer versions have theirs on
[GitHub releases](https://github.com/tristangrichard/homeassistant_trueguard/releases).

## 2.6.0
- YAML setup removed. An existing `trueguard:` block is imported into a config entry once, and a Repairs notice asks you to remove it. If the import fails (for example a wrong password), a Repairs notice says why.
- The YAML-only `report_server_codes` mapping and the old Egardia `[ACCOUNT STATUS]` report format are gone; use the SIA / Contact ID push receiver.
- All remaining Egardia code names removed (`TrueguardAlarm`, `TrueguardZoneSensor`, `TrueguardCoordinator`). Entity and device IDs are unchanged.
- `manifest.json` now lists this repository as the documentation and issue tracker, with @tristangrichard as code owner. Removed the outdated `requirements.txt`.

## 2.5.0
- Panel status sensors from the panel's own status answer: battery, tamper, radio interference, 230 V power, GSM problem, and GSM signal.
- Per-zone battery and tamper diagnostic sensors, and per-zone signal sensors (disabled by default). The attributes on the main sensors are unchanged.
- New push receiver for SIA DC-09 and Contact ID reports, adapted from MRDonnii/trueguard-mz-home-assistant (MIT). The alarm can now show **triggered**, with cause, zone, and time attributes, and every report fires a `trueguard_report` event. Replaces the threaded `depend/egardiaserver.py`; the old Egardia frame format is still understood.
- Optional account number for the receiver under **Configure**.
- DHCP discovery of Climax panels (MAC prefix `00:1D:94`). A panel set up with an IP address is followed when its address changes; device and entity IDs stay the same.
- Diagnostics download with credentials, MAC, and account redacted.

## 2.4.0
- New async panel client (`api.py`) on Home Assistant's shared `aiohttp` session, replacing the blocking `requests`-based `depend/egardiadevice.py`. The alarm state and sensor list are read at the same time on each poll.
- Network errors: reads are retried once; arm/disarm commands are never retried after a network error (the panel may already have acted). Both are retried once if the panel answers "Unauthorized", which some panels do now and then.
- A failed arm/disarm command now shows an error in Home Assistant instead of only being logged.
- New parsers (`parser.py`) with a tolerant reader for the panel's JavaScript-style answers, so commas, colons, or quotes in sensor names no longer break parsing. Answers without a declared charset are read as UTF-8, falling back to Latin-1.
- Entities are only updated when something changed: the coordinator skips unchanged polls, and each sensor only writes its state when its own data or availability changed.
- Startup reads the panel once instead of twice.
- Tests: `python -m pytest tests` runs the parser tests, including real (anonymised) SMARTHOME answers.
- Report server on/off and port can be changed under **Configure** (the integration restarts once).
- New **Reconfigure** option to change host/IP, port, panel version, and login without removing the integration. The device and entity IDs stay the same.

## 2.3.2
- Adjustable polling interval (`Configure` in the UI, or `scan_interval` in YAML). The default is now 5 seconds instead of a fixed 1 second, which cuts requests to the panel by 80%.
- Fixed the report server never reaching the alarm entity with UI setup: the callback was looked up where only YAML setup stored the server.
- Fixed report-server events updating the alarm entity from the server's own thread; they are now handed to Home Assistant's event loop.
- Report codes without a mapping no longer clear the alarm state; they trigger an immediate refresh from the panel instead (useful because the UI setup has no report-code field).
- The report server now releases its port on unload/reload, runs as a daemon thread, survives malformed frames, and no longer adds its own DEBUG log handler.
- If the panel is unreachable when Home Assistant starts, setup is retried automatically (`ConfigEntryNotReady`) instead of failing permanently.
- A rejected login (at setup or while polling) now starts Home Assistant's reauthentication flow, so you can enter new credentials without removing the integration.
- The setup form now checks the credentials and panel version before creating the entry, and has English labels and error messages (`translations/en.json`).

## 2.3.1
- Home Assistant 2026.9 compatibility: entities only attach to a device when they belong to a config entry (UI setup). YAML-configured entities no longer report `device_info`, which avoids the new "entity without config entry cannot attach a device" warning (this becomes an error in HA 2027.8).
- Fixed a leftover debug string in the report-server status fallback (`UNKNOWN Tristan` → `UNKNOWN`).
- Removed the unused `sensor.py` signal-strength platform. It was no longer loaded after 2.1.0 consolidated diagnostics into binary sensor attributes; `rssi` remains available as an attribute.

## 2.3.0
- Pass `config_entry` explicitly to `TrueguardSensorCoordinator` instead of relying on Home Assistant's deprecated `ContextVar`-based auto-detection, ahead of that behavior being removed for core integrations in HA 2026.8 (custom integrations still get a deprecation warning today, but this avoids it).
- Added a missing `custom_components/trueguard/depend/__init__.py`. Without it, `depend` was an implicit namespace package, which broke `from .depend import egardiadevice, egardiaserver` on some Home Assistant setups with `ImportError: cannot import name 'egardiadevice' from 'custom_components.trueguard.depend' (unknown location)`.

## 2.2.3
- Trimmed the empty transparent margin around the icon artwork and re-padded it to a consistent 10px (20px on the hDPI `icon@2x.png`) top/bottom margin, preserving aspect ratio, so the logo fills the icon frame properly.

## 2.2.2
- Fixed `brand/icon.png` and `brand/icon@2x.png` to have an opaque white background inside the rounded-rect logo instead of transparency, so the icon renders cleanly instead of looking washed out.
- Resized icon assets to the `256x256` / `512x512` spec used by Home Assistant's brand icon system.

## 2.2.1
- Fixed alarm state updates after manual overrides by restoring `CoordinatorEntity` subscription in `alarm_control_panel` (`async_added_to_hass` now calls `super()`).
- Reduced log noise by changing per-poll request/state lines in `egardiadevice` from info level to debug level.

## 2.2.0
- Refactored polling to use a shared coordinator refresh path for both alarm state and binary sensors.
- Reduced duplicate panel requests by fan-out from one fetched payload (`state` + `sensors`) per refresh cycle.
- Improved icon mapping resilience for siren, keypad, and remote entities using type code + type text + name matching.
- Hardened sensor state parsing for known type codes (`2`, `4`, `11`, `27`, `37`, `45`, `46`) to reduce `None` state edge cases.

## 2.1.0
- Consolidated per-sensor diagnostics into attributes on the main sensor entity (no extra battery/tamper/signal entities).
- Updated config-entry platform setup so entities are correctly owned by the integration domain.
- Improved sensor naming to use clean panel sensor names without `trueguard_` prefix.

## 2.0.1
- Added UI setup flow (`config_flow` + config entry setup paths).
- Added diagnostics for battery/tamper/signal.
- Improved SMARTHOME state parsing and sensor type handling.
- Added entity icons and better siren/door class mapping.
- Added local `brand/` assets support for newer Home Assistant branding behavior.
