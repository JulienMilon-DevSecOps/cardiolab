"""Tests of the missing data and the explanation of a session load (#89)."""

from __future__ import annotations

import itertools
import json
import math

import numpy as np
import pytest

import cardiolab
from cardiolab.analytics.training_load import (
    explain_session_load,
    missing_load_data,
    session_load,
    trimp_banister,
    trimp_hrv_based,
    trimp_session_rpe,
)

NAN = float("nan")

# Complete data of each method; the banister one is the example of the site
COMPLETE = {
    "hrv": {"duration_min": 60, "readiness": 72.0},
    "banister": {"duration_min": 52, "hr_mean": 125, "hr_max": 185, "hr_rest": 56},
    "rpe": {"duration_min": 60, "rpe": 5},
}
METHODS = list(COMPLETE)


class TestMissingLoadData:
    """missing_load_data()."""

    @pytest.mark.parametrize("method", METHODS)
    def test_nothing_missing(self, method):
        """Complete data: empty list, the load is computed."""
        assert missing_load_data(method, **COMPLETE[method]) == []
        assert session_load(method, **COMPLETE[method]) is not None

    @pytest.mark.parametrize("method", METHODS)
    def test_every_combination(self, method):
        """Exactly the absent data is listed, and the load is pending."""
        names = list(COMPLETE[method])
        for n in range(1, len(names) + 1):
            for absent in itertools.combinations(names, n):
                for empty in (None, NAN, math.inf):
                    data = COMPLETE[method] | dict.fromkeys(absent, empty)
                    assert missing_load_data(method, **data) == list(absent)
                    assert session_load(method, **data) is None

    @pytest.mark.parametrize("duration", [0, -5])
    @pytest.mark.parametrize("method", METHODS)
    def test_no_duration(self, method, duration):
        """A duration of 0 or less is missing."""
        data = COMPLETE[method] | {"duration_min": duration}
        assert missing_load_data(method, **data) == ["duration_min"]
        assert session_load(method, **data) is None

    def test_other_methods_data_ignored(self):
        """Only the data of the chosen method counts."""
        assert missing_load_data("rpe", 60, hr_mean=140, readiness=50) == ["rpe"]

    def test_unknown_method(self):
        """Same error as session_load."""
        with pytest.raises(ValueError, match="Unknown load method"):
            missing_load_data("watts", 60)
        with pytest.raises(ValueError, match="Unknown load method"):
            explain_session_load("watts", 60)


class TestExplainSessionLoad:
    """explain_session_load()."""

    @pytest.mark.parametrize("method", METHODS)
    def test_same_load(self, method):
        """The load, the data used and nothing missing."""
        e = explain_session_load(method, **COMPLETE[method])
        assert e.load == session_load(method, **COMPLETE[method])
        assert (e.method, e.inputs, e.missing) == (method, COMPLETE[method], ())

    def test_hrv_factor(self):
        """Duration × factor is the load."""
        e = explain_session_load("hrv", 60, readiness=72.0)
        assert e.load_factor == pytest.approx(0.28)
        assert e.load == 60 * e.load_factor
        assert e.hr_reserve_share is e.sex_coefficient is e.sex_assumed is None

    @pytest.mark.parametrize(
        ("sex", "load", "coefficient", "assumed"),
        [
            ("female", 68, 1.67, False),
            ("male", 78, 1.92, False),
            (None, 78, 1.92, True),
        ],
    )
    def test_banister_example(self, sex, load, coefficient, assumed):
        """Example of the site; without a sex, the male coefficient is reported."""
        e = explain_session_load("banister", **COMPLETE["banister"], sex=sex)
        assert round(e.load) == load
        assert round(e.hr_reserve_share, 2) == 0.53
        assert (e.sex_coefficient, e.sex_assumed) == (coefficient, assumed)
        rebuilt = 52 * e.hr_reserve_share * math.exp(coefficient * e.hr_reserve_share)
        assert e.load == rebuilt

    @pytest.mark.parametrize(("hr_mean", "share"), [(40, 0.0), (200, 1.0)])
    def test_share_clamped(self, hr_mean, share):
        """Heart rate outside the reserve: share kept in [0, 1], as in the load."""
        data = COMPLETE["banister"] | {"hr_mean": hr_mean}
        e = explain_session_load("banister", **data)
        assert e.hr_reserve_share == share
        assert e.load == session_load("banister", **data)

    def test_rpe_has_no_detail(self):
        """Duration × RPE: no intermediate value."""
        e = explain_session_load("rpe", 60, rpe=5)
        assert e.load == 300.0
        assert e.load_factor is e.hr_reserve_share is e.sex_coefficient is None

    def test_pending(self):
        """Data present and missing are both listed, without a detail."""
        e = explain_session_load("banister", 52, hr_mean=NAN, hr_max=185)
        assert e.load is None
        assert e.inputs == {"duration_min": 52, "hr_max": 185}
        assert e.missing == ("hr_mean", "hr_rest")
        assert e.hr_reserve_share is e.sex_coefficient is e.sex_assumed is None

    @pytest.mark.parametrize(
        ("method", "change"),
        [
            ("hrv", {"readiness": 120}),
            ("hrv", {"readiness": -1}),
            ("rpe", {"rpe": 11}),
            ("rpe", {"rpe": 4.5}),
            ("banister", {"hr_max": 50}),
            ("banister", {"sex": "M"}),
        ],
    )
    def test_out_of_range(self, method, change):
        """Same error as session_load; the value is not listed as missing."""
        data = COMPLETE[method] | change
        assert missing_load_data(method, **data) == []
        with pytest.raises(ValueError) as expected:
            session_load(method, **data)
        with pytest.raises(ValueError) as raised:
            explain_session_load(method, **data)
        assert str(raised.value) == str(expected.value)

    @pytest.mark.parametrize("method", METHODS)
    def test_to_dict_is_json(self, method):
        """Complete (NumPy values included) or pending, without nan."""
        numpy_data = {k: np.float64(v) for k, v in COMPLETE[method].items()}
        for data in (numpy_data, {"duration_min": NAN}):
            d = explain_session_load(method, **data).to_dict()
            assert json.loads(json.dumps(d, allow_nan=False)) == d

    def test_public(self):
        """Exported by the package."""
        for name in (
            "session_load",
            "missing_load_data",
            "explain_session_load",
            "LoadExplanation",
        ):
            assert name in cardiolab.__all__
            assert hasattr(cardiolab, name)


class TestDirectFunctions:
    """The load functions called directly cannot be pending: they refuse."""

    @pytest.mark.parametrize("bad", [NAN, math.inf])
    @pytest.mark.parametrize("name", ["hr_mean", "hr_max", "hr_rest"])
    def test_banister_heart_rate(self, name, bad):
        """A nan heart rate no longer gives the maximal load."""
        with pytest.raises(ValueError, match="finite"):
            trimp_banister(**(COMPLETE["banister"] | {name: bad}))

    @pytest.mark.parametrize("sex", ["M", "Female", "", None])
    def test_banister_unknown_sex(self, sex):
        """An unknown sex no longer gives the female coefficient."""
        with pytest.raises(ValueError, match="sex"):
            trimp_banister(**COMPLETE["banister"], sex=sex)

    def test_duration(self):
        """A nan duration is refused by the three functions."""
        with pytest.raises(ValueError, match="duration_min"):
            trimp_hrv_based(NAN, 50)
        with pytest.raises(ValueError, match="duration_min"):
            trimp_banister(NAN, 125, 185, 56)
        with pytest.raises(ValueError, match="duration_min"):
            trimp_session_rpe(NAN, 5)
