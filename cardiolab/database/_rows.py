"""Conversions between result objects and table rows, and ``OrthostaticRecord``."""

from __future__ import annotations

import math
from dataclasses import dataclass

from psycopg2.extras import Json

from cardiolab.database._schema import (
    _HRV_METRICS,
    _ORTHO_COLUMNS,
)
from cardiolab.protocols.autonomic_tests import (
    AutonomicTestsResult,
    DeepBreathingResult,
    Ratio3015Result,
    ValsalvaResult,
    deep_breathing_limits,
)
from cardiolab.protocols.cardiac_coherence import CoherenceResult
from cardiolab.protocols.cardiac_drift import DriftResult
from cardiolab.protocols.dfa_thresholds import ThresholdRecord
from cardiolab.protocols.hr_max_test import HRMaxTestResult
from cardiolab.protocols.hrr import HRRResult
from cardiolab.protocols.lsct import STAGES as _LSCT_STAGES
from cardiolab.protocols.lsct import LSCTResult, LSCTStage
from cardiolab.protocols.orthostatic import OrthostaticResult
from cardiolab.protocols.resting import HRVFeatures
from cardiolab.protocols.vo2max import VO2maxResult
from cardiolab.signals.quality import SignalQuality, quality_columns

# ======================
# ORTHOSTATIC RECORD (load return type)
# ======================


@dataclass
class OrthostaticRecord:
    """Orthostatic session reconstructed from database storage.

    This is the read-side counterpart of ``OrthostaticResult``. It cannot
    carry the raw ``RRSeries`` (not stored in the DB), but it exposes all
    computed metrics as ``HRVFeatures`` objects so that ``record.supine.rmssd``
    etc. work the same way as with the live protocol output.

    Attributes:
        date: ISO date string of the recording session.
        supine: Full HRV features for the supine phase.
        standing: Full HRV features for the standing phase.
        transition_features: HRV features for the transition window.
            Computed on a short segment (≈ 20–60 s); frequency-domain
            metrics should be interpreted with care.
        transition_start_sec: Transition onset time in seconds from the
            start of the recording.
        transition_end_sec: Transition end time in seconds.
        transition_duration_sec: Duration of the transition window (s).
        transition_delta_hr: HR rise from supine baseline to peak (bpm).
        transition_peak_hr: Maximum HR reached during the transition (bpm).
        hr_response: HR increase from supine to standing mean (bpm).
        lf_hf_ratio_change: Standing LF/HF divided by supine LF/HF.
        hf_response_pct: Relative HF power change supine → standing (%).
        hf_hr_pct_change: Relative change in the HF/FC ratio supine → standing (%).
            Formula: (HF/FC_standing − HF/FC_supine) / HF/FC_supine × 100.
        interpretation: Clinical classification of the orthostatic response.
        score: Composite autonomic score [0–100] computed by
            :func:`cardiolab.analytics.scoring.orthostatic_score`. Defaults to
            0.0 for rows imported before the score column was added.
        quality: Signal quality of the whole recording; each phase carries its
            own index in ``supine.quality`` etc. ``None`` for rows stored
            before v0.4.0.
        readiness_score: Score de forme from the supine phase (``None`` for
            rows stored before v0.5.0, until reprocessed).

    """

    date: str
    supine: HRVFeatures
    standing: HRVFeatures
    transition_features: HRVFeatures
    transition_start_sec: float
    transition_end_sec: float
    transition_duration_sec: float
    transition_delta_hr: float
    transition_peak_hr: float
    hr_response: float
    lf_hf_ratio_change: float
    hf_response_pct: float
    hf_hr_pct_change: float
    lf_hr_pct_change: float
    delta_rmssd: float
    interpretation: str
    score: float = 0.0
    quality: SignalQuality | None = None
    readiness_score: float | None = None

    def to_flat_dict(self) -> dict:
        """Return a flat dict of all fields (one row per session).

        Mirrors the structure produced by ``OrthostaticResult.to_flat_dict()``
        so that export functions that iterate over result objects can handle
        ``OrthostaticRecord`` with the same code path.

        HRV fields are prefixed ``supine_``, ``transition_``, and
        ``standing_``.  Timing and response metrics are unprefixed.

        Returns:
            Dictionary with one key per metric, suitable for CSV export.

        """

        def _hrv_fields(prefix: str, features: HRVFeatures) -> dict:
            return {
                f"{prefix}_rmssd": features.rmssd,
                f"{prefix}_ln_rmssd": features.ln_rmssd,
                f"{prefix}_sdnn": features.sdnn,
                f"{prefix}_pnn50": features.pnn50,
                f"{prefix}_mean_hr": features.mean_hr,
                f"{prefix}_vlf": features.vlf,
                f"{prefix}_lf": features.lf,
                f"{prefix}_hf": features.hf,
                f"{prefix}_lf_hf": features.lf_hf,
                f"{prefix}_hf_pct": features.hf_pct,
                f"{prefix}_lf_nu": features.lf_nu,
                f"{prefix}_hf_nu": features.hf_nu,
                f"{prefix}_hf_hr": features.hf_hr,
                f"{prefix}_sd1": features.sd1,
                f"{prefix}_sd2": features.sd2,
                f"{prefix}_sd_ratio": features.sd_ratio,
                f"{prefix}_dfa_alpha1": features.dfa_alpha1,
                f"{prefix}_apen": features.apen,
                f"{prefix}_sampen": features.sampen,
            }

        return {
            "date": self.date,
            **_hrv_fields("supine", self.supine),
            **_hrv_fields("transition", self.transition_features),
            **_hrv_fields("standing", self.standing),
            "transition_start_sec": self.transition_start_sec,
            "transition_end_sec": self.transition_end_sec,
            "transition_duration_sec": self.transition_duration_sec,
            "transition_delta_hr": self.transition_delta_hr,
            "transition_peak_hr": self.transition_peak_hr,
            "hr_response": self.hr_response,
            "lf_hf_ratio_change": self.lf_hf_ratio_change,
            "hf_response_pct": self.hf_response_pct,
            "hf_hr_pct_change": self.hf_hr_pct_change,
            "lf_hr_pct_change": self.lf_hr_pct_change,
            "delta_rmssd": self.delta_rmssd,
            "interpretation": self.interpretation,
            "score": self.score,
            "readiness_score": self.readiness_score,
            **quality_columns(self.quality),
        }

    def to_reporting_row(self) -> dict:
        """Return a condensed dict for use in reporting tables.

        Produces the same keys as ``table_orthostatic_history`` expects so
        that ``OrthostaticRecord`` objects can be passed to reporting helpers
        without conversion.

        Returns:
            Dictionary with date, key supine/standing metrics, response
            indicators, and interpretation.

        """
        return {
            "date": self.date,
            "supine_rmssd": self.supine.rmssd,
            "standing_rmssd": self.standing.rmssd,
            "supine_hr": self.supine.mean_hr,
            "standing_hr": self.standing.mean_hr,
            "hr_response": self.hr_response,
            "lf_hf_change": self.lf_hf_ratio_change,
            "hf_response_pct": self.hf_response_pct,
            "hf_hr_pct_change": self.hf_hr_pct_change,
            "lf_hr_pct_change": self.lf_hr_pct_change,
            "delta_rmssd": self.delta_rmssd,
            "interpretation": self.interpretation,
            "score": self.score,
            "readiness_score": self.readiness_score,
            "quality_grade": self.quality.grade if self.quality else None,
        }


# ======================
# ROW HELPERS
# ======================


def _features_from_row(
    row: tuple,
    offset: int,
    date: str | None = None,
    duration: float = 0.0,
) -> HRVFeatures:
    """Reconstruct an ``HRVFeatures`` from 19 consecutive row values.

    Reads ``row[offset]`` through ``row[offset + 18]`` in the order of
    ``_HRV_METRICS``: rmssd, ln_rmssd, sdnn, pnn50, mean_hr, vlf, lf, hf,
    lf_hf, hf_pct, lf_nu, hf_nu, hf_hr, sd1, sd2, sd_ratio, dfa_alpha1,
    apen, sampen.

    Args:
        row: Full database row as a tuple.
        offset: Index of the first HRV column within ``row``.
        date: Optional date string to attach to the reconstructed features.
        duration: Phase duration in seconds.

    Returns:
        A populated ``HRVFeatures`` instance.

    """
    values = row[offset : offset + len(_HRV_METRICS)]
    return HRVFeatures(
        date=date,
        duration=duration,
        **dict(zip(_HRV_METRICS, values, strict=True)),
    )


def _phase_features(
    r: dict,
    prefix: str,
    date: str,
    duration: float = 0.0,
) -> HRVFeatures:
    """Rebuild the ``HRVFeatures`` of one orthostatic phase from a named row.

    Args:
        r: Row as ``{column_name: value}``.
        prefix: Phase prefix — ``"supine"``, ``"transition"`` or ``"standing"``.
        date: Session date attached to the features.
        duration: Phase duration in seconds.

    Returns:
        The phase features, with the session-wide spectral method.

    """
    values = tuple(r[f"{prefix}_{metric}"] for metric in _HRV_METRICS)
    features = _features_from_row(values, offset=0, date=date, duration=duration)
    features.method = r["spectral_method"] or "welch"
    features.quality = SignalQuality.from_dict((r.get("quality") or {}).get(prefix))
    return features


def _build_ortho_row(
    result: OrthostaticResult,
    user_id: str,
    date: str,
) -> tuple:
    """Flatten an ``OrthostaticResult`` into a DB row tuple.

    Values are gathered by column name and returned in the order of
    ``_ORTHO_COLUMNS`` (``user_id``, ``date``, then ``_ORTHO_DATA_COLUMNS``),
    so the row can never drift out of sync with the schema: a column without
    a value raises ``KeyError``.

    Args:
        result: Protocol output from ``orthostatic_hrv()``.
        user_id: User identifier.
        date: ISO date string for the session.

    Returns:
        A flat tuple ready for ``cursor.execute()``.

    """
    p = result.phases
    values: dict = {"user_id": user_id, "date": date}
    for prefix, phase in (
        ("supine", p.supine),
        ("transition", p.transition),
        ("standing", p.standing),
    ):
        values.update(
            {f"{prefix}_{m}": getattr(phase.features, m) for m in _HRV_METRICS}
        )
    values.update(
        supine_duration_sec=p.supine.duration_sec,
        transition_start_sec=p.transition.start_sec,
        transition_end_sec=p.transition.end_sec,
        transition_duration_sec=p.transition.duration_sec,
        transition_delta_hr=p.transition.delta_hr,
        transition_peak_hr=p.transition.peak_hr,
        standing_duration_sec=p.standing.duration_sec,
        hr_response=result.hr_response,
        lf_hf_ratio_change=result.lf_hf_ratio_change,
        hf_response_pct=result.hf_response_pct,
        hf_hr_pct_change=result.hf_hr_pct_change,
        lf_hr_pct_change=result.lf_hr_pct_change,
        delta_rmssd=result.delta_rmssd,
        interpretation=result.interpretation,
        # Same spectral method for all phases — stored once
        spectral_method=p.supine.features.method,
        score=result.score,
        readiness_score=_float_or_none(getattr(result, "readiness_score", None)),
        quality=_ortho_quality(result),
    )
    return tuple(values[c] for c in _ORTHO_COLUMNS)


def _float_or_none(value) -> float | None:
    """Return a real number as ``float``, anything else (``None``, mocks…) as ``None``."""
    return float(value) if isinstance(value, (int, float)) else None


def _ortho_quality(result: OrthostaticResult) -> Json | None:
    """Quality JSON of an orthostatic session: whole recording + each phase."""
    p = result.phases
    data = {
        "overall": result.quality,
        "supine": p.supine.features.quality,
        "transition": p.transition.features.quality,
        "standing": p.standing.features.quality,
    }
    data = {k: q.to_dict() for k, q in data.items() if isinstance(q, SignalQuality)}
    return Json(data) if data else None


# ── Row → result object (one per protocol table) ─────────────────────────────
# Each receives {"date": …, <data column>: …} and restores the defaults of
# nullable columns exactly as stored results are expected downstream.


def _or(value, default):
    """Return ``default`` when a nullable column is NULL."""
    return default if value is None else value


def _resting_from_row(r: dict) -> HRVFeatures:
    """Rebuild a resting session (quality ``None`` for rows stored before v0.4.0)."""
    return HRVFeatures(
        **r
        | {
            "date": str(r["date"]),
            "method": r["method"] or "welch",
            "quality": SignalQuality.from_dict(r["quality"]),
        }
    )


def _ortho_record_from_row(r: dict) -> OrthostaticRecord:
    """Rebuild an orthostatic session (three phases + derived metrics)."""
    date = str(r["date"])
    return OrthostaticRecord(
        date=date,
        supine=_phase_features(r, "supine", date, r["supine_duration_sec"]),
        transition_start_sec=r["transition_start_sec"],
        transition_end_sec=r["transition_end_sec"],
        transition_duration_sec=r["transition_duration_sec"],
        transition_delta_hr=r["transition_delta_hr"],
        transition_peak_hr=r["transition_peak_hr"],
        transition_features=_phase_features(r, "transition", date),
        standing=_phase_features(r, "standing", date, r["standing_duration_sec"]),
        hr_response=r["hr_response"],
        lf_hf_ratio_change=r["lf_hf_ratio_change"],
        hf_response_pct=r["hf_response_pct"],
        hf_hr_pct_change=r["hf_hr_pct_change"],
        lf_hr_pct_change=r["lf_hr_pct_change"],
        delta_rmssd=r["delta_rmssd"],
        interpretation=r["interpretation"],
        score=r["score"] or 0.0,
        readiness_score=r["readiness_score"],
        quality=SignalQuality.from_dict((r["quality"] or {}).get("overall")),
    )


def _coherence_from_row(r: dict) -> CoherenceResult:
    """Rebuild a cardiac coherence session."""
    return CoherenceResult(
        **r
        | {
            "date": str(r["date"]),
            "score": _or(r["score"], 0.0),
            "quality": SignalQuality.from_dict(r["quality"]),
        }
    )


def _hrr_from_row(r: dict) -> HRRResult:
    """Rebuild a Heart Rate Recovery session (HRR2 is NULL for < 120 s)."""
    return HRRResult(
        **r
        | {
            "date": str(r["date"]),
            "hr_at_120s": _or(r["hr_at_120s"], math.nan),
            "hrr_120": _or(r["hrr_120"], math.nan),
            "hrr_60_category": r["hrr_60_category"] or "",
            "hrr_120_category": r["hrr_120_category"] or "",
            "score": _or(r["score"], 0.0),
        }
    )


def _drift_from_row(r: dict) -> DriftResult:
    """Rebuild a cardiac drift session."""
    return DriftResult(
        **r
        | {
            "date": str(r["date"]),
            "drift_detected": bool(r["drift_detected"]),
            "n_windows": int(r["n_windows"]),
            "interpretation": r["interpretation"] or "no_drift",
            "score": _or(r["score"], 0.0),
        }
    )


def _vo2max_from_row(r: dict) -> VO2maxResult:
    """Rebuild a VO2max estimation (Uth model is NULL without hr_max)."""
    return VO2maxResult(
        **r
        | {
            "date": str(r["date"]),
            "vo2max_uth": _or(r["vo2max_uth"], math.nan),
            # Deprecated model (0.4.0): NULL / NaN — rows stored before keep it
            "vo2max_esco_flatt": _or(r["vo2max_esco_flatt"], math.nan),
            "hr_max": _or(r["hr_max"], math.nan),
            "fitness_category": r["fitness_category"] or "poor",
            "score": _or(r["score"], 0.0),
            "quality": SignalQuality.from_dict(r["quality"]),
        }
    )


def _dfa_thresholds_from_row(r: dict) -> ThresholdRecord:
    """Rebuild stored thresholds (NULL floats → ``nan``)."""
    floats = {
        k: _or(r[k], math.nan)
        for k in (
            "vt1_hr",
            "vt2_hr",
            "vt1_intensity",
            "vt2_intensity",
            "vt1_r_squared",
            "vt2_r_squared",
            "hr_max_observed",
        )
    }
    return ThresholdRecord(
        **r
        | floats
        | {
            "date": str(r["date"]),
            "sport": r["sport"] or "other",
            "vt1_status": r["vt1_status"] or "not_reached",
            "vt2_status": r["vt2_status"] or "not_reached",
            "quality": SignalQuality.from_dict(r["quality"]),
        }
    )


def _lsct_from_row(r: dict) -> LSCTResult:
    """Rebuild an LSCT (targets recomputed from ``hr_max``)."""
    hr_max = _or(r["hr_max"], math.nan)
    stages = [
        LSCTStage(
            stage=n,
            target_pct=pct,
            target_hr=pct / 100.0 * hr_max,
            mean_power=_or(r[f"stage{n}_power"], math.nan),
            mean_hr=_or(r[f"stage{n}_hr"], math.nan),
            hr_end=_or(r[f"stage{n}_hr_end"], math.nan),
            target_reached=bool(r[f"stage{n}_target_reached"]),
            rpe=r[f"stage{n}_rpe"],
        )
        for n, (pct, _duration) in enumerate(_LSCT_STAGES, start=1)
    ]
    return LSCTResult(
        stages=stages,
        hrr_60=_or(r["hrr_60"], math.nan),
        hr_max=hr_max,
        start_sec=_or(r["start_sec"], 0.0),
        date=str(r["date"]),
    )


def _autonomic_from_row(r: dict) -> AutonomicTestsResult:
    """Rebuild the autonomic tests of a day (cycles and warnings are not stored)."""
    deep = valsalva = r3015 = None
    if r["db_hr_difference"] is not None or r["db_status"] is not None:
        age = r["age"]
        diff_limit, ratio_limit = (
            deep_breathing_limits(age) if age is not None else (10.0, math.nan)
        )
        deep = DeepBreathingResult(
            hr_difference=_or(r["db_hr_difference"], math.nan),
            ei_ratio=_or(r["db_ei_ratio"], math.nan),
            n_cycles=int(_or(r["db_n_cycles"], 0)),
            breathing_rate=_or(r["db_breathing_rate"], math.nan),
            interpretation=_or(r["db_interpretation"], ""),
            reference=_or(r["db_reference"], "ewing_1985"),
            age=age,
            hr_difference_limit=diff_limit,
            ei_ratio_limit=ratio_limit,
            status=_or(r["db_status"], "ok"),
        )
    if r["valsalva_ratio"] is not None:
        valsalva = ValsalvaResult(
            ratio=r["valsalva_ratio"],
            max_hr=_or(r["valsalva_max_hr"], math.nan),
            min_hr=_or(r["valsalva_min_hr"], math.nan),
            baseline_hr=math.nan,
            strain_sec=_or(r["valsalva_strain_sec"], math.nan),
            interpretation=_or(r["valsalva_interpretation"], ""),
            status=_or(r["valsalva_status"], "ok"),
        )
    if r["ratio_30_15"] is not None:
        r3015 = Ratio3015Result(
            ratio=r["ratio_30_15"],
            stand_sec=_or(r["ratio_30_15_stand_sec"], math.nan),
            stand_estimated=bool(r["ratio_30_15_stand_estimated"]),
            shortest_beat=-1,
            longest_beat=-1,
            interpretation=_or(r["ratio_30_15_interpretation"], ""),
        )
    return AutonomicTestsResult(
        date=str(r["date"]), deep_breathing=deep, valsalva=valsalva, ratio_30_15=r3015
    )


def _hr_max_test_from_row(r: dict) -> HRMaxTestResult:
    """Rebuild an HRmax test (warnings are not stored)."""
    return HRMaxTestResult(
        hr_max=_or(r["hr_max"], math.nan),
        sport=_or(r["sport"], "other"),
        date=str(r["date"]),
        peak_time_sec=_or(r["peak_time_sec"], math.nan),
        raw_max=_or(r["raw_max"], math.nan),
        final_effort_sec=_or(r["final_effort_sec"], math.nan),
        plateau_reached=bool(r["plateau_reached"]),
        sensor=r["sensor"],
        status=_or(r["status"], "valid"),
    )


class _Flat:
    """Attribute view of a dict, for :meth:`_ProtocolTable.values`."""

    def __init__(self, data: dict) -> None:
        self.__dict__.update(data)
