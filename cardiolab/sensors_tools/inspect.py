"""Recognise a recording file and suggest what it is.

:func:`inspect_recording` reads any supported file without being told its
format: it is recognised from the **content**, not the extension, so a
renamed file still opens. It returns the recordings found (one for an RR
file or a FIT activity, one per day for an HRV4Training export) and, for
each, the type it probably is, with the reason:

* ``"orthostatic"`` — the heart rate rises and stays higher, with a lying
  and a standing phase long enough for :func:`~cardiolab.protocols.orthostatic.orthostatic_hrv`;
* ``"resting"`` — a stable recording of a few minutes at a resting heart rate;
* ``"workout"`` — a FIT activity with a sport;
* ``"unknown"`` — anything else (too short, too long, heart rate too high,
  no RR intervals). The other protocols (coherence, LSCT, tests…) are chosen
  by the user, never suggested.

Added in 0.12.0.
"""

from __future__ import annotations

import csv
import io
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from cardiolab.sensors_tools import garmin as _garmin
from cardiolab.sensors_tools.hrv4training import parse_hrv4training_csv
from cardiolab.signals.quality import SignalQuality, signal_quality
from cardiolab.signals.rr import RRSeries
from cardiolab.sports import normalize_sport

RECORDING_FORMATS = ("rr_text", "rr_csv", "hrv4training_csv", "garmin_fit")
"""Formats recognised by :func:`inspect_recording`.

* ``"rr_text"`` — one RR interval (ms) per line (Polar H10, Elite HRV…);
* ``"rr_csv"`` — a CSV with an RR column (Polar and Garmin exports share it);
* ``"hrv4training_csv"`` — HRV4Training export, one row per day;
* ``"garmin_fit"`` — FIT activity file (Garmin, training apps).
"""

RECORDING_TYPES = ("resting", "orthostatic", "workout", "unknown")
"""Types :func:`inspect_recording` can suggest."""

MIN_RESTING_SEC = 60.0
"""Shortest recording suggested as resting (HRV4Training records 1 min)."""

MAX_RESTING_SEC = 30 * 60.0
"""Longest recording suggested as resting or orthostatic."""

MAX_RESTING_HR = 100.0
"""Mean heart rate (bpm) above which a recording is not suggested as resting."""

MIN_ORTHOSTATIC_PHASE_SEC = 240.0
"""Shortest lying and standing phase for an orthostatic suggestion.

The default ``min_phase_duration`` of
:func:`~cardiolab.protocols.orthostatic.orthostatic_hrv`: a suggested test
can be analysed.
"""

_FIT_SIGNATURE = b".FIT"
_TEXT_SAMPLE_BYTES = 4096
_CSV_DELIMITERS = ",;\t"
_MIN_NUMERIC_SHARE = 0.9


# ======================
# ERRORS
# ======================


class RecordingError(ValueError):
    """A file :func:`inspect_recording` cannot use (base of the errors below)."""


class UnknownFormatError(RecordingError):
    """The content matches none of the :data:`RECORDING_FORMATS`."""


class UnreadableFileError(RecordingError):
    """The format is recognised but the file is empty, truncated or corrupted."""


class NoRRIntervalsError(RecordingError):
    """The file is readable but holds no usable recording."""


# ======================
# RESULT
# ======================


@dataclass(frozen=True)
class Recording:
    """One recording found in a file.

    Attributes:
        rr: RR intervals, ``None`` when the recording has none (HRV4Training
            summary row, FIT activity without beat intervals).
        date: Day of the recording, ``None`` when the file does not say it
            (RR text and CSV files).
        start: Start time, for FIT activities (UTC, as written in the file).
        n_beats: Number of RR intervals.
        duration_sec: Duration (s): of the RR intervals, or of the FIT
            activity without them.
        quality: Quality of the RR signal
            (:func:`~cardiolab.signals.quality.signal_quality`), ``None``
            without RR intervals.
        suggested_type: One of :data:`RECORDING_TYPES`.
        reason: Why this type is suggested, in one sentence.
        sport: Sport code of a FIT activity
            (:func:`cardiolab.sports.normalize_sport`), ``None`` otherwise.

    """

    rr: RRSeries | None
    date: date | None
    n_beats: int
    duration_sec: float
    quality: SignalQuality | None
    suggested_type: str
    reason: str
    start: datetime | None = None
    sport: str | None = None


@dataclass(frozen=True)
class RecordingInfo:
    """What :func:`inspect_recording` found in a file.

    Attributes:
        source: File name, without directory.
        format: One of :data:`RECORDING_FORMATS`.
        recordings: Recordings in the file, in file order.
        suggested_type: Type of the file as a whole: the type of its
            recordings with RR intervals when they all agree, ``"unknown"``
            otherwise.
        reason: Why this type is suggested.

    """

    source: str
    format: str
    recordings: list[Recording] = field(default_factory=list)
    suggested_type: str = "unknown"
    reason: str = ""


# ======================
# PUBLIC API
# ======================


def inspect_recording(path: str | Path) -> RecordingInfo:
    """Recognise a recording file and suggest its type.

    The format is recognised from the content (see :data:`RECORDING_FORMATS`);
    the extension is ignored. The type is a suggestion for the user to
    confirm (see the module documentation for the rules).

    Args:
        path: Path to the file.

    Returns:
        The format, the recordings found and the suggested type.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        UnknownFormatError: If the content matches no supported format
            (binary file, CSV without RR column, free text…).
        UnreadableFileError: If the file is empty, truncated or corrupted.
        NoRRIntervalsError: If the file holds no usable recording.
        ImportError: For a FIT file when ``fitparse`` is not installed
            (``pip install cardiolab[garmin]``).

    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)

    data = path.read_bytes()
    if not data.strip():
        raise UnreadableFileError(f"{path.name} is empty")

    if len(data) >= 12 and data[8:12] == _FIT_SIGNATURE:
        recordings = [_inspect_fit(path)]
        fmt = "garmin_fit"
    else:
        fmt, recordings = _inspect_text(path, data)

    suggested, reason = _overall_type(recordings)
    return RecordingInfo(
        source=path.name,
        format=fmt,
        recordings=recordings,
        suggested_type=suggested,
        reason=reason,
    )


def suggest_type(rr: RRSeries) -> tuple[str, str]:
    """Suggest the type of an RR recording, with the reason.

    ``"orthostatic"`` when :func:`~cardiolab.protocols.orthostatic.detect_phases`
    finds a rise with a lying and a standing phase of at least
    :data:`MIN_ORTHOSTATIC_PHASE_SEC`; ``"resting"`` between
    :data:`MIN_RESTING_SEC` and :data:`MAX_RESTING_SEC` with a mean heart
    rate below :data:`MAX_RESTING_HR`; ``"unknown"`` otherwise. A workout is
    only recognised from a FIT activity (its sport), never from RR intervals.

    Args:
        rr: The RR intervals.

    Returns:
        ``(type, reason)``.

    """
    duration = rr.duration
    minutes = duration / 60.0
    if duration > MAX_RESTING_SEC:
        return "unknown", (
            f"{minutes:.0f} min recording, longer than a resting measurement "
            f"or an orthostatic test ({MAX_RESTING_SEC / 60:.0f} min at most)"
        )
    orthostatic = _orthostatic_reason(rr)
    if orthostatic is not None:
        return "orthostatic", orthostatic
    if duration < MIN_RESTING_SEC:
        return "unknown", (
            f"{duration:.0f} s recording, shorter than a resting measurement "
            f"({MIN_RESTING_SEC:.0f} s at least)"
        )
    if rr.mean_hr > MAX_RESTING_HR:
        return "unknown", (
            f"mean heart rate {rr.mean_hr:.0f} bpm, too high for a resting "
            f"measurement (below {MAX_RESTING_HR:.0f} bpm)"
        )
    return "resting", (
        f"{minutes:.1f} min at a stable heart rate ({rr.mean_hr:.0f} bpm), "
        "without a change of position"
    )


# ======================
# FORMATS
# ======================


def _inspect_fit(path: Path) -> Recording:
    """Read a FIT activity: beat intervals, per-second records and sport."""
    _garmin._require_fitparse()
    try:
        fitfile = _garmin._fitparse.FitFile(str(path))
        intervals = _garmin._read_hrv(fitfile)
        records = _garmin._read_records(fitfile)
        sport_raw, sub_sport_raw = _garmin._read_sport(fitfile)
    except (ValueError, OSError, EOFError, KeyError, IndexError) as exc:
        raise UnreadableFileError(
            f"{path.name} is a FIT file but cannot be read (truncated or "
            f"corrupted): {exc}"
        ) from exc

    has_activity = records is not None
    rr = _rr_or_none(intervals)
    if rr is None and not has_activity:
        raise NoRRIntervalsError(
            f"{path.name}: FIT file without beat intervals nor activity records"
        )

    sport = normalize_sport(sport_raw, sub_sport_raw) if sport_raw else None
    start = records.start if has_activity else None
    if sport is not None and sport != "other":
        suggested, reason = "workout", f"FIT activity, sport: {sport}"
    elif rr is not None:
        suggested, reason = suggest_type(rr)
    else:
        suggested, reason = (
            "unknown",
            "FIT activity without a sport nor beat intervals",
        )

    return Recording(
        rr=rr,
        date=start.date() if start is not None else None,
        start=start,
        n_beats=len(rr.intervals) if rr is not None else 0,
        duration_sec=_duration(rr, records.duration_sec if has_activity else 0.0),
        quality=signal_quality(rr) if rr is not None else None,
        suggested_type=suggested,
        reason=reason,
        sport=sport,
    )


def _inspect_text(path: Path, data: bytes) -> tuple[str, list[Recording]]:
    """Recognise and read a text file: RR text, RR CSV or HRV4Training."""
    if b"\x00" in data[:_TEXT_SAMPLE_BYTES]:
        raise UnknownFormatError(f"{path.name} is a binary file of an unknown format")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header = lines[0]
    if _is_number(header) or not any(d in header for d in _CSV_DELIMITERS):
        return "rr_text", [_read_rr_text(path, lines)]

    delimiter = _sniff_delimiter(header)
    columns = {
        c.strip().lower(): c for c in next(csv.reader([header], delimiter=delimiter))
    }
    if "date" in columns and any(
        k in columns for k in ("rmssd", "rr intervals", "rr_intervals")
    ):
        return "hrv4training_csv", _read_hrv4training(path)
    rr_column = next((columns[k] for k in columns if "rr" in k), None)
    if rr_column is None:
        raise UnknownFormatError(
            f"{path.name}: CSV without an RR column "
            f"(columns: {', '.join(columns.values())})"
        )
    return "rr_csv", [_read_rr_csv(path, text, delimiter, rr_column)]


def _read_rr_text(path: Path, lines: list[str]) -> Recording:
    """One RR interval per line; a header line is allowed."""
    values = [float(line) for line in lines if _is_number(line)]
    if not values or len(values) < _MIN_NUMERIC_SHARE * len(lines) - 1:
        raise UnknownFormatError(
            f"{path.name} is a text file but not a list of RR intervals"
        )
    return _rr_recording(path, values)


def _read_rr_csv(path: Path, text: str, delimiter: str, rr_column: str) -> Recording:
    """RR column of a CSV (Polar or Garmin export); invalid rows skipped."""
    values: list[float] = []
    try:
        for row in csv.DictReader(io.StringIO(text), delimiter=delimiter):
            value = (row.get(rr_column) or "").strip().replace(",", ".")
            if _is_number(value):
                values.append(float(value))
    except csv.Error as exc:
        raise UnreadableFileError(f"{path.name}: malformed CSV: {exc}") from exc
    return _rr_recording(path, values)


def _read_hrv4training(path: Path) -> list[Recording]:
    """One recording per day; days without RR intervals are kept and flagged."""
    try:
        entries = parse_hrv4training_csv(path)
    except (ValueError, csv.Error, UnicodeDecodeError) as exc:
        raise UnreadableFileError(f"{path.name}: {exc}") from exc
    if not entries:
        raise NoRRIntervalsError(f"{path.name}: HRV4Training export without any entry")

    recordings = []
    for entry in entries:
        rr = _rr_or_none(entry["rr_intervals"] or [])
        if rr is None:
            suggested, reason = (
                "unknown",
                "no RR intervals in this entry (summary-only export)",
            )
        else:
            suggested, reason = suggest_type(rr)
        recordings.append(
            Recording(
                rr=rr,
                date=_parse_date(entry["date"]),
                n_beats=len(rr.intervals) if rr is not None else 0,
                duration_sec=_duration(rr, 0.0),
                quality=signal_quality(rr) if rr is not None else None,
                suggested_type=suggested,
                reason=reason,
            )
        )
    return recordings


# ======================
# INTERNAL HELPERS
# ======================


def _rr_recording(path: Path, values: list[float]) -> Recording:
    """Build the recording of an RR text or CSV file, which gives no date."""
    rr = _rr_or_none(values)
    if rr is None:
        raise NoRRIntervalsError(f"{path.name}: fewer than 2 valid RR intervals")
    suggested, reason = suggest_type(rr)
    return Recording(
        rr=rr,
        date=None,
        n_beats=len(rr.intervals),
        duration_sec=_duration(rr, 0.0),
        quality=signal_quality(rr),
        suggested_type=suggested,
        reason=reason,
    )


def _rr_or_none(values: list[float]) -> RRSeries | None:
    """RR series of the positive values, ``None`` below 2 intervals."""
    positive = [v for v in values if v > 0]
    return RRSeries(positive) if len(positive) >= 2 else None


def _orthostatic_reason(rr: RRSeries) -> str | None:
    """Reason of an orthostatic suggestion, ``None`` without a valid rise."""
    from cardiolab.protocols.orthostatic import detect_phases

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # short phases, physiological values
        try:
            phases = detect_phases(rr)
        except ValueError:
            return None
    supine, standing = phases.supine, phases.standing
    if min(supine.duration_sec, standing.duration_sec) < MIN_ORTHOSTATIC_PHASE_SEC:
        return None
    rise = standing.features.mean_hr - supine.features.mean_hr
    return (
        f"heart rate rises by {rise:.0f} bpm after {supine.duration_sec / 60:.1f} min "
        f"lying, then {standing.duration_sec / 60:.1f} min standing"
    )


def _overall_type(recordings: list[Recording]) -> tuple[str, str]:
    """Type of the file: the one of its recordings with RR intervals, if they agree."""
    if len(recordings) == 1:
        return recordings[0].suggested_type, recordings[0].reason
    without_rr = sum(r.rr is None for r in recordings)
    types = {r.suggested_type for r in recordings if r.rr is not None}
    missing = f"; {without_rr} without RR intervals" if without_rr else ""
    if len(types) == 1:
        (only,) = types
        return (
            only,
            f"all {len(recordings) - without_rr} entries with RR intervals: {only}{missing}",
        )
    if not types:
        return "unknown", f"no entry with RR intervals ({len(recordings)} entries)"
    return "unknown", f"entries of different types: {', '.join(sorted(types))}{missing}"


def _duration(rr: RRSeries | None, fallback: float) -> float:
    """Duration of the RR intervals (s), ``fallback`` without them."""
    return round(float(rr.duration), 1) if rr is not None else round(fallback, 1)


def _sniff_delimiter(header: str) -> str:
    """Delimiter of a CSV header line (comma by default)."""
    try:
        return csv.Sniffer().sniff(header, delimiters=_CSV_DELIMITERS).delimiter
    except csv.Error:
        return ","


def _parse_date(value: str) -> date | None:
    """ISO date at the start of ``value``, ``None`` when it is not one."""
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _is_number(value: str) -> bool:
    """Return ``True`` when ``value`` is a finite number."""
    try:
        number = float(value)
    except ValueError:
        return False
    return number == number and number not in (float("inf"), float("-inf"))
