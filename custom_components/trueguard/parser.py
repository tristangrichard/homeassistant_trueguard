"""Parsers for the Trueguard / Climax panel's /action/ responses.

The panel answers with JavaScript-style objects wrapped in a comment, for
example::

    /*-secure-
    {	senrows : [{no : 1, type : "Door Contact", name : "Hall", cond : ""}]}
    */

Keys are unquoted, so the text is not valid JSON. ``loads_panel_json`` turns
it into JSON with a small tokenizer that only touches text outside strings,
so commas, colons, or quotes inside sensor names are left alone.

This module has no Home Assistant imports so it can be tested on its own.
"""
from __future__ import annotations

import json
import re
from typing import Any

DEVICE_SMART_HOME = "SMARTHOME"
SUPPORTED_VERSIONS = ("WV-1716", "GATE-01", "GATE-02", "GATE-03", DEVICE_SMART_HOME)

# Versions that use the older sensor list (sensorListGet) and condition codes.
LEGACY_VERSIONS = ("WV-1716", "GATE-01", "GATE-02")
# Versions that report sensor state through the numeric "st" field.
MODERN_VERSIONS = ("GATE-03", DEVICE_SMART_HOME)

# These lists, SUPPORTED_VERSIONS, and GATE03_STATES_MAPPING are modified from
# pythonegardia (MIT), see THIRD_PARTY_NOTICES.
SENSOR_TYPES_TO_IGNORE = ("Remote Controller", "Remote Keypad", "Keypad")
# A wrong password is answered with HTTP 200 and plain text, for example
# "Adgang nægtet: Forkert password!".
UNAUTHORIZED_MESSAGES = ("Unauthorized", "Access Denied", "Forkert password")
# The panel sometimes answers a request with a plain-text session error,
# "Adgang nægtet: Sessionen er udløbet!", and has then done nothing. Asking
# again works. ("Adgang nægtet" alone also starts the wrong-password answer.)
SESSION_EXPIRED_MESSAGES = ("Sessionen er udløbet", "Session expired")

GATE03_STATES_MAPPING = {
    "FULL ARM": "ARM",
    "HOME ARM 1": "HOME",
    "HOME ARM 2": "HOME",
    "HOME ARM 3": "HOME",
    "DISARM": "DISARM",
}
SMARTHOME_STATES_MAPPING = {
    "FRAKOBLET": "DISARM",
    "DELTILKOBLING 1": "HOME",
    "DELTILKOBLING 2": "NIGHT",
    "DELTILKOBLING 3": "CUSTOM",
    "FULDSIKRING": "ARM",
    # English firmware; partial arm 1 and other texts are in MODE_PREFIXES.
    "HOME ARM 2": "NIGHT",
    "HOME ARM 3": "CUSTOM",
    # French firmware. The numbered texts have not been seen on a panel yet.
    "ARRÊT": "DISARM",
    "MARCHE PARTIELLE": "HOME",
    "MARCHE PARTIELLE 1": "HOME",
    "MARCHE PARTIELLE 2": "NIGHT",
    "MARCHE PARTIELLE 3": "CUSTOM",
    "MARCHE TOTALE": "ARM",
}
# Fallbacks by prefix for mode texts that vary between firmware versions,
# for example "Deltilkoblet 2" or "Fuldtilkoblet".
MODE_PREFIXES = (
    ("FRAKOBL", "DISARM"),
    ("DISARM", "DISARM"),
    ("DELTILKOBLING 2", "NIGHT"),
    ("DELTILKOBLET 2", "NIGHT"),
    ("DELTILKOBLING 3", "CUSTOM"),
    ("DELTILKOBLET 3", "CUSTOM"),
    ("DELTILKOBL", "HOME"),
    ("HOME ARM", "HOME"),
    ("FULDSIKR", "ARM"),
    ("FULDTILKOBL", "ARM"),
    ("FULL ARM", "ARM"),
)
# Words in a mode text that mean the panel is in alarm or counting down.
# They win over MODE_PREFIXES: "Deltilkobling alarm" is an alarm.
MODE_WORDS = (
    ("ALARM", "TRIGGERED"),
    ("UDLØST", "TRIGGERED"),
    ("TILKOBLER", "ARMING"),
    ("UDGANG", "ARMING"),
    ("INDGANG", "PENDING"),
)


def map_mode(mapping: dict[str, str], status: str) -> str:
    """Map a panel mode text to a mode in alarm_control_panel.STATES.

    Returns UNKNOWN if the text is not recognised.
    """
    if status in mapping:
        return mapping[status]
    for word, mode in MODE_WORDS:
        if word in status:
            return mode
    for prefix, mode in MODE_PREFIXES:
        if status.startswith(prefix):
            return mode
    return "UNKNOWN"

# panelCondPost "mode" values per command and version.
ARM_AWAY_MODE = {"WV-1716": 0, "GATE-01": 0, "GATE-02": 0, "GATE-03": 1, DEVICE_SMART_HOME: 1}
ARM_HOME_MODE = {"WV-1716": 1, "GATE-01": 1, "GATE-02": 1, "GATE-03": 2, DEVICE_SMART_HOME: 2}
DISARM_MODE = {"WV-1716": 2, "GATE-01": 4, "GATE-02": 4, "GATE-03": 0, DEVICE_SMART_HOME: 0}
# Partial arm 2 and 3 ("Deltilkobling 2" / "3"), tested on a SMARTHOME panel only.
ARM_NIGHT_MODE = {DEVICE_SMART_HOME: 3}
ARM_CUSTOM_BYPASS_MODE = {DEVICE_SMART_HOME: 4}

# Sensor type codes.
TYPE_REMOTE = 2
TYPE_DOOR = 4
TYPE_INFRARED = 9  # motion detector without a camera
TYPE_SMOKE = 11
TYPE_MOTION = 27
TYPE_KEYPAD = 37
TYPE_SIREN = 45
TYPE_SIREN_2 = 46

_TYPE_TEXT_TO_CODE = {
    "door contact": TYPE_DOOR,
    "dørkontakt": TYPE_DOOR,
    "smoke alarm": TYPE_SMOKE,
    "røg alarm": TYPE_SMOKE,
    "pir kamera": TYPE_MOTION,
    "pir camera": TYPE_MOTION,
    "ir": TYPE_MOTION,
    "ir camera": TYPE_MOTION,
    "keypad": TYPE_KEYPAD,
    "tastatur": TYPE_KEYPAD,
    "remote keypad": TYPE_KEYPAD,
    "remote": TYPE_REMOTE,
    "remote controller": TYPE_REMOTE,
    "fjernbetjening": TYPE_REMOTE,
    "sirene": TYPE_SIREN,
    "siren": TYPE_SIREN,
}


class TrueguardError(Exception):
    """Base error for panel communication."""


class UnauthorizedError(TrueguardError):
    """The panel rejected the login."""


class VersionError(TrueguardError):
    """The configured panel version does not match the panel."""


class PanelParseError(TrueguardError):
    """The panel answered with something that could not be understood."""


class SessionExpiredError(TrueguardError):
    """The panel answered with a session error and did not act on the request."""


class CommandRejectedError(TrueguardError):
    """The panel answered an arm or disarm command with a failure result."""


def is_session_expired(text: str) -> bool:
    """Return True if the panel's answer is a session error."""
    return any(msg in text for msg in SESSION_EXPIRED_MESSAGES)


def is_unauthorized(text: str) -> bool:
    """Return True if the panel's answer is a login rejection."""
    return any(msg in text for msg in UNAUTHORIZED_MESSAGES)


# --- Tolerant JSON ---------------------------------------------------------

_IDENT_START = re.compile(r"[A-Za-z_$]")
_IDENT = re.compile(r"[A-Za-z0-9_$]*")
_BARE_VALUES = {"true": "true", "false": "false", "null": "null", "undefined": "null"}


def _strip_wrapper(text: str) -> str:
    text = text.strip()
    if text.startswith("/*-secure-"):
        text = text[len("/*-secure-"):]
    elif text.startswith("/*"):
        text = text[2:]
    text = text.rstrip()
    if text.endswith("*/"):
        text = text[:-2]
    return text.strip()


def _read_string(text: str, i: int) -> tuple[str, int]:
    """Read a quoted string starting at text[i]; return it as JSON and the end index."""
    quote = text[i]
    j = i + 1
    chars: list[str] = []
    while j < len(text):
        c = text[j]
        if c == "\\" and j + 1 < len(text):
            nxt = text[j + 1]
            if quote == "'" and nxt == "'":
                chars.append("'")
            else:
                chars.append(c + nxt)
            j += 2
            continue
        if c == quote:
            break
        if c == '"':  # only possible inside a single-quoted string
            chars.append('\\"')
        else:
            chars.append(c)
        j += 1
    return '"' + "".join(chars) + '"', j + 1


def _to_json(text: str) -> str:
    """Quote bare keys, normalise strings, and drop trailing commas."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            token, i = _read_string(text, i)
            out.append(token)
            continue
        if _IDENT_START.match(c):
            m = _IDENT.match(text, i + 1)
            word = c + m.group(0)
            i = m.end()
            k = i
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] == ":":
                out.append(json.dumps(word))
            else:
                out.append(_BARE_VALUES.get(word, word))
            continue
        if c in "}]":
            # Remove a trailing comma before a closing bracket.
            k = len(out) - 1
            while k >= 0 and out[k].isspace():
                k -= 1
            if k >= 0 and out[k] == ",":
                del out[k]
        out.append(c)
        i += 1
    return "".join(out)


def loads_panel_json(text: str) -> Any:
    """Parse the panel's JavaScript-style answer into Python objects."""
    try:
        return json.loads(_to_json(_strip_wrapper(text)), strict=False)
    except (ValueError, IndexError) as err:
        raise PanelParseError(f"Could not parse panel answer: {err}") from err


def find_key(data: Any, key: str) -> Any:
    """Return the first value for key anywhere in nested dicts and lists."""
    if isinstance(data, dict):
        if key in data:
            return data[key]
        values = data.values()
    elif isinstance(data, list):
        values = data
    else:
        return None
    for value in values:
        found = find_key(value, key)
        if found is not None:
            return found
    return None


# --- panelCondGet ------------------------------------------------------------

def _state_key(version: str) -> str:
    return "mode_st" if version == "WV-1716" else "mode_a1"


def parse_panel_state(text: str, version: str) -> str:
    """Return the alarm mode (ARM, HOME, DISARM, ...) from a panelCondGet answer."""
    return parse_panel_status(text, version)[0]


def parse_panel_status(text: str, version: str) -> tuple[str, dict[str, Any]]:
    """Return the alarm mode and the panel's status values from panelCondGet.

    The status values are the flat "updates" block, for example
    {"battery_ok": "1", "tamper_ok": "1", "sig_gsm": "9", ...}.
    """
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    key = _state_key(version)
    raw: Any = None
    panel: dict[str, Any] = {}
    try:
        data = loads_panel_json(text)
    except PanelParseError:
        data = None
    if data is not None:
        raw = find_key(data, key)
        updates = find_key(data, "updates")
        if isinstance(updates, dict):
            panel = {
                k: v for k, v in updates.items() if not isinstance(v, (dict, list))
            }
    if raw is None:
        # Fall back to a direct search if the object could not be parsed.
        match = re.search(rf'"?{key}"?\s*:\s*"([^"]*)"', text)
        if match is None:
            raise PanelParseError(f"No {key} in panel state answer")
        raw = match.group(1)

    return _mode(raw, version), panel


def _mode(raw: Any, version: str) -> str:
    """Map a mode text from the panel to an alarm mode."""
    status = str(raw).strip().upper()
    if version == "GATE-03":
        return map_mode(GATE03_STATES_MAPPING, status)
    if version == DEVICE_SMART_HOME:
        return map_mode(SMARTHOME_STATES_MAPPING, status)
    return status


def second_area_mode(
    panel: dict[str, Any], sensors: dict[Any, dict[str, Any]], version: str
) -> str | None:
    """Return area 2's alarm mode, or None when area 2 is not in use.

    Panels report mode_a2 even when only area 1 is used, so a device in area 2
    is what shows that it is. Only SMARTHOME panels are known to take commands
    for area 2.
    """
    if version != DEVICE_SMART_HOME or panel.get("mode_a2") is None:
        return None
    if not any(_as_int(sensor.get("area")) == 2 for sensor in sensors.values()):
        return None
    return _mode(panel["mode_a2"], version)


def flag_ok(value: Any) -> bool | None:
    """Read a panel "_ok" flag: "1" means normal, "0" means a problem."""
    if value is None or str(value).strip() == "":
        return None
    return str(value).strip() == "1"


_SIGNAL_NUMBER = re.compile(r"(-?\d+)\s*$")


def signal_level(value: Any) -> int | None:
    """Read a signal value such as "Stærk, 7", "God, 5", or "9" as a number."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = _SIGNAL_NUMBER.search(str(value).strip())
    return int(match.group(1)) if match else None


# --- deviceListGet / sensorListGet -------------------------------------------

def sensor_list_action(version: str) -> str:
    """Return the /action/ name that lists sensors for this version."""
    return "sensorListGet" if version in ("WV-1716", "GATE-01") else "deviceListGet"


def parse_sensor_list(text: str, version: str) -> dict[Any, dict[str, Any]]:
    """Return the panel's sensors keyed by id, without SENSOR_TYPES_TO_IGNORE."""
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    if "is not defined" in text:
        raise VersionError(
            "Unable to communicate with the device. "
            "Did you configure your version correctly?"
        )
    rows = find_key(loads_panel_json(text), "senrows")
    if not isinstance(rows, list):
        raise PanelParseError("No senrows in panel sensor answer")

    type_field = "type_f" if version == "GATE-03" else "type"
    sensors: dict[Any, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get(type_field) in SENSOR_TYPES_TO_IGNORE:
            continue
        sensor = dict(row)
        if version in ("WV-1716", "GATE-01"):
            sensor["id"] = sensor.pop("no", None)
        elif version in MODERN_VERSIONS:
            # GATE-03 reports the readable type in type_f; use it as "type".
            sensor["type"] = sensor.pop(type_field, None)
        if sensor.get("id") is None:
            continue
        sensors[sensor["id"]] = sensor
    return sensors


# --- Sensor state --------------------------------------------------------------

def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def sensor_type_code(sensor: dict[str, Any]) -> int | None:
    """Return the numeric type code, derived from the type text if needed."""
    raw_type = sensor.get("type")
    code = _as_int(raw_type)
    if code is not None:
        return code
    if isinstance(raw_type, str):
        code = _TYPE_TEXT_TO_CODE.get(raw_type.strip().lower())
        if code is not None:
            return code
    type_name = str(sensor.get("type_f", "")).strip().lower()
    return _TYPE_TEXT_TO_CODE.get(type_name) if type_name else None


def has_open_state(sensor: dict[str, Any]) -> bool:
    """Return False for remotes and keypads, which are never open or triggered."""
    return sensor_type_code(sensor) not in (TYPE_REMOTE, TYPE_KEYPAD)


def sensor_is_on(sensor: dict[str, Any] | None, version: str) -> bool | None:
    """Return whether a sensor is open/triggered, or None if unknown."""
    if sensor is None:
        return None

    status = str(sensor.get("status", "")).upper()
    cond = str(sensor.get("cond", ""))
    st_value = _as_int(sensor.get("st"))
    sensor_type = sensor_type_code(sensor)

    if sensor_type == TYPE_DOOR:
        if status in ("DOOR OPEN", "LÅS OP", "OPEN", "DC OUVERT") or st_value == 3:
            return True
        if status in ("DOOR CLOSE", "LÅS", "CLOSED", "DC FERMÉ") or st_value == 2:
            return False
        if st_value is not None:
            return st_value > 0
        return len(cond.strip()) > 0

    if sensor_type == TYPE_SMOKE:
        if st_value is not None:
            return st_value > 0
        return any(k in status for k in ("SMOKE", "RØG", "ALARM", "FIRE"))

    if sensor_type in (TYPE_MOTION, TYPE_INFRARED):
        # On modern panels cond is a fault text such as "En panne" when cond_ok
        # is "0". Legacy panels report motion in cond.
        fault = version in MODERN_VERSIONS and flag_ok(sensor.get("cond_ok")) is False
        if sensor_type == TYPE_MOTION and cond.strip() and not fault:
            return True
        if st_value is not None:
            return st_value > 0
        return any(k in status for k in ("MOTION", "TRIGGER", "ALARM"))

    if sensor_type in (TYPE_REMOTE, TYPE_KEYPAD, TYPE_SIREN, TYPE_SIREN_2):
        return st_value > 0 if st_value is not None else False

    if version in LEGACY_VERSIONS:
        return len(cond) > 0

    if st_value is not None:
        return st_value > 0
    return None


# --- reportEventListGet ---------------------------------------------------------

# The report list's "new_event" column to a Contact ID qualifier.
_REPORT_QUALIFIERS = {
    "trigger": "1",
    "ok": "3",
    "restore": "3",
    # French firmware.
    "déclenchement": "1",
    "rétablissement": "3",
}


def parse_report_list(text: str) -> list[dict[str, Any]]:
    """Return the panel's report list (Contact ID events), newest first.

    Each row is {"uid", "qualifier", "code", "area", "zone", "device_id",
    "message", "time", "status"}. "zone" is the panel's "Zone / user" column. The uid grows with every report, so it shows which rows
    are new; the time comes from the panel clock and can be wrong.
    """
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    rows = find_key(loads_panel_json(text), "rptrows")
    if not isinstance(rows, list):
        raise PanelParseError("No rptrows in panel report list answer")
    reports = []
    for row in rows:
        if not isinstance(row, dict) or (uid := _as_int(row.get("uid"))) is None:
            continue
        code = str(row.get("cid_event") or "").strip()
        reports.append(
            {
                "uid": uid,
                "qualifier": _REPORT_QUALIFIERS.get(
                    str(row.get("new_event") or "").strip().casefold(), ""
                ),
                "code": code.zfill(3) if code.isdigit() else code,
                "area": _as_int(row.get("area")),
                "zone": _as_int(row.get("zone_user")),
                "device_id": str(row.get("device_id") or "").strip(),
                "message": str(row.get("message") or "").strip(),
                "time": str(row.get("time") or ""),
                "status": str(row.get("status") or ""),
            }
        )
    reports.sort(key=lambda report: report["uid"], reverse=True)
    return reports


# Report list statuses that mean the report is still being sent.
_PENDING_STATUS_WORDS = ("vent", "pending", "wait")
# ... that mean the panel only logged it and sent it nowhere, for example the
# French "Reçue (Pas de Transmission)". It says nothing about delivery.
_NOT_SENT_STATUS_WORDS = ("pas de transmission",)
# ... and that mean it could not be delivered, for example "Fejlede" or "Echec".
_FAILED_STATUS_WORDS = ("fejl", "fail", "error", "ingen forbindelse", "echec", "échec")


def report_delivery(reports: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return whether the newest finished report could be delivered.

    reports is parse_report_list's answer, newest first. Returns None when no
    row has a delivery status, for example on a panel that reports nowhere.
    """
    for report in reports:
        status = report["status"].strip()
        text = status.casefold()
        if not text or any(
            word in text for word in _PENDING_STATUS_WORDS + _NOT_SENT_STATUS_WORDS
        ):
            continue
        return {
            "failed": any(word in text for word in _FAILED_STATUS_WORDS),
            "status": status,
            "message": report["message"],
            "code": report["code"],
            "time": report["time"],
        }
    return None


# --- areaGet and panelFaultGet ---------------------------------------------------

def parse_area_settings(text: str) -> dict[str, Any]:
    """Return an area's settings from areaGet, for example
    {"entry_time1_1": 30, "exit_time_1": 30, "alarm_len": 180, ...}.
    """
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    form = find_key(loads_panel_json(text), "areaform")
    if not isinstance(form, dict):
        raise PanelParseError("No areaform in panel area answer")
    return form


def siren_seconds(area: dict[str, Any]) -> int | None:
    """The siren time from an area's settings, in seconds; None if not set.

    "alarm_len" is assumed to be seconds: a SMARTHOME panel answers 180.
    """
    value = _as_int(area.get("alarm_len"))
    return value if value and value > 0 else None


def parse_fault_list(text: str) -> list[dict[str, Any]]:
    """Return the panel's active faults from panelFaultGet.

    Each row is {"id", "reason", "clear"}; an empty list means no faults.
    """
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    rows = find_key(loads_panel_json(text), "faultrows")
    if not isinstance(rows, list):
        raise PanelParseError("No faultrows in panel fault answer")
    return [
        {
            "id": row.get("id"),
            "reason": str(row.get("reason") or "").strip(),
            "clear": row.get("clear"),
        }
        for row in rows
        if isinstance(row, dict)
    ]


def zone_bypassed(sensor: dict[str, Any]) -> bool:
    """Whether a zone is bypassed with the panel's Bypass button (temp_bypass)."""
    return str(sensor.get("temp_bypass") or "0").strip() not in ("", "0")


# --- panelCondPost --------------------------------------------------------------

def parse_command_result(text: str) -> str:
    """Return the panel's result value from a panelCondPost answer."""
    if is_unauthorized(text):
        raise UnauthorizedError("The panel rejected the login")
    try:
        result = find_key(loads_panel_json(text), "result")
    except PanelParseError:
        result = None
    if result is None:
        match = re.search(r'"?result"?\s*:\s*"?([^,}"\s]*)', text)
        result = match.group(1) if match else ""
    return str(result)


def parse_command_message(text: str) -> str:
    """Return the panel's explanation from a panelCondPost answer, if any.

    For example "Kunne ikke skifte tilstand : Område1Zone4(Stue) DC åbnet".
    """
    try:
        message = find_key(loads_panel_json(text), "message")
    except PanelParseError:
        return ""
    return str(message).strip() if message else ""


def command_rejected(result: str) -> bool:
    """Return True for a failure result: zero or negative.

    A SMARTHOME panel answers 1 when it accepts a command and 0 when it refuses,
    for example to arm with an open door. No result at all is not treated as a
    failure, because not every firmware has been seen.
    """
    value = _as_int(result)
    return value is not None and value <= 0
