"""Recognise a recording file and suggest what it is.

:func:`inspect_recording` reads any supported file without being told its
format: it is recognised from the **content**, not the extension, so a
renamed file still opens. It returns the recordings found (one for an RR
file or a FIT activity, one per day for an HRV4Training export) and, for
each, the type it probably is, with the reason:

* ``"orthostatic"`` — the heart rate rises and stays higher, at a standing
  rest level, with a lying and a standing phase long enough for
  :func:`~cardiolab.protocols.orthostatic.orthostatic_hrv`;
* ``"resting"`` — a few minutes at a stable, resting heart rate;
* ``"workout"`` — a FIT activity with a sport;
* ``"unknown"`` — anything else (too short, too long, heart rate too high or
  drifting, slow paced breathing, no RR intervals): the user chooses.

Only the morning measurement and the orthostatic test are recognised from RR
intervals. Recordings during or after an effort (recovery, cardiac drift,
LSCT, DFA thresholds, HRmax test…) give ``"unknown"`` — the reason says when
the heart rate is the one of an effort — and the user chooses the protocol:
``"unknown"`` never prevents recording a file under any protocol.

Added in 0.12.0.
"""

from __future__ import annotations

import csv
import io
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import numpy as np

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

MAX_RR_MS = 10_000.0
"""Longest value (ms) read as an RR interval; longer ones are dropped.

Ten seconds never separate two heart beats: such a value is a damaged file,
not an artefact to correct. Values between 2 000 and 10 000 ms are kept, as
artefact correction handles them (a missed beat doubles an interval). Values
of zero or below are dropped as well.
"""

MIN_RESTING_SEC = 60.0
"""Shortest recording suggested as resting (HRV4Training records 1 min)."""

MAX_RESTING_SEC = 30 * 60.0
"""Longest recording suggested as resting or orthostatic."""

MAX_RESTING_HR = 100.0
"""Mean heart rate (bpm) above which a recording is not suggested as resting."""

MAX_RESTING_DRIFT_BPM = 10.0
"""Largest change of heart rate (bpm) between the first and the last third
of a resting recording, up or down. The rise ``detect_phases`` takes for a
change of position; real morning measurements drift by 3 bpm at most.
"""

MAX_STANDING_HR = 110.0
"""Highest mean heart rate (bpm) of the standing phase of an orthostatic test.

Standing at rest the heart rate rises by 10 to 30 bpm and settles, usually
below 100 bpm; higher, the rise is an effort (warm-up, easy pedalling).
"""

PACED_BREATHING_SCORE = 40.0
"""Coherence score (%) from which a rest is taken for paced breathing.

Cardiac coherence (5-5 breathing) and the deep-breathing test of the Ewing
battery breathe at 6 breaths/min: the heart rate swings in one large wave
near 0.1 Hz. Real resting recordings score 5–22 % over 5 min and 40 % at most
over 1 min; paced breathing scores 40–95 %.
"""

PACED_BREATHING_HZ = (0.07, 0.13)
"""Frequency band (Hz) of the coherence peak for paced breathing (4–8 breaths/min)."""

MIN_ORTHOSTATIC_PHASE_SEC = 240.0
"""Shortest lying and standing phase for an orthostatic suggestion.

The default ``min_phase_duration`` of
:func:`~cardiolab.protocols.orthostatic.orthostatic_hrv`: a suggested test
can be analysed.
"""

_EFFORT = (
    ": an effort? Choose the protocol (recovery, cardiac drift, LSCT, "
    "DFA thresholds, HRmax test…)"
)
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


class RecordingTooLongError(RecordingError):
    """A recording has more beats than ``max_beats`` (added in 0.15.0)."""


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


def inspect_recording(path: str | Path, max_beats: int | None = None) -> RecordingInfo:
    """Recognise a recording file and suggest its type.

    The format is recognised from the content (see :data:`RECORDING_FORMATS`);
    the extension is ignored. The type is a suggestion for the user to
    confirm (see the module documentation for the rules).

    Args:
        path: Path to the file.
        max_beats: Most RR intervals a recording may hold, counted once the
            file is read and before any analysis (type, quality, phases),
            whose cost grows with the number of beats. ``None`` (default):
            no limit. Added in 0.15.0.

    Returns:
        The format, the recordings found and the suggested type.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        UnknownFormatError: If the content matches no supported format
            (binary file, CSV without RR column, free text…).
        UnreadableFileError: If the file is empty, truncated or corrupted.
        NoRRIntervalsError: If the file holds no usable recording.
        RecordingTooLongError: If a recording has more than ``max_beats``
            RR intervals (an HRV4Training export: any of its days).
        ValueError: If ``max_beats`` is below 1.
        ImportError: For a FIT file when ``fitdecode`` is not installed
            (``pip install cardiolab[garmin]``).

    """
    if max_beats is not None and max_beats < 1:
        raise ValueError(f"max_beats must be at least 1, got {max_beats}")
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)

    data = path.read_bytes()
    if not data.strip():
        raise UnreadableFileError(f"{path.name} is empty")

    if len(data) >= 12 and data[8:12] == _FIT_SIGNATURE:
        recordings = [_inspect_fit(path, max_beats)]
        fmt = "garmin_fit"
    else:
        fmt, recordings = _inspect_text(path, data, max_beats)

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

    Rules, in this order:

    1. longer than :data:`MAX_RESTING_SEC` → ``"unknown"``;
    2. :func:`~cardiolab.protocols.orthostatic.detect_phases` finds a rise
       with a lying and a standing phase of at least
       :data:`MIN_ORTHOSTATIC_PHASE_SEC` → ``"orthostatic"``, unless the
       standing heart rate is above :data:`MAX_STANDING_HR` (an effort) →
       ``"unknown"``;
    3. shorter than :data:`MIN_RESTING_SEC` → ``"unknown"``;
    4. mean heart rate above :data:`MAX_RESTING_HR` (an effort) → ``"unknown"``;
    5. heart rate changing by more than :data:`MAX_RESTING_DRIFT_BPM` between
       the first and the last third → ``"unknown"``;
    6. coherence score of at least :data:`PACED_BREATHING_SCORE` with its peak
       in :data:`PACED_BREATHING_HZ` (paced breathing: cardiac coherence,
       deep-breathing test) → ``"unknown"``;
    7. otherwise ``"resting"``.

    A workout is only recognised from a FIT activity (its sport), never from
    RR intervals; the protocols with an effort are chosen by the user.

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
            + (_EFFORT if rr.mean_hr > MAX_RESTING_HR else "")
        )
    orthostatic = _orthostatic(rr)
    if orthostatic is not None:
        return orthostatic
    if duration < MIN_RESTING_SEC:
        return "unknown", (
            f"{duration:.0f} s recording, shorter than a resting measurement "
            f"({MIN_RESTING_SEC:.0f} s at least)"
        )
    if rr.mean_hr > MAX_RESTING_HR:
        return "unknown", (
            f"mean heart rate {rr.mean_hr:.0f} bpm, too high for a resting "
            f"measurement (below {MAX_RESTING_HR:.0f} bpm)" + _EFFORT
        )
    drift = _hr_drift(rr)
    if abs(drift) > MAX_RESTING_DRIFT_BPM:
        direction = "rises" if drift > 0 else "falls"
        return "unknown", (
            f"heart rate {direction} by {abs(drift):.0f} bpm between the start and "
            f"the end, not stable enough for a resting measurement "
            f"({MAX_RESTING_DRIFT_BPM:.0f} bpm at most)"
        )
    paced = _paced_breathing(rr)
    if paced is not None:
        return "unknown", paced
    return "resting", (
        f"{minutes:.1f} min at a stable heart rate ({rr.mean_hr:.0f} bpm), "
        "without a change of position"
    )


# ======================
# FORMATS
# ======================


def _inspect_fit(path: Path, max_beats: int | None) -> Recording:
    """Read a FIT activity: beat intervals, per-second records and sport."""
    try:
        content = _garmin._read_fit(path)
    except (ValueError, OSError, EOFError) as exc:
        raise UnreadableFileError(str(exc)) from exc
    intervals, records = content.intervals, content.records
    sport_raw, sub_sport_raw = content.sport, content.sub_sport

    has_activity = records is not None
    rr = _rr_or_none(intervals, max_beats, path)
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


def _inspect_text(
    path: Path, data: bytes, max_beats: int | None
) -> tuple[str, list[Recording]]:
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
        return "rr_text", [_read_rr_text(path, lines, max_beats)]

    delimiter = _sniff_delimiter(header)
    columns = {
        c.strip().lower(): c for c in next(csv.reader([header], delimiter=delimiter))
    }
    if "date" in columns and any(
        k in columns for k in ("rmssd", "rr intervals", "rr_intervals")
    ):
        return "hrv4training_csv", _read_hrv4training(path, max_beats)
    rr_column = next((columns[k] for k in columns if "rr" in k), None)
    if rr_column is None:
        raise UnknownFormatError(
            f"{path.name}: CSV without an RR column "
            f"(columns: {', '.join(columns.values())})"
        )
    return "rr_csv", [_read_rr_csv(path, text, delimiter, rr_column, max_beats)]


def _read_rr_text(path: Path, lines: list[str], max_beats: int | None) -> Recording:
    """One RR interval per line; a header line is allowed."""
    values = [float(line) for line in lines if _is_number(line)]
    if not values or len(values) < _MIN_NUMERIC_SHARE * len(lines) - 1:
        raise UnknownFormatError(
            f"{path.name} is a text file but not a list of RR intervals"
        )
    return _rr_recording(path, values, max_beats)


def _read_rr_csv(
    path: Path, text: str, delimiter: str, rr_column: str, max_beats: int | None
) -> Recording:
    """RR column of a CSV (Polar or Garmin export); invalid rows skipped."""
    values: list[float] = []
    try:
        for row in csv.DictReader(io.StringIO(text), delimiter=delimiter):
            value = (row.get(rr_column) or "").strip().replace(",", ".")
            if _is_number(value):
                values.append(float(value))
    except csv.Error as exc:
        raise UnreadableFileError(f"{path.name}: malformed CSV: {exc}") from exc
    return _rr_recording(path, values, max_beats)


def _read_hrv4training(path: Path, max_beats: int | None) -> list[Recording]:
    """One recording per day; days without RR intervals are kept and flagged."""
    try:
        entries = parse_hrv4training_csv(path)
    except (ValueError, csv.Error, UnicodeDecodeError) as exc:
        raise UnreadableFileError(f"{path.name}: {exc}") from exc
    if not entries:
        raise NoRRIntervalsError(f"{path.name}: HRV4Training export without any entry")

    recordings = []
    for entry in entries:
        rr = _rr_or_none(entry["rr_intervals"] or [], max_beats, path)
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


def _rr_recording(path: Path, values: list[float], max_beats: int | None) -> Recording:
    """Build the recording of an RR text or CSV file, which gives no date."""
    rr = _rr_or_none(values, max_beats, path)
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


def _rr_or_none(
    values: list[float], max_beats: int | None = None, path: Path | None = None
) -> RRSeries | None:
    """RR series of the values in ``(0, MAX_RR_MS]``, ``None`` below 2 intervals.

    Raises:
        RecordingTooLongError: More than ``max_beats`` intervals kept.

    """
    kept = [v for v in values if 0 < v <= MAX_RR_MS]
    if max_beats is not None and len(kept) > max_beats:
        name = f"{path.name}: " if path is not None else ""
        raise RecordingTooLongError(
            f"{name}{len(kept)} RR intervals, more than {max_beats}"
        )
    return RRSeries(kept) if len(kept) >= 2 else None


def _orthostatic(rr: RRSeries) -> tuple[str, str] | None:
    """Suggestion for a valid rise, ``None`` without one.

    ``"orthostatic"``, or ``"unknown"`` when the heart rate after the rise is
    the one of an effort.
    """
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
    standing_hr = standing.features.mean_hr
    rise = standing_hr - supine.features.mean_hr
    if standing_hr > MAX_STANDING_HR:
        return "unknown", (
            f"heart rate rises by {rise:.0f} bpm to {standing_hr:.0f} bpm, too "
            f"high for standing at rest (below {MAX_STANDING_HR:.0f} bpm)" + _EFFORT
        )
    return "orthostatic", (
        f"heart rate rises by {rise:.0f} bpm after {supine.duration_sec / 60:.1f} min "
        f"lying, then {standing.duration_sec / 60:.1f} min standing"
    )


def _paced_breathing(rr: RRSeries) -> str | None:
    """Reason when the recording shows slow paced breathing, ``None`` otherwise."""
    from cardiolab.protocols.cardiac_coherence import cardiac_coherence

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # short recordings
        try:
            result = cardiac_coherence(rr)
        except ValueError:
            return None
    low, high = PACED_BREATHING_HZ
    if result.coherence_score < PACED_BREATHING_SCORE or not (
        low <= result.resonance_freq <= high
    ):
        return None
    return (
        f"heart rate swinging at {result.resonance_freq * 60:.0f} breaths/min "
        f"(coherence {result.coherence_score:.0f} %): slow paced breathing, not "
        "a resting measurement. Choose the protocol (cardiac coherence, "
        "deep-breathing test…)"
    )


def _hr_drift(rr: RRSeries) -> float:
    """Mean heart rate of the last third minus the first third (bpm)."""
    times = np.cumsum(rr.intervals) / 1000.0
    hr = 60000.0 / rr.intervals
    first = hr[times <= times[-1] / 3]
    last = hr[times > 2 * times[-1] / 3]
    if len(first) == 0 or len(last) == 0:
        return 0.0
    return float(last.mean() - first.mean())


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
