"""Tests of the effect of a session on the training state (#92)."""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta

import pytest

from cardiolab import TrainingLoad, session_effect
from cardiolab.analytics.training_load import TrainingState, form_zone

_FIRST = date(2026, 6, 1)


def _session(activity_id, day, trimp=60.0):
    """Session on the given day of the history (0 = first)."""
    return {
        "activity_id": activity_id,
        "date": str(_FIRST + timedelta(days=day)),
        "trimp": trimp,
    }


def _expected(sessions, day):
    """State read directly in TrainingLoad."""
    tl = TrainingLoad.from_sessions(sessions)
    i = tl.dates.index(day)
    return tl.atl[i], tl.ctl[i], tl.tsb[i], tl.form[i]


def _values(state):
    """Values of a state, in the order of _expected()."""
    return state.atl, state.ctl, state.tsb, state.form_pct


@pytest.fixture
def history():
    """Sixty days, a session every other day."""
    return [_session(f"s{d}", d) for d in range(0, 60, 2)]


class TestSessionEffect:
    """session_effect()."""

    @pytest.mark.parametrize("activity_id", ["s44", "s50", "s58"])
    def test_same_as_training_load(self, history, activity_id):
        """After: whole history; before: load set to 0. Same day, input untouched."""
        original = copy.deepcopy(history)
        effect = session_effect(history, activity_id)
        without = [
            s | {"trimp": 0.0} if s["activity_id"] == activity_id else s
            for s in history
        ]
        assert effect.date == str(_FIRST + timedelta(days=int(activity_id[1:])))
        assert _values(effect.after) == _expected(history, effect.date)
        assert _values(effect.before) == _expected(without, effect.date)
        assert effect.after.zone == form_zone(effect.after.form_pct)
        assert effect.before.zone == form_zone(effect.before.form_pct)
        assert effect.after.atl > effect.before.atl
        assert effect.after.form_pct < effect.before.form_pct
        assert history == original

    def test_example_of_the_site(self):
        """Load 68 after a day at 19.0 / 31.6: 16.5 → 25.5, 30.9 → 32.5."""
        k_atl, k_ctl = (
            TrainingLoad.from_sessions([_session("x", 0, 1.0)]).atl[0],
            TrainingLoad.from_sessions([_session("x", 0, 1.0)]).ctl[0],
        )
        assert round(19.0 * (1 - k_atl), 1) == 16.5
        assert round(19.0 * (1 - k_atl) + 68 * k_atl, 1) == 25.5
        assert round(31.6 * (1 - k_ctl), 1) == 30.9
        assert round(31.6 * (1 - k_ctl) + 68 * k_ctl, 1) == 32.5

    def test_two_sessions_same_day(self, history):
        """Each effect is computed with the other session kept."""
        sessions = [*history, _session("extra", 58, 30.0)]
        main, extra = (session_effect(sessions, a) for a in ("s58", "extra"))
        assert main.after == extra.after
        # Without the extra session: the history before it was added
        assert _values(extra.before) == _expected(history, extra.date)
        assert main.before.atl < extra.before.atl < main.after.atl

    @pytest.mark.parametrize("trimp", [None, float("nan")])
    def test_pending(self, history, trimp):
        """A pending session has no known effect; another one counts as 0."""
        sessions = [*history, _session("pending", 58, trimp)]
        assert session_effect(sessions, "pending") is None
        assert session_effect(sessions, "s58") == session_effect(history, "s58")

    def test_first_42_days(self, history):
        """No form nor zone, other values given."""
        effect = session_effect(history, "s40")
        for state in (effect.before, effect.after):
            assert state.form_pct is state.zone is None
            assert state.atl > 0
        assert session_effect(history, "s42").after.form_pct is not None

    def test_very_first_session(self, history):
        """Without it, everything is at 0."""
        effect = session_effect(history, "s0")
        assert effect.before == TrainingState(0.0, 0.0, 0.0, None, None)
        assert effect.after.atl > 0

    def test_first_load_after_42_days(self):
        """Only pending sessions before: no form without it, a form with it."""
        sessions = [_session("old", 0, None), _session("new", 50)]
        effect = session_effect(sessions, "new")
        assert effect.before.ctl == 0
        assert effect.before.form_pct is effect.before.zone is None
        assert effect.after.zone == "overload"

    def test_to_dict(self, history):
        """JSON-serialisable, without nan."""
        for activity_id in ("s0", "s58"):
            d = session_effect(history, activity_id).to_dict()
            assert json.loads(json.dumps(d, allow_nan=False)) == d
            assert set(d) == {"date", "before", "after"}

    def test_unknown(self, history):
        """Unknown session, or no history."""
        for sessions in (history, []):
            with pytest.raises(ValueError, match="activity_id"):
                session_effect(sessions, "unknown")
