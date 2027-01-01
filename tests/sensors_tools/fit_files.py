"""Build FIT activity files for the tests: invented values, no real recording.

A minimal encoder of the FIT protocol (Garmin's binary activity format): a
file header, then definition and data messages, then a CRC. It writes the
messages cardiolab reads: ``file_id``, ``record`` (time, heart rate, power,
cadence, speed), ``hrv`` (beat intervals), ``session`` and ``sport`` (sport
and sub-sport, and the timer of a session). The files are read by the real FIT reader, as the users'
files are.
"""

from __future__ import annotations

import struct
from datetime import UTC, datetime

_FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
_CRC_TABLE = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)  # fmt: skip

# Base types of the FIT profile: (code, struct format, invalid value)
_ENUM = (0x00, "B", 0xFF)
_UINT8 = (0x02, "B", 0xFF)
_UINT16 = (0x84, "H", 0xFFFF)
_UINT32 = (0x86, "I", 0xFFFFFFFF)
_HRV_PER_MESSAGE = 5

# Values of the FIT profile ``sport`` and ``sub_sport`` enums used by the tests
SPORTS = {
    "generic": 0,
    "running": 1,
    "cycling": 2,
    "swimming": 5,
    "soccer": 7,
    "training": 10,
    "meditation": 67,
}
SUB_SPORTS = {
    "generic": 0,
    "trail": 3,
    "road": 7,
    "mountain": 8,
    "lap_swimming": 17,
    "strength_training": 20,
    "virtual_activity": 58,
}

START = datetime(2026, 1, 15, 6, 30, tzinfo=UTC)

# Fields of a ``record`` message: number, base type, scale
_RECORD_FIELDS = {
    "timestamp": (253, _UINT32, 1),
    "heart_rate": (3, _UINT8, 1),
    "cadence": (4, _UINT8, 1),
    "speed": (6, _UINT16, 1000),
    "power": (7, _UINT16, 1),
    "enhanced_speed": (73, _UINT32, 1000),
}


def _crc(data: bytes, crc: int = 0) -> int:
    for byte in data:
        for nibble in (byte & 0xF, byte >> 4):
            low = _CRC_TABLE[crc & 0xF]
            crc = ((crc >> 4) & 0x0FFF) ^ low ^ _CRC_TABLE[nibble]
    return crc


def _stamp(moment: datetime) -> int:
    return int((moment - _FIT_EPOCH).total_seconds())


class _Writer:
    """Definition and data messages, one local type per message layout."""

    def __init__(self) -> None:
        self.body = b""
        self._locals: dict[tuple, int] = {}

    def message(self, number: int, fields: list[tuple[int, tuple, int, int]]) -> None:
        """Write one message; ``fields`` are ``(number, type, count, value…)``."""
        layout = (number, tuple((f[0], f[1][0], f[2]) for f in fields))
        if layout not in self._locals:
            local = len(self._locals)
            if local > 15:
                raise ValueError("too many message layouts for this test encoder")
            self._locals[layout] = local
            size = [struct.calcsize(f[1][1]) * f[2] for f in fields]
            self.body += struct.pack("<BBBHB", 0x40 | local, 0, 0, number, len(fields))
            self.body += b"".join(
                struct.pack("<BBB", f[0], s, f[1][0])
                for f, s in zip(fields, size, strict=True)
            )
        local = self._locals[layout]
        data = b"".join(struct.pack(f"<{f[2]}{f[1][1]}", *f[3:]) for f in fields)
        self.body += struct.pack("<B", local) + data


def _record_fields(row: dict) -> list[tuple]:
    fields = []
    for name, (number, base, scale) in _RECORD_FIELDS.items():
        if name not in row:
            continue
        value = row[name]
        if name == "timestamp":
            value = _stamp(value)
        elif value is None:
            value = base[2]
        else:
            value = round(value * scale)
        fields.append((number, base, 1, value))
    return fields


def _enum(table: dict[str, int], value: str | int | None) -> int:
    if value is None:
        return _ENUM[2]
    return table[value] if isinstance(value, str) else value


def fit_file(
    rr_ms: list[float] | tuple[float, ...] = (),
    *,
    records: list[dict] | None = None,
    session: tuple[str | int | None, str | int | None] | None = None,
    sport_msg: tuple[str | int | None, str | int | None] | None = None,
    timers: list[float | None] | None = None,
    start: datetime = START,
) -> bytes:
    """Return a FIT activity file.

    Args:
        rr_ms: Beat intervals (ms), written in ``hrv`` messages.
        records: ``record`` messages, one dict each with any of ``timestamp``
            (aware datetime), ``heart_rate``, ``power``, ``cadence``, ``speed``
            and ``enhanced_speed`` (m/s); ``None`` writes the field as
            invalid, a missing key leaves the field out.
        session: ``(sport, sub_sport)`` of a ``session`` message, as names of
            :data:`SPORTS` / :data:`SUB_SPORTS` or profile numbers.
        sport_msg: Same, for a ``sport`` message.
        timers: ``total_timer_time`` (s) of the ``session`` messages, one
            message each; ``None`` writes the field as invalid. Without
            ``timers``, ``session`` is written once without this field.
        start: Time of the ``file_id`` message (UTC).

    """
    w = _Writer()
    w.message(0, [(0, _ENUM, 1, 4), (4, _UINT32, 1, _stamp(start))])  # activity
    for row in records or []:
        w.message(20, _record_fields(row))
    values = [round(v) for v in rr_ms]
    for i in range(0, len(values), _HRV_PER_MESSAGE):
        chunk = values[i : i + _HRV_PER_MESSAGE]
        chunk += [_UINT16[2]] * (_HRV_PER_MESSAGE - len(chunk))
        w.message(78, [(0, _UINT16, _HRV_PER_MESSAGE, *chunk)])
    if sport_msg is not None:
        sport, sub = sport_msg
        w.message(
            12,
            [
                (0, _ENUM, 1, _enum(SPORTS, sport)),
                (1, _ENUM, 1, _enum(SUB_SPORTS, sub)),
            ],
        )
    if session is not None or timers is not None:
        sport, sub = session or (None, None)
        fields = [
            (253, _UINT32, 1, _stamp(start)),
            (5, _ENUM, 1, _enum(SPORTS, sport)),
            (6, _ENUM, 1, _enum(SUB_SPORTS, sub)),
        ]
        if timers is None:
            w.message(18, fields)
        for timer in timers or []:
            value = _UINT32[2] if timer is None else round(timer * 1000)
            w.message(18, [*fields, (8, _UINT32, 1, value)])
    header = struct.pack("<BBHI4s", 14, 0x20, 2132, len(w.body), b".FIT")
    header += struct.pack("<H", _crc(header))
    data = header + w.body
    return data + struct.pack("<H", _crc(data))


def write_fit(path, *args, **kwargs):
    """Write :func:`fit_file` to ``path`` and return the path."""
    path.write_bytes(fit_file(*args, **kwargs))
    return path
