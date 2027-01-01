"""cardiolab — HRV analysis toolkit.

Scientific core of the cardioanalysis platform. Provides RR signal processing,
HRV feature extraction, physiological protocols, analytics, and training load
modelling.

Quick-start::

    from cardiolab import RRSeries, resting_hrv, Baseline, TrainingLoad

Submodules
----------
cardiolab.signals
    RR series and ECG signal processing.
cardiolab.features
    Time-domain, frequency-domain and non-linear HRV metrics.
cardiolab.protocols
    Resting, orthostatic, cardiac coherence, HRR, cardiac drift and VO2max
    protocols — each returns a typed result dataclass.
cardiolab.analytics
    Baseline rolling window, readiness scoring, anomaly detection, trends,
    and training load (ATL/CTL/TSB, TRIMP).
cardiolab.sports
    Reference list of sports (codes, FR/EN labels, colours, families) and
    ``normalize_sport()`` for free text and Garmin FIT sport values.
cardiolab.datasets
    Sample RR recordings shipped with the package (``load_sample()``).
cardiolab.visualization
    Matplotlib figures, with the ``plots`` extra
    (``pip install "cardiolab[plots]"``). Import separately::

        from cardiolab.visualization import plot_psd_welch, plot_hrv_radar

cardiolab.database
    PostgreSQL persistence layer and migration runner. Import separately to
    avoid requiring psycopg2 in pure-computation contexts::

        from cardiolab.database import HRVRepository, run_migrations

"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _dist_version

# Single source of truth: [project].version in pyproject.toml (checked against
# the release tag by the CI version-check job).
try:
    __version__ = _dist_version("cardiolab")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

__author__ = "Julien MILON"

# ── Signals ───────────────────────────────────────────────────────────────────
# ── Analytics — baseline and scoring ─────────────────────────────────────────
from cardiolab.analytics.anomaly import detect_rmssd_anomaly
from cardiolab.analytics.baseline import Baseline
from cardiolab.analytics.scoring import (
    READINESS_WEIGHTS,
    READINESS_ZONES,
    ReadinessComponents,
    coherence_score_100,
    drift_score,
    hrr_score,
    orthostatic_score,
    readiness_components,
    readiness_score_composite,
    readiness_score_multi,
    readiness_score_nonlinear,
    readiness_zone,
    vo2max_score,
)

# ── Analytics — training load ─────────────────────────────────────────────────
from cardiolab.analytics.training_load import (
    LoadExplanation,
    LoadTotals,
    SessionEffect,
    TrainingLoad,
    TrainingState,
    WeeklyLoad,
    compute_atl,
    compute_ctl,
    compute_tsb,
    explain_session_load,
    load_readiness_for_date,
    load_totals,
    missing_load_data,
    session_effect,
    session_load,
    trimp_banister,
    trimp_hrv_based,
    trimp_session_rpe,
    weekly_load,
)
from cardiolab.analytics.trends import trend_rmssd

# ── Protocols — functions and result types ────────────────────────────────────
from cardiolab.protocols.cardiac_coherence import CoherenceResult, cardiac_coherence
from cardiolab.protocols.cardiac_drift import DriftResult, cardiac_drift
from cardiolab.protocols.dfa_thresholds import DFAThresholdsResult, dfa_thresholds
from cardiolab.protocols.hrr import HRRResult, heart_rate_recovery
from cardiolab.protocols.lsct import LSCTResult, compare_lsct, lsct
from cardiolab.protocols.orthostatic import OrthostaticResult, orthostatic_hrv
from cardiolab.protocols.resting import HRVFeatures, resting_hrv
from cardiolab.protocols.vo2max import VO2maxResult, vo2max_from_hrv
from cardiolab.signals.artifacts import ArtifactReport
from cardiolab.signals.quality import SignalQuality, signal_quality
from cardiolab.signals.rr import PhysiologicalWarning, RRSeries
from cardiolab.sports import (
    Sport,
    get_sport,
    list_sports,
    normalize_sport,
    validate_sport,
)

__all__ = [
    "__version__",
    # ── Signals
    "RRSeries",
    "PhysiologicalWarning",
    "ArtifactReport",
    "SignalQuality",
    "signal_quality",
    # ── Protocols — functions
    "resting_hrv",
    "orthostatic_hrv",
    "cardiac_coherence",
    "heart_rate_recovery",
    "cardiac_drift",
    "vo2max_from_hrv",
    "dfa_thresholds",
    "lsct",
    "compare_lsct",
    # ── Protocols — result types
    "HRVFeatures",
    "OrthostaticResult",
    "CoherenceResult",
    "HRRResult",
    "DriftResult",
    "VO2maxResult",
    "DFAThresholdsResult",
    "LSCTResult",
    # ── Analytics — baseline
    "Baseline",
    # ── Analytics — readiness scoring (baseline-relative)
    "readiness_score_multi",
    "readiness_score_nonlinear",
    "readiness_score_composite",
    "readiness_components",
    "ReadinessComponents",
    "READINESS_WEIGHTS",
    "READINESS_ZONES",
    "readiness_zone",
    # ── Analytics — protocol scores (absolute thresholds)
    "hrr_score",
    "coherence_score_100",
    "drift_score",
    "vo2max_score",
    "orthostatic_score",
    # ── Analytics — anomaly and trends
    "detect_rmssd_anomaly",
    "trend_rmssd",
    # ── Training load
    "TrainingLoad",
    "compute_atl",
    "compute_ctl",
    "compute_tsb",
    "session_load",
    "missing_load_data",
    "explain_session_load",
    "LoadExplanation",
    "load_totals",
    "LoadTotals",
    "session_effect",
    "SessionEffect",
    "TrainingState",
    "weekly_load",
    "WeeklyLoad",
    "trimp_hrv_based",
    "trimp_banister",
    "trimp_session_rpe",
    "load_readiness_for_date",
    # ── Sports reference list
    "Sport",
    "get_sport",
    "list_sports",
    "normalize_sport",
    "validate_sport",
]
