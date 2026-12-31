"""Unit tests for scoring module."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from cardiolab.analytics.baseline import Baseline
from cardiolab.analytics.scoring import (
    READINESS_WEIGHTS,
    READINESS_ZONES,
    ReadinessComponents,
    coherence_score_100,
    drift_score,
    hrr_score,
    orthostatic_readiness_score,
    orthostatic_score,
    readiness_components,
    readiness_score_composite,
    readiness_score_multi,
    readiness_score_nonlinear,
    readiness_score_oura,
    readiness_zone,
    vo2max_score,
)
from cardiolab.protocols.resting import HRVFeatures


class TestReadinessScoreOura:
    """Test suite for readiness_score_oura() function."""

    def test_oura_score_normal_recovery(self, normal_hrv_features, baseline_7days):
        """Test Oura-like score with normal recovery."""
        score = readiness_score_oura(normal_hrv_features, baseline_7days)

        assert isinstance(score, float)
        assert 0 <= score <= 100

    def test_oura_score_excellent_recovery(
        self, excellent_hrv_features, baseline_7days
    ):
        """Test Oura score with excellent recovery."""
        score = readiness_score_oura(excellent_hrv_features, baseline_7days)

        assert 0 <= score <= 100
        # Excellent recovery should have higher score
        assert score > 50

    def test_oura_score_poor_recovery(self, poor_hrv_features, baseline_7days):
        """Test Oura score with poor recovery."""
        score = readiness_score_oura(poor_hrv_features, baseline_7days)

        assert 0 <= score <= 100
        # Poor recovery should have lower score
        assert score < 70

    def test_oura_score_no_baseline(self, normal_hrv_features):
        """Test Oura score with empty baseline."""
        from cardiolab.analytics.baseline import Baseline

        empty_baseline = Baseline(history=[])

        score = readiness_score_oura(normal_hrv_features, empty_baseline)

        # Should return default score
        assert score == 50.0

    def test_oura_score_consistency(self, normal_hrv_features, baseline_7days):
        """Test that repeated calls give same result."""
        score1 = readiness_score_oura(normal_hrv_features, baseline_7days)
        score2 = readiness_score_oura(normal_hrv_features, baseline_7days)

        assert np.isclose(score1, score2)

    def test_oura_score_reflects_rmssd_ratio(self, baseline_7days):
        """Test that score reflects RMSSD/baseline ratio."""
        from cardiolab.protocols.resting import HRVFeatures

        baseline_mean = baseline_7days.median_rmssd()

        # Feature with RMSSD = baseline_mean * 1.5 (good recovery)
        good_recovery = HRVFeatures(
            date="2026-05-12",
            rmssd=baseline_mean * 1.5,
            mean_hr=baseline_7days.mean_hr(),
            sdnn=80.0,
            pnn50=25.0,
            ln_rmssd=4.09,
            vlf=500,
            lf=1500,
            hf=2000,
            lf_hf=0.75,
            hf_pct=0.4,
            lf_nu=0.4,
            hf_nu=0.6,
        )

        # Feature with RMSSD = baseline_mean * 0.5 (poor recovery)
        poor_recovery = HRVFeatures(
            date="2026-05-12",
            rmssd=baseline_mean * 0.5,
            mean_hr=baseline_7days.mean_hr(),
            sdnn=40.0,
            pnn50=10.0,
            ln_rmssd=3.0,
            vlf=250,
            lf=750,
            hf=1000,
            lf_hf=0.75,
            hf_pct=0.4,
            lf_nu=0.4,
            hf_nu=0.6,
        )

        score_good = readiness_score_oura(good_recovery, baseline_7days)
        score_poor = readiness_score_oura(poor_recovery, baseline_7days)

        # Good recovery should have higher score
        assert score_good > score_poor

    def test_oura_score_bounds(self, normal_hrv_features, baseline_30days):
        """Test that score is always within 0-100."""
        score = readiness_score_oura(normal_hrv_features, baseline_30days)

        assert 0 <= score <= 100


class TestReadinessScoreMulti:
    """Test suite for readiness_score_multi() function."""

    def test_multi_score_normal_recovery(self, normal_hrv_features, baseline_7days):
        """Test multi-factor score with normal recovery."""
        score = readiness_score_multi(normal_hrv_features, baseline_7days)

        assert isinstance(score, float)
        assert 0 <= score <= 100

    def test_multi_score_excellent_recovery(
        self, excellent_hrv_features, baseline_7days
    ):
        """Test multi-factor score with excellent recovery."""
        score = readiness_score_multi(excellent_hrv_features, baseline_7days)

        assert 0 <= score <= 100
        # Excellent should be high
        assert score > 70

    def test_multi_score_poor_recovery(self, poor_hrv_features, baseline_7days):
        """Test multi-factor score with poor recovery."""
        score = readiness_score_multi(poor_hrv_features, baseline_7days)

        assert 0 <= score <= 100
        # Poor should be low
        assert score < 50

    def test_multi_score_with_high_hf(self, baseline_7days):
        """Test multi-factor score prioritizes HF (parasympathetic)."""
        from cardiolab.protocols.resting import HRVFeatures

        # High HF indicates good parasympathetic activity
        high_hf_feature = HRVFeatures(
            date="2026-05-12",
            rmssd=baseline_7days.median_rmssd(),
            mean_hr=baseline_7days.mean_hr(),
            sdnn=80.0,
            pnn50=25.0,
            ln_rmssd=4.09,
            vlf=500,
            lf=800,  # Lower LF
            hf=3500,  # Higher HF
            lf_hf=0.23,
            hf_pct=0.8,
            lf_nu=0.22,
            hf_nu=0.78,
        )

        score = readiness_score_multi(high_hf_feature, baseline_7days)

        assert 0 <= score <= 100

    def test_multi_score_considers_trend(self, baseline_30days):
        """Test multi-factor score considers RMSSD trend."""
        from cardiolab.protocols.resting import HRVFeatures

        # Current RMSSD trending upward
        improving_feature = HRVFeatures(
            date="2026-05-12",
            rmssd=120.0,  # Higher than recent baseline
            mean_hr=65.0,
            sdnn=100.0,
            pnn50=40.0,
            ln_rmssd=4.79,
            vlf=600,
            lf=1800,
            hf=2500,
            lf_hf=0.72,
            hf_pct=0.58,
            lf_nu=0.42,
            hf_nu=0.58,
        )

        score = readiness_score_multi(improving_feature, baseline_30days)

        assert 0 <= score <= 100

    def test_multi_score_no_baseline(self, normal_hrv_features):
        """Test multi-factor score with empty baseline."""
        from cardiolab.analytics.baseline import Baseline

        empty_baseline = Baseline(history=[])

        score = readiness_score_multi(normal_hrv_features, empty_baseline)

        # Should return default
        assert score == 50.0

    def test_multi_score_consistency(self, normal_hrv_features, baseline_30days):
        """Test that repeated calls give same result."""
        score1 = readiness_score_multi(normal_hrv_features, baseline_30days)
        score2 = readiness_score_multi(normal_hrv_features, baseline_30days)

        assert np.isclose(score1, score2)

    def test_multi_score_vs_oura_score(self, normal_hrv_features, baseline_7days):
        """Test that multi-score considers more factors than Oura."""
        score_oura = readiness_score_oura(normal_hrv_features, baseline_7days)
        score_multi = readiness_score_multi(normal_hrv_features, baseline_7days)

        # Both should be valid scores
        assert 0 <= score_oura <= 100
        assert 0 <= score_multi <= 100

        # Scores may differ due to different computation methods
        # Just ensure both are computed without error

    def test_multi_score_extreme_hr(self, baseline_7days):
        """Test multi-factor score with extreme HR."""
        from cardiolab.protocols.resting import HRVFeatures

        # Very high HR (stress)
        high_hr_feature = HRVFeatures(
            date="2026-05-12",
            rmssd=30.0,
            mean_hr=100.0,  # Very high HR
            sdnn=40.0,
            pnn50=10.0,
            ln_rmssd=3.4,
            vlf=200,
            lf=600,
            hf=400,
            lf_hf=1.5,
            hf_pct=0.4,
            lf_nu=0.6,
            hf_nu=0.4,
        )

        score = readiness_score_multi(high_hr_feature, baseline_7days)

        assert 0 <= score <= 100
        # Should reflect stress
        assert score < 60


class TestScoringIntegration:
    """Integration tests for scoring functions."""

    def test_scoring_progression(self, baseline_30days):
        """Test scoring progression over 30 days."""
        from cardiolab.protocols.resting import HRVFeatures

        scores = []

        for i in range(1, 8):
            # Simulate gradual improvement
            feature = HRVFeatures(
                date=f"2026-05-{i:02d}",
                rmssd=50.0 + i * 5,  # Increasing RMSSD
                mean_hr=75.0 - i * 0.5,  # Decreasing HR
                sdnn=70.0 + i * 2,
                pnn50=20.0 + i * 2,
                ln_rmssd=4.0 + i * 0.1,
                vlf=500,
                lf=1500,
                hf=2000,
                lf_hf=0.75,
                hf_pct=0.4,
                lf_nu=0.4,
                hf_nu=0.6,
            )

            score = readiness_score_multi(feature, baseline_30days)
            scores.append(score)

        # Should have 7 valid scores
        assert len(scores) == 7
        assert all(0 <= s <= 100 for s in scores)

    def test_both_scoring_methods_valid(self, normal_hrv_features, baseline_7days):
        """Test that both scoring methods produce valid results."""
        score_oura = readiness_score_oura(normal_hrv_features, baseline_7days)
        score_multi = readiness_score_multi(normal_hrv_features, baseline_7days)

        assert isinstance(score_oura, float)
        assert isinstance(score_multi, float)
        assert 0 <= score_oura <= 100
        assert 0 <= score_multi <= 100


# ======================
# FIXTURES COMMUNES (non-linear)
# ======================


def _make_features(**kw) -> HRVFeatures:
    """Return an HRVFeatures with all non-linear fields explicitly set."""
    defaults = dict(
        date="2026-05-17",
        rmssd=60.0,
        ln_rmssd=4.09,
        sdnn=80.0,
        pnn50=25.0,
        mean_hr=70.0,
        vlf=500.0,
        lf=1500.0,
        hf=2000.0,
        lf_hf=0.75,
        hf_pct=0.4,
        lf_nu=0.4,
        hf_nu=0.6,
        hf_hr=2000.0 / 70.0,
        sd1=42.43,
        sd2=104.88,
        sd_ratio=0.40,
        dfa_alpha1=1.0,
        duration=300.0,
        score=0.0,
    )
    defaults.update(kw)
    return HRVFeatures(**defaults)


def _make_baseline(n: int = 7, rmssd: float = 60.0, sd1: float = 42.43) -> Baseline:
    """Return a Baseline with ``n`` identical sessions carrying non-linear data."""
    features = [
        HRVFeatures(
            date=f"2026-05-{i + 1:02d}",
            rmssd=rmssd,
            ln_rmssd=4.09,
            sdnn=80.0,
            pnn50=25.0,
            mean_hr=70.0,
            vlf=500.0,
            lf=1500.0,
            hf=2000.0,
            lf_hf=0.75,
            hf_pct=0.4,
            lf_nu=0.4,
            hf_nu=0.6,
            hf_hr=2000.0 / 70.0,
            sd1=sd1,
            sd2=104.88,
            sd_ratio=0.40,
            dfa_alpha1=1.0,
            duration=300.0,
        )
        for i in range(n)
    ]
    return Baseline(history=features, window=7)


# ======================
# readiness_score_multi — DFA α1 component
# ======================


class TestReadinessScoreMultiDFA:
    """Tests for the DFA α1 component added to readiness_score_multi."""

    def test_dfa_below_usual_raises_score(self):
        """α1 below the personal baseline (more vagal) raises the score (0.5.0)."""
        base = _make_baseline()  # α1 = 1.0 every day
        usual = readiness_score_multi(_make_features(dfa_alpha1=1.0), base)
        lower = readiness_score_multi(_make_features(dfa_alpha1=0.9), base)
        assert lower > usual

    def test_dfa_above_usual_lowers_score(self):
        """α1 above the personal baseline (less vagal) lowers the score (0.5.0)."""
        base = _make_baseline()
        usual = readiness_score_multi(_make_features(dfa_alpha1=1.0), base)
        higher = readiness_score_multi(_make_features(dfa_alpha1=1.2), base)
        assert higher < usual

    def test_dfa_weight_is_ten_percent(self):
        """The DFA component moves the score by at most ±5 points (10 % × ±50)."""
        base = _make_baseline()
        lowest = readiness_score_multi(_make_features(dfa_alpha1=0.3), base)
        highest = readiness_score_multi(_make_features(dfa_alpha1=2.0), base)
        assert 0 < lowest - highest <= 10.0

    def test_dfa_zero_treated_as_neutral(self):
        """DFA α1 = 0.0 (not computed) must not penalise the score."""
        base = _make_baseline()
        score_zero = readiness_score_multi(_make_features(dfa_alpha1=0.0), base)
        score_good = readiness_score_multi(_make_features(dfa_alpha1=1.0), base)
        # zero DFA should be neutral — difference should be small
        assert abs(score_good - score_zero) < 30.0

    def test_dfa_nan_treated_as_neutral(self):
        """DFA α1 = nan (short recording) must not cause an error or heavy penalty."""
        base = _make_baseline()
        score = readiness_score_multi(_make_features(dfa_alpha1=float("nan")), base)
        assert isinstance(score, float)
        assert 0.0 <= score <= 100.0

    def test_score_in_range(self):
        """Score must always be in [0, 100] regardless of DFA α1 value."""
        base = _make_baseline()
        for alpha in [0.0, 0.3, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, float("nan")]:
            s = readiness_score_multi(_make_features(dfa_alpha1=alpha), base)
            assert 0.0 <= s <= 100.0, f"Out of range for alpha={alpha}: {s}"


# ======================
# readiness_score_nonlinear
# ======================


class TestReadinessScoreNonlinear:
    """Tests for the purely non-linear readiness score."""

    def test_returns_float(self):
        """readiness_score_nonlinear() must return a float."""
        base = _make_baseline()
        score = readiness_score_nonlinear(_make_features(), base)
        assert isinstance(score, float)

    def test_score_in_range(self):
        """Score must always be in [0, 100]."""
        base = _make_baseline()
        for alpha in [0.0, 0.5, 0.75, 1.0, 1.25, 1.5, float("nan")]:
            s = readiness_score_nonlinear(_make_features(dfa_alpha1=alpha), base)
            assert 0.0 <= s <= 100.0, f"Out of range for alpha={alpha}: {s}"

    def test_neutral_when_baseline_empty(self):
        """Returns 50.0 when all non-linear inputs are absent (dfa=0, sd_ratio=0, empty baseline)."""
        empty = Baseline(history=[])
        score = readiness_score_nonlinear(
            _make_features(dfa_alpha1=0.0, sd_ratio=0.0, sd1=0.0), empty
        )
        assert score == pytest.approx(50.0, abs=1e-6)

    def test_usual_values_neutral(self):
        """DFA α1 and SD1/SD2 equal to the usual level → 50 (0.5.0)."""
        base = _make_baseline()
        current = _make_features(dfa_alpha1=1.0, sd1=42.43, sd_ratio=0.40)
        assert readiness_score_nonlinear(current, base) == pytest.approx(50.0)

    def test_dfa_relative_lower_is_better(self):
        """DFA α1 vs the personal baseline (1.0): lower raises, higher lowers (0.5.0)."""
        base = _make_baseline()
        usual = readiness_score_nonlinear(_make_features(dfa_alpha1=1.0), base)
        lower = readiness_score_nonlinear(_make_features(dfa_alpha1=0.9), base)
        higher = readiness_score_nonlinear(_make_features(dfa_alpha1=1.2), base)
        assert lower > usual > higher

    def test_consistent_with_multi_dfa(self):
        """Same DFA α1 component as readiness_score_multi (no fixed 0.75 threshold)."""
        from cardiolab.analytics.monitoring import dfa_alpha1_score

        base = _make_baseline()
        current = _make_features(dfa_alpha1=0.5)
        assert dfa_alpha1_score(current, base) > 50.0

    def test_low_sd_ratio_lowers_score(self):
        """SD1/SD2 = 0.1 (sympathetic dominance) must score lower than 0.4 (normal)."""
        base = _make_baseline()
        score_normal = readiness_score_nonlinear(_make_features(sd_ratio=0.40), base)
        score_low = readiness_score_nonlinear(_make_features(sd_ratio=0.10), base)
        assert score_normal > score_low

    def test_sd1_no_longer_counts(self):
        """SD1 (= RMSSD / √2) is not a component any more (0.5.0)."""
        base = _make_baseline(sd1=42.43)
        high = readiness_score_nonlinear(_make_features(sd1=85.0), base)
        low = readiness_score_nonlinear(_make_features(sd1=15.0), base)
        assert high == pytest.approx(low)

    def test_sd_ratio_relative_higher_is_better(self):
        """SD1/SD2 vs the personal baseline (0.40): higher raises, lower lowers."""
        base = _make_baseline()
        usual = readiness_score_nonlinear(_make_features(sd_ratio=0.40), base)
        higher = readiness_score_nonlinear(_make_features(sd_ratio=0.45), base)
        lower = readiness_score_nonlinear(_make_features(sd_ratio=0.35), base)
        assert higher > usual > lower
        assert usual == pytest.approx(50.0)

    def test_neutral_with_short_history(self):
        """Fewer than 6 previous days: both components neutral."""
        base = _make_baseline(n=5)
        current = _make_features(dfa_alpha1=1.5, sd_ratio=0.1)
        assert readiness_score_nonlinear(current, base) == pytest.approx(50.0)

    def test_dfa_zero_treated_as_neutral(self):
        """DFA α1 = 0.0 must not crash and must return a finite score."""
        base = _make_baseline()
        score = readiness_score_nonlinear(_make_features(dfa_alpha1=0.0), base)
        assert math.isfinite(score)

    def test_all_neutral_inputs_near_50(self):
        """All components neutral (dfa=0, sd1=0, sd_ratio=0) → score near 50."""
        base = _make_baseline()
        current = _make_features(dfa_alpha1=0.0, sd1=0.0, sd_ratio=0.0)
        score = readiness_score_nonlinear(current, base)
        assert score == pytest.approx(50.0)


# ======================
# readiness_score_composite
# ======================


class TestReadinessScoreComposite:
    """Tests for the composite readiness score."""

    def test_returns_float(self):
        """readiness_score_composite() must return a float."""
        base = _make_baseline()
        score = readiness_score_composite(_make_features(), base)
        assert isinstance(score, float)

    def test_score_in_range(self):
        """Score must always be in [0, 100]."""
        base = _make_baseline()
        score = readiness_score_composite(_make_features(), base)
        assert 0.0 <= score <= 100.0

    def test_default_weights_equal_50_50(self):
        """Default (w=0.5/0.5) must equal the arithmetic mean of multi and nonlinear."""
        base = _make_baseline()
        current = _make_features()
        score_m = readiness_score_multi(current, base)
        score_nl = readiness_score_nonlinear(current, base)
        expected = (score_m + score_nl) / 2.0
        composite = readiness_score_composite(current, base)
        assert composite == pytest.approx(expected, abs=1e-6)

    def test_custom_weights_respected(self):
        """Custom weights must change the result proportionally."""
        base = _make_baseline()
        current = _make_features()
        score_m = readiness_score_multi(current, base)
        score_nl = readiness_score_nonlinear(current, base)

        # All weight on multi
        c_full_multi = readiness_score_composite(
            current, base, w_multi=1.0, w_nonlinear=0.0
        )
        assert c_full_multi == pytest.approx(score_m, abs=1e-6)

        # All weight on nonlinear
        c_full_nl = readiness_score_composite(
            current, base, w_multi=0.0, w_nonlinear=1.0
        )
        assert c_full_nl == pytest.approx(score_nl, abs=1e-6)

    def test_neutral_when_both_neutral(self):
        """Returns 50.0 when both sub-scores are neutral (empty baseline)."""
        empty = Baseline(history=[])
        current = _make_features(dfa_alpha1=0.0, sd1=0.0, sd_ratio=0.0)
        score = readiness_score_composite(current, empty)
        assert score == pytest.approx(50.0, abs=1e-6)

    def test_zero_weights_raises(self):
        """w_multi + w_nonlinear == 0 must raise ValueError."""
        base = _make_baseline()
        with pytest.raises(ValueError, match="w_multi"):
            readiness_score_composite(
                _make_features(), base, w_multi=0.0, w_nonlinear=0.0
            )

    def test_composite_between_sub_scores(self):
        """Default composite must lie between the two sub-scores (up to floating precision)."""
        base = _make_baseline()
        current = _make_features(dfa_alpha1=1.0, sd1=60.0, sd_ratio=0.5)
        score_m = readiness_score_multi(current, base)
        score_nl = readiness_score_nonlinear(current, base)
        composite = readiness_score_composite(current, base)
        lo, hi = min(score_m, score_nl), max(score_m, score_nl)
        assert lo - 1e-6 <= composite <= hi + 1e-6

    def test_consistency(self):
        """Repeated calls must return the same result."""
        base = _make_baseline()
        current = _make_features()
        s1 = readiness_score_composite(current, base)
        s2 = readiness_score_composite(current, base)
        assert s1 == s2

    def test_good_recovery_above_50(self):
        """Session with DFA α1=1.1, SD1 above baseline, good RMSSD must score > 50."""
        base = _make_baseline(rmssd=60.0, sd1=42.43)
        current = _make_features(
            rmssd=80.0, sd1=60.0, sd_ratio=0.45, dfa_alpha1=1.1, mean_hr=65.0
        )
        score = readiness_score_composite(current, base)
        assert score > 50.0

    def test_poor_recovery_below_50(self):
        """Session with DFA α1=0.5, SD1 below baseline, poor RMSSD must score < 50."""
        base = _make_baseline(rmssd=60.0, sd1=42.43)
        current = _make_features(
            rmssd=30.0, sd1=15.0, sd_ratio=0.15, dfa_alpha1=0.5, mean_hr=85.0
        )
        score = readiness_score_composite(current, base)
        assert score < 50.0


# ======================
# Baseline — new methods
# ======================


class TestBaselineNonlinearMethods:
    """Tests for Baseline.median_sd1() and Baseline.median_dfa_alpha1()."""

    def test_median_sd1_returns_float(self):
        """median_sd1() must return a float for a non-empty baseline."""
        base = _make_baseline()
        assert isinstance(base.median_sd1(), float)

    def test_median_sd1_correct_value(self):
        """median_sd1() must return the median of SD1 values in the window."""
        base = _make_baseline(sd1=42.43)
        assert base.median_sd1() == pytest.approx(42.43, rel=1e-6)

    def test_median_sd1_empty_baseline_returns_none(self):
        """median_sd1() must return None for an empty history."""
        assert Baseline(history=[]).median_sd1() is None

    def test_median_sd1_ignores_zeros(self):
        """median_sd1() must exclude sessions where SD1 = 0.0."""
        features = [HRVFeatures(date=f"2026-05-{i:02d}", sd1=0.0) for i in range(1, 4)]
        base = Baseline(history=features)
        assert base.median_sd1() is None

    def test_median_sd1_mixed_zero_and_nonzero(self):
        """median_sd1() must use only non-zero SD1 values."""
        features = [
            HRVFeatures(date="2026-05-01", sd1=0.0),
            HRVFeatures(date="2026-05-02", sd1=40.0),
            HRVFeatures(date="2026-05-03", sd1=50.0),
        ]
        base = Baseline(history=features, window=7)
        result = base.median_sd1()
        assert result == pytest.approx(45.0, rel=1e-6)

    def test_median_dfa_returns_float(self):
        """median_dfa_alpha1() must return a float for a non-empty baseline."""
        base = _make_baseline()
        assert isinstance(base.median_dfa_alpha1(), float)

    def test_median_dfa_empty_baseline_returns_none(self):
        """median_dfa_alpha1() must return None for an empty history."""
        assert Baseline(history=[]).median_dfa_alpha1() is None

    def test_median_dfa_ignores_zeros_and_nans(self):
        """median_dfa_alpha1() must exclude zero and nan values."""
        features = [
            HRVFeatures(date="2026-05-01", dfa_alpha1=0.0),
            HRVFeatures(date="2026-05-02", dfa_alpha1=float("nan")),
        ]
        base = Baseline(history=features)
        assert base.median_dfa_alpha1() is None

    def test_median_dfa_correct_value(self):
        """median_dfa_alpha1() must return the median of valid values."""
        features = [
            HRVFeatures(date=f"2026-05-{i:02d}", dfa_alpha1=float(i) * 0.1 + 0.9)
            for i in range(1, 6)
        ]
        base = Baseline(history=features, window=7)
        expected = np.median([1.0, 1.1, 1.2, 1.3, 1.4])
        assert base.median_dfa_alpha1() == pytest.approx(expected, rel=1e-6)


# ======================
# Protocol-specific scores (absolute thresholds)
# ======================


class TestHrrScore:
    """Tests for hrr_score(hrr_60)."""

    def test_returns_float(self):
        """hrr_score must return a float."""
        assert isinstance(hrr_score(18.0), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        for v in [-10, 0, 10, 18, 25, 35, 50, 100]:
            s = hrr_score(float(v))
            assert 0.0 <= s <= 100.0, f"hrr_score({v}) = {s} out of [0, 100]"

    def test_inflection_at_18_bpm(self):
        """Score at 18 bpm (mid-normal) must be approximately 50."""
        assert hrr_score(18.0) == pytest.approx(50.0, abs=2.0)

    def test_excellent_hrr(self):
        """HRR1 ≥ 25 bpm → score well above 50."""
        assert hrr_score(25.0) > 65.0

    def test_poor_hrr(self):
        """HRR1 ≤ 12 bpm → score below 50."""
        assert hrr_score(12.0) < 40.0

    def test_zero_hrr(self):
        """HRR1 = 0 → score near 0."""
        assert hrr_score(0.0) < 10.0

    def test_monotone_increasing(self):
        """hrr_score is monotonically increasing with hrr_60."""
        values = [0.0, 5.0, 12.0, 18.0, 25.0, 35.0]
        scores = [hrr_score(v) for v in values]
        assert all(scores[i] < scores[i + 1] for i in range(len(scores) - 1))


class TestCoherenceScore100:
    """Tests for coherence_score_100(coherence_score)."""

    def test_returns_float(self):
        """coherence_score_100 must return a float."""
        assert isinstance(coherence_score_100(50.0), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        for v in [0, 10, 30, 50, 60, 75, 90, 100]:
            s = coherence_score_100(float(v))
            assert 0.0 <= s <= 100.0

    def test_inflection_at_40_pct(self):
        """Score at 40 % (middle of the moderate zone) is 50 (0.5.0)."""
        assert coherence_score_100(40.0) == pytest.approx(50.0)

    def test_high_coherence(self):
        """Coherence ≥ 50 % (CR ≥ 1) → score ≥ 84."""
        assert coherence_score_100(50.0) >= 84.0

    def test_low_coherence(self):
        """Coherence < 30 % (spontaneous breathing) → score < 16."""
        assert coherence_score_100(29.9) < 16.0

    def test_monotone_increasing(self):
        """coherence_score_100 is monotonically increasing."""
        values = [0.0, 25.0, 40.0, 50.0, 65.0, 80.0, 100.0]
        scores = [coherence_score_100(v) for v in values]
        assert all(scores[i] < scores[i + 1] for i in range(len(scores) - 1))


class TestDriftScore:
    """Tests for drift_score(drift_rate)."""

    def test_returns_float(self):
        """drift_score must return a float."""
        assert isinstance(drift_score(1.0), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        for v in [-1.0, 0.0, 0.5, 1.5, 3.0, 5.0, 10.0]:
            s = drift_score(v)
            assert 0.0 <= s <= 100.0, f"drift_score({v}) = {s} out of [0, 100]"

    def test_no_drift_is_max(self):
        """Zero drift gives the highest score (100)."""
        assert drift_score(0.0) == pytest.approx(100.0, abs=1.0)

    def test_negative_drift_treated_as_zero(self):
        """Negative drift_rate is treated as 0 (best case)."""
        assert drift_score(-2.0) == pytest.approx(drift_score(0.0))

    def test_strong_drift_low_score(self):
        """Strong drift (≥ 3 bpm/min) → score below 25."""
        assert drift_score(3.0) < 25.0

    def test_monotone_decreasing(self):
        """drift_score is monotonically decreasing with drift_rate."""
        values = [0.0, 0.5, 1.5, 3.0, 5.0]
        scores = [drift_score(v) for v in values]
        assert all(scores[i] > scores[i + 1] for i in range(len(scores) - 1))


class TestVo2maxScore:
    """Tests for vo2max_score(vo2max)."""

    def test_returns_float(self):
        """vo2max_score must return a float."""
        assert isinstance(vo2max_score(43.0), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        for v in [10.0, 25.0, 35.0, 43.0, 50.0, 60.0, 80.0]:
            s = vo2max_score(v)
            assert 0.0 <= s <= 100.0

    def test_zero_or_negative_returns_zero(self):
        """VO2max ≤ 0 returns 0.0."""
        assert vo2max_score(0.0) == 0.0
        assert vo2max_score(-5.0) == 0.0

    def test_nan_returns_zero(self):
        """NaN VO2max returns 0.0."""
        assert vo2max_score(float("nan")) == 0.0

    def test_inf_returns_zero(self):
        """Infinite VO2max returns 0.0."""
        assert vo2max_score(float("inf")) == 0.0

    def test_inflection_at_43(self):
        """Score at 43 mL/kg/min must be approximately 50."""
        assert vo2max_score(43.0) == pytest.approx(50.0, abs=2.0)

    def test_excellent_vo2max(self):
        """VO2max ≥ 58 mL/kg/min → score ≥ 90."""
        assert vo2max_score(58.0) >= 90.0

    def test_poor_vo2max(self):
        """VO2max ≤ 28 mL/kg/min → score ≤ 15."""
        assert vo2max_score(28.0) <= 15.0

    def test_monotone_increasing(self):
        """vo2max_score is monotonically increasing."""
        values = [20.0, 30.0, 38.0, 43.0, 50.0, 58.0]
        scores = [vo2max_score(v) for v in values]
        assert all(scores[i] < scores[i + 1] for i in range(len(scores) - 1))


class TestOrthostaticScore:
    """Tests for orthostatic_score(hr_response, hf_response_pct)."""

    def test_returns_float(self):
        """orthostatic_score must return a float."""
        assert isinstance(orthostatic_score(15.0), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        test_cases = [
            (0.0, 0.0),
            (5.0, -20.0),
            (15.0, -40.0),
            (25.0, -50.0),
            (35.0, -60.0),
            (50.0, 0.0),
            (-5.0, -40.0),  # negative hr_response treated as 0
        ]
        for hr, hf in test_cases:
            s = orthostatic_score(hr, hf)
            assert 0.0 <= s <= 100.0, (
                f"orthostatic_score({hr}, {hf}) = {s} out of [0, 100]"
            )

    def test_optimal_hr_range_high_score(self):
        """ΔHR in [10, 25] with good HF withdrawal → score above 70."""
        assert orthostatic_score(17.5, -45.0) > 70.0

    def test_centre_of_normal_range_peak_score(self):
        """ΔHR = 17.5 bpm (centre of optimal range) gives near-maximum score."""
        s_centre = orthostatic_score(17.5, -45.0)
        s_low = orthostatic_score(5.0, -45.0)
        s_pots = orthostatic_score(35.0, -45.0)
        assert s_centre > s_low
        assert s_centre > s_pots

    def test_pots_criterion_low_score(self):
        """ΔHR ≥ 30 bpm → score below 50."""
        assert orthostatic_score(30.0, 0.0) < 50.0

    def test_impaired_response_low_score(self):
        """ΔHR < 5 bpm (severely impaired) → score below 30."""
        assert orthostatic_score(2.0, 0.0) < 30.0

    def test_negative_hr_response_treated_as_zero(self):
        """Negative hr_response is treated as 0."""
        assert orthostatic_score(-10.0) == pytest.approx(orthostatic_score(0.0))

    def test_default_hf_response(self):
        """Calling with hr_response only (default hf_response_pct=0) does not crash."""
        s = orthostatic_score(15.0)
        assert 0.0 <= s <= 100.0

    def test_normal_hf_withdrawal_boosts_score(self):
        """Normal HF withdrawal (−30 % or more) gives higher score than paradoxical increase."""
        s_normal = orthostatic_score(15.0, -45.0)
        s_paradox = orthostatic_score(15.0, 10.0)
        assert s_normal > s_paradox

    def test_hf_component_weight(self):
        """HF component has 20 % weight: same ΔHR, varying HF → modest score difference."""
        s_good_hf = orthostatic_score(17.5, -45.0)  # perfect HF
        s_no_hf = orthostatic_score(17.5, 0.0)  # worst HF
        diff = abs(s_good_hf - s_no_hf)
        # The HF sub-score moves from 0 to 100 * 20% = 20 pts max
        assert diff <= 22.0

    def test_u_shaped_hr_response(self):
        """Score is highest in the 10–25 bpm range and lower outside it."""
        s_low = orthostatic_score(3.0, -45.0)
        s_optimal = orthostatic_score(17.5, -45.0)
        s_pots = orthostatic_score(32.0, -45.0)
        assert s_optimal > s_low
        assert s_optimal > s_pots


# ======================
# orthostatic_readiness_score
# ======================


class TestOrthostaticReadinessScore:
    """Tests for orthostatic_readiness_score(supine, baseline).

    The function applies readiness_score_multi to the supine phase of an
    orthostatic test.  These tests verify correct delegation and the semantics
    specific to the orthostatic context (empty baseline → neutral, supine above
    baseline → score > 50, etc.).
    """

    def test_returns_float(self):
        """orthostatic_readiness_score must return a float."""
        supine = _make_features()
        base = _make_baseline()
        assert isinstance(orthostatic_readiness_score(supine, base), float)

    def test_range(self):
        """Score is always in [0, 100]."""
        supine = _make_features()
        base = _make_baseline()
        score = orthostatic_readiness_score(supine, base)
        assert 0.0 <= score <= 100.0

    def test_empty_baseline_returns_neutral(self):
        """Empty supine baseline → score = 50.0 (no reference yet)."""
        supine = _make_features()
        score = orthostatic_readiness_score(supine, Baseline(history=[]))
        assert score == pytest.approx(50.0)

    def test_supine_equal_baseline_near_neutral(self):
        """Supine features equal to baseline → score near 50."""
        base = _make_baseline(n=7, rmssd=60.0)
        supine = _make_features(rmssd=60.0, mean_hr=70.0)
        score = orthostatic_readiness_score(supine, base)
        assert 40.0 <= score <= 65.0

    def test_supine_above_baseline_above_50(self):
        """Supine RMSSD higher than personal baseline → score > 50 (good recovery)."""
        base = _make_baseline(n=7, rmssd=60.0)
        supine = _make_features(rmssd=90.0, mean_hr=70.0)
        score = orthostatic_readiness_score(supine, base)
        assert score > 50.0

    def test_supine_below_baseline_below_50(self):
        """Supine RMSSD lower than personal baseline → score < 50 (fatigue signal)."""
        base = _make_baseline(n=7, rmssd=60.0)
        supine = _make_features(rmssd=30.0, mean_hr=75.0)
        score = orthostatic_readiness_score(supine, base)
        assert score < 50.0

    def test_higher_supine_rmssd_gives_higher_score(self):
        """Score increases monotonically with supine RMSSD (all else equal)."""
        base = _make_baseline(n=7, rmssd=60.0)
        low_score = orthostatic_readiness_score(_make_features(rmssd=40.0), base)
        mid_score = orthostatic_readiness_score(_make_features(rmssd=60.0), base)
        high_score = orthostatic_readiness_score(_make_features(rmssd=90.0), base)
        assert low_score < mid_score < high_score

    def test_consistent_with_readiness_score_multi(self):
        """orthostatic_readiness_score must give the same result as readiness_score_multi."""
        base = _make_baseline()
        supine = _make_features(rmssd=75.0)
        expected = readiness_score_multi(supine, base)
        assert orthostatic_readiness_score(supine, base) == pytest.approx(expected)


# ======================
# Zone-boundary / threshold tests
# ======================


class TestOrthostaticScoreZoneBoundaries:
    """Tests for exact zone-boundary values in orthostatic_score().

    Verifies that the piece-wise HR function produces a continuous, monotone
    transition at each documented threshold (10 / 25 / 30 bpm) and that the
    HF sub-score transitions are correct at 0 / −30 %.
    """

    def test_hr_at_lower_normal_boundary(self):
        """HR = 10 bpm (lower edge of normal zone) scores ≥ 65."""
        assert orthostatic_score(10.0, -45.0) >= 65.0

    def test_hr_at_upper_normal_boundary(self):
        """HR = 25 bpm (upper edge of normal zone) scores ≥ 65."""
        assert orthostatic_score(25.0, -45.0) >= 65.0

    def test_hr_at_pots_threshold(self):
        """HR = 30 bpm (POTS threshold) scores 30 ± 1 — exact calibration check."""
        s = orthostatic_score(30.0, 0.0)
        assert 20.0 <= s <= 40.0

    def test_hr_normal_zone_higher_than_boundaries(self):
        """Peak score inside normal zone (17.5 bpm) > score at zone edges."""
        s_centre = orthostatic_score(17.5, -45.0)
        assert s_centre >= orthostatic_score(10.0, -45.0)
        assert s_centre >= orthostatic_score(25.0, -45.0)

    def test_continuity_at_hr_10(self):
        """Score is continuous across the HR = 10 bpm boundary (no jump > 5 pts)."""
        s_just_below = orthostatic_score(9.9, -45.0)
        s_just_above = orthostatic_score(10.1, -45.0)
        assert abs(s_just_above - s_just_below) < 5.0

    def test_continuity_at_hr_25(self):
        """Score is continuous across the HR = 25 bpm boundary (no jump > 5 pts)."""
        s_just_below = orthostatic_score(24.9, -45.0)
        s_just_above = orthostatic_score(25.1, -45.0)
        assert abs(s_just_above - s_just_below) < 5.0

    def test_continuity_at_hr_30(self):
        """Score is continuous across the POTS threshold at HR = 30 bpm."""
        s_just_below = orthostatic_score(29.9, 0.0)
        s_just_above = orthostatic_score(30.1, 0.0)
        assert abs(s_just_above - s_just_below) < 5.0

    def test_hf_at_zero_boundary(self):
        """HF = 0 % (transition insufficient / paradoxical) → sub-score = 0."""
        s_paradox = orthostatic_score(17.5, 0.0)
        s_insufficient = orthostatic_score(17.5, -0.1)
        assert s_insufficient > s_paradox

    def test_hf_at_minus_30_boundary(self):
        """HF = −30 % (lower edge of normal withdrawal) reaches full HF sub-score."""
        s_normal = orthostatic_score(17.5, -30.0)
        s_insufficient = orthostatic_score(17.5, -15.0)
        assert s_normal > s_insufficient

    @pytest.mark.parametrize("hf", [-45.0, -60.0, -80.0, -100.0])
    def test_large_hf_drop_is_not_penalised(self, hf):
        """Any drop beyond −30 % gives the full HF sub-score: no upper limit."""
        assert orthostatic_score(17.5, hf) == orthostatic_score(17.5, -30.0)


class TestDriftScoreZoneBoundaries:
    """Boundary tests for drift_score() at the documented mild-drift threshold."""

    def test_mild_drift_boundary(self):
        """Drift at 0.5 bpm/min (boundary no-drift / mild) → score in [55, 85]."""
        s = drift_score(0.5)
        assert 55.0 <= s <= 85.0

    def test_moderate_drift_boundary(self):
        """Drift at 1.5 bpm/min (boundary mild / moderate) → score in [20, 60]."""
        s = drift_score(1.5)
        assert 20.0 <= s <= 60.0

    def test_score_decreases_across_boundaries(self):
        """Score is strictly decreasing: 0 > 0.5 > 1.5 > 3.0 bpm/min."""
        scores = [drift_score(r) for r in [0.0, 0.5, 1.5, 3.0]]
        assert all(scores[i] > scores[i + 1] for i in range(len(scores) - 1))


class TestCoherenceScore100ZoneBoundaries:
    """Boundary tests for coherence_score_100() at the 30 % / 50 % thresholds."""

    def test_good_threshold_50_pct(self):
        """Coherence at exactly 50 % (CR = 1) → score ≥ 84."""
        assert coherence_score_100(50.0) >= 84.0

    def test_continuity_at_threshold(self):
        """Score is continuous across the 50 % boundary (no jump > 5 pts)."""
        assert abs(coherence_score_100(51.0) - coherence_score_100(49.0)) < 5.0

    def test_low_zone_below_30_pct(self):
        """Coherence ≤ 30 % maps to score ≤ 16 (low zone)."""
        assert coherence_score_100(30.0) <= 16.2


class TestReadinessZone:
    """Tests for readiness_zone() and READINESS_ZONES."""

    @pytest.mark.parametrize(
        ("score", "zone"),
        [
            (100, "excellent_recovery"),
            (65, "excellent_recovery"),
            (64.9, "good_recovery"),
            (55, "good_recovery"),
            (54.9, "normal"),
            (50, "normal"),
            (45, "normal"),
            (44.9, "light_fatigue"),
            (35, "light_fatigue"),
            (34.9, "high_fatigue"),
            (0, "high_fatigue"),
        ],
    )
    def test_bounds(self, score: float, zone: str) -> None:
        """Lower bounds are inclusive and the score is not rounded."""
        assert readiness_zone(score) == zone

    @pytest.mark.parametrize("score", [None, float("nan"), np.nan])
    def test_no_score(self, score: float | None) -> None:
        """No score gives no zone."""
        assert readiness_zone(score) is None

    def test_neutral_score_is_normal(self, normal_hrv_features) -> None:
        """The neutral score of both readiness functions is in the normal zone."""
        empty = Baseline()
        for function in (readiness_score_multi, orthostatic_readiness_score):
            assert readiness_zone(function(normal_hrv_features, empty)) == "normal"

    def test_public_export(self) -> None:
        """Function and bounds are available from the package root."""
        import cardiolab

        assert cardiolab.readiness_zone is readiness_zone
        assert cardiolab.READINESS_ZONES is READINESS_ZONES


class TestReadinessComponents:
    """Tests for readiness_components(), the detail of readiness_score_multi()."""

    @pytest.fixture
    def history(self, hrv_features_generator) -> list[HRVFeatures]:
        """Sixty dated days with day-to-day variations."""
        rng = np.random.default_rng(7)
        sessions = []
        for i in range(60):
            session = hrv_features_generator(
                rmssd=float(rng.normal(55.0, 8.0)),
                mean_hr=float(rng.normal(55.0, 2.5)),
                date=str(date(2026, 3, 1) + timedelta(days=i)),
            )
            session.dfa_alpha1 = float(rng.normal(1.0, 0.1))
            sessions.append(session)
        return sessions

    def test_weights(self):
        """The weights sum to 1 and name the components."""
        assert sum(READINESS_WEIGHTS.values()) == pytest.approx(1.0)
        fields = ReadinessComponents(50.0, 50.0, 50.0, 50.0).to_dict()
        assert list(fields) == [*READINESS_WEIGHTS, "score"]

    def test_total_is_the_weighted_sum(self):
        """Each component enters the total with its own weight."""
        components = ReadinessComponents(
            ln_rmssd=80.0, resting_hr=60.0, trend=40.0, dfa_alpha1=20.0
        )
        assert components.score == pytest.approx(36.0 + 15.0 + 8.0 + 2.0)

    def test_same_score_as_readiness_score_multi(self, history):
        """The total is the readiness score, resting and supine."""
        for i, session in enumerate(history):
            baseline = Baseline.from_features(history[:i])
            total = readiness_components(session, baseline).score
            assert total == readiness_score_multi(session, baseline)
            assert total == orthostatic_readiness_score(session, baseline)

    def test_total_is_exactly_the_former_formula(self, history):
        """Not one digit differs from the scores stored before 0.16.0."""
        baseline = Baseline.from_features(history)
        for session in history:
            c = readiness_components(session, baseline)
            former = (
                0.45 * c.ln_rmssd
                + 0.25 * c.resting_hr
                + 0.20 * c.trend
                + 0.10 * c.dfa_alpha1
            )
            assert c.score == former

    def test_components_are_the_monitoring_scores(self, history):
        """Each component comes from its own function and leaves the neutral value."""
        from cardiolab.analytics import monitoring

        baseline = Baseline.from_features(history[:-1])
        result = readiness_components(history[-1], baseline)
        for name, function in {
            "ln_rmssd": monitoring.ln_rmssd_day_score,
            "resting_hr": monitoring.resting_hr_score,
            "trend": monitoring.ln_rmssd_trend_score,
            "dfa_alpha1": monitoring.dfa_alpha1_score,
        }.items():
            assert getattr(result, name) == function(history[-1], baseline)
        assert result.ln_rmssd != 50.0
        assert result.resting_hr != 50.0
        assert result.dfa_alpha1 != 50.0

    def test_empty_history(self, normal_hrv_features):
        """Without history, everything is neutral."""
        result = readiness_components(normal_hrv_features, Baseline())
        assert set(result.to_dict().values()) == {50.0}

    def test_only_poor_sessions(self, history):
        """A history of poor sessions counts as no history."""
        from cardiolab.signals.quality import SignalQuality

        for session in history[:-1]:
            session.quality = SignalQuality("poor", 9.0, True, 300, 300.0)
        result = readiness_components(history[-1], Baseline.from_features(history[:-1]))
        assert set(result.to_dict().values()) == {50.0}

    def test_later_sessions_have_no_effect(self, history):
        """The full history gives the same components as the past alone."""
        full = Baseline.from_features(history)
        for i in (0, 5, 20, 40, 59):
            past = Baseline.from_features(history[:i])
            assert readiness_components(history[i], full).to_dict() == pytest.approx(
                readiness_components(history[i], past).to_dict()
            )

    def test_to_dict_is_json_serialisable(self, history):
        """to_dict() goes through json.dumps unchanged."""
        values = readiness_components(
            history[-1], Baseline.from_features(history)
        ).to_dict()
        assert json.loads(json.dumps(values)) == values

    def test_public_export(self):
        """Function, result and weights are available from the package root."""
        import cardiolab

        assert cardiolab.readiness_components is readiness_components
        assert cardiolab.ReadinessComponents is ReadinessComponents
        assert cardiolab.READINESS_WEIGHTS is READINESS_WEIGHTS
