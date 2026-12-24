"""Data coordinator for Trueguard sensors."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import timedelta
import logging
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import TrueguardClient, TrueguardError, UnauthorizedError, VersionError
from .parser import TYPE_REMOTE, report_delivery, sensor_type_code, siren_seconds
from .receiver import PushReport
from .reports import PARTIAL_ARM_CODES, USER_CODES, code_text

# Fired on the event bus for every report the panel pushes, and for every new
# row in its report list.
EVENT_TRUEGUARD_REPORT = "trueguard_report"

# PushReport.format of a row read from the panel's report list.
REPORT_LIST = "LIST"
# Rows read from the report list each time. The panel adds a row for every
# alarm, restore, and fault report; more new rows than this between two reads
# means the oldest of them are missed.
REPORT_ROWS = 20
# Seconds between reads of the report list when nothing else changed. It is
# also read at once whenever the alarm state, a zone, or a panel fault changes
# (see _report_signature); signal strength and other readings do not count.
REPORT_INTERVAL = 60
# Seconds between reads of the area settings (siren time), which rarely change.
AREA_INTERVAL = 3600
# A pushed report shows up in the report list too; within this many seconds,
# that row is not handled a second time.
PUSH_MATCH = 600
# The other way round: a poll can read the row just before the push arrives. The
# push is then not handled a second time if it comes within this many seconds.
LIST_MATCH = 30
# Some panels push the same report twice, a few milliseconds apart; within this
# many seconds, an identical one is ignored.
PUSH_REPEAT = 2

_LOGGER = logging.getLogger(__name__)


class TrueguardCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinate shared refreshes of Trueguard panel state and sensors.

    Each poll reads the alarm state and the sensor list at the same time.
    Entities are only notified when something actually changed
    (always_update=False).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: TrueguardClient,
        config_entry: ConfigEntry | None,
        interval_seconds: float = 5,
    ) -> None:
        """Initialize coordinator."""
        self._client = client
        self._report_listeners: list[Callable[[PushReport, str | None], None]] = []
        # Zone ids the entities were created for.
        self._zones: set[Any] | None = None
        # A changed zone list must be seen on two polls in a row before
        # reloading, so a one-off glitch in the panel's answer is ignored.
        self._pending_zones: set[Any] | None = None
        self._reload_scheduled = False
        # Newest report list uid already handled; rows already in the list
        # when the integration starts are not handled.
        self._last_report_uid: int | None = None
        self._reports_read_at: float | None = None
        self._report_failures = 0
        self._report_signature: tuple | None = None
        # Delivery of the newest finished report (parser.report_delivery).
        self._report_delivery: dict[str, Any] | None = None
        # Active faults (panelFaultGet), read with the report list; None until
        # the panel has answered.
        self._faults: list[dict[str, Any]] | None = None
        # Siren time in seconds from each area's settings, read every AREA_INTERVAL.
        self._siren_seconds: dict[int, int | None] = {}
        self._area_read_at: float | None = None
        # (monotonic time, report) of recent pushed reports.
        self._recent_pushes: list[tuple[float, PushReport]] = []
        # The same for report list rows that were handled before their push.
        self._recent_rows: list[tuple[float, PushReport]] = []
        # When each report was last pushed, to ignore immediate repeats.
        self._pushed_at: dict[tuple, float] = {}
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="trueguard_sensor_refresh",
            update_interval=timedelta(seconds=interval_seconds),
            always_update=False,
        )

    def set_interval(self, interval_seconds: float) -> None:
        """Change the polling interval; takes effect from the next poll."""
        _LOGGER.debug("Polling Trueguard panel every %s s", interval_seconds)
        self.update_interval = timedelta(seconds=interval_seconds)

    @property
    def client(self) -> TrueguardClient:
        """The panel client."""
        return self._client

    @property
    def last_report_uid(self) -> int | None:
        """Newest report list row handled, for diagnostics."""
        return self._last_report_uid

    def _device(self, report: PushReport) -> dict[str, Any] | None:
        """The panel's device a report is about, if known."""
        sensors = (self.data or {}).get("sensors", {})
        if report.device_id and report.device_id in sensors:
            return sensors[report.device_id]
        if report.zone is None:
            return None
        in_zone = [
            sensor
            for sensor in sensors.values()
            if str(sensor.get("zone")) == str(report.zone)
        ]
        if report.code in USER_CODES:
            if report.format == REPORT_LIST or report.code not in PARTIAL_ARM_CODES:
                return None
            # A pushed partial arm does not tell a user from a remote. A remote
            # in the zone with that number is far more likely than a user with
            # the same number. The report list names the device instead.
            in_zone = [
                sensor for sensor in in_zone if sensor_type_code(sensor) == TYPE_REMOTE
            ]
        for sensor in in_zone:
            if str(sensor.get("area")) == str(report.group):
                return sensor
        return in_zone[0] if in_zone else None

    def changed_by(self, report: PushReport) -> str | None:
        """Who armed or disarmed: a remote's name or "User 1", if known.

        The panel's user names are not used: it only gives them together with
        the users' PIN codes.
        """
        if (device := self._device(report)) is not None:
            if report.device_id or sensor_type_code(device) == TYPE_REMOTE:
                return device.get("name")
            return None
        if report.code not in USER_CODES or not report.zone:
            return None
        return f"User {report.zone}"

    @callback
    def async_add_report_listener(
        self, listener: Callable[[PushReport, str | None], None]
    ) -> CALLBACK_TYPE:
        """Call listener(report, zone_name) for each pushed report."""
        self._report_listeners.append(listener)

        def _remove() -> None:
            if listener in self._report_listeners:
                self._report_listeners.remove(listener)

        return _remove

    @callback
    def async_handle_report(self, report: PushReport) -> None:
        """Handle a report pushed by the panel (runs on the event loop)."""
        if self._is_repeat(report):
            _LOGGER.debug("Ignored a repeated Trueguard report %s", report)
            return
        if report.cid and _take_match(self._recent_rows, report, LIST_MATCH):
            _LOGGER.debug("Already read from the report list: %s", report)
        else:
            if report.cid:
                self._recent_pushes.append((monotonic(), report))
            self._async_dispatch_report(report)
        if report.format != "NULL":
            # Read the panel at once so sensors and the mode catch up.
            self.hass.async_create_task(self.async_request_refresh())

    def _is_repeat(self, report: PushReport) -> bool:
        """Return True if the same report was pushed a moment ago."""
        if not report.cid and not report.sia_code:
            return False
        now = monotonic()
        self._pushed_at = {
            key: when for key, when in self._pushed_at.items() if now - when < PUSH_REPEAT
        }
        key = (
            report.format,
            report.account,
            report.cid,
            report.sia_code,
            report.group,
            report.zone,
        )
        if key in self._pushed_at:
            return True
        self._pushed_at[key] = now
        return False

    @callback
    def _async_dispatch_report(self, report: PushReport) -> None:
        """Fire the report event and tell the listeners."""
        device = self._device(report)
        zone_name = device.get("name") if device else None
        _LOGGER.debug("Trueguard report %s (zone %s %s)", report, report.zone, zone_name)
        self.hass.bus.async_fire(
            EVENT_TRUEGUARD_REPORT,
            {
                "format": report.format,
                "account": report.account,
                "cid": report.cid,
                "qualifier": report.qualifier,
                "code": report.code,
                "description": code_text(report.code),
                "sia_code": report.sia_code,
                "group": report.group,
                "zone": report.zone,
                "zone_name": zone_name,
                "config_entry_id": self.config_entry.entry_id if self.config_entry else None,
            },
        )
        for listener in list(self._report_listeners):
            listener(report, zone_name)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest alarm state and sensors from panel."""
        try:
            data = await self._client.async_get_data()
        except UnauthorizedError as err:
            if self.config_entry is not None:
                # Starts the reauthentication flow.
                raise ConfigEntryAuthFailed("Wrong username or password") from err
            raise UpdateFailed(f"Trueguard panel rejected the login: {err}") from err
        except VersionError as err:
            if self.config_entry is not None:
                raise ConfigEntryError(str(err)) from err
            raise UpdateFailed(str(err)) from err
        except TrueguardError as err:
            raise UpdateFailed(f"Failed to refresh Trueguard panel data: {err}") from err
        self._check_zones(data)
        await self._async_check_report_list(data)
        await self._async_check_area(data["states"])
        if self._report_delivery is not None:
            data["report_delivery"] = self._report_delivery
        if self._faults is not None:
            data["faults"] = self._faults
        data["siren_seconds"] = dict(self._siren_seconds)
        return data

    async def _async_check_area(self, areas: Iterable[int]) -> None:
        """Read the siren time from each area's settings every AREA_INTERVAL."""
        now = monotonic()
        if self._area_read_at is not None and now - self._area_read_at < AREA_INTERVAL:
            return
        self._area_read_at = now
        for area in areas:
            try:
                settings = await self._client.async_get_area(area)
            except TrueguardError as err:
                _LOGGER.debug("Could not read Trueguard area %s: %s", area, err)
                continue
            self._siren_seconds[area] = siren_seconds(settings)

    async def _async_read_faults(self) -> None:
        """Read the panel's active faults; kept as they were if that fails."""
        try:
            self._faults = await self._client.async_get_faults()
        except TrueguardError as err:
            _LOGGER.debug("Could not read the Trueguard fault list: %s", err)

    async def _async_check_report_list(self, data: dict[str, Any]) -> None:
        """Handle new rows in the panel's report list like pushed reports.

        Read every REPORT_INTERVAL, and at once when the alarm state, a zone,
        or a panel fault changed, so an alarm shows up even without the push
        receiver. A panel that cannot answer is only asked again every
        REPORT_INTERVAL.
        """
        now = monotonic()
        signature = _report_signature(data)
        changed = (
            self._report_signature is not None and signature != self._report_signature
        )
        self._report_signature = signature
        due = (
            self._reports_read_at is None
            or now - self._reports_read_at >= REPORT_INTERVAL
        )
        if not due and not (changed and self._report_failures == 0):
            return
        self._reports_read_at = now
        # Faults change when the panel reports something, so they are read
        # at the same times as the report list.
        await self._async_read_faults()
        try:
            reports = await self._client.async_get_reports(REPORT_ROWS)
        except TrueguardError as err:
            self._report_failures += 1
            _LOGGER.debug("Could not read the Trueguard report list: %s", err)
            return
        self._report_failures = 0
        self._report_delivery = report_delivery(reports)
        newest = reports[0]["uid"] if reports else 0
        if self._last_report_uid is None or newest < self._last_report_uid:
            # First read, or the panel's list was cleared.
            self._last_report_uid = newest
            return
        new = [row for row in reports if row["uid"] > self._last_report_uid]
        self._last_report_uid = newest
        # Without the push receiver nothing else drops the old ones.
        self._recent_rows = [
            (when, row) for when, row in self._recent_rows if now - when <= LIST_MATCH
        ]
        for row in reversed(new):
            report = PushReport(
                format=REPORT_LIST,
                qualifier=row["qualifier"],
                code=row["code"],
                group=row["area"],
                zone=row["zone"],
                raw=row["message"],
                device_id=row["device_id"],
            )
            if not _take_match(self._recent_pushes, report, PUSH_MATCH):
                self._recent_rows.append((monotonic(), report))
                self._async_dispatch_report(report)

    def _check_zones(self, data: dict[str, Any]) -> None:
        """Reload when zones or area 2 were added or removed on the panel.

        Entities are created for the zones and areas present at startup, so a
        change needs a reload. The change must be seen on two polls in a
        row. Entities follow a renamed zone by themselves.
        """
        zones = set(data.get("sensors", {})) | {
            f"area {area}" for area in data["states"]
        }
        if self._zones is None:
            self._zones = zones
            return
        if zones == self._zones:
            self._pending_zones = None
            return
        if self._reload_scheduled or self.config_entry is None:
            return
        if zones != self._pending_zones:
            self._pending_zones = zones
            return
        added = sorted(map(str, zones - self._zones))
        removed = sorted(map(str, self._zones - zones))
        _LOGGER.info(
            "Trueguard zones changed on the panel (added %s, removed %s); reloading",
            added or "none",
            removed or "none",
        )
        self._reload_scheduled = True
        self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)


def _take_match(
    recent: list[tuple[float, PushReport]], report: PushReport, seconds: float
) -> bool:
    """Return True, once, if this report is among those of the last seconds.

    Older ones are dropped from the list.
    """
    cutoff = monotonic() - seconds
    recent[:] = [(when, other) for when, other in recent if when >= cutoff]
    for index, (_, other) in enumerate(recent):
        if _same_report(other, report):
            del recent[index]
            return True
    return False


def _same_report(one: PushReport, other: PushReport) -> bool:
    """Whether a pushed report and a report list row are the same report.

    The areas only tell them apart when both name one (0 is the whole panel).
    """
    if (one.cid, one.zone) != (other.cid, other.zone):
        return False
    return not one.group or not other.group or one.group == other.group


# Panel status flags whose change means the panel may have reported something.
_PANEL_REPORT_KEYS = (
    "mode_a1",
    "mode_a2",
    "mode_st",
    "battery_ok",
    "tamper_ok",
    "interference_ok",
    "ac_activation_ok",
)
# Zone fields whose change means the panel may have reported something.
_ZONE_REPORT_KEYS = (
    "st",
    "status",
    "cond",
    "cond_ok",
    "battery_ok",
    "tamper_ok",
    "bypass",
    "temp_bypass",
)


def _report_signature(data: dict[str, Any]) -> tuple:
    """The parts of the panel's answer that change when it reports something.

    Signal strength and other readings change on their own, so they are left
    out.
    """
    panel = data.get("panel", {})
    sensors = data.get("sensors", {})
    return (
        data.get("state"),
        tuple(panel.get(key) for key in _PANEL_REPORT_KEYS),
        tuple(
            (str(sensor_id), *(sensors[sensor_id].get(key) for key in _ZONE_REPORT_KEYS))
            for sensor_id in sorted(sensors, key=str)
        ),
    )
