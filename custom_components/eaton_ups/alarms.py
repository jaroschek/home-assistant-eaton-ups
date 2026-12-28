"""Combine UPS-MIB and XUPS-MIB alarm descriptions from one refresh."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .const import ALARM_NAMES, ALARM_TABLES, ALARMS_INFORMATIONAL

# Bound the work for an invalid Gauge32 while allowing vendor-specific alarms.
MAX_ALARM_ROWS = 128
# Per-refresh evidence for counters that still include a removed row.
ALARM_TABLE_ENDS = "_alarm_table_ends"
_ROW_INDEX = re.compile(r"[1-9][0-9]{0,9}")
_ALARM_OID = re.compile(r"[012](?:\.[0-9]+)+")


@dataclass(frozen=True, slots=True)
class AlarmSummary:
    """Keep confirmed rows even when the total alarm count is unknown."""

    alarms: tuple[str, ...]
    oids: tuple[str, ...]
    complete: bool

    @property
    def faults(self) -> frozenset[str]:
        """Return the conditions that require attention."""
        return frozenset(self.alarms).difference(ALARMS_INFORMATIONAL)


def decode_alarms(data: dict) -> AlarmSummary:
    """Decode sparse alarm rows in index order and deduplicate by condition."""
    reported = False
    complete = True
    oids: dict[str, None] = {}
    for count_oid, prefix in ALARM_TABLES:
        if count_oid not in data:
            continue
        reported = True
        count = data[count_oid]
        if type(count) is not int or not 0 <= count <= MAX_ALARM_ROWS:
            complete = False
            continue

        rows: dict[int, str] = {}
        for oid, value in data.items():
            if not oid.startswith(prefix):
                continue
            index = oid[len(prefix) :]
            alarm = str(value).removeprefix(".")
            if not _ROW_INDEX.fullmatch(index) or not _ALARM_OID.fullmatch(alarm):
                complete = False
                continue
            rows[int(index)] = alarm
        # A stale positive counter can outlive a row. A short snapshot alone
        # cannot distinguish this case from a failed or inaccessible table.
        if len(rows) != count and not (
            0 < len(rows) < count and prefix in data.get(ALARM_TABLE_ENDS, ())
        ):
            complete = False
        for index in sorted(rows):
            oids[rows[index]] = None

    alarms = tuple(dict.fromkeys(ALARM_NAMES.get(oid, oid) for oid in oids))
    return AlarmSummary(alarms, tuple(oids), reported and complete)
