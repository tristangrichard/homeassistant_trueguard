"""Tests for custom_components/trueguard/parser.py.

parser.py has no Home Assistant imports, so it is loaded straight from its
file and these tests run with plain pytest:

    python -m pytest tests
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).parents[1] / "custom_components" / "trueguard" / "parser.py"
_spec = importlib.util.spec_from_file_location("trueguard_parser", _PATH)
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)


# Older panels (WV-1716, GATE-01, GATE-02) use unquoted keys.
LEGACY_STATE = (
    '/*-secure-\n{\tupdates : {mode_a1 : "%s", mode_a2 : "Disarm", '
    'battery_ok : "1"}, result : 1}\n*/'
)
WV1716_STATE = '/*-secure-\n{\tupdates : {mode_st : "%s", battery_ok : "1"}, result : 1}\n*/'
# GATE-03 and SMARTHOME quote their keys.
MODERN_STATE = '/*-secure-\n{\t"updates" : {"mode_a1" : "%s", "mode_a2" : "Disarm"}, "result" : 1}\n*/'

LEGACY_SENSORS = (
    "/*-secure-\n{\tsenrows : ["
    '{no : 1, type : "Door Contact", area : 1, zone : 1, name : "Hall door", '
    'cond : "", battery_ok : "1", tamper_ok : "1", rssi : "Strong, 9", status : ""},\n'
    '{no : 2, type : "Remote Controller", area : 1, zone : 2, name : "Fob", cond : ""},\n'
    '{no : 3, type : "IR", area : 1, zone : 3, name : "Living: room", cond : "Open"}'
    "]}\n*/"
)
MODERN_SENSORS = (
    '/*-secure-\n{\t"senrows" : ['
    '{"id" : "RF:01", "type" : 4, "type_f" : "Dørkontakt", "name" : "Hoveddør", '
    '"status" : "Door Close", "st" : "2", "battery_ok" : 1, "tamper_ok" : 1},\n'
    '{"id" : "RF:02", "type" : "Keypad", "type_f" : "Tastatur", "name" : "Tastatur", "st" : "0"},\n'
    '{"id" : "RF:03", "type" : 27, "type_f" : "PIR kamera", "name" : "Stue", "cond" : "", "st" : "1"}'
    "]}\n*/"
)


# --- Tolerant JSON ---------------------------------------------------------

def test_unquoted_keys_and_wrapper():
    assert P.loads_panel_json('/*-secure-\n{a : 1, b_c : "x"}\n*/') == {"a": 1, "b_c": "x"}


def test_text_inside_strings_is_left_alone():
    data = P.loads_panel_json('{name : "Door, type : back", note : \'it\\\'s "ok"\'}')
    assert data == {"name": "Door, type : back", "note": 'it\'s "ok"'}


def test_trailing_commas_and_undefined():
    assert P.loads_panel_json("{rows : [1, 2,], x : undefined,}") == {"rows": [1, 2], "x": None}


def test_garbage_raises_parse_error():
    with pytest.raises(P.PanelParseError):
        P.loads_panel_json("<html>oops</html>")


# --- Panel state ---------------------------------------------------------------

@pytest.mark.parametrize(
    ("version", "template", "raw", "expected"),
    [
        ("WV-1716", WV1716_STATE, "Arm", "ARM"),
        ("GATE-01", LEGACY_STATE, "Home", "HOME"),
        ("GATE-02", LEGACY_STATE, "Disarm", "DISARM"),
        ("GATE-03", MODERN_STATE, "Full Arm", "ARM"),
        ("GATE-03", MODERN_STATE, "Home Arm 2", "HOME"),
        ("GATE-03", MODERN_STATE, "Something", "UNKNOWN"),
        ("SMARTHOME", MODERN_STATE, "Frakoblet", "DISARM"),
        ("SMARTHOME", MODERN_STATE, "Deltilkobling 1", "HOME"),
        ("SMARTHOME", MODERN_STATE, "Fuldsikring", "ARM"),
    ],
)
def test_parse_panel_state(version, template, raw, expected):
    assert P.parse_panel_state(template % raw, version) == expected


def test_panel_state_unauthorized():
    with pytest.raises(P.UnauthorizedError):
        P.parse_panel_state("401 Unauthorized", "SMARTHOME")


def test_panel_state_missing_mode():
    with pytest.raises(P.PanelParseError):
        P.parse_panel_state('{"result" : 1}', "SMARTHOME")


# --- Sensor list ----------------------------------------------------------------

def test_legacy_sensor_list_renames_no_to_id_and_skips_remotes():
    sensors = P.parse_sensor_list(LEGACY_SENSORS, "GATE-01")
    assert list(sensors) == [1, 3]
    assert sensors[1]["name"] == "Hall door"
    assert sensors[1]["rssi"] == "Strong, 9"
    assert sensors[3]["name"] == "Living: room"


def test_modern_sensor_list_skips_keypad():
    sensors = P.parse_sensor_list(MODERN_SENSORS, "SMARTHOME")
    assert list(sensors) == ["RF:01", "RF:03"]
    assert sensors["RF:01"]["name"] == "Hoveddør"


def test_gate03_uses_type_f_as_type():
    sensors = P.parse_sensor_list(MODERN_SENSORS, "GATE-03")
    assert sensors["RF:01"]["type"] == "Dørkontakt"
    assert "type_f" not in sensors["RF:01"]


def test_wrong_version_detected():
    with pytest.raises(P.VersionError):
        P.parse_sensor_list("ReferenceError: senrows is not defined", "GATE-02")


def test_sensor_list_unauthorized():
    with pytest.raises(P.UnauthorizedError):
        P.parse_sensor_list("Access Denied", "GATE-02")


# --- Sensor state ----------------------------------------------------------------

@pytest.mark.parametrize(
    ("sensor", "version", "expected"),
    [
        ({"type": 4, "status": "Door Open"}, "SMARTHOME", True),
        ({"type": 4, "st": "2"}, "SMARTHOME", False),
        ({"type": 4, "st": "3"}, "SMARTHOME", True),
        ({"type": "Door Contact", "cond": "Open"}, "GATE-01", True),
        ({"type": "Door Contact", "cond": ""}, "GATE-01", False),
        ({"type": 11, "st": "0"}, "SMARTHOME", False),
        ({"type": "Røg alarm", "status": "Røg"}, "SMARTHOME", True),
        ({"type": 27, "cond": "Trigger"}, "SMARTHOME", True),
        ({"type": "IR", "cond": ""}, "GATE-02", False),
        # A camera's fault is not motion, but does not hide motion either.
        ({"type": 27, "cond": "En panne", "cond_ok": "0"}, "SMARTHOME", False),
        ({"type": 27, "cond": "En panne", "cond_ok": "0", "st": 0}, "SMARTHOME", False),
        ({"type": 27, "cond": "En panne", "cond_ok": "0", "st": 1}, "SMARTHOME", True),
        ({"type": "IR", "cond": "Open", "cond_ok": "0"}, "GATE-02", True),
        ({"type": 45, "st": "1"}, "SMARTHOME", True),
        ({"type": 37}, "SMARTHOME", False),
        ({"type": 99, "st": "1"}, "SMARTHOME", True),
        ({"type": 99}, "SMARTHOME", None),
        ({"type": "Power Switch Meter", "cond": "On"}, "GATE-02", True),
    ],
)
def test_sensor_is_on(sensor, version, expected):
    assert P.sensor_is_on(sensor, version) is expected


def test_sensor_is_on_none():
    assert P.sensor_is_on(None, "SMARTHOME") is None


# --- Commands -----------------------------------------------------------------------

def test_command_result():
    assert P.parse_command_result("/*-secure-\n{\tresult : 1, mode : 0}\n*/") == "1"


@pytest.mark.parametrize("version", P.SUPPORTED_VERSIONS)
def test_every_version_has_command_modes(version):
    assert version in P.ARM_AWAY_MODE
    assert version in P.ARM_HOME_MODE
    assert version in P.DISARM_MODE


# --- Real answers from a SMARTHOME panel (names anonymised) ---------------------

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(params=[False, True], ids=["plain", "secure-wrapper"])
def wrap(request):
    if request.param:
        return lambda text: f"/*-secure-\n{text}\n*/"
    return lambda text: text


def test_real_smarthome_state(wrap):
    text = (FIXTURES / "smarthome_panelcondget.txt").read_text(encoding="utf-8")
    assert P.parse_panel_state(wrap(text), "SMARTHOME") == "DISARM"


def test_real_smarthome_sensor_list(wrap):
    text = (FIXTURES / "smarthome_devicelistget.txt").read_text(encoding="utf-8")
    sensors = P.parse_sensor_list(wrap(text), "SMARTHOME")
    assert len(sensors) == 26
    door = sensors["RF:00e5ec10"]
    assert door["type"] == 4
    assert door["type_f"] == "Dørkontakt"
    assert door["rssi"] == "Stærk, 6"
    assert P.sensor_is_on(door, "SMARTHOME") is False
    assert P.sensor_is_on({**door, "st": 3, "status": "Lås op"}, "SMARTHOME") is True
    assert all(P.sensor_is_on(s, "SMARTHOME") is False for s in sensors.values())


def test_real_smarthome_panel_status():
    text = (FIXTURES / "smarthome_panelcondget.txt").read_text(encoding="utf-8")
    state, panel = P.parse_panel_status(text, "SMARTHOME")
    assert state == "DISARM"
    assert panel["battery_ok"] == "1"
    assert panel["ac_activation"] == "Normal"
    assert panel["sig_gsm"] == "9"
    assert "pcondform1" not in panel  # nested forms are left out


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("0", False), (1, True), ("", None), (None, None)],
)
def test_flag_ok(value, expected):
    assert P.flag_ok(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Stærk, 7", 7), ("God, 5", 5), ("N/A", None), ("9", 9), (3, 3), (None, None)],
)
def test_signal_level(value, expected):
    assert P.signal_level(value) == expected


@pytest.mark.parametrize(
    ("version", "raw", "expected"),
    [
        ("SMARTHOME", "Deltilkobling 2", "NIGHT"),
        ("SMARTHOME", "Deltilkoblet 2", "NIGHT"),
        ("SMARTHOME", "Deltilkobling 3", "CUSTOM"),
        ("SMARTHOME", "Deltilkoblet 1", "HOME"),
        ("SMARTHOME", "Fuldtilkoblet", "ARM"),
        ("SMARTHOME", "Frakoblet", "DISARM"),
        ("SMARTHOME", "Arrêt", "DISARM"),
        ("SMARTHOME", "Marche partielle", "HOME"),
        ("SMARTHOME", "Marche totale", "ARM"),
        ("SMARTHOME", "Noget nyt", "UNKNOWN"),
        ("SMARTHOME", "Marche partielle 2", "NIGHT"),
        ("SMARTHOME", "Marche partielle 3", "CUSTOM"),
        ("SMARTHOME", "Home Arm 1", "HOME"),
        ("SMARTHOME", "Home Arm 2", "NIGHT"),
        ("SMARTHOME", "Home Arm 3", "CUSTOM"),
        ("GATE-03", "Home Arm 2", "HOME"),
        ("GATE-03", "Home Arm 4", "HOME"),
    ],
)
def test_mode_variants(version, raw, expected):
    assert P.parse_panel_state(MODERN_STATE % raw, version) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ALARM", "TRIGGERED"),
        ("UDLØST", "TRIGGERED"),
        ("DELTILKOBLING ALARM", "TRIGGERED"),
        ("TILKOBLER", "ARMING"),
        ("UDGANGSTID", "ARMING"),
        ("INDGANGSTID", "PENDING"),
        ("FULDTILKOBLET", "ARM"),
        ("DELTILKOBLET 2", "NIGHT"),
    ],
)
def test_map_mode_words(text, expected):
    assert P.map_mode(P.SMARTHOME_STATES_MAPPING, text) == expected


@pytest.mark.parametrize(
    ("result", "rejected"),
    [("1", False), ("0", True), ("-1", True), ("", False), ("ok", False)],
)
def test_command_rejected(result, rejected):
    assert P.command_rejected(result) is rejected


@pytest.mark.parametrize(
    ("sensor", "expected"),
    [
        ({"type": 37}, False),
        ({"type": 2}, False),
        ({"type": "Tastatur"}, False),
        ({"type": "Fjernbetjening"}, False),
        ({"type": 4}, True),
        ({"type": 45}, True),
        ({"type": "Noget nyt"}, True),
    ],
)
def test_has_open_state(sensor, expected):
    assert P.has_open_state(sensor) is expected


def test_command_answers_from_a_real_panel():
    accepted = '{\n  "result" : 1,\n  "message" : "Opdateret."\n}\n'
    refused = (
        '{\n  "result" : 0,\n  "message" : "Kunne ikke skifte tilstand : '
        'Område1Zone4(Stue  Door  1) DC åbnet"\n}\n'
    )
    assert not P.command_rejected(P.parse_command_result(accepted))
    assert P.command_rejected(P.parse_command_result(refused))
    assert "Zone4" in P.parse_command_message(refused)
    assert P.parse_command_message('{"result" : 0}') == ""


# Rows in the shape a SMARTHOME panel answers reportEventListGet (anonymised).
REPORT_LIST = """{
  "rptrows": [
{"uid": 5130, "device_id": "RF:00000001", "area": 1, "zone_user": 14, "new_event": "ok", "cid_event": "383", "message": "Sabotage ok", "time": "2026-10-24 12:47:26", "status": "Færdig", "comment": ""},
{"uid": 5131, "device_id": "", "area": 1, "zone_user": 3, "new_event": "Trigger", "cid_event": "131", "message": "Indbrud (Perimeter)", "time": "2026-10-24 13:00:00", "status": "Fejlede", "comment": ""},
{"uid": 5123, "device_id": "", "area": 0, "zone_user": 0, "new_event": "Trigger", "cid_event": "305", "message": "System nulstillet", "time": "2023-06-29 19:40:07", "status": "Færdig", "comment": ""},
{"uid": 5100, "device_id": "", "area": 0, "zone_user": 0, "new_event": "Noget nyt", "cid_event": "99", "message": "", "time": "", "status": "", "comment": ""}]
}"""


def test_report_list():
    rows = P.parse_report_list(REPORT_LIST)
    assert [row["uid"] for row in rows] == [5131, 5130, 5123, 5100]
    assert rows[0] == {
        "uid": 5131,
        "qualifier": "1",
        "code": "131",
        "area": 1,
        "zone": 3,
        "device_id": "",
        "message": "Indbrud (Perimeter)",
        "time": "2026-10-24 13:00:00",
        "status": "Fejlede",
    }
    assert rows[1]["qualifier"] == "3"  # "ok" is a restore
    assert (rows[3]["qualifier"], rows[3]["code"]) == ("", "099")


@pytest.mark.parametrize(
    ("area", "version", "mode"),
    [(2, "SMARTHOME", "ARM"), (1, "SMARTHOME", None), (2, "GATE-03", None)],
)
def test_second_area_needs_a_device_in_it(area, version, mode):
    panel = {"mode_a1": "Arrêt", "mode_a2": "Marche totale"}
    assert P.second_area_mode(panel, {"RF:1": {"area": area}}, version) == mode


def test_report_list_empty_and_broken():
    assert P.parse_report_list('{"rptrows": [\n]}') == []
    with pytest.raises(P.PanelParseError):
        P.parse_report_list('{"result": 1}')


def _rows(*statuses):
    return [
        {"uid": 10 - i, "status": status, "message": f"row {i}", "code": "602", "time": ""}
        for i, status in enumerate(statuses)
    ]


@pytest.mark.parametrize(
    ("statuses", "failed"),
    [
        (("Færdig", "Fejlede"), False),
        (("Fejlede", "Færdig"), True),
        (("Venter", "Fejlede"), True),  # a report still being sent is skipped
        (("Ingen forbindelse",), True),
        (("Done",), False),
        (("Failed",), True),
        (("Reçue", "Echec"), False),
        (("Echec", "Reçue"), True),
        (("Reçue (Pas de Transmission)", "Echec"), True),
        (("Reçue (Pas de Transmission)", "Reçue"), False),
    ],
)
def test_report_delivery(statuses, failed):
    assert P.report_delivery(_rows(*statuses))["failed"] is failed


def test_report_delivery_unknown():
    assert P.report_delivery([]) is None
    assert P.report_delivery(_rows("", "Venter")) is None
    assert P.report_delivery(_rows("Reçue (Pas de Transmission)")) is None
    delivery = P.report_delivery(P.parse_report_list(REPORT_LIST))
    assert delivery == {
        "failed": True,
        "status": "Fejlede",
        "message": "Indbrud (Perimeter)",
        "code": "131",
        "time": "2026-10-24 13:00:00",
    }


def test_session_expired_answer():
    assert P.is_session_expired("Adgang nægtet: Sessionen er udløbet!")
    assert not P.is_unauthorized("Adgang nægtet: Sessionen er udløbet!")
    assert not P.is_session_expired('{"result" : 1, "message" : "Opdateret."}')


def test_wrong_password_answer():
    # What a SMARTHOME panel answers, with HTTP 200, to a wrong password.
    assert P.is_unauthorized("Adgang nægtet: Forkert password!")
    assert not P.is_session_expired("Adgang nægtet: Forkert password!")


def test_area_settings_and_siren_time():
    area = P.parse_area_settings(
        '{\n  "forms" : {\n    "areaform" : {\n      "exit_time_1": 30,\n'
        '      "alarm_len": 180\n    }\n  }\n}'
    )
    assert area["exit_time_1"] == 30
    assert P.siren_seconds(area) == 180
    assert P.siren_seconds({"alarm_len": 0}) is None
    assert P.siren_seconds({}) is None
    with pytest.raises(P.PanelParseError):
        P.parse_area_settings('{"result": 1}')


def test_fault_list():
    assert P.parse_fault_list('{\n  "faultrows": [\n]\n}') == []
    faults = P.parse_fault_list(
        '{"faultrows": [{"id": "3", "reason": " Lavt batteri i central ", "clear": 0}]}'
    )
    assert faults == [{"id": "3", "reason": "Lavt batteri i central", "clear": 0}]
    with pytest.raises(P.PanelParseError):
        P.parse_fault_list('{"result": 1}')


@pytest.mark.parametrize(
    ("temp_bypass", "bypassed"), [("0", False), ("1", True), ("", False), (None, False)]
)
def test_zone_bypassed(temp_bypass, bypassed):
    assert P.zone_bypassed({"temp_bypass": temp_bypass}) is bypassed


# --- French SMARTHOME panel (issue 25, anonymised) -------------------------------

def test_french_sensor_list():
    text = (FIXTURES / "smarthome_fr_devicelistget.txt").read_text(encoding="utf-8")
    sensors = P.parse_sensor_list(text, "SMARTHOME")
    # These rows have no numeric "st", so doors are read from the status text.
    assert not any("st" in sensor for sensor in sensors.values())
    assert {s["name"]: P.sensor_is_on(s, "SMARTHOME") for s in sensors.values()} == {
        "Door 1": True,
        "Door 2": False,
        "Motion 1": False,
        "Camera 1": False,
        "Keypad 1": False,
        "Siren 1": False,
        "Remote 1": False,
        "Remote 2": False,
    }
    assert [s["name"] for s in sensors.values() if not P.has_open_state(s)] == [
        "Keypad 1",
        "Remote 1",
        "Remote 2",
    ]
    assert [P.signal_level(s["rssi"]) for s in sensors.values()] == [
        9, 3, 9, 9, 9, None, 5, 7,
    ]


@pytest.mark.parametrize(
    ("new_event", "qualifier"), [("Déclenchement", "1"), ("Rétablissement", "3")]
)
def test_french_report_qualifiers(new_event, qualifier):
    rows = P.parse_report_list(
        '{"rptrows": [{"uid": 1, "area": 1, "zone_user": 1, "cid_event": "130", '
        f'"new_event": "{new_event}", "message": "Intrusion", "status": "Reçue"}}]}}'
    )
    assert rows[0]["qualifier"] == qualifier


def test_infrared_detector_with_numeric_state():
    assert P.sensor_is_on({"type": 9, "st": 1}, "SMARTHOME") is True
    assert P.sensor_is_on({"type": 9, "st": 0}, "SMARTHOME") is False
    # A fault is not motion.
    assert P.sensor_is_on({"type": 9, "cond": "En panne"}, "SMARTHOME") is False
