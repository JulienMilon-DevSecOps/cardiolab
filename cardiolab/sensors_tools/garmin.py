"""Parsers for FIT activity files and Garmin Connect CSV exports.

FIT is the activity format of Garmin devices and of most training apps
(MyWhoosh, Zwift, Wahoo…). Three readers:

* :func:`parse_garmin_fit` — beat-to-beat intervals (``hrv`` messages, only
  recorded by a device paired with a chest strap, HRV logging on);
* :func:`parse_fit_records` — the per-second ``record`` messages: heart rate,
  power, cadence, speed (indoor trainers, power meters);
* :func:`extract_training_session_garmin` — the session summary;

and :func:`merge_fit_records`, which combines two recordings of the same
session (heart rate from the watch, power from the training app), with
:func:`align_from_anchors` to correct the clock of one of them.

See ``docs/sensors/indoor_cycling.md`` for the recording set-ups that give
power, heart rate and beat intervals together.

Requires the optional ``fitdecode`` dependency for FIT file support::

    pip install cardiolab[garmin]

CSV parsing works without any optional dependency.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

try:
    import fitdecode as _fitdecode

    _FITDECODE_AVAILABLE = True
except ImportError:
    _fitdecode = None  # type: ignore[assignment]
    _FITDECODE_AVAILABLE = False

from cardiolab.signals.rr import RRSeries
from cardiolab.sports import normalize_sport

# ======================
# PUBLIC API
# ======================


def parse_garmin_fit(filepath: str | Path) -> RRSeries:
    """Extract RR intervals from a Garmin FIT file.

    Reads ``hrv`` messages embedded in the FIT file and converts the
    beat-to-beat intervals (stored in seconds) to milliseconds.

    Args:
        filepath: Path to the Garmin ``.fit`` file.

    Returns:
        :class:`RRSeries` built from all HRV intervals found in the file.

    Raises:
        ImportError: If ``fitdecode`` is not installed
            (``pip install cardiolab[garmin]``).
        FileNotFoundError: If ``filepath`` does not exist.
        ValueError: If the FIT file contains no HRV messages, or is
            truncated or corrupted.

    """
    rr_intervals = _read_fit(filepath).intervals

    if not rr_intervals:
        raise ValueError(f"No HRV messages found in FIT file: {Path(filepath).name}")

    return RRSeries(rr_intervals)


def parse_garmin_csv(filepath: str | Path) -> RRSeries:
    """Parse a Garmin RR interval CSV export.

    Detects the RR column by scanning the header for any name containing
    ``"rr"`` (case-insensitive).  Positive numeric values are kept; negative,
    zero, and non-numeric entries are silently skipped.

    Args:
        filepath: Path to the Garmin CSV file.

    Returns:
        :class:`RRSeries` built from the valid RR intervals.

    Raises:
        FileNotFoundError: If ``filepath`` does not exist.
        ValueError: If no RR column is found, the file is empty, or no
            valid intervals could be extracted.

    """
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(filepath)

    rr_intervals: list[float] = []

    with open(filepath, newline="") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames is None:
            raise ValueError("Empty or unreadable CSV file")

        fields_lower = {name.lower().strip(): name for name in reader.fieldnames}
        rr_col = next((fields_lower[k] for k in fields_lower if "rr" in k), None)

        if rr_col is None:
            raise ValueError("No RR interval column found in Garmin CSV")

        for row in reader:
            try:
                v = float(row[rr_col])
                if v > 0:
                    rr_intervals.append(v)
            except (ValueError, TypeError):
                continue

    if not rr_intervals:
        raise ValueError(f"No valid RR intervals found in: {filepath.name}")

    return RRSeries(rr_intervals)


@dataclass
class FitRecords:
    """Per-second samples of a FIT activity (``record`` messages).

    Every series has one value per record, ``nan`` where the field is
    missing. A heart rate of 0 (sensor drop-out) is stored as ``nan``; a
    power or cadence of 0 is a real value (freewheeling) and is kept.

    Attributes:
        start: Timestamp of the first record (UTC, as written in the file).
        time_sec: Seconds since the first record.
        heart_rate: Heart rate (bpm).
        power: Power (W).
        cadence: Cadence (rpm, or steps per minute for running).
        speed: Speed (m/s; ``enhanced_speed`` when present).
        sport: Sport code of the reference list (``"other"`` if absent).
        sport_raw: FIT ``sport`` value as read, for diagnosis.
        timer_sec: Time of the watch's timer (s), pauses excluded, as written
            in the file; ``None`` without a usable value, and for merged
            recordings. Added in 0.17.2.

    """

    start: datetime
    time_sec: np.ndarray
    heart_rate: np.ndarray
    power: np.ndarray
    cadence: np.ndarray
    speed: np.ndarray
    sport: str = "other"
    sport_raw: str | None = None
    timer_sec: float | None = None

    @property
    def duration_sec(self) -> float:
        """Time between the first and the last record (s)."""
        return float(self.time_sec[-1]) if len(self.time_sec) else 0.0

    def has(self, field: str) -> bool:
        """Return ``True`` when ``field`` has at least one recorded value."""
        return bool(np.any(np.isfinite(getattr(self, field))))

    def intensity(self, field: str = "power") -> tuple[np.ndarray, np.ndarray]:
        """Return ``(time_sec, values)`` of ``field`` without missing samples.

        Ready for the ``intensity`` argument of
        :func:`cardiolab.protocols.dfa_thresholds.dfa_thresholds`, whose time
        counts from the first beat: both start at the beginning of the
        activity when the beats come from the same file
        (:func:`parse_garmin_fit`).

        Args:
            field: ``"power"`` (W), ``"speed"`` (m/s), ``"cadence"`` or
                ``"heart_rate"``.

        Raises:
            ValueError: If ``field`` is unknown or has no recorded value.

        """
        if field not in ("power", "speed", "cadence", "heart_rate"):
            raise ValueError(f"Unknown record field: {field!r}")
        values = getattr(self, field)
        ok = np.isfinite(values)
        if not np.any(ok):
            raise ValueError(f"No {field} recorded in this file")
        return self.time_sec[ok], values[ok]


def parse_fit_records(filepath: str | Path) -> FitRecords:
    """Read the per-second samples of a FIT activity file.

    Works with any FIT activity: Garmin watches and bike computers, indoor
    training apps (tested with a MyWhoosh export: power, cadence, speed and
    heart rate at 1 Hz).

    Args:
        filepath: Path to the ``.fit`` file.

    Returns:
        :class:`FitRecords` with heart rate, power, cadence and speed.

    Raises:
        ImportError: If ``fitdecode`` is not installed.
        FileNotFoundError: If ``filepath`` does not exist.
        ValueError: If the file has no timestamped ``record`` message, or is
            truncated or corrupted.

    """
    content = _read_fit(filepath)
    records = content.records
    if records is None:
        raise ValueError(
            f"No timestamped record messages in FIT file: {Path(filepath).name}"
        )
    records.sport = normalize_sport(content.sport, content.sub_sport)
    records.sport_raw = content.sport
    records.timer_sec = content.timer_sec
    return records


RECORD_FIELDS = ("heart_rate", "power", "cadence", "speed")
"""Series of :class:`FitRecords`, in the order :func:`merge_fit_records` fills them."""

TIMER_MARGIN_SEC = 60.0
"""Most time (s) the watch's timer may exceed the records; beyond, it is ignored."""

PAUSE_GAP_SEC = 30.0
"""Gap (s) between two records beyond which the recording was paused."""

MERGE_MAX_GAP_SEC = 30.0
"""Longest gap (s) bridged by interpolation when merging two recordings."""


def merge_fit_records(
    first: FitRecords,
    second: FitRecords,
    *,
    second_offset_sec: float = 0.0,
    second_time_scale: float = 1.0,
    clock: str = "first",
    span: str = "overlap",
    max_gap_sec: float = MERGE_MAX_GAP_SEC,
) -> FitRecords:
    """Merge two recordings of the same session into one, on a 1-second grid.

    Set-up C of ``docs/sensors/indoor_cycling.md``: the watch records the
    heart rate (chest strap), the training app records the power. Both files
    are aligned on their **timestamps** (UTC, as written in the files) and
    resampled every second.

    Each series comes from the first file that has it (``first`` wins when
    both do): heart rate from the watch, power, cadence and speed from the
    app. Gaps up to ``max_gap_sec`` are filled by linear interpolation —
    watches in "smart recording" write a sample only every 1–15 s; longer
    gaps (pause, sensor drop-out) stay ``nan``. Outside the period a file
    covers, its series are ``nan``.

    **Clock correction.** A time ``t`` of ``second`` (seconds since its own
    start) is placed at ``second_offset_sec + second_time_scale × t`` seconds
    after its written start, on the clock of ``first``. The offset corrects a
    start time written late or early; the scale corrects a recording that
    drifts from the watch (MyWhoosh, author's test of 2026-11-12: about 35 s
    lost over 15 min, scale ≈ 0.96). The correction is linear: a drift that
    is not regular is only averaged out between the landmarks. Both can be
    computed from two landmarks with :func:`align_from_anchors`.

    Beat intervals (``hrv`` messages) are not part of the records: read them
    with :func:`parse_garmin_fit` from the watch file. They start with the
    watch recording, while ``time_sec`` of the result counts from its own
    ``start``: with ``clock="first"``, add
    ``(merged.start - watch.start).total_seconds()`` to the merged times
    before pairing them with the beats.

    Args:
        first: Recording that takes precedence (usually the watch).
        second: Other recording (usually the training app).
        second_offset_sec: Seconds added to the times of ``second`` to
            correct a clock difference between the two devices (positive when
            its clock is behind).
        second_time_scale: Real seconds (clock of ``first``) per recorded
            second of ``second``; 1.0 when both clocks run at the same rate.
        clock: Clock of the result's ``time_sec``: ``"first"`` (real time of
            the watch) or ``"second"`` (the app's time, the one shown on its
            screen — use it when a protocol was timed on the app, like the
            LSCT stages). One step of the grid is one second of that clock.
        span: Period of the result: ``"overlap"`` (only the seconds both
            files cover), ``"first"`` (the whole of ``first`` — keeps, for
            instance, a seated recovery recorded by the watch after the app
            stopped) or ``"all"`` (from the earliest start to the latest end).
        max_gap_sec: Longest gap filled by interpolation (s, on ``clock``).

    Returns:
        :class:`FitRecords` at 1 Hz on ``clock``. ``start`` is the real time
        (clock of ``first``) of its first sample.

    Raises:
        ValueError: If the two recordings do not overlap, ``max_gap_sec`` is
            negative, ``second_time_scale`` is not positive, or ``clock`` /
            ``span`` is unknown.

    """
    if max_gap_sec < 0:
        raise ValueError("max_gap_sec must not be negative")
    if not second_time_scale > 0:
        raise ValueError(f"second_time_scale must be positive, got {second_time_scale}")
    if clock not in ("first", "second"):
        raise ValueError(f"clock must be 'first' or 'second', got {clock!r}")
    if span not in ("overlap", "first", "all"):
        raise ValueError(f"span must be 'overlap', 'first' or 'all', got {span!r}")

    # Times of both recordings in seconds since first.start (clock of first)
    second_shift = (second.start - first.start).total_seconds() + second_offset_sec
    abs_first = np.asarray(first.time_sec, dtype=float)
    abs_second = second_shift + second_time_scale * np.asarray(
        second.time_sec, dtype=float
    )

    def to_clock(t_abs: np.ndarray) -> np.ndarray:
        if clock == "first":
            return t_abs
        return (t_abs - second_shift) / second_time_scale

    t_first, t_second = to_clock(abs_first), to_clock(abs_second)
    overlap_start = max(t_first[0], t_second[0])
    overlap_end = min(t_first[-1], t_second[-1])
    if overlap_end <= overlap_start:
        raise ValueError("The two recordings do not overlap in time")
    lo, hi = {
        "overlap": (overlap_start, overlap_end),
        "first": (t_first[0], t_first[-1]),
        "all": (min(t_first[0], t_second[0]), max(t_first[-1], t_second[-1])),
    }[span]
    t_start, t_end = np.ceil(lo), np.floor(hi)
    grid = np.arange(t_start, t_end + 1.0)

    series: dict[str, np.ndarray] = {}
    for field in RECORD_FIELDS:
        source, times = (first, t_first) if first.has(field) else (second, t_second)
        series[field] = _resample(times, getattr(source, field), grid, max_gap_sec)

    sport, sport_raw = (
        (first.sport, first.sport_raw)
        if first.sport != "other"
        else (second.sport, second.sport_raw)
    )
    real_start = (
        float(t_start)
        if clock == "first"
        else (second_shift + second_time_scale * float(t_start))
    )
    return FitRecords(
        start=first.start + timedelta(seconds=real_start),
        time_sec=grid - t_start,
        sport=sport,
        sport_raw=sport_raw,
        **series,
    )


def align_from_anchors(
    first: FitRecords,
    second: FitRecords,
    anchors: list[tuple[float, float]] | tuple[tuple[float, float], ...],
) -> tuple[float, float]:
    """Clock correction of ``second`` from landmarks seen in both recordings.

    A landmark is one moment located in each file, in seconds since the
    start of that file — for an indoor session: the first pedal stroke (power
    rises in the app, heart rate starts rising on the watch a few seconds
    later), or stopping pedalling at the end of an LSCT (the heart rate
    starts to fall). One landmark gives the offset only; two or more also
    give the scale (least squares when more than two).

    Args:
        first: Recording used as the reference clock (usually the watch).
        second: Recording to correct (usually the training app).
        anchors: ``(first_sec, second_sec)`` pairs.

    Returns:
        ``(second_offset_sec, second_time_scale)`` for
        :func:`merge_fit_records`.

    Raises:
        ValueError: Without any landmark, or with landmarks that give a
            non-positive scale (same time twice in ``second``, or order
            reversed).

    """
    pairs = np.asarray(anchors, dtype=float).reshape(-1, 2)
    if len(pairs) == 0:
        raise ValueError("At least one anchor is needed")
    shift = (second.start - first.start).total_seconds()
    f, s = pairs[:, 0], pairs[:, 1]
    if len(pairs) == 1:
        scale = 1.0
    else:
        if np.ptp(s) == 0:
            raise ValueError(
                "The anchors must be at different times in the second file"
            )
        scale = float(np.polyfit(s, f, 1)[0])
        if not scale > 0:
            raise ValueError(
                f"The anchors give a non-positive time scale ({scale:.3f})"
            )
    offset = float(np.mean(f - scale * s)) - shift
    return offset, scale


def extract_training_session_garmin(filepath: str | Path) -> dict:
    """Extract a training session summary from a Garmin FIT file.

    Reads ``record`` messages (sampled at ~1 Hz) to compute heart rate and
    power statistics, and the ``session`` / ``sport`` messages for the
    duration and the sport of the activity.

    Since 0.6.0 the heart rate is optional: a file without it (indoor app
    recording power only, watch not paired) gives ``hr_mean = None`` — the
    session can still be saved, its heart-rate load stays pending. Heart rate
    values of 0 (sensor drop-outs) are ignored.

    Args:
        filepath: Path to the ``.fit`` file.

    Returns:
        Dictionary with keys:

        * ``"start_time"`` (:class:`~datetime.datetime`) — time of the first
          record, in UTC **with its time zone**. Saved with the session, it
          recognises a file already imported. Added in 0.17.0.
        * ``"duration_min"`` (:class:`float`) — time of the watch's timer in
          minutes, **pauses excluded** (since 0.17.2); summed over the
          sessions of a multisport file. Without a usable timer, time between
          the first and the last record. The timer is not usable when it is
          missing (even in one of several sessions), zero, or longer than the
          records by more than :data:`TIMER_MARGIN_SEC`.
        * ``"elapsed_min"`` (:class:`float`) — time between the first and the
          last record in minutes, pauses included; never below
          ``"duration_min"``. Added in 0.17.2.
        * ``"hr_mean"`` / ``"hr_max"`` (:class:`float` | ``None``) — mean and
          maximum heart rate (bpm), ``None`` without heart rate. Since
          0.17.3 the means are weighted by time: each record counts until
          the next one, and the pauses (no record for more than
          :data:`PAUSE_GAP_SEC`) do not count.
        * ``"hr_peak"`` (:class:`float` | ``None``) — highest heart rate
          held 5 s (:func:`cardiolab.analytics.hr_max.sustained_peak`), the
          value stored for the HRmax observed in sessions. Added in 0.10.0.
        * ``"power_mean"`` / ``"power_max"`` (:class:`float` | ``None``) —
          mean (weighted by time) and maximum power (W), ``None`` without
          power.
        * ``"sport"`` (:class:`str`) — sport code of the reference list
          (:func:`cardiolab.sports.normalize_sport` of the FIT ``sport`` and
          ``sub_sport`` fields); ``"other"`` when the file has no sport.
        * ``"sport_raw"`` (:class:`str` | ``None``) — FIT ``sport`` value as
          read from the file, for diagnosis.

    Raises:
        ImportError: If ``fitdecode`` is not installed.
        FileNotFoundError: If ``filepath`` does not exist.
        ValueError: If the file has no timestamped ``record`` message, or is
            truncated or corrupted.

    """
    rec = parse_fit_records(filepath)
    active_sec = _active_duration(rec)
    return {
        "start_time": rec.start.replace(tzinfo=UTC),
        "duration_min": round(active_sec / 60.0, 2),
        "elapsed_min": round(max(rec.duration_sec, active_sec) / 60.0, 2),
        "hr_mean": _time_weighted_mean(rec.time_sec, rec.heart_rate),
        "hr_max": _finite_max(rec.heart_rate),
        "hr_peak": _held_peak(rec),
        "power_mean": _time_weighted_mean(rec.time_sec, rec.power),
        "power_max": _finite_max(rec.power),
        "sport": rec.sport,
        "sport_raw": rec.sport_raw,
    }


# ======================
# INTERNAL HELPERS
# ======================


def _active_duration(rec: FitRecords) -> float:
    """Time of the watch's timer (s), or of the records when it is not usable.

    A timer cannot run longer than the activity: a larger value is wrong, or
    comes from a repeated ``session`` message.
    """
    timer = rec.timer_sec
    if timer is None or timer > rec.duration_sec + TIMER_MARGIN_SEC:
        return rec.duration_sec
    return timer


def _total_timer(timers: list) -> float | None:
    """Sum of the timers of the ``session`` messages (s).

    ``None`` without a session, or when one of them has no positive timer:
    the sum would be too short.
    """
    values = [_as_float(t) for t in timers]
    if not values or not all(math.isfinite(v) and v > 0 for v in values):
        return None
    return sum(values)


def _held_peak(rec: FitRecords) -> float | None:
    """Highest heart rate held 5 s, rounded to 0.1 bpm (``None`` without one)."""
    from cardiolab.analytics.hr_max import sustained_peak

    peak = sustained_peak(rec.time_sec, rec.heart_rate)
    return round(peak.hr_max, 1) if math.isfinite(peak.hr_max) else None


@dataclass
class _FitContent:
    """What cardiolab reads from a FIT file, in one pass."""

    intervals: list[float]
    records: FitRecords | None
    sport: str | None
    sub_sport: str | None
    timer_sec: float | None


def _read_fit(filepath: str | Path) -> _FitContent:
    """Read the beat intervals, records, sport and timer of a FIT file.

    The file is read once. Its CRC is checked: a truncated or corrupted file
    raises ``ValueError`` instead of giving part of its content.

    Raises:
        ImportError: If ``fitdecode`` is not installed.
        FileNotFoundError: If ``filepath`` does not exist.
        ValueError: If the file is truncated or corrupted.

    """
    _require_fit_reader()
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(filepath)

    intervals: list[float] = []
    rows: list[tuple] = []
    sports: dict[str, tuple[str, str | None]] = {}
    timers: list = []  # one per session message
    try:
        with _fitdecode.FitReader(
            str(filepath), check_crc=_fitdecode.CrcCheck.ENABLED
        ) as reader:
            for frame in reader:
                if not isinstance(frame, _fitdecode.FitDataMessage):
                    continue
                if frame.name == "hrv":
                    intervals.extend(_hrv_intervals(_value(frame, "time")))
                elif frame.name == "record":
                    row = _record_row(frame)
                    if row is not None:
                        rows.append(row)
                elif frame.name in ("session", "sport"):
                    if frame.name == "session":
                        timers.append(_value(frame, "total_timer_time"))
                    sport = _value(frame, "sport")
                    if sport is not None and frame.name not in sports:
                        sub_sport = _value(frame, "sub_sport")
                        sports[frame.name] = (
                            str(sport),
                            str(sub_sport) if sub_sport is not None else None,
                        )
    except (_fitdecode.FitError, TypeError, ValueError, KeyError, IndexError) as exc:
        raise ValueError(
            f"{filepath.name} is a FIT file but cannot be read (truncated or "
            f"corrupted): {exc}"
        ) from exc

    # The session message describes the activity; the sport message is a fallback
    sport, sub_sport = sports.get("session") or sports.get("sport") or (None, None)
    return _FitContent(
        intervals, _records(rows), sport, sub_sport, _total_timer(timers)
    )


def _value(frame, name: str):
    """Value of a field of a FIT message, ``None`` when it is absent."""
    return frame.get_value(name, fallback=None)


def _hrv_intervals(value) -> list[float]:
    """Beat intervals of one ``hrv`` message (seconds), in milliseconds."""
    if value is None:
        return []
    values = value if isinstance(value, (tuple, list)) else (value,)
    return [v * 1000.0 for v in values if v is not None and v > 0]


def _record_row(frame) -> tuple | None:
    """``(time, heart rate, power, cadence, speed)`` of a ``record`` message.

    ``None`` without a timestamp. The time is in UTC, without a time zone, as
    written in the file.
    """
    ts = _value(frame, "timestamp")
    if not isinstance(ts, datetime):
        return None
    h = _value(frame, "heart_rate")
    spd = _value(frame, "enhanced_speed")
    return (
        ts.replace(tzinfo=None),
        float(h) if h else np.nan,  # 0 = drop-out
        _as_float(_value(frame, "power")),
        _as_float(_value(frame, "cadence")),
        _as_float(spd if spd is not None else _value(frame, "speed")),
    )


def _records(rows: list[tuple]) -> FitRecords | None:
    """Per-second samples of the ``record`` rows, or ``None`` if there is none."""
    if not rows:
        return None
    t0 = rows[0][0]
    stamps, hr, power, cadence, speed = zip(*rows, strict=True)
    return FitRecords(
        start=t0,
        time_sec=np.array([(t - t0).total_seconds() for t in stamps]),
        heart_rate=np.array(hr),
        power=np.array(power),
        cadence=np.array(cadence),
        speed=np.array(speed),
    )


def _resample(
    times: np.ndarray, values: np.ndarray, grid: np.ndarray, max_gap_sec: float
) -> np.ndarray:
    """Interpolate ``values`` on ``grid``; ``nan`` across gaps longer than ``max_gap_sec``."""
    values = np.asarray(values, dtype=float)
    ok = np.isfinite(values)
    out = np.full(len(grid), np.nan)
    if not np.any(ok):
        return out
    t, v = times[ok], values[ok]
    inside = (grid >= t[0]) & (grid <= t[-1])
    out[inside] = np.interp(grid[inside], t, v)
    # Distance from each grid point to the samples around it
    right = np.searchsorted(t, grid[inside], side="left")
    right = np.clip(right, 0, len(t) - 1)
    left = np.clip(right - 1, 0, len(t) - 1)
    exact = t[right] == grid[inside]
    gap = np.where(exact, 0.0, t[right] - t[left])
    out[np.flatnonzero(inside)[gap > max_gap_sec]] = np.nan
    return out


def _as_float(value) -> float:
    """Return ``value`` as a float, ``nan`` when missing."""
    return float(value) if value is not None else np.nan


def _time_weighted_mean(time_sec: np.ndarray, values: np.ndarray) -> float | None:
    """Mean of the finite values over time, rounded to 0.1 (``None`` without any).

    Each value counts for the time until the next record: with smart
    recording, a watch writes more records while the values change. Before a
    pause (:data:`PAUSE_GAP_SEC`) and at the end, it counts for the usual
    (median) interval of the file. The time of a missing value is left out.
    """
    ok = np.isfinite(values)
    if not ok.any():
        return None
    weights = np.ones(len(values))
    gaps = np.diff(time_sec)
    usual = gaps[(gaps > 0) & (gaps <= PAUSE_GAP_SEC)]
    if len(usual):
        interval = float(np.median(usual))
        weights[:-1] = np.where(gaps > PAUSE_GAP_SEC, interval, np.maximum(gaps, 0.0))
        weights[-1] = interval
    if weights[ok].sum() <= 0:
        weights = np.ones(len(values))
    return round(float(np.average(values[ok], weights=weights[ok])), 1)


def _finite_max(values: np.ndarray) -> float | None:
    """Maximum of the finite values, or ``None`` without any."""
    ok = values[np.isfinite(values)]
    return float(ok.max()) if len(ok) else None


def _require_fit_reader() -> None:
    """Raise ImportError if fitdecode, the FIT reader, is not available."""
    if not _FITDECODE_AVAILABLE:
        raise ImportError(
            "fitdecode is required for Garmin FIT support: pip install cardiolab[garmin]"
        )
