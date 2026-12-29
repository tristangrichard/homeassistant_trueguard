"""Tests for receiver.py (push frames) and reports.py (what they mean).

Both modules have no Home Assistant imports, so they are loaded straight
from their files and run with plain pytest.
"""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys

import pytest

_DIR = Path(__file__).parents[1] / "custom_components" / "trueguard"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"trueguard_{name}", _DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up here
    spec.loader.exec_module(module)
    return module


R = _load("receiver")
A = _load("reports")


def dc09(message: str, crc_bytes: bool = False) -> bytes:
    """Build a SIA DC-09 frame the way a panel sends it."""
    body = message.encode()
    crc = R.crc16(body)
    crc_part = bytes.fromhex(crc) if crc_bytes else crc.encode()
    return b"\n" + crc_part + f"{len(body):04X}".encode() + body + b"\r"


# --- Frames ----------------------------------------------------------------------

def test_adm_cid_frame():
    report = R.parse_frame(dc09('"ADM-CID"0001L0#1234[#1234|1130 01 015]'))
    assert (report.format, report.account, report.cid, report.zone) == ("ADM-CID", "1234", "1130", 15)


def test_climax_binary_crc():
    report = R.parse_frame(dc09('"ADM-CID"0002L0#1234[#1234|3401 01 001]', crc_bytes=True))
    assert report.crc_format == "bin"
    assert report.cid == "3401"


def test_sia_dcs_frame_maps_to_contact_id():
    report = R.parse_frame(dc09('"SIA-DCS"0003L0#1234[#1234|Nri1/FA020]'))
    assert (report.sia_code, report.cid, report.zone) == ("FA", "1110", 20)


def test_sia_dcs_frame_has_the_area():
    report = R.parse_frame(dc09('"SIA-DCS"0003L0#1234[#1234|Nri2/OP001]'))
    assert (report.group, report.cid, report.zone) == (2, "1401", 1)
    assert R.parse_frame(dc09('"SIA-DCS"0003L0#1234[#1234|NFA020]')).group is None


def test_null_heartbeat():
    assert R.parse_frame(dc09('"NULL"0004L0#1234[]')).format == "NULL"


def test_bad_crc_rejected():
    frame = bytearray(dc09('"ADM-CID"0001L0#1234[#1234|1130 01 015]'))
    frame[1:5] = b"0000"
    assert R.parse_frame(bytes(frame)) is None


def test_raw_contact_id():
    report = R.parse_frame(b"[1234 18 1130 01 015 C]")
    assert (report.format, report.cid, report.zone) == ("CID", "1130", 15)


def test_unknown_frame_ignored():
    assert R.parse_frame(b"[1234 ARM]") is None


def test_ack_echoes_sequence_and_account():
    report = R.parse_frame(dc09('"ADM-CID"0042L0#1234[#1234|1130 01 015]'))
    ack = R.dc09_ack(report)
    assert b'"ACK"0042L0#1234[]' in ack and ack.endswith(b"\r")


def test_receiver_accepts_panel_and_acks():
    async def run():
        got = []
        receiver = R.ReportReceiver(0, {"127.0.0.1", "::1"}, "1234", got.append)
        await receiver.async_start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", receiver.bound_port)
            writer.write(dc09('"ADM-CID"0001L0#1234[#1234|1130 01 015]'))
            await writer.drain()
            ack = await asyncio.wait_for(reader.read(100), 2)
            writer.close()
        finally:
            await receiver.async_stop()
        return got, ack

    got, ack = asyncio.run(run())
    assert b'"ACK"' in ack
    assert [r.cid for r in got] == ["1130"]


def receive(*chunks):
    """Send chunks one by one on one connection; return zones and the answer."""

    async def run():
        got = []
        receiver = R.ReportReceiver(0, {"127.0.0.1", "::1"}, "1234", got.append)
        await receiver.async_start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", receiver.bound_port)
            for chunk in chunks:
                writer.write(chunk)
                await writer.drain()
                await asyncio.sleep(0.05)
            writer.write_eof()
            answer = await asyncio.wait_for(reader.read(), 2)
            writer.close()
        finally:
            await receiver.async_stop()
        return [r.zone for r in got], answer

    return asyncio.run(run())


ONE = '"ADM-CID"0001L0#1234[#1234|1130 01 015]'
TWO = '"ADM-CID"0002L0#1234[#1234|1130 01 016]'


@pytest.mark.parametrize("crc_bytes", [False, True])
def test_receiver_splits_joined_frames(crc_bytes):
    zones, answer = receive(dc09(ONE, crc_bytes) + dc09(TWO, crc_bytes))
    assert zones == [15, 16]
    assert answer.count(b'"ACK"') == 2


@pytest.mark.parametrize("crc_bytes", [False, True])
def test_every_split_of_two_frames(crc_bytes):
    one, two = dc09(ONE, crc_bytes), dc09(TWO, crc_bytes)
    stream = one + two
    for cut in range(1, len(stream)):
        buffer, zones = b"", []
        for chunk in (stream[:cut], stream[cut:]):
            buffer += chunk
            while True:
                frame, buffer = R.take_frame(buffer)
                if frame is None:
                    break
                zones.append(R.parse_frame(frame).zone)
        # A CR that comes after its frame was taken may be left over.
        assert (zones, buffer.strip(b"\r")) == ([15, 16], b""), cut


def test_receiver_joins_a_split_frame():
    frame = dc09(ONE)
    zones, answer = receive(frame[:25], frame[25:])
    assert zones == [15]
    assert answer.count(b'"ACK"') == 1


def test_receiver_answers_a_frame_without_cr():
    zones, answer = receive(dc09(ONE)[:-1], b"\r", dc09(TWO))
    assert zones == [15, 16]
    assert answer.count(b'"ACK"') == 2


def test_receiver_keeps_the_frame_after_a_bad_one():
    zones, answer = receive(dc09(ONE).replace(b"015", b"017") + dc09(TWO))
    assert zones == [16]
    assert answer.count(b'"ACK"') == 1


def test_receiver_joins_split_raw_contact_id():
    zones, answer = receive(b"[1234 18 1130 01 0", b"15 C]")
    assert (zones, answer) == ([15], R.ACK)


def test_receiver_ignores_garbage():
    assert receive(b"GET / HTTP/1.1\r\n\r\n") == ([], b"")
    assert receive(b"x" * 3000) == ([], b"")


def test_raw_crc_bytes_can_have_any_value():
    """A CRC byte can be a line feed, CR, space, quote, or hex digit."""
    first, last = set(), set()
    for number in range(10000):
        message = f'"ADM-CID"{number:04d}L0#1234[#1234|1130 01 015]'
        crc = bytes.fromhex(R.crc16(message.encode()))
        first.add(crc[0])
        last.add(crc[1])
        frame, rest = R.take_frame(dc09(message, crc_bytes=True))
        report = R.parse_frame(frame)
        assert (report.zone, report.crc_format, rest) == (15, "bin", b""), crc
    assert {0x0A, 0x0D, 0x22} <= first | last


def test_receiver_without_allowed_hosts_accepts_nothing():
    async def run():
        got = []
        receiver = R.ReportReceiver(0, set(), "", got.append)
        await receiver.async_start()
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", receiver.bound_port)
            writer.write(b"[1234 18 1130 01 015 C]")
            await writer.drain()
            await asyncio.sleep(0.1)
            writer.close()
        finally:
            await receiver.async_stop()
        return got

    assert asyncio.run(run()) == []


def test_receiver_ignores_other_hosts_and_accounts():
    async def run():
        got = []
        receiver = R.ReportReceiver(0, {"10.9.9.9"}, "", got.append)
        await receiver.async_start()
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", receiver.bound_port)
            writer.write(b"[1234 18 1130 01 015 C]")
            await writer.drain()
            await asyncio.sleep(0.1)
            writer.close()
        finally:
            await receiver.async_stop()
        receiver = R.ReportReceiver(0, {"127.0.0.1", "::1"}, "9999", got.append)
        await receiver.async_start()
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", receiver.bound_port)
            writer.write(dc09('"ADM-CID"0001L0#1234[#1234|1130 01 015]'))
            await writer.drain()
            await asyncio.sleep(0.1)
            writer.close()
        finally:
            await receiver.async_stop()
        return got

    assert asyncio.run(run()) == []


# --- Meaning -----------------------------------------------------------------------

@pytest.mark.parametrize(
    ("qualifier", "code", "kind", "burglary"),
    [
        ("1", "130", "alarm", True),
        ("3", "130", "restore", True),
        ("1", "110", "alarm", False),
        ("1", "154", "alarm", False),
        ("1", "121", "none", False),  # duress: event only
        ("1", "144", "none", False),  # sensor tamper: not an alarm
        ("1", "401", "disarm", False),
        ("3", "401", "arm_away", False),
        ("3", "441", "arm_home", False),
        ("3", "456", "arm_home", False),
        ("1", "384", "none", False),  # low battery
        ("1", "602", "none", False),
    ],
)
def test_action_for(qualifier, code, kind, burglary):
    action = A.action_for(qualifier, code, 15)
    assert action.kind == kind
    assert action.burglary is burglary


def test_code_text():
    assert A.code_text("130") == "Burglary"
    assert A.code_text("999") == "Contact ID 999"


def test_panel_tamper_is_not_an_alarm():
    assert A.action_for("1", "137").kind == "none"
    assert A.action_for("1", "131").kind == "alarm"
