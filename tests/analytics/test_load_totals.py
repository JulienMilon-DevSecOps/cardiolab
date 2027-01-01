"""Tests of the state on a given day, the totals and the weekly load (#91)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, timedelta

import numpy as np
import pytest

from cardiolab import TrainingLoad, load_totals, weekly_load
from cardiolab.analytics.training_load import (
    LoadTotals,
    WeeklyLoad,
    _ctl_trend,
    compute_ctl,
)


def _session(day, trimp=50.0, duration=60.0, sport="running"):
    """Session as returned by load_training_sessions()."""
    return {
        "date": str(day),
        "trimp": trimp,
        "duration_min": duration,
        "sport_type": sport,
    }


@pytest.fixture
def year():
    """One year of sessions, some pending, some without a sport, some same day."""
    rng = np.random.default_rng(3)
    sessions = []
    for i in range(365):
        for _ in range(rng.integers(0, 3)):
            sessions.append(
                _session(
                    date(2026, 3, 5) + timedelta(days=i),
                    None if rng.random() < 0.15 else float(rng.uniform(10, 200)),
                    None if rng.random() < 0.05 else float(rng.uniform(20, 180)),
                    [None, "running", "cycling", "strength"][rng.integers(4)],
                )
            )
    return sessions


class TestUntil:
    """TrainingLoad.from_sessions(until=)."""

    def test_rest_days_added(self, year):
        """Days added at 0, earlier values unchanged, fatigue going down."""
        full = TrainingLoad.from_sessions(year)
        last = date.fromisoformat(full.dates[-1])
        longer = TrainingLoad.from_sessions(year, until=last + timedelta(days=5))
        n = len(full.dates)
        assert len(longer.dates) == n + 5
        assert longer.dates[-1] == str(last + timedelta(days=5))
        assert not longer.trimp[n:].any()
        for name in ("trimp", "atl", "ctl", "tsb", "form"):
            np.testing.assert_array_equal(
                getattr(longer, name)[:n], getattr(full, name)
            )
        assert longer.atl[-1] < full.atl[-1]
        assert longer.form[-1] > full.form[-1]

    def test_earlier_day_does_not_shorten(self, year):
        """An earlier day changes nothing."""
        full = TrainingLoad.from_sessions(year)
        same = TrainingLoad.from_sessions(year, until="2026-06-01")
        assert same.dates == full.dates
        np.testing.assert_array_equal(same.ctl, full.ctl)

    def test_no_session(self):
        """Empty series, even with a day."""
        assert TrainingLoad.from_sessions([], until="2026-06-01").dates == []

    def test_invalid_day(self):
        """A wrong date is refused, with or without sessions."""
        for sessions in ([], [_session("2026-06-01")]):
            with pytest.raises(ValueError):
                TrainingLoad.from_sessions(sessions, until="01/06/2026")

    def test_nan_load_is_pending(self):
        """A nan load counts as 0 instead of spreading to the whole series."""
        tl = TrainingLoad.from_sessions(
            [_session("2026-06-01", float("nan")), _session("2026-06-02")]
        )
        assert tl.trimp.tolist() == [0.0, 50.0]


class TestSummary:
    """TrainingLoad.summary()."""

    def test_values(self, year):
        """Rounded values of the last day, JSON-serialisable."""
        tl = TrainingLoad.from_sessions(year)
        s = tl.summary()
        assert s["atl"] == round(float(tl.atl[-1]), 2)
        assert s["form_pct"] == round(float(tl.form[-1]), 1)
        assert s["load_ratio"] == round(float(tl.atl[-1] / tl.ctl[-1]), 2)
        assert s["tsb_zone"] == tl.zones[-1]
        assert json.loads(json.dumps(s, allow_nan=False)) == s

    def test_short_history(self):
        """First 42 days: no form nor zone."""
        s = TrainingLoad.from_sessions([_session("2026-06-01")]).summary()
        assert s["form_pct"] is s["load_ratio"] is s["tsb_zone"] is None

    def test_empty(self):
        """Nothing to summarise."""
        with pytest.raises(ValueError, match="at least one day"):
            TrainingLoad().summary()

    def test_without_pandas(self):
        """Available in an installation without pandas (the API)."""
        code = (
            "import sys; sys.modules['pandas'] = None\n"
            "from cardiolab import TrainingLoad, weekly_load\n"
            "s = [{'date': '2026-06-01', 'trimp': 1.0}]\n"
            "TrainingLoad.from_sessions(s).summary()\n"
            "weekly_load(s, '2026-06-01', '2026-06-02')\n"
        )
        subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


class TestCtlTrend:
    """Trend of CTL over 7 days."""

    @pytest.mark.parametrize("scale", [1.0, 2.0, 10.0])
    @pytest.mark.parametrize(
        ("factor", "trend"),
        [(1.15, "increasing"), (1.05, "stable"), (0.95, "stable"), (0.8, "decreasing")],
    )
    def test_same_for_every_scale(self, scale, factor, trend):
        """The same change of training reads the same for every load method."""
        loads = np.full(300, 23.0 * scale)
        loads[-7:] *= factor
        assert _ctl_trend(compute_ctl(loads)) == trend

    def test_threshold(self):
        """The limit itself is stable; beyond it, a trend."""
        for now, trend in [
            (102, "stable"),
            (102.1, "increasing"),
            (97.9, "decreasing"),
        ]:
            assert _ctl_trend(np.array([100.0] * 7 + [now])) == trend

    def test_edges(self):
        """Less than 8 days, or no load at all: stable; a first load: rising."""
        assert _ctl_trend(np.array([10.0, 11.0, 12.0])) == "stable"
        assert _ctl_trend(np.zeros(30)) == "stable"
        assert _ctl_trend(np.array([0.0] * 7 + [0.5])) == "increasing"


class TestLoadTotals:
    """load_totals()."""

    def test_period(self):
        """Seven days ending on the day, both ends included."""
        sessions = [_session(f"2026-06-{d:02d}", trimp=d) for d in (3, 4, 7, 10, 11)]
        assert load_totals(sessions, "2026-06-10") == LoadTotals(21.0, 180.0, 3, 0)
        assert load_totals(sessions, date(2026, 6, 10), days=1).load == 10.0

    def test_pending(self):
        """Counted in the duration and the number, not in the load."""
        sessions = [
            _session("2026-06-10", trimp=None, duration=40),
            _session("2026-06-10", trimp=float("nan"), duration=None),
            _session("2026-06-10"),
        ]
        assert load_totals(sessions, "2026-06-10") == LoadTotals(50.0, 100.0, 3, 2)

    def test_nothing(self):
        """No session: zeros."""
        assert load_totals([], "2026-06-10") == LoadTotals()

    def test_invalid(self):
        """Wrong day or length."""
        with pytest.raises(ValueError):
            load_totals([], "10/06/2026")
        with pytest.raises(ValueError, match="days"):
            load_totals([], "2026-06-10", days=0)


class TestWeeklyLoad:
    """weekly_load()."""

    def test_matches_direct_computation(self, year):
        """Every week of a year against a direct sum, overall and per sport."""
        weeks = weekly_load(year, "2026-03-05", "2027-03-04")
        assert weeks[0].week_start == "2026-03-02"
        assert weeks[-1].week_end == "2027-03-07"
        for w in weeks:
            items = [s for s in year if w.week_start <= s["date"] <= w.week_end]
            assert w.total.load == pytest.approx(sum(s["trimp"] or 0 for s in items))
            assert w.total.duration_min == pytest.approx(
                sum(s["duration_min"] or 0 for s in items)
            )
            assert w.total.sessions == len(items)
            assert w.total.pending == sum(s["trimp"] is None for s in items)
            assert set(w.by_sport) == {s["sport_type"] or "other" for s in items}
            for name in ("load", "duration_min", "sessions", "pending"):
                parts = sum(getattr(t, name) for t in w.by_sport.values())
                assert parts == pytest.approx(getattr(w.total, name))
            assert w.total == load_totals(year, w.week_end)
        assert sum(w.total.sessions for w in weeks) == len(year)

    def test_empty_week_present(self):
        """A week without a session is there, at 0."""
        sessions = [_session("2026-06-01"), _session("2026-06-15")]
        weeks = weekly_load(sessions, "2026-06-03", "2026-06-16")
        assert [w.week_start for w in weeks] == [
            "2026-06-01",
            "2026-06-08",
            "2026-06-15",
        ]
        assert weeks[1] == WeeklyLoad("2026-06-08", "2026-06-14", LoadTotals(), {})

    def test_across_years(self):
        """The week of 1 January is a single week."""
        sessions = [_session("2026-12-31"), _session("2027-01-01")]
        weeks = weekly_load(sessions, "2026-12-31", "2027-01-01")
        assert len(weeks) == 1
        assert (weeks[0].week_start, weeks[0].week_end) == ("2026-12-28", "2027-01-03")
        assert weeks[0].total.sessions == 2

    def test_to_dict(self):
        """JSON-serialisable."""
        d = weekly_load(
            [_session("2026-06-01", sport=None)], "2026-06-01", "2026-06-01"
        )
        d = d[0].to_dict()
        assert json.loads(json.dumps(d)) == d
        assert d["by_sport"]["other"]["sessions"] == 1

    def test_reversed_period(self):
        """Start after end: refused."""
        with pytest.raises(ValueError, match="start"):
            weekly_load([], "2026-06-08", "2026-06-01")
