"""Unit tests for inspect_recording (format recognition and type suggestion)."""

from __future__ import annotations

import shutil
import struct
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from cardiolab.sensors_tools import inspect_recording
from cardiolab.sensors_tools.inspect import (
    MAX_RESTING_SEC,
    MAX_RR_MS,
    RECORDING_FORMATS,
    RECORDING_TYPES,
    NoRRIntervalsError,
    RecordingError,
    RecordingInfo,
    RecordingTooLongError,
    UnknownFormatError,
    UnreadableFileError,
    suggest_type,
)
from cardiolab.signals.rr import RRSeries
from tests.sensors_tools.fit_files import fit_file

DATASETS = Path(__file__).resolve().parents[2] / "cardiolab" / "datasets"
RESTING = DATASETS / "resting" / "2026-04-26.txt"
ORTHOSTATIC = DATASETS / "orthostatic" / "2026-05-17.txt"

# Header of a FIT file: size, protocol, profile, data size, ".FIT", CRC
FIT_HEADER = struct.pack("<BBHI4sH", 14, 0x10, 2132, 0, b".FIT", 0)

_T0 = datetime(2026, 12, 10, 7, 30, 0, tzinfo=UTC)


# ======================
# HELPERS
# ======================


def _rr(mean_ms: float, seconds: float, seed: int = 0) -> list[float]:
    """Beat intervals around ``mean_ms`` (±2 %) covering ``seconds``."""
    rng = np.random.default_rng(seed)
    n = int(seconds * 1000 / mean_ms)
    return list(np.round(mean_ms * (1 + 0.02 * rng.standard_normal(n)), 1))


def _ramp(hr_start: float, hr_end: float, seconds: float) -> list[float]:
    """Beat intervals with a heart rate going linearly from start to end."""
    out: list[float] = []
    t = 0.0
    while t < seconds:
        hr = hr_start + (hr_end - hr_start) * t / seconds
        out.append(round(60000.0 / hr, 1))
        t += out[-1] / 1000.0
    return out


def _paced(seconds: float, amplitude: float = 60.0) -> list[float]:
    """Beat intervals of breathing at 6 breaths/min: a 0.1 Hz wave."""
    rng = np.random.default_rng(0)
    out: list[float] = []
    t = 0.0
    while t < seconds:
        out.append(
            round(
                1000
                + amplitude * np.sin(2 * np.pi * 0.1 * t)
                + 10 * rng.standard_normal(),
                1,
            )
        )
        t += out[-1] / 1000.0
    return out


def _write_lines(path: Path, values) -> Path:
    path.write_text("\n".join(str(v) for v in values) + "\n")
    return path


def _fit(path: Path, rr_sec=(), hr=(), sport=None) -> RecordingInfo:
    """Write a real FIT activity in ``path`` and inspect it.

    ``hrv`` messages for ``rr_sec``, 1 Hz ``record`` messages for ``hr``, a
    ``session`` message for ``sport``.
    """
    records = [
        {"timestamp": _T0 + timedelta(seconds=i), "heart_rate": h}
        for i, h in enumerate(hr)
    ]
    path.write_bytes(
        fit_file(
            [v * 1000 for v in rr_sec],
            records=records,
            session=(sport, None) if sport else None,
        )
    )
    return inspect_recording(path)


@pytest.fixture
def fit_path(tmp_path):
    """Return the path of a FIT file with a misleading extension."""
    pytest.importorskip("fitdecode")
    return tmp_path / "activity.txt"


# ======================
# RR TEXT
# ======================


class TestRRText:
    """One RR interval per line (Polar H10)."""

    def test_resting_sample(self):
        """A 5-min morning measurement is suggested as resting."""
        info = inspect_recording(RESTING)
        assert info.format == "rr_text"
        assert info.source == RESTING.name
        assert info.suggested_type == "resting"
        (rec,) = info.recordings
        assert rec.suggested_type == "resting"
        assert rec.date is None
        assert rec.n_beats == len(rec.rr.intervals) == 307
        assert rec.duration_sec == pytest.approx(333.1, abs=0.1)
        assert rec.quality is not None
        assert rec.quality.n_beats == rec.n_beats

    def test_orthostatic_sample(self):
        """5 min lying then 5 min standing is suggested as orthostatic."""
        info = inspect_recording(ORTHOSTATIC)
        assert info.suggested_type == "orthostatic"
        assert "rises" in info.reason
        assert "standing" in info.reason

    def test_synthetic_orthostatic(self, tmp_path):
        """A rise from 60 to 80 bpm in the middle of 10 min is a test."""
        values = _rr(1000, 300, seed=1) + _rr(750, 300, seed=2)
        info = inspect_recording(_write_lines(tmp_path / "ortho.txt", values))
        assert info.suggested_type == "orthostatic"

    def test_short_standing_phase_is_not_orthostatic(self, tmp_path):
        """Standing up for 1 min only: not an analysable test."""
        values = _rr(1000, 300, seed=1) + _rr(750, 60, seed=2)
        info = inspect_recording(_write_lines(tmp_path / "r.txt", values))
        assert info.suggested_type != "orthostatic"

    def test_header_line_allowed(self, tmp_path):
        """A header line before the values is skipped."""
        path = _write_lines(tmp_path / "r.txt", ["RR (ms)", *_rr(1000, 300)])
        info = inspect_recording(path)
        assert info.format == "rr_text"
        assert info.suggested_type == "resting"

    def test_wrong_extension(self, tmp_path):
        """A text file renamed .fit or .csv is still read from its content."""
        for name in ("measure.fit", "measure.csv", "measure"):
            path = tmp_path / name
            shutil.copy(RESTING, path)
            info = inspect_recording(path)
            assert info.format == "rr_text"
            assert info.suggested_type == "resting"

    def test_free_text_is_unknown_format(self, tmp_path):
        """Text that is not a list of numbers: unknown format."""
        path = tmp_path / "notes.txt"
        path.write_text("Morning run\nfelt good\n12 km\n")
        with pytest.raises(UnknownFormatError):
            inspect_recording(path)

    def test_single_value_has_no_rr(self, tmp_path):
        """One interval is not a recording."""
        with pytest.raises(NoRRIntervalsError):
            inspect_recording(_write_lines(tmp_path / "r.txt", [800]))

    def test_absurd_values_dropped(self, tmp_path):
        """Values above MAX_RR_MS, zero or negative are not RR intervals."""
        values = _rr(1000, 300)
        n = len(values)
        values[100:100] = ["1e43", MAX_RR_MS + 1, 0, -800]
        (rec,) = inspect_recording(_write_lines(tmp_path / "r.txt", values)).recordings
        assert rec.n_beats == n
        assert rec.rr.intervals.max() <= MAX_RR_MS

    def test_long_artefact_kept(self, tmp_path):
        """A 2.5-s interval (missed beats) is kept for artefact correction."""
        values = _rr(1000, 300)
        values[100] = 2500.0
        (rec,) = inspect_recording(_write_lines(tmp_path / "r.txt", values)).recordings
        assert 2500.0 in rec.rr.intervals
        corrected, report = rec.rr.correct_artifacts()
        assert report.n_corrected >= 1
        assert corrected.intervals.max() < 2500.0


# ======================
# RR CSV
# ======================


class TestRRCsv:
    """A CSV with an RR column: Polar and Garmin exports."""

    def test_comma_csv(self, tmp_path):
        """Garmin-style header, timestamp column ignored."""
        values = _rr(1000, 300)
        rows = [f"2026-12-10T07:30:{i % 60:02d},{v},60" for i, v in enumerate(values)]
        path = tmp_path / "export.txt"
        path.write_text("Timestamp,RR Interval (ms),HR (bpm)\n" + "\n".join(rows))
        info = inspect_recording(path)
        assert info.format == "rr_csv"
        assert info.suggested_type == "resting"
        assert info.recordings[0].n_beats == len(values)

    def test_semicolon_csv_with_decimal_comma(self, tmp_path):
        """European CSV: semicolon delimiter, decimal comma."""
        values = _rr(1000, 300)
        rows = [f"{i};{str(v).replace('.', ',')}" for i, v in enumerate(values)]
        path = tmp_path / "polar.csv"
        path.write_text("Sample;RR\n" + "\n".join(rows))
        info = inspect_recording(path)
        assert info.format == "rr_csv"
        assert info.recordings[0].n_beats == len(values)

    def test_invalid_rows_skipped(self, tmp_path):
        """Empty, negative and non-numeric values are skipped."""
        path = tmp_path / "rr.csv"
        path.write_text("time,rr\n0,800\n1,abc\n2,-5\n3,810\n4,\n5,790\n")
        info = inspect_recording(path)
        assert info.recordings[0].n_beats == 3

    def test_csv_without_rr_column(self, tmp_path):
        """A CSV without RR column is not a recording format."""
        path = tmp_path / "hr.csv"
        path.write_text("Timestamp,HR (bpm)\n2026-12-10T07:30:00,60\n")
        with pytest.raises(UnknownFormatError, match="RR column"):
            inspect_recording(path)

    def test_rr_column_without_values(self, tmp_path):
        """An RR column without any valid value: no RR intervals."""
        path = tmp_path / "rr.csv"
        path.write_text("time,rr\n0,\n1,n/a\n")
        with pytest.raises(NoRRIntervalsError):
            inspect_recording(path)


# ======================
# HRV4TRAINING
# ======================


class TestHRV4Training:
    """One entry per day; entries without RR intervals are kept and flagged."""

    def _write(self, tmp_path, rows) -> Path:
        path = tmp_path / "hrv4t.csv"
        lines = ["date,rMSSD,RR intervals"]
        lines += [f"{d},{r},{';'.join(str(v) for v in rr)}" for d, r, rr in rows]
        path.write_text("\n".join(lines) + "\n")
        return path

    def test_one_recording_per_day(self, tmp_path):
        """One recording per row, the day without RR flagged."""
        path = self._write(
            tmp_path,
            [
                ("2026-12-08", 60.1, _rr(1000, 90, seed=1)),
                ("2026-12-09", 58.4, []),
                ("2026-12-10", 62.0, _rr(950, 90, seed=2)),
            ],
        )
        info = inspect_recording(path)
        assert info.format == "hrv4training_csv"
        assert [r.date for r in info.recordings] == [
            date(2026, 12, 8),
            date(2026, 12, 9),
            date(2026, 12, 10),
        ]
        without = info.recordings[1]
        assert without.rr is None
        assert without.n_beats == 0
        assert without.quality is None
        assert without.suggested_type == "unknown"
        assert "no RR intervals" in without.reason
        assert info.recordings[0].suggested_type == "resting"
        assert info.suggested_type == "resting"
        assert "1 without RR intervals" in info.reason

    def test_summary_only_export(self, tmp_path):
        """An export without RR intervals is listed, its type unknown."""
        path = tmp_path / "hrv4t.csv"
        path.write_text("date,rMSSD\n2026-12-08,60.1\n2026-12-09,58.4\n")
        info = inspect_recording(path)
        assert info.format == "hrv4training_csv"
        assert len(info.recordings) == 2
        assert info.suggested_type == "unknown"
        assert "no entry with RR intervals" in info.reason

    def test_mixed_types_are_unknown(self, tmp_path):
        """Entries of different types give an unknown file type."""
        path = self._write(
            tmp_path,
            [
                ("2026-12-08", 60.1, _rr(1000, 90)),
                ("2026-12-09", 58.4, _rr(1000, 20)),
            ],
        )
        info = inspect_recording(path)
        assert info.suggested_type == "unknown"
        assert "different types" in info.reason

    def test_unparsable_date(self, tmp_path):
        """A date that is not ISO is left empty."""
        path = self._write(tmp_path, [("08/12/2026", 60.1, _rr(1000, 90))])
        assert inspect_recording(path).recordings[0].date is None

    def test_header_only(self, tmp_path):
        """A header without rows: no recording."""
        path = tmp_path / "hrv4t.csv"
        path.write_text("date,rMSSD,RR intervals\n")
        with pytest.raises(NoRRIntervalsError):
            inspect_recording(path)


# ======================
# FIT
# ======================


class TestFit:
    """FIT activities, recognised by their header whatever the extension."""

    def test_running_is_workout(self, fit_path):
        """A running activity without beat intervals: workout."""
        info = _fit(fit_path, hr=[140.0] * 1800, sport="running")
        assert info.format == "garmin_fit"
        assert info.suggested_type == "workout"
        (rec,) = info.recordings
        assert rec.sport == "running"
        assert rec.rr is None
        assert rec.quality is None
        assert rec.start == _T0.replace(tzinfo=None)  # UTC, as in the file
        assert rec.date == date(2026, 12, 10)
        assert rec.duration_sec == pytest.approx(1799.0)
        assert "running" in rec.reason

    def test_workout_with_beat_intervals(self, fit_path):
        """A sport wins over the RR rules; the beats are kept."""
        rr_sec = [v / 1000 for v in _rr(500, 600)]
        info = _fit(fit_path, rr_sec=rr_sec, hr=[120.0] * 600, sport="cycling")
        rec = info.recordings[0]
        assert info.suggested_type == "workout"
        assert rec.n_beats == len(rr_sec)
        assert rec.quality is not None

    def test_beat_intervals_without_sport(self, fit_path):
        """Without a sport, the RR rules decide (morning measurement on a watch)."""
        rr_sec = [v / 1000 for v in _rr(1000, 300)]
        info = _fit(fit_path, rr_sec=rr_sec, sport="generic")
        assert info.suggested_type == "resting"
        assert info.recordings[0].sport == "other"

    def test_meditation_activity_uses_the_rr_rules(self, fit_path):
        """A test recorded as a Meditation activity is not taken for a workout."""
        rr_sec = [v / 1000 for v in _rr(1000, 300)]
        info = _fit(fit_path, rr_sec=rr_sec, hr=[60.0] * 300, sport="meditation")
        assert info.suggested_type == "resting"
        assert info.recordings[0].sport == "other"

    def test_records_without_sport_nor_rr(self, fit_path):
        """Records without a sport nor beats: unknown."""
        info = _fit(fit_path, hr=[70.0] * 60)
        assert info.suggested_type == "unknown"

    def test_empty_activity(self, fit_path):
        """Neither beats nor records: no recording."""
        with pytest.raises(NoRRIntervalsError):
            _fit(fit_path)

    def test_header_without_data(self, fit_path):
        """A FIT header without any message: unreadable."""
        fit_path.write_bytes(FIT_HEADER)
        with pytest.raises(UnreadableFileError, match="FIT"):
            inspect_recording(fit_path)

    def test_truncated_file(self, fit_path):
        """An activity cut in the middle: unreadable, not read in part."""
        rr_sec = [v / 1000 for v in _rr(1000, 300)]
        fit_path.write_bytes(fit_file([v * 1000 for v in rr_sec])[:-100])
        with pytest.raises(UnreadableFileError, match="truncated or corrupted"):
            inspect_recording(fit_path)

    def test_wrong_crc(self, fit_path):
        """One byte changed: the CRC check refuses the file."""
        data = bytearray(fit_file(_rr(1000, 300)))
        data[-5] ^= 0x01
        fit_path.write_bytes(bytes(data))
        with pytest.raises(UnreadableFileError, match="truncated or corrupted"):
            inspect_recording(fit_path)

    def test_fit_reader_missing(self, fit_path):
        """Without fitdecode, the error says which extra to install."""
        fit_path.write_bytes(FIT_HEADER)
        with (
            patch("cardiolab.sensors_tools.garmin._FITDECODE_AVAILABLE", False),
            pytest.raises(ImportError, match="cardiolab\\[garmin\\]"),
        ):
            inspect_recording(fit_path)


# ======================
# ERRORS
# ======================


class TestErrors:
    """Distinct errors: missing, empty, binary."""

    def test_missing_file(self, tmp_path):
        """A missing path raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            inspect_recording(tmp_path / "missing.txt")

    def test_directory(self, tmp_path):
        """A directory is not a file."""
        with pytest.raises(FileNotFoundError):
            inspect_recording(tmp_path)

    @pytest.mark.parametrize("content", [b"", b"\n\n  \n"])
    def test_empty_file(self, tmp_path, content):
        """Empty or blank file: unreadable."""
        path = tmp_path / "empty.txt"
        path.write_bytes(content)
        with pytest.raises(UnreadableFileError, match="empty"):
            inspect_recording(path)

    def test_binary_file(self, tmp_path):
        """A binary file of another kind: unknown format."""
        path = tmp_path / "picture.txt"
        path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256)))
        with pytest.raises(UnknownFormatError, match="binary"):
            inspect_recording(path)

    def test_errors_are_value_errors(self):
        """The three errors share RecordingError and ValueError."""
        for error in (UnknownFormatError, UnreadableFileError, NoRRIntervalsError):
            assert issubclass(error, RecordingError)
            assert issubclass(error, ValueError)


# ======================
# suggest_type
# ======================


class TestSuggestType:
    """Rules on an RR series alone."""

    def test_too_short(self):
        """Under one minute: unknown."""
        kind, reason = suggest_type(RRSeries(_rr(1000, 30)))
        assert kind == "unknown"
        assert "shorter" in reason

    def test_too_long(self):
        """Over 30 minutes: unknown."""
        kind, reason = suggest_type(RRSeries(_rr(1000, MAX_RESTING_SEC + 120)))
        assert kind == "unknown"
        assert "longer" in reason

    def test_heart_rate_too_high(self):
        """120 bpm at rest: unknown."""
        kind, reason = suggest_type(RRSeries(_rr(500, 300)))
        assert kind == "unknown"
        assert "too high" in reason

    def test_heart_rate_rising(self):
        """A slow walk: HR rising from 60 to 80 bpm, too short a rest phase."""
        rr = RRSeries(_ramp(60, 80, 360))
        kind, reason = suggest_type(rr)
        assert kind == "unknown"
        assert "rises" in reason
        assert "not stable" in reason

    def test_heart_rate_falling(self):
        """Recovery after an effort: HR falling from 95 to 70 bpm."""
        kind, reason = suggest_type(RRSeries(_ramp(95, 70, 300)))
        assert kind == "unknown"
        assert "falls" in reason

    def test_small_drift_is_resting(self):
        """A drift of a few bpm stays a resting measurement."""
        kind, _ = suggest_type(RRSeries(_ramp(58, 54, 300)))
        assert kind == "resting"

    def test_effort_after_rest_is_not_orthostatic(self):
        """5 min still, then 5 min pedalling at 120 bpm: an effort, not a test."""
        rr = RRSeries(_rr(1000, 300, seed=1) + _rr(500, 300, seed=2))
        kind, reason = suggest_type(rr)
        assert kind == "unknown"
        assert "standing at rest" in reason
        assert "effort" in reason

    def test_high_heart_rate_mentions_effort(self):
        """The reason points to the protocols with an effort."""
        _, reason = suggest_type(RRSeries(_rr(500, 300)))
        assert "effort" in reason
        assert "LSCT" in reason

    @pytest.mark.parametrize("seconds", [60, 300])
    def test_paced_breathing_is_not_resting(self, seconds):
        """Coherence or deep breathing (6 breaths/min) is not a morning measurement."""
        kind, reason = suggest_type(RRSeries(_paced(seconds)))
        assert kind == "unknown"
        assert "6 breaths/min" in reason
        assert "coherence" in reason

    def test_weak_paced_breathing(self):
        """A beginner's session, small swings, is still recognised."""
        kind, _ = suggest_type(RRSeries(_paced(120, amplitude=15)))
        assert kind == "unknown"

    def test_resting_samples_are_not_paced(self):
        """The real morning measurements of the package stay resting."""
        for path in sorted((DATASETS / "resting").glob("*.txt")):
            assert inspect_recording(path).suggested_type == "resting", path.name

    def test_types_and_formats_listed(self):
        """The public lists match the issue."""
        assert set(RECORDING_TYPES) == {"resting", "orthostatic", "workout", "unknown"}
        assert set(RECORDING_FORMATS) == {
            "rr_text",
            "rr_csv",
            "hrv4training_csv",
            "garmin_fit",
        }


# ======================
# MAX BEATS
# ======================


class TestMaxBeats:
    """``max_beats``: refused once read, before any analysis (0.15.0)."""

    @pytest.fixture
    def no_analysis(self, monkeypatch):
        """Fail if the type or the quality is computed."""
        from cardiolab.sensors_tools import inspect as module

        def never(*_args, **_kwargs):
            raise AssertionError("analysed")

        monkeypatch.setattr(module, "suggest_type", never)
        monkeypatch.setattr(module, "signal_quality", never)

    def test_text_over_the_limit(self, tmp_path, no_analysis):
        """RR text: refused, not analysed."""
        path = _write_lines(tmp_path / "r.txt", [800] * 101)
        with pytest.raises(
            RecordingTooLongError, match="101 RR intervals, more than 100"
        ):
            inspect_recording(path, max_beats=100)

    def test_csv_over_the_limit(self, tmp_path, no_analysis):
        """RR CSV: the same."""
        path = tmp_path / "rr.csv"
        path.write_text("time,rr\n" + "\n".join(f"{i},800" for i in range(101)))
        with pytest.raises(RecordingTooLongError):
            inspect_recording(path, max_beats=100)

    def test_fit_over_the_limit(self, fit_path, no_analysis):
        """FIT activity: the same, once the file is read."""
        fit_path.write_bytes(fit_file([800] * 101))
        with pytest.raises(RecordingTooLongError):
            inspect_recording(fit_path, max_beats=100)

    def test_hrv4training_one_day_over(self, tmp_path):
        """HRV4Training: one day over the limit refuses the file."""
        path = tmp_path / "hrv4t.csv"
        rows = [
            f"2026-12-0{d},60,{';'.join(['800'] * n)}" for d, n in ((8, 50), (9, 101))
        ]
        path.write_text("date,rMSSD,RR intervals\n" + "\n".join(rows) + "\n")
        with pytest.raises(RecordingTooLongError):
            inspect_recording(path, max_beats=100)

    def test_limit_included(self, tmp_path):
        """Exactly ``max_beats``: read and analysed as usual."""
        values = _rr(1000, 300)
        path = _write_lines(tmp_path / "r.txt", values)
        info = inspect_recording(path, max_beats=len(values))
        assert info.recordings[0].n_beats == len(values)
        assert info.suggested_type == "resting"

    def test_dropped_values_not_counted(self, tmp_path):
        """Only the values kept as RR intervals count."""
        values = _rr(1000, 300)
        path = _write_lines(tmp_path / "r.txt", [*values, 0, -1, "1e43"])
        assert inspect_recording(path, max_beats=len(values)).recordings[
            0
        ].n_beats == len(values)

    def test_no_limit_by_default(self, tmp_path):
        """``None``: as before 0.15.0."""
        path = _write_lines(tmp_path / "r.txt", _rr(1000, 300))
        assert inspect_recording(path).recordings[0].n_beats > 100

    @pytest.mark.parametrize("value", [0, -5])
    def test_invalid_limit(self, tmp_path, value):
        """A limit below 1 is a programming error."""
        with pytest.raises(ValueError, match="max_beats"):
            inspect_recording(
                _write_lines(tmp_path / "r.txt", [800, 810]), max_beats=value
            )

    def test_is_a_recording_error(self):
        """Caught with the other errors of the reader."""
        assert issubclass(RecordingTooLongError, RecordingError)
