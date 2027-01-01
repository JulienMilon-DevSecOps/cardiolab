"""Unit tests for the Garmin FIT and CSV parsers.

The FIT files are built by :mod:`tests.sensors_tools.fit_files` and read by
the real ``fitdecode``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

import numpy as np
import pytest

from cardiolab.sensors_tools.garmin import (
    FitRecords,
    _require_fit_reader,
    align_from_anchors,
    extract_training_session_garmin,
    merge_fit_records,
    parse_fit_records,
    parse_garmin_csv,
    parse_garmin_fit,
)
from cardiolab.signals.rr import RRSeries
from tests.sensors_tools.fit_files import START, fit_file, write_fit

pytest.importorskip("fitdecode")

# ======================
# HELPERS — FIT files
# ======================

# RR intervals (ms), representative resting session at ~75 bpm
_RR_MS = [800.0, 810.0, 795.0, 820.0, 805.0, 790.0, 815.0, 800.0, 810.0, 795.0]

# HR samples of a training session, one every 5 s (smart recording)
_HR_SAMPLES = [140.0, 145.0, 150.0, 148.0, 152.0, 147.0, 143.0, 138.0]
_TIMESTAMPS = [START + timedelta(seconds=i * 5) for i in range(len(_HR_SAMPLES))]
_HR_ROWS = [
    {"timestamp": ts, "heart_rate": hr}
    for ts, hr in zip(_TIMESTAMPS, _HR_SAMPLES, strict=True)
]


@pytest.fixture
def fit(tmp_path):
    """Write a FIT file built with :func:`fit_file` and return its path."""

    def _write(*args, **kwargs):
        return write_fit(tmp_path / "activity.fit", *args, **kwargs)

    return _write


# ======================
# parse_garmin_fit
# ======================


class TestParseGarminFit:
    """Tests for parse_garmin_fit()."""

    def test_returns_rrseries(self, fit):
        """Returns a valid RRSeries from a FIT file with HRV messages."""
        assert isinstance(parse_garmin_fit(fit(_RR_MS)), RRSeries)

    def test_rr_values_in_ms_and_in_order(self, fit):
        """Intervals (seconds in the file) are given in ms, in file order."""
        rr = parse_garmin_fit(fit(_RR_MS))
        assert np.allclose(rr.intervals, _RR_MS)

    def test_padding_values_skipped(self, fit):
        """The unused slots of the last hrv message are not intervals."""
        rr = parse_garmin_fit(fit(_RR_MS[:7]))  # 5 + 2 values, 3 empty slots
        assert len(rr) == 7

    def test_file_not_found(self, tmp_path):
        """Raises FileNotFoundError for a missing file."""
        with pytest.raises(FileNotFoundError):
            parse_garmin_fit(tmp_path / "missing.fit")

    def test_no_hrv_messages_raises(self, fit):
        """Raises ValueError when the FIT file has no HRV messages."""
        with pytest.raises(ValueError, match="No HRV messages"):
            parse_garmin_fit(fit(records=_HR_ROWS))

    def test_accepts_string_path(self, fit):
        """Accepts a string path as well as a Path object."""
        assert isinstance(parse_garmin_fit(str(fit(_RR_MS))), RRSeries)

    def test_fit_reader_not_available_raises(self, fit):
        """Raises ImportError when fitdecode is not installed."""
        path = fit(_RR_MS)
        with (
            patch("cardiolab.sensors_tools.garmin._FITDECODE_AVAILABLE", False),
            pytest.raises(ImportError, match="fitdecode"),
        ):
            parse_garmin_fit(path)


class TestDamagedFitFile:
    """A truncated or corrupted FIT file is refused, never read in part."""

    def test_truncated_file(self, tmp_path):
        """Cut in the middle of the messages: ValueError."""
        path = tmp_path / "cut.fit"
        path.write_bytes(fit_file(_RR_MS, records=_HR_ROWS)[:60])
        with pytest.raises(ValueError, match="cannot be read"):
            parse_garmin_fit(path)

    def test_wrong_crc(self, tmp_path):
        """One value changed, CRC no longer matching: ValueError."""
        data = bytearray(fit_file(_RR_MS, records=_HR_ROWS))
        data[-5] ^= 0x01
        path = tmp_path / "bad-crc.fit"
        path.write_bytes(bytes(data))
        with pytest.raises(ValueError, match="cannot be read"):
            parse_fit_records(path)

    def test_header_only(self, tmp_path):
        """A header without any message: ValueError."""
        path = tmp_path / "header.fit"
        path.write_bytes(fit_file()[:14])
        with pytest.raises(ValueError, match="cannot be read"):
            parse_garmin_fit(path)


# ======================
# CSV fixture
# ======================

GARMIN_CSV = """\
Timestamp,RR Interval (ms),HR (bpm)
2026-01-10T07:30:00,800,75
2026-01-10T07:30:01,810,74
2026-01-10T07:30:01,795,76
2026-01-10T07:30:02,820,73
2026-01-10T07:30:03,805,74
2026-01-10T07:30:04,790,76
2026-01-10T07:30:05,815,74
"""

GARMIN_CSV_NO_RR = """\
Timestamp,HR (bpm)
2026-01-10T07:30:00,75
"""

GARMIN_CSV_WITH_NEGATIVES = """\
Timestamp,RR Interval (ms)
2026-01-10T07:30:00,800
2026-01-10T07:30:01,-50
2026-01-10T07:30:01,0
2026-01-10T07:30:02,810
"""


# ======================
# parse_garmin_csv
# ======================


class TestParseGarminCsv:
    """Tests for parse_garmin_csv()."""

    def test_returns_rrseries(self, tmp_path):
        """Returns a valid RRSeries from a Garmin CSV."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV)
        rr = parse_garmin_csv(f)
        assert isinstance(rr, RRSeries)

    def test_length_matches_rows(self, tmp_path):
        """RRSeries length matches the number of valid data rows."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV)
        rr = parse_garmin_csv(f)
        assert len(rr) == 7

    def test_rr_values_correct(self, tmp_path):
        """First RR interval matches the CSV value."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV)
        rr = parse_garmin_csv(f)
        assert rr.intervals[0] == pytest.approx(800.0)

    def test_negative_values_filtered(self, tmp_path):
        """Negative and zero RR values are silently skipped."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV_WITH_NEGATIVES)
        rr = parse_garmin_csv(f)
        assert len(rr) == 2
        assert all(v > 0 for v in rr.intervals)

    def test_no_rr_column_raises(self, tmp_path):
        """Raises ValueError when no RR column is found."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV_NO_RR)
        with pytest.raises(ValueError, match="No RR interval column"):
            parse_garmin_csv(f)

    def test_file_not_found(self, tmp_path):
        """Raises FileNotFoundError for a missing file."""
        with pytest.raises(FileNotFoundError):
            parse_garmin_csv(tmp_path / "missing.csv")

    def test_empty_file_raises(self, tmp_path):
        """Raises ValueError for an empty file."""
        f = tmp_path / "garmin.csv"
        f.write_text("")
        with pytest.raises(ValueError):
            parse_garmin_csv(f)

    def test_accepts_string_path(self, tmp_path):
        """Accepts a string path as well as a Path object."""
        f = tmp_path / "garmin.csv"
        f.write_text(GARMIN_CSV)
        rr = parse_garmin_csv(str(f))
        assert isinstance(rr, RRSeries)


# ======================
# extract_training_session_garmin
# ======================


class TestExtractTrainingSessionGarmin:
    """Tests for extract_training_session_garmin()."""

    def test_returns_dict(self, fit):
        """Returns a dict with the expected keys (sport fields added in v0.3.4)."""
        result = extract_training_session_garmin(fit(records=_HR_ROWS))
        assert set(result.keys()) == {
            "start_time",
            "duration_min",
            "elapsed_min",
            "hr_mean",
            "hr_max",
            "hr_peak",
            "power_mean",
            "power_max",
            "sport",
            "sport_raw",
        }

    def test_start_time_in_utc(self, fit):
        """start_time is the first record, in UTC with its time zone."""
        start = extract_training_session_garmin(fit(records=_HR_ROWS))["start_time"]
        assert start.utcoffset() == timedelta(0)
        assert start.replace(tzinfo=None) == START.replace(tzinfo=None)

    def test_hr_mean_computed(self, fit):
        """hr_mean is the mean of all recorded HR values."""
        result = extract_training_session_garmin(fit(records=_HR_ROWS))
        expected_mean = sum(_HR_SAMPLES) / len(_HR_SAMPLES)
        assert result["hr_mean"] == pytest.approx(expected_mean, abs=0.1)

    def test_hr_peak_smart_recording(self, fit):
        """One sample every 5 s (smart recording): held peak still found, below hr_max."""
        result = extract_training_session_garmin(fit(records=_HR_ROWS))
        assert result["hr_peak"] is not None
        assert 148.0 <= result["hr_peak"] <= max(_HR_SAMPLES)

    def test_hr_max_computed(self, fit):
        """hr_max is the maximum HR value."""
        result = extract_training_session_garmin(fit(records=_HR_ROWS))
        assert result["hr_max"] == max(_HR_SAMPLES)

    def test_duration_computed(self, fit):
        """duration_min is derived from first and last timestamps."""
        result = extract_training_session_garmin(fit(records=_HR_ROWS))
        # 8 samples × 5 s apart = 35 s total = 35/60 min
        expected_min = (len(_HR_SAMPLES) - 1) * 5 / 60.0
        assert result["duration_min"] == pytest.approx(expected_min, abs=0.01)

    def test_file_not_found(self, tmp_path):
        """Raises FileNotFoundError for a missing file."""
        with pytest.raises(FileNotFoundError):
            extract_training_session_garmin(tmp_path / "missing.fit")

    def test_no_records_raises(self, fit):
        """Raises ValueError when the FIT file has no record message."""
        with pytest.raises(ValueError, match="No timestamped record"):
            extract_training_session_garmin(fit(_RR_MS))

    def test_fit_reader_not_available_raises(self, fit):
        """Raises ImportError when fitdecode is not installed."""
        path = fit(records=_HR_ROWS)
        with (
            patch("cardiolab.sensors_tools.garmin._FITDECODE_AVAILABLE", False),
            pytest.raises(ImportError, match="fitdecode"),
        ):
            extract_training_session_garmin(path)


class TestExtractTrainingSessionGarminDuration:
    """Duration without the pauses, read from the watch's timer (v0.17.2)."""

    # 20 min of ride, 10 min stopped, 30 min of ride: 60 min elapsed
    _ROWS = [
        {"timestamp": START + timedelta(minutes=m), "heart_rate": 140}
        for m in (*range(21), *range(30, 61))
    ]

    def _durations(self, fit, **messages):
        s = extract_training_session_garmin(fit(records=self._ROWS, **messages))
        return s["duration_min"], s["elapsed_min"]

    def test_pause_excluded(self, fit):
        """The duration is the timer; the elapsed time keeps the pause."""
        assert self._durations(fit, timers=[3000.0]) == (50.0, 60.0)

    @pytest.mark.parametrize(
        "messages",
        [{}, {"session": ("cycling", None)}, {"timers": [None]}, {"timers": [0.0]}],
        ids=["no session", "no timer field", "invalid timer", "zero timer"],
    )
    def test_no_usable_timer(self, fit, messages):
        """Without a usable timer, the time between the records is kept."""
        assert self._durations(fit, **messages) == (60.0, 60.0)

    def test_multisport_sums_the_timers(self, fit):
        """The timers of several sessions add up; the sport is the first one."""
        path = fit(
            records=self._ROWS, session=("running", None), timers=[900, 120, 1800]
        )
        result = extract_training_session_garmin(path)
        assert result["duration_min"] == 47.0
        assert result["sport"] == "running"

    @pytest.mark.parametrize("missing", [None, 0.0])
    def test_multisport_with_a_missing_timer(self, fit, missing):
        """One session without timer: the sum would be too short, not used."""
        assert self._durations(fit, timers=[1200.0, missing]) == (60.0, 60.0)

    def test_repeated_session_message(self, fit):
        """A timer longer than the activity is wrong, not used."""
        assert self._durations(fit, timers=[3000.0, 3000.0]) == (60.0, 60.0)

    def test_margin(self, fit):
        """The timer may exceed the records by one minute, no more."""
        assert self._durations(fit, timers=[3660.0]) == (61.0, 61.0)
        assert self._durations(fit, timers=[3661.0]) == (60.0, 60.0)

    def test_elapsed_never_below_the_duration(self, fit):
        """A timer one second longer than the records gives no negative pause."""
        duration, elapsed = self._durations(fit, timers=[3601.0])
        assert duration == elapsed == pytest.approx(60.02)

    def test_records_unchanged(self, fit):
        """FitRecords keeps the elapsed time, and carries the timer."""
        rec = parse_fit_records(fit(records=self._ROWS, timers=[3000.0]))
        assert rec.duration_sec == 3600.0
        assert rec.timer_sec == 3000.0


class TestExtractTrainingSessionGarminMeans:
    """Means weighted by the time between the records (v0.17.3)."""

    def _means(self, fit, points, field="heart_rate"):
        """Means of ``(second, value)`` points."""
        rows = [
            {"timestamp": START + timedelta(seconds=s), field: v} for s, v in points
        ]
        result = extract_training_session_garmin(fit(records=rows))
        return result["hr_mean"] if field == "heart_rate" else result["power_mean"]

    @pytest.mark.parametrize("step", [1, 5, 20, 60])
    def test_regular_records_give_the_plain_mean(self, fit, step):
        """Same interval everywhere: the mean of the records, as before."""
        points = [(i * step, hr) for i, hr in enumerate(_HR_SAMPLES)]
        assert self._means(fit, points) == pytest.approx(np.mean(_HR_SAMPLES), abs=0.05)

    @pytest.mark.parametrize("field", ["heart_rate", "power"])
    def test_irregular_records(self, fit, field):
        """A value held 10 s counts ten times one held 1 s."""
        points = [(0, 150), (10, 100), (11, 100), (12, 100)]
        # 150 for 10 s, then 100 for 1 + 1 + 1 s (usual interval: 1 s)
        assert self._means(fit, points, field) == round((1500 + 300) / 13, 1)

    def test_long_smart_recording_gap_is_not_a_pause(self, fit):
        """Up to 30 s without a record, the last value still counts."""
        points = [(0, 150), (30, 100), (31, 100), (32, 100)]
        assert self._means(fit, points) == round((150 * 30 + 300) / 33, 1)

    def test_pause_does_not_count(self, fit):
        """The value before a pause counts for the usual interval only."""
        points = [(0, 100), (1, 100), (2, 160), (602, 100), (603, 100)]
        assert self._means(fit, points) == 112.0

    @pytest.mark.parametrize("missing", [None, 0])
    def test_drop_out_is_left_out_with_its_time(self, fit, missing):
        """The time without heart rate is not given to the value before it."""
        points = [(0, 150), (1, missing), (21, 100), (22, 100)]
        assert self._means(fit, points) == round(350 / 3, 1)

    def test_single_record(self, fit):
        """One record gives its own value."""
        assert self._means(fit, [(0, 142)]) == 142.0

    def test_records_at_the_same_time(self, fit):
        """Without any duration, the plain mean is used."""
        assert self._means(fit, [(0, 140), (0, 150)]) == 145.0

    def test_no_value(self, fit):
        """No heart rate at all: ``None``."""
        assert self._means(fit, [(0, None), (1, 0)]) is None

    def test_value_only_where_time_is_zero(self, fit):
        """The only values have no duration: their plain mean."""
        points = [(0, 140), (0, 150), (0, None), (1, None)]
        assert self._means(fit, points) == 145.0


class TestExtractTrainingSessionGarminSport:
    """Sport read from the FIT session / sport messages (v0.3.4)."""

    def _extract(self, fit, **messages):
        return extract_training_session_garmin(fit(records=_HR_ROWS, **messages))

    @pytest.mark.parametrize(
        ("session", "expected"),
        [
            (("running", "generic"), "running"),
            (("running", "trail"), "trail"),
            (("cycling", "mountain"), "mountain_bike"),
            (("swimming", "lap_swimming"), "swimming"),
            (("training", "strength_training"), "strength"),
            (("soccer", None), "football"),
        ],
    )
    def test_sport_from_session_message(self, fit, session, expected):
        """FIT sport + sub-sport are normalised to a reference code."""
        result = self._extract(fit, session=session)
        assert result["sport"] == expected
        assert result["sport_raw"] == session[0]

    def test_falls_back_to_sport_message(self, fit):
        """Without a session sport, the sport message is used."""
        result = self._extract(fit, sport_msg=("cycling", "road"))
        assert result["sport"] == "cycling"

    def test_session_message_takes_priority(self, fit):
        """The session message wins over the sport message."""
        result = self._extract(
            fit, session=("running", "trail"), sport_msg=("cycling", None)
        )
        assert result["sport"] == "trail"

    def test_no_sport_gives_other(self, fit):
        """A file without sport information gives "other" and no error."""
        result = self._extract(fit)
        assert result["sport"] == "other"
        assert result["sport_raw"] is None

    def test_meditation_gives_other(self, fit):
        """A sport the reference list does not know is "other", name kept."""
        result = self._extract(fit, session=("meditation", "generic"))
        assert result["sport"] == "other"
        assert result["sport_raw"] == "meditation"

    def test_sport_missing_from_the_profile_gives_other(self, fit):
        """A sport number unknown to the reader is kept as a number."""
        result = self._extract(fit, session=(200, None))
        assert result["sport"] == "other"
        assert result["sport_raw"] == "200"


class TestRequireFitReader:
    """Tests for the internal _require_fit_reader guard."""

    def test_raises_when_unavailable(self):
        """Raises ImportError with install hint when fitdecode is missing."""
        with (
            patch("cardiolab.sensors_tools.garmin._FITDECODE_AVAILABLE", False),
            pytest.raises(ImportError, match="cardiolab\\[garmin\\]"),
        ):
            _require_fit_reader()

    def test_passes_when_available(self):
        """Does not raise when fitdecode is available."""
        _require_fit_reader()  # must not raise


# ======================
# parse_fit_records — per-second samples (power, HR, cadence, speed)
# ======================


def _indoor_rows(n=6, hr=True):
    """Indoor-trainer records at 1 Hz: power, cadence, speed, optional HR."""
    rows = []
    for i in range(n):
        row = {
            "timestamp": START + timedelta(seconds=i),
            "power": 150 + 10 * i,
            "cadence": 85,
            "speed": 8.0,
        }
        if hr:
            row["heart_rate"] = 120 + i
        rows.append(row)
    return rows


class TestParseFitRecords:
    """parse_fit_records() — the per-second samples of any FIT activity."""

    def _parse(self, fit, rows, session=("cycling", "virtual_activity")):
        return parse_fit_records(fit(records=rows, session=session))

    def test_series_and_time(self, fit):
        """One value per record, time in seconds from the first record."""
        rec = self._parse(fit, _indoor_rows())
        assert isinstance(rec, FitRecords)
        assert list(rec.time_sec) == [0, 1, 2, 3, 4, 5]
        assert list(rec.power) == [150, 160, 170, 180, 190, 200]
        assert list(rec.heart_rate) == [120, 121, 122, 123, 124, 125]
        assert list(rec.cadence) == [85] * 6
        assert rec.duration_sec == 5.0
        assert rec.sport == "cycling"

    def test_start_in_utc_without_time_zone(self, fit):
        """The start is the UTC time written in the file, without a time zone."""
        rec = self._parse(fit, _indoor_rows())
        assert rec.start == START.replace(tzinfo=None)
        assert rec.start.tzinfo is None

    def test_heart_rate_zero_is_missing(self, fit):
        """A heart rate of 0 is a drop-out (nan); a power of 0 is kept."""
        rows = _indoor_rows()
        rows[2]["heart_rate"] = 0
        rows[3]["power"] = 0
        rec = self._parse(fit, rows)
        assert np.isnan(rec.heart_rate[2])
        assert rec.power[3] == 0

    def test_missing_field_is_nan(self, fit):
        """Without heart rate (indoor app only): nan series, has() is False."""
        rec = self._parse(fit, _indoor_rows(hr=False))
        assert not rec.has("heart_rate")
        assert rec.has("power")
        assert np.all(np.isnan(rec.heart_rate))

    def test_invalid_value_is_nan(self, fit):
        """A field written as invalid (sensor lost) is nan."""
        rows = _indoor_rows()
        rows[1]["power"] = None
        assert np.isnan(self._parse(fit, rows).power[1])

    def test_speed_in_metres_per_second(self, fit):
        """Speed (stored in mm/s) is given in m/s."""
        rows = _indoor_rows()
        rows[0]["speed"] = 9.25
        assert self._parse(fit, rows).speed[0] == pytest.approx(9.25)

    def test_enhanced_speed_only(self, fit):
        """Recent devices write enhanced_speed only: it gives the speed."""
        rows = _indoor_rows()
        for r in rows:
            del r["speed"]
            r["enhanced_speed"] = 9.5
        rec = self._parse(fit, rows)
        assert np.all(rec.speed == 9.5)

    def test_records_without_timestamp_skipped(self, fit):
        """Records without timestamp are left out."""
        rows = _indoor_rows()
        rows.insert(1, {"power": 999})
        rec = self._parse(fit, rows)
        assert 999 not in rec.power
        assert len(rec.power) == 6

    def test_intensity_for_dfa_thresholds(self, fit):
        """intensity() gives (time_sec, values) without missing samples."""
        rows = _indoor_rows()
        del rows[4]["power"]
        t, v = self._parse(fit, rows).intensity("power")
        assert list(t) == [0, 1, 2, 3, 5]
        assert list(v) == [150, 160, 170, 180, 200]

    def test_intensity_errors(self, fit):
        """Unknown field or field never recorded: ValueError."""
        rec = self._parse(fit, _indoor_rows(hr=False))
        with pytest.raises(ValueError, match="Unknown"):
            rec.intensity("altitude")
        with pytest.raises(ValueError, match="No heart_rate"):
            rec.intensity("heart_rate")

    def test_no_records_raises(self, fit):
        """A file without timestamped records is refused."""
        with pytest.raises(ValueError, match="No timestamped record"):
            self._parse(fit, [])

    def test_file_not_found(self, tmp_path):
        """Missing file: FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            parse_fit_records(tmp_path / "missing.fit")

    def test_beats_and_records_in_one_file(self, fit):
        """A watch file holds both: each reader finds its own messages."""
        path = fit(_RR_MS, records=_indoor_rows(), session=("cycling", "road"))
        assert len(parse_garmin_fit(path)) == len(_RR_MS)
        assert len(parse_fit_records(path).power) == 6


class TestExtractTrainingSessionWithoutHeartRate:
    """extract_training_session_garmin() on indoor files (since 0.6.0)."""

    def _extract(self, fit, rows):
        return extract_training_session_garmin(
            fit(records=rows, session=("cycling", "virtual_activity"))
        )

    def test_without_heart_rate(self, fit):
        """Power only: hr_mean / hr_max are None, the session is still read."""
        res = self._extract(fit, _indoor_rows(hr=False))
        assert res["hr_mean"] is None
        assert res["hr_max"] is None
        assert res["power_mean"] == pytest.approx(175.0)
        assert res["power_max"] == 200.0
        assert res["sport"] == "cycling"

    def test_heart_rate_dropouts_ignored(self, fit):
        """Heart rate values of 0 do not lower the mean."""
        rows = _indoor_rows()
        rows[0]["heart_rate"] = 0
        res = self._extract(fit, rows)
        assert res["hr_mean"] == pytest.approx(123.0)


# ======================
# merge_fit_records
# ======================

_T0 = datetime(2026, 11, 8, 9, 28, 8)


def _records(start, times, *, hr=None, power=None, sport="cycling"):
    """Build FitRecords from lists (missing series = all nan)."""
    n = len(times)
    nan = np.full(n, np.nan)
    return FitRecords(
        start=start,
        time_sec=np.asarray(times, dtype=float),
        heart_rate=np.asarray(hr, dtype=float) if hr is not None else nan.copy(),
        power=np.asarray(power, dtype=float) if power is not None else nan.copy(),
        cadence=nan.copy(),
        speed=nan.copy(),
        sport=sport,
        sport_raw=sport,
    )


class TestMergeFitRecords:
    """merge_fit_records(): watch heart rate + app power (set-up C)."""

    def test_aligns_on_timestamps(self):
        """The app starts 85 s after the watch: the result starts with the app."""
        watch = _records(_T0, range(0, 400), hr=[100.0 + t / 10 for t in range(400)])
        app = _records(_T0 + timedelta(seconds=85), range(0, 200), power=range(200))
        res = merge_fit_records(watch, app)
        assert res.start == _T0 + timedelta(seconds=85)
        assert res.duration_sec == 199.0
        assert res.heart_rate[0] == pytest.approx(108.5)  # watch value at t = 85 s
        assert res.power[0] == 0.0
        assert res.power[-1] == 199.0

    def test_series_from_the_file_that_has_them(self):
        """Heart rate from the watch, power from the app; first wins when both have it."""
        watch = _records(_T0, range(10), hr=[120.0] * 10)
        app = _records(_T0, range(10), hr=[90.0] * 10, power=[150.0] * 10)
        res = merge_fit_records(watch, app)
        assert np.all(res.heart_rate == 120.0)
        assert np.all(res.power == 150.0)
        assert not res.has("cadence")

    def test_falls_back_to_second_heart_rate(self):
        """A watch file without heart rate takes the app's."""
        watch = _records(_T0, range(10))
        app = _records(_T0, range(10), hr=[130.0] * 10)
        assert np.all(merge_fit_records(watch, app).heart_rate == 130.0)

    def test_short_gaps_interpolated(self):
        """Smart recording (one sample every few seconds) is filled to 1 Hz."""
        watch = _records(_T0, [0, 4, 10], hr=[100.0, 108.0, 120.0])
        app = _records(_T0, range(11), power=[200.0] * 11)
        res = merge_fit_records(watch, app)
        assert len(res.time_sec) == 11
        assert res.heart_rate[2] == pytest.approx(104.0)
        assert res.heart_rate[7] == pytest.approx(114.0)

    def test_long_gaps_stay_missing(self):
        """A gap longer than max_gap_sec is not invented."""
        watch = _records(_T0, [0, 1, 60, 61], hr=[100.0, 100.0, 140.0, 140.0])
        app = _records(_T0, range(62), power=[200.0] * 62)
        res = merge_fit_records(watch, app, max_gap_sec=30.0)
        assert res.heart_rate[1] == 100.0
        assert np.isnan(res.heart_rate[2])
        assert np.isnan(res.heart_rate[59])
        assert res.heart_rate[60] == 140.0

    def test_clock_offset(self):
        """second_offset_sec shifts the second recording."""
        watch = _records(_T0, range(100), hr=[120.0] * 100)
        app = _records(_T0, range(100), power=range(100))
        res = merge_fit_records(watch, app, second_offset_sec=10.0)
        assert res.start == _T0 + timedelta(seconds=10)
        assert res.power[0] == 0.0
        assert res.duration_sec == 89.0

    def test_sport_from_first_known(self):
        """The sport of the first file, unless it is unknown."""
        watch = _records(_T0, range(5), hr=[120.0] * 5, sport="other")
        app = _records(_T0, range(5), power=[100.0] * 5, sport="cycling")
        assert merge_fit_records(watch, app).sport == "cycling"

    def test_no_overlap_raises(self):
        """Two recordings at different times cannot be merged."""
        watch = _records(_T0, range(10), hr=[120.0] * 10)
        app = _records(_T0 + timedelta(hours=2), range(10), power=[100.0] * 10)
        with pytest.raises(ValueError, match="overlap"):
            merge_fit_records(watch, app)

    def test_negative_gap_raises(self):
        """max_gap_sec must not be negative."""
        rec = _records(_T0, range(5), hr=[120.0] * 5)
        with pytest.raises(ValueError, match="max_gap_sec"):
            merge_fit_records(rec, rec, max_gap_sec=-1)

    def test_lsct_on_merged_records(self):
        """The merged records feed lsct_from_records."""
        from cardiolab.protocols.lsct import lsct_from_records

        n = 1100
        hr = np.concatenate(
            [np.full(360, 114.0), np.full(360, 152.0), np.full(380, 171.0)]
        )
        watch = _records(_T0, range(0, n, 2), hr=hr[::2])
        power = np.concatenate(
            [np.full(360, 120.0), np.full(360, 200.0), np.full(380, 250.0)]
        )
        app = _records(_T0, range(n), power=power)
        res = lsct_from_records(merge_fit_records(watch, app), hr_max=190.0)
        assert res.stage(1).mean_power == pytest.approx(120.0)
        assert res.stage(3).mean_power == pytest.approx(250.0)

    def test_time_scale(self):
        """A recording whose seconds last 0.96 real second is stretched back."""
        watch = _records(_T0, range(1000), hr=np.arange(1000.0))  # hr = real time
        app = _records(_T0, range(1000), power=np.arange(1000.0))
        res = merge_fit_records(watch, app, second_time_scale=0.96)
        assert res.duration_sec == 959.0
        # App second 500 happened at real second 480
        assert res.power[480] == pytest.approx(500.0)
        assert res.heart_rate[480] == pytest.approx(480.0)

    def test_clock_second(self):
        """clock="second": one grid step is one second of the app."""
        watch = _records(_T0, range(1000), hr=np.arange(1000.0))
        app = _records(_T0 + timedelta(seconds=40), range(900), power=np.arange(900.0))
        res = merge_fit_records(watch, app, second_time_scale=0.96, clock="second")
        assert res.start == _T0 + timedelta(seconds=40)
        assert res.duration_sec == 899.0
        assert res.power[500] == 500.0
        assert res.heart_rate[500] == pytest.approx(40.0 + 0.96 * 500)

    def test_span_first_keeps_the_watch_only_part(self):
        """span="first": the recovery recorded by the watch alone is kept."""
        watch = _records(_T0, range(200), hr=[150.0] * 200)
        app = _records(_T0, range(100), power=[200.0] * 100)
        res = merge_fit_records(watch, app, span="first")
        assert res.duration_sec == 199.0
        assert res.power[99] == 200.0
        assert np.isnan(res.power[150])
        assert res.heart_rate[150] == 150.0

    def test_span_all_on_second_clock(self):
        """span="all" covers both recordings, on the chosen clock."""
        watch = _records(_T0, range(100), hr=[150.0] * 100)
        app = _records(_T0 + timedelta(seconds=50), range(100), power=[200.0] * 100)
        res = merge_fit_records(watch, app, clock="second", span="all")
        assert res.start == _T0
        assert res.duration_sec == 149.0
        assert np.isnan(res.heart_rate[-1])
        assert np.isnan(res.power[0])

    @pytest.mark.parametrize(
        ("kwargs", "match"),
        [
            ({"second_time_scale": 0.0}, "second_time_scale"),
            ({"clock": "app"}, "clock"),
            ({"span": "union"}, "span"),
        ],
    )
    def test_invalid_options_raise(self, kwargs, match):
        """Unknown clock / span, non-positive scale."""
        rec = _records(_T0, range(5), hr=[120.0] * 5)
        with pytest.raises(ValueError, match=match):
            merge_fit_records(rec, rec, **kwargs)


class TestAlignFromAnchors:
    """align_from_anchors(): offset and scale from landmarks."""

    def test_two_anchors(self):
        """Test of 2026-11-12: app written 40 s late, 0.96 s per app second."""
        watch = _records(_T0, range(1023), hr=[120.0] * 1023)
        app = _records(_T0 + timedelta(seconds=40), range(992), power=[0.0] * 992)
        offset, scale = align_from_anchors(watch, app, [(40.0, 2.0), (905.0, 902.0)])
        assert scale == pytest.approx(865 / 900)
        # App second 2 → watch second 40, app second 902 → watch second 905
        assert 40 + offset + scale * 2 == pytest.approx(40.0)
        assert 40 + offset + scale * 902 == pytest.approx(905.0)

    def test_round_trip_with_merge(self):
        """The anchors put the landmarks at the same merged second."""
        watch = _records(_T0, range(1000), hr=np.arange(1000.0))
        app = _records(_T0 + timedelta(seconds=30), range(900), power=np.arange(900.0))
        offset, scale = align_from_anchors(watch, app, [(10.0, 0.0), (874.0, 900.0)])
        res = merge_fit_records(
            watch,
            app,
            second_offset_sec=offset,
            second_time_scale=scale,
            clock="second",
        )
        assert res.heart_rate[0] == pytest.approx(10.0)
        assert res.heart_rate[450] == pytest.approx(10.0 + 0.96 * 450)

    def test_one_anchor_offset_only(self):
        """One landmark: offset only, scale 1."""
        watch = _records(_T0, range(100), hr=[120.0] * 100)
        app = _records(_T0 + timedelta(seconds=40), range(50), power=[0.0] * 50)
        offset, scale = align_from_anchors(watch, app, [(10.0, 0.0)])
        assert scale == 1.0
        assert offset == pytest.approx(-30.0)

    def test_invalid_anchors(self):
        """No anchor, twice the same app time, reversed order."""
        rec = _records(_T0, range(100), hr=[120.0] * 100)
        with pytest.raises(ValueError, match="anchor"):
            align_from_anchors(rec, rec, [])
        with pytest.raises(ValueError, match="different times"):
            align_from_anchors(rec, rec, [(0.0, 5.0), (10.0, 5.0)])
        with pytest.raises(ValueError, match="non-positive"):
            align_from_anchors(rec, rec, [(0.0, 10.0), (10.0, 0.0)])
