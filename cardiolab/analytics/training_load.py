"""TRIMP computation, ATL/CTL/TSB model, and readiness loading.

Three load formulas are provided:

* :func:`trimp_hrv_based` — HRV-readiness-weighted TRIMP (cardiolab
  heuristic). The readiness score is computed from the protocol that was
  chosen as primary for the user (``"resting"`` or ``"orthostatic"``); the
  two are never mixed (see protocol consistency rule in
  ``docs/training_load/atl_ctl_tsb.md``).
* :func:`trimp_banister` — Classical Banister (1991) formula using the mean
  HR of the session from a sensor.
* :func:`trimp_session_rpe` — session RPE (Foster et al. 2001): duration ×
  perceived effort on the CR-10 scale. Valid for every sport, no heart rate
  needed (strength, intervals, team sports).

The three formulas have **different scales**: each athlete has one method
(``user_profiles.load_method``), applied to every session by
:func:`session_load` — a session missing its data stays pending, it is never
computed with another method.

ATL / CTL / TSB — Banister impulse-response model:

* :func:`compute_atl` — 7-day EMA of TRIMP (acute fatigue).
* :func:`compute_ctl` — 42-day EMA of TRIMP (chronic fitness).
* :func:`compute_tsb` — TSB = CTL − ATL (form / freshness).
* :func:`relative_form` / :func:`form_zone` — TSB in % of CTL and its zone
  (:data:`FORM_ZONES`, after the acute:chronic workload ratio — Gabbett
  2016): the same reading whatever the load method.
* :class:`TrainingLoad` — end-to-end container: builds a dense daily series
  from ``load_training_sessions()`` output and exposes the ATL/CTL/TSB
  arrays plus a pandas DataFrame export.

Loading readiness from the database:

* :func:`load_readiness_for_date` — strict, single-protocol lookup.
  Returns ``None`` when no session is found for the requested date.
  Never falls back to the other protocol.

References:
    Gabbett, T. J. (2016). The training—injury prevention paradox: should
    athletes be training smarter and harder? *British Journal of Sports
    Medicine*, 50(5), 273–280.

    Williams, S., West, S., Cross, M. J., & Stokes, K. A. (2017). Better way
    to determine the acute:chronic workload ratio? *British Journal of
    Sports Medicine*, 51(3), 209–210.

    Impellizzeri, F. M., Tenan, M. S., Kempton, T., Novak, A., & Coutts,
    A. J. (2020). Acute:chronic workload ratio: conceptual issues and
    fundamental pitfalls. *International Journal of Sports Physiology and
    Performance*, 15(6), 907–913.

"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date as _date
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

import numpy as np
from scipy.signal import lfilter

from cardiolab.analytics.baseline import Baseline
from cardiolab.analytics.scoring import (
    orthostatic_readiness_score,
    readiness_score_multi,
)
from cardiolab.sports import normalize_sport

if TYPE_CHECKING:
    from cardiolab.database.repository import HRVRepository


def _is_missing(value: float | None) -> bool:
    """Whether a value is absent: ``None``, ``nan`` or infinite."""
    return value is None or not math.isfinite(value)


def _as_date(day: str | _date) -> _date:
    """Day given as an ISO string (only ``[:10]`` is used) or a ``date``."""
    return _date.fromisoformat(str(day)[:10])


def _check_duration(duration_min: float) -> None:
    """Raise ValueError unless the duration is a finite number above 0."""
    if not (math.isfinite(duration_min) and duration_min > 0.0):
        raise ValueError(f"duration_min must be > 0, got {duration_min}")


def _hrv_load_factor(readiness_score: float) -> float:
    """Weight of a minute in the HRV-based load, from the readiness score."""
    return 1.0 - readiness_score / 100.0


SEX_COEFFICIENTS: dict[str, float] = {"male": 1.92, "female": 1.67}
"""Exponent ``b`` of the Banister load, per sex (Banister 1991)."""


def _hr_reserve_share(hr_mean: float, hr_max: float, hr_rest: float) -> float:
    """Share of the heart rate reserve used by the session, kept in [0, 1]."""
    return max(0.0, min(1.0, (hr_mean - hr_rest) / (hr_max - hr_rest)))


def trimp_hrv_based(duration_min: float, readiness_score: float) -> float:
    """Compute a TRIMP using the HRV readiness score.

    Formula: ``TRIMP = duration_min × (1 − readiness_score / 100)``.

    The readiness score drives the load factor: a fully recovered athlete
    (readiness = 100) produces zero cost for any workout; a severely stressed
    athlete (readiness = 0) produces maximum cost equal to the session
    duration in minutes.

    Args:
        duration_min: Workout duration in minutes. Must be strictly positive.
        readiness_score: Daily readiness in [0, 100] from the HRV protocol.
            50 is neutral (at baseline); > 50 is above baseline.

    Returns:
        TRIMP as a non-negative float (dimensionless).

    Raises:
        ValueError: If ``duration_min`` ≤ 0 or ``readiness_score`` is outside
            [0, 100].

    This is a cardiolab heuristic, not a published TRIMP: it weights the
    duration by the morning state of the athlete, not by the intensity of
    the session (see ``docs/training_load/atl_ctl_tsb.md``).

    """
    _check_duration(duration_min)
    if not (0.0 <= readiness_score <= 100.0):
        raise ValueError(f"readiness_score must be in [0, 100], got {readiness_score}")
    return duration_min * _hrv_load_factor(readiness_score)


def trimp_banister(
    duration_min: float,
    hr_mean: float,
    hr_max: float,
    hr_rest: float,
    sex: Literal["male", "female"] = "male",
) -> float:
    """Compute a TRIMP using the Banister (1991) heart rate reserve formula.

    Formula::

        HRR = (hr_mean − hr_rest) / (hr_max − hr_rest)
        TRIMP = duration_min × HRR × exp(b × HRR)

    where ``b = 1.92`` for males and ``b = 1.67`` for females (sex-specific
    weighting constants from Banister 1991).

    Requires an HR monitor that provides the mean HR of the session.

    Args:
        duration_min: Workout duration in minutes. Must be strictly positive.
        hr_mean: Mean heart rate during the session (bpm).
        hr_max: Maximal heart rate of the athlete (bpm). Must be > ``hr_rest``.
        hr_rest: Resting heart rate of the athlete (bpm).
        sex: ``"male"`` (default) or ``"female"`` — selects the ``b``
            coefficient from Banister 1991.

    Returns:
        TRIMP as a non-negative float (dimensionless).

    Raises:
        ValueError: If ``duration_min`` ≤ 0, ``hr_max`` ≤ ``hr_rest``, a heart
            rate is not a finite number, or ``sex`` is unknown. Changed in
            0.17.0: a ``nan`` heart rate gave the maximal load, and an
            unknown ``sex`` the female coefficient.

    References:
        Banister EW. (1991). Modeling elite athletic performance. In:
        *Physiological Testing of the High-Performance Athlete*. Human
        Kinetics, pp. 403–424.

    """
    _check_duration(duration_min)
    if not all(math.isfinite(hr) for hr in (hr_mean, hr_max, hr_rest)):
        raise ValueError(
            "hr_mean, hr_max and hr_rest must be finite numbers, got "
            f"{hr_mean}, {hr_max}, {hr_rest}"
        )
    if sex not in SEX_COEFFICIENTS:
        raise ValueError(
            f"Unknown sex: {sex!r}. Choose from {', '.join(SEX_COEFFICIENTS)}."
        )
    if hr_max <= hr_rest:
        raise ValueError(f"hr_max ({hr_max}) must be greater than hr_rest ({hr_rest})")
    hrr = _hr_reserve_share(hr_mean, hr_max, hr_rest)
    return duration_min * hrr * math.exp(SEX_COEFFICIENTS[sex] * hrr)


RPE_SCALE: dict[int, str] = {
    0: "Rest",
    1: "Very, very easy",
    2: "Easy",
    3: "Moderate",
    4: "Somewhat hard",
    5: "Hard",
    6: "Hard",
    7: "Very hard",
    8: "Very hard",
    9: "Very hard",
    10: "Maximal",
}
"""CR-10 scale used for session RPE (Foster et al. 2001, after Borg).

≤ 4 ≈ below the first ventilatory threshold, 5–6 between the thresholds, ≥ 7
above the second (Seiler & Kjerland 2006) — running and cycling equivalents in
``docs/training_load/atl_ctl_tsb.md``."""


def validate_rpe(rpe) -> int | None:
    """Check a session RPE: an integer between 0 and 10, or ``None`` (not entered).

    Args:
        rpe: Perceived effort of the whole session on the CR-10 scale.

    Returns:
        The RPE as an ``int``, or ``None``.

    Raises:
        ValueError: If ``rpe`` is not a whole number between 0 and 10.

    """
    if rpe is None:
        return None
    if isinstance(rpe, bool) or not isinstance(rpe, (int, float)) or rpe != int(rpe):
        raise ValueError(f"rpe must be a whole number between 0 and 10, got {rpe!r}")
    if not 0 <= rpe <= 10:
        raise ValueError(f"rpe must be between 0 and 10, got {rpe}")
    return int(rpe)


def trimp_session_rpe(duration_min: float, rpe: int) -> float:
    """Compute the session-RPE training load (Foster et al. 2001).

    Formula::

        load = duration_min × RPE

    The athlete rates the **whole session** about 30 minutes after it ends,
    on the CR-10 scale (:data:`RPE_SCALE`: 0 rest … 10 maximal). Simple,
    valid for every sport and without heart rate — strength training, short
    intervals and team sports, where heart-rate methods underestimate the
    load. Expressed in arbitrary units (AU): a 60-minute session rated 5
    gives 300 AU.

    The scale differs from :func:`trimp_hrv_based` and :func:`trimp_banister`:
    use one method consistently for a given athlete's ATL / CTL / TSB.

    Args:
        duration_min: Session duration in minutes. Must be strictly positive.
        rpe: Perceived effort, whole number from 0 to 10.

    Returns:
        Session load in arbitrary units.

    Raises:
        ValueError: If ``duration_min`` ≤ 0 or ``rpe`` is not 0–10.

    References:
        Foster, C., Florhaug, J. A., Franklin, J., Gottschall, L., Hrovatin,
        L. A., Parker, S., Doleshal, P., & Dodge, C. (2001). A new approach to
        monitoring exercise training. *Journal of Strength and Conditioning
        Research*, 15(1), 109–115.

    """
    _check_duration(duration_min)
    value = validate_rpe(rpe)
    if value is None:
        raise ValueError("rpe is required for the session-RPE load")
    return float(duration_min * value)


LOAD_METHODS: tuple[str, ...] = ("hrv", "banister", "rpe")
"""Load methods an athlete can choose (``user_profiles.load_method``)."""

LOAD_METHOD_REQUIREMENTS: dict[str, dict[str, str]] = {
    "hrv": {
        "session": "duration",
        "other": "the morning measurement of the same day (score de forme of the main protocol)",
    },
    "banister": {
        "session": "duration, mean heart rate of the session",
        "other": "profile: maximal HR, resting HR (sex: male coefficient if missing)",
    },
    "rpe": {
        "session": "duration, perceived effort 0–10 rated about 30 minutes after the session",
        "other": "—",
    },
}
"""Minimum data of each load method — without them the load stays pending (``None``).

Sentences for a reader; :func:`missing_load_data` gives codes for a program."""

_LOAD_INPUTS: dict[str, tuple[str, ...]] = {
    "hrv": ("duration_min", "readiness"),
    "banister": ("duration_min", "hr_mean", "hr_max", "hr_rest"),
    "rpe": ("duration_min", "rpe"),
}


def validate_load_method(method: str) -> str:
    """Check a load method name.

    Args:
        method: ``"hrv"`` (score de forme of the day), ``"banister"`` (session
            heart rate) or ``"rpe"`` (perceived effort).

    Returns:
        The method.

    Raises:
        ValueError: If the method is unknown.

    """
    if method not in LOAD_METHODS:
        raise ValueError(
            f"Unknown load method {method!r}. Choose from {', '.join(LOAD_METHODS)}."
        )
    return method


def missing_load_data(
    method: str,
    duration_min: float | None,
    *,
    readiness: float | None = None,
    hr_mean: float | None = None,
    hr_max: float | None = None,
    hr_rest: float | None = None,
    sex: str | None = "male",
    rpe: int | None = None,
) -> list[str]:
    """List the data a session still needs before its load can be computed.

    Takes the parameters of :func:`session_load`; the data the method does not
    use is ignored. ``None``, ``nan`` and infinite values are missing, and so
    is a duration of 0 or less. A missing ``sex`` never prevents the
    computation (male coefficient).

    The values are not checked: a readiness of 120 is not missing, it is
    refused by :func:`session_load`.

    Added in 0.17.0.

    Args:
        method: Load method (:data:`LOAD_METHODS`).
        duration_min: Session duration in minutes.
        readiness: Score de forme of the day (``"hrv"``).
        hr_mean: Mean HR of the session (``"banister"``).
        hr_max: Maximal HR of the athlete (``"banister"``).
        hr_rest: Resting HR of the athlete (``"banister"``).
        sex: Not required by any method.
        rpe: Perceived effort 0–10 (``"rpe"``).

    Returns:
        Codes among ``"duration_min"``, ``"readiness"``, ``"hr_mean"``,
        ``"hr_max"``, ``"hr_rest"`` and ``"rpe"``, in this order. Empty when
        the load can be computed.

    Raises:
        ValueError: If ``method`` is unknown.

    """
    validate_load_method(method)
    values = {
        "duration_min": duration_min,
        "readiness": readiness,
        "hr_mean": hr_mean,
        "hr_max": hr_max,
        "hr_rest": hr_rest,
        "rpe": rpe,
    }
    return [
        name
        for name in _LOAD_INPUTS[method]
        if _is_missing(values[name]) or (name == "duration_min" and values[name] <= 0)
    ]


def session_load(
    method: str,
    duration_min: float | None,
    *,
    readiness: float | None = None,
    hr_mean: float | None = None,
    hr_max: float | None = None,
    hr_rest: float | None = None,
    sex: str | None = "male",
    rpe: int | None = None,
) -> float | None:
    """Load of one session with the athlete's method — ``None`` when data is missing.

    One method per athlete (``user_profiles.load_method``), applied to every
    session so that ATL / CTL / TSB stay on one scale:

    * ``"hrv"`` — :func:`trimp_hrv_based` (needs the day's ``readiness``);
    * ``"banister"`` — :func:`trimp_banister` (needs ``hr_mean``, ``hr_max``,
      ``hr_rest``);
    * ``"rpe"`` — :func:`trimp_session_rpe` (needs ``rpe``).

    A session without the data its method needs is **pending** (``None``):
    its load is never computed with another method. :func:`missing_load_data`
    tells what it lacks, :func:`explain_session_load` how the load was obtained.

    Changed in 0.17.0: a ``nan`` value is missing data. It gave the maximal
    load with ``"banister"``, and an error with the other methods.

    Args:
        method: Load method (:data:`LOAD_METHODS`).
        duration_min: Session duration in minutes.
        readiness: Score de forme of the day (``"hrv"``).
        hr_mean: Mean HR of the session (``"banister"``).
        hr_max: Maximal HR of the athlete (``"banister"``).
        hr_rest: Resting HR of the athlete (``"banister"``).
        sex: ``"male"`` / ``"female"`` (``"banister"`` coefficient); ``None``
            uses the male one.
        rpe: Perceived effort 0–10 (``"rpe"``).

    Returns:
        The load, or ``None`` when a required value is missing.

    Raises:
        ValueError: If ``method`` is unknown or a value is out of range.

    """
    if missing_load_data(
        method,
        duration_min,
        readiness=readiness,
        hr_mean=hr_mean,
        hr_max=hr_max,
        hr_rest=hr_rest,
        rpe=rpe,
    ):
        return None
    if method == "hrv":
        return trimp_hrv_based(duration_min, readiness)
    if method == "banister":
        return trimp_banister(duration_min, hr_mean, hr_max, hr_rest, sex=sex or "male")
    return trimp_session_rpe(duration_min, rpe)


@dataclass(frozen=True)
class LoadExplanation:
    """How the load of a session was obtained, or what it still needs.

    The intermediate values are ``None`` when the method does not use them and
    while the load is pending.

    Attributes:
        method: Load method (:data:`LOAD_METHODS`).
        load: Same value as :func:`session_load`; ``None`` = pending.
        inputs: Data used by the method, by code (without the missing ones).
        missing: Codes of the missing data (:func:`missing_load_data`).
        load_factor: ``"hrv"`` — ``1 − readiness / 100``, the weight of a
            minute.
        hr_reserve_share: ``"banister"`` — share of the heart rate reserve,
            in [0, 1].
        sex_coefficient: ``"banister"`` — exponent
            (:data:`SEX_COEFFICIENTS`).
        sex_assumed: ``"banister"`` — ``True`` when the sex is not given and
            the male coefficient was used.

    Added in 0.17.0.

    """

    method: str
    load: float | None
    inputs: dict[str, float]
    missing: tuple[str, ...] = ()
    load_factor: float | None = None
    hr_reserve_share: float | None = None
    sex_coefficient: float | None = None
    sex_assumed: bool | None = None

    def to_dict(self) -> dict:
        """Return every field, JSON-serialisable."""
        return {**asdict(self), "missing": list(self.missing)}


def explain_session_load(
    method: str,
    duration_min: float | None,
    *,
    readiness: float | None = None,
    hr_mean: float | None = None,
    hr_max: float | None = None,
    hr_rest: float | None = None,
    sex: str | None = "male",
    rpe: int | None = None,
) -> LoadExplanation:
    """Explain the load of one session: data used, data missing, intermediate values.

    The load is the one of :func:`session_load` with the same values. It may
    differ from a stored load if the profile or the readiness of the day has
    changed since.

    Added in 0.17.0.

    Args:
        method: Load method (:data:`LOAD_METHODS`).
        duration_min: Session duration in minutes.
        readiness: Score de forme of the day (``"hrv"``).
        hr_mean: Mean HR of the session (``"banister"``).
        hr_max: Maximal HR of the athlete (``"banister"``).
        hr_rest: Resting HR of the athlete (``"banister"``).
        sex: ``"male"`` / ``"female"`` (``"banister"`` coefficient); ``None``
            uses the male one, reported by ``sex_assumed``.
        rpe: Perceived effort 0–10 (``"rpe"``).

    Returns:
        The explanation, pending (``load=None``) when data is missing.

    Raises:
        ValueError: If ``method`` is unknown or a value is out of range, as in
            :func:`session_load`.

    Examples:
        >>> e = explain_session_load(
        ...     "banister", 52, hr_mean=125, hr_max=185, hr_rest=56, sex="female"
        ... )
        >>> round(e.load), round(e.hr_reserve_share, 2)
        (68, 0.53)
        >>> explain_session_load("hrv", 60).missing
        ('readiness',)

    """
    values = {
        "readiness": readiness,
        "hr_mean": hr_mean,
        "hr_max": hr_max,
        "hr_rest": hr_rest,
        "rpe": rpe,
    }
    load = session_load(method, duration_min, sex=sex, **values)
    missing = missing_load_data(method, duration_min, **values)
    values["duration_min"] = duration_min
    inputs = {
        name: float(values[name])
        for name in _LOAD_INPUTS[method]
        if name not in missing
    }
    details: dict = {}
    if load is not None and method == "hrv":
        details["load_factor"] = float(_hrv_load_factor(readiness))
    elif load is not None and method == "banister":
        details = {
            "hr_reserve_share": float(_hr_reserve_share(hr_mean, hr_max, hr_rest)),
            "sex_coefficient": SEX_COEFFICIENTS[sex or "male"],
            "sex_assumed": not sex,
        }
    return LoadExplanation(
        method=method,
        load=None if load is None else float(load),
        inputs=inputs,
        missing=tuple(missing),
        **details,
    )


def load_readiness_for_date(
    user_id: str,
    date: str,
    repo: HRVRepository,
    baseline: Baseline | None,
    protocol: Literal["resting", "orthostatic"],
) -> float | None:
    """Load the readiness score for a given date from the database.

    Looks up the HRV session recorded on ``date`` and computes a readiness
    score relative to ``baseline`` with the same scorer as the one stored and
    displayed for that protocol, so that the TRIMP is built from the score the
    athlete actually sees:

    * ``"resting"`` → :func:`readiness_score_multi`;
    * ``"orthostatic"`` → :func:`orthostatic_readiness_score` (supine phase).

    Changed in 0.3.2: earlier versions used the legacy
    :func:`readiness_score_oura` (RMSSD 70 % + HR 30 %), which gave a
    different value from the displayed readiness score.

    Protocol consistency rule — the ``protocol`` parameter is **strict**:

    * ``"resting"`` → reads from the resting protocol table (``hrv_features``).
    * ``"orthostatic"`` → reads from the orthostatic table and uses the
      **supine phase** RMSSD, not the ΔHR score. The supine phase is
      physiologically equivalent to a resting measurement and produces
      meaningful day-to-day variability.

    The two protocols are **never** crossed. If the wrong protocol is
    specified, the session will not be found and ``None`` is returned.

    Args:
        user_id: Athlete identifier.
        date: ISO date string of the target session (``"YYYY-MM-DD"`` or
            ``"YYYY-MM-DDTHH:MM:SS"`` — only the date part is matched).
        repo: An open ``HRVRepository`` context (must be used inside a
            ``with`` block by the caller).
        baseline: Personal reference built from previous sessions of the
            **same protocol** (resting sessions, or supine phases). Must not mix
            resting and orthostatic sessions. ``None`` → the score stored with
            the session is returned (``score`` for resting, ``readiness_score``
            for orthostatic, cardiolab ≥ 0.5.0); ``None`` if not stored.
        protocol: Primary protocol to read from.

    Returns:
        Readiness score in [0, 100] if a session exists for ``date``,
        ``None`` otherwise.

    """
    if protocol == "resting":
        feat = repo.load_features_for_date(user_id, date)
        if feat is None:
            return None
        return feat.score if baseline is None else readiness_score_multi(feat, baseline)

    # protocol == "orthostatic": use the supine phase as the readiness input
    record = repo.load_orthostatic_for_date(user_id, date)
    if record is None:
        return None
    if baseline is None:
        return record.readiness_score
    return orthostatic_readiness_score(record.supine, baseline)


# ======================
# EMA — INTERNAL
# ======================


def _ema(trimp: np.ndarray, tau: int) -> np.ndarray:
    """Exponential moving average with time constant *tau* days.

    ``k = 1 − exp(−1/tau)``.  Each day:
    ``EMA[i] = trimp[i] * k + EMA[i-1] * (1 − k)``.

    Implemented as a first-order IIR filter via ``scipy.signal.lfilter``
    (numerator ``b=[k]``, denominator ``a=[1, -(1-k)]``) which is
    mathematically equivalent to the recurrence and vectorised in C.

    Args:
        trimp: Dense daily TRIMP array (one value per consecutive day).
        tau: Time constant in days (7 for ATL, 42 for CTL).

    Returns:
        Array of the same length as *trimp*.

    """
    k = 1.0 - math.exp(-1.0 / tau)
    return lfilter([k], [1.0, -(1.0 - k)], trimp)


# ======================
# PUBLIC EMA FUNCTIONS
# ======================


def compute_atl(trimp: np.ndarray, tau: int = 7) -> np.ndarray:
    """Compute the Acute Training Load (short-term fatigue) via 7-day EMA.

    ATL rises quickly during training blocks and decays fast during rest.
    It represents accumulated fatigue over the past ~7 days.

    The input must be a **dense** daily array — one TRIMP value per
    consecutive day, with ``0`` on rest days. Gaps in the series will
    produce incorrect results.

    Args:
        trimp: Dense daily TRIMP array, oldest first.
        tau: Time constant in days. Default 7 (standard ATL).

    Returns:
        ATL array of the same length as *trimp*. Initial condition: 0.

    References:
        Banister EW et al. (1975). *Aust J Sports Med*, 7, 57–61.
        Morton RH et al. (1990). *J Appl Physiol*, 69(3), 1171–1177.

    """
    return _ema(trimp, tau)


def compute_ctl(trimp: np.ndarray, tau: int = 42) -> np.ndarray:
    """Compute the Chronic Training Load (long-term fitness) via 42-day EMA.

    CTL responds slowly to daily changes, rising over training blocks lasting
    weeks or months and decaying slowly during detraining. It represents
    accumulated aerobic adaptation built by consistent training.

    CTL is not meaningful until ~6 weeks of data (one time constant).

    Args:
        trimp: Dense daily TRIMP array, oldest first.
        tau: Time constant in days. Default 42 (standard CTL).

    Returns:
        CTL array of the same length as *trimp*. Initial condition: 0.

    """
    return _ema(trimp, tau)


def compute_tsb(ctl: np.ndarray, atl: np.ndarray) -> np.ndarray:
    """Compute the Training Stress Balance (form) as CTL − ATL.

    TSB > 0 indicates the athlete is fresh (CTL > ATL — fitness exceeds
    fatigue).  TSB < 0 indicates accumulated fatigue. TSB is in the unit of
    the load: read it relative to CTL (:func:`relative_form`), not against
    fixed thresholds — the load methods differ by up to ×10.

    Args:
        ctl: Chronic Training Load array.
        atl: Acute Training Load array. Must be the same length as *ctl*.

    Returns:
        TSB array of the same length as *ctl*.

    """
    return ctl - atl


# ======================
# RELATIVE FORM AND ZONES
# ======================

MIN_HISTORY_DAYS = 42
"""Days of history before the form zone is assessed (one CTL time constant)."""

FORM_ZONES: tuple[tuple[float, str], ...] = (
    (20.0, "fresh_detraining"),
    (5.0, "optimal"),
    (-30.0, "neutral"),
    (-50.0, "accumulated_fatigue"),
)
"""Lower bounds of the form zones, in % of CTL (``overload`` below −50 %).

Relative form = TSB / CTL × 100 = (1 − ATL / CTL) × 100: the same reading
for every load method. The bounds follow the acute:chronic workload ratio
(ACWR = ATL / CTL) of Gabbett (2016) — « sweet spot » 0.8–1.3 (form −30 % to
+20 %), « danger zone » ≥ 1.5 (form ≤ −50 %), with EWMA loads as proposed
by Williams et al. (2017); the +5 % split inside the fresh side is
cardiolab's. These ratios are debated (Impellizzeri et al. 2020): read them
as markers of a rapid change of load, not as injury predictions."""


def relative_form(tsb: np.ndarray, ctl: np.ndarray) -> np.ndarray:
    """Form in % of CTL — ``TSB / CTL × 100`` (``nan`` where CTL ≤ 0).

    Args:
        tsb: Training Stress Balance array.
        ctl: Chronic Training Load array (same length).

    Returns:
        Relative form array, in %.

    """
    tsb = np.asarray(tsb, dtype=float)
    ctl = np.asarray(ctl, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(ctl > 0, 100.0 * tsb / ctl, np.nan)


def form_zone(form_pct: float) -> str | None:
    """Zone of a relative form value (:data:`FORM_ZONES`).

    Args:
        form_pct: Form in % of CTL.

    Returns:
        ``"fresh_detraining"`` (> +20 %), ``"optimal"`` (+5 to +20 %),
        ``"neutral"`` (−30 to +5 %), ``"accumulated_fatigue"`` (−50 to −30 %),
        ``"overload"`` (< −50 %), or ``None`` for ``nan`` (not enough
        history).

    """
    if form_pct is None or not math.isfinite(form_pct):
        return None
    for bound, zone in FORM_ZONES:
        if form_pct > bound:
            return zone
    return "overload"


CTL_TREND_PCT = 2.0
"""Change of CTL over 7 days, in %, above which it rises or falls.

A cardiolab choice, not a published value. Relative, because the scales of the
load methods differ by up to ×10."""


def _ctl_trend(
    ctl: np.ndarray, window: int = 7, threshold_pct: float = CTL_TREND_PCT
) -> str:
    """``"increasing"``, ``"stable"`` or ``"decreasing"`` CTL over ``window`` days."""
    if len(ctl) < window + 1:
        return "stable"
    before, now = float(ctl[-(window + 1)]), float(ctl[-1])
    limit = abs(before) * threshold_pct / 100.0
    if now - before > limit:
        return "increasing"
    if now - before < -limit:
        return "decreasing"
    return "stable"


# ======================
# TrainingLoad CLASS
# ======================


@dataclass
class TrainingLoad:
    """ATL / CTL / TSB time series computed from a session TRIMP history.

    Attributes:
        dates: Dense list of ISO date strings (one per consecutive day).
        trimp: Daily TRIMP values (0 on rest days or when readiness was absent).
        atl: Acute Training Load — 7-day EMA of TRIMP.
        ctl: Chronic Training Load — 42-day EMA of TRIMP.
        tsb: Training Stress Balance — CTL − ATL (unit of the load).
        form: Relative form — TSB in % of CTL (:func:`relative_form`);
            ``nan`` during the first :data:`MIN_HISTORY_DAYS` days of the
            history, while CTL is still building up.

    Changed in 0.5.0: ``form`` added; zones are read on it, no longer on
    TSB against fixed thresholds.

    """

    dates: list[str] = field(default_factory=list)
    trimp: np.ndarray = field(default_factory=lambda: np.array([], dtype=float))
    atl: np.ndarray = field(default_factory=lambda: np.array([], dtype=float))
    ctl: np.ndarray = field(default_factory=lambda: np.array([], dtype=float))
    tsb: np.ndarray = field(default_factory=lambda: np.array([], dtype=float))
    form: np.ndarray = field(default_factory=lambda: np.array([], dtype=float))

    def __post_init__(self) -> None:
        """Derive ``form`` from TSB / CTL when it is not given."""
        if len(self.form) == 0 and len(self.tsb) > 0:
            self.form = relative_form(self.tsb, self.ctl)
            self.form[:MIN_HISTORY_DAYS] = np.nan

    @property
    def zones(self) -> list[str | None]:
        """Form zone of each day (:func:`form_zone`)."""
        return [form_zone(float(v)) for v in self.form]

    @property
    def load_ratio(self) -> np.ndarray:
        """Acute:chronic ratio ATL / CTL (``nan`` where ``form`` is ``nan``)."""
        return 1.0 - self.form / 100.0

    def between(self, start: str | None = None, end: str | None = None) -> TrainingLoad:
        """Return the days from ``start`` to ``end`` (ISO, inclusive).

        The values are those computed on the **whole** history: cropping
        after the computation keeps ATL / CTL warmed up by the earlier
        sessions (filtering the sessions first would restart them at 0).

        Args:
            start: First day kept (``None`` → first day).
            end: Last day kept (``None`` → last day).

        Returns:
            A new :class:`TrainingLoad`.

        """
        keep = [
            i
            for i, d in enumerate(self.dates)
            if (start is None or d >= start) and (end is None or d <= end)
        ]
        return TrainingLoad(
            dates=[self.dates[i] for i in keep],
            trimp=self.trimp[keep],
            atl=self.atl[keep],
            ctl=self.ctl[keep],
            tsb=self.tsb[keep],
            form=self.form[keep],
        )

    def summary(self) -> dict:
        """Summarise the last day of the series, JSON-serialisable.

        For the state on a given day, build the series with
        ``from_sessions(sessions, until=day)`` and crop it with
        ``between(end=day)``.

        Added in 0.17.0.

        Returns:
            A dict with keys:

            * ``atl`` / ``ctl`` / ``tsb`` — rounded to 2 decimals;
            * ``form_pct`` — TSB in % of CTL, 1 decimal (``None`` during the
              first 42 days);
            * ``load_ratio`` — ATL / CTL, 2 decimals (``None`` likewise);
            * ``tsb_zone`` — zone of ``form_pct`` (``None`` likewise);
            * ``ctl_trend`` — ``"increasing"``, ``"stable"`` or
              ``"decreasing"``: change of CTL over 7 days, beyond
              :data:`CTL_TREND_PCT`.

        Raises:
            ValueError: If the series is empty.

        """
        if not self.dates:
            raise ValueError("TrainingLoad must contain at least one day of data.")
        form = float(self.form[-1])
        known = math.isfinite(form)
        return {
            "atl": round(float(self.atl[-1]), 2),
            "ctl": round(float(self.ctl[-1]), 2),
            "tsb": round(float(self.tsb[-1]), 2),
            "form_pct": round(form, 1) if known else None,
            "load_ratio": round(1.0 - form / 100.0, 2) if known else None,
            "tsb_zone": form_zone(form),
            "ctl_trend": _ctl_trend(self.ctl),
        }

    # ======================
    # FACTORY
    # ======================

    @classmethod
    def from_sessions(
        cls,
        sessions: list[dict],
        tau_atl: int = 7,
        tau_ctl: int = 42,
        min_history: int = MIN_HISTORY_DAYS,
        until: str | _date | None = None,
    ) -> TrainingLoad:
        """Build a TrainingLoad from a list of session dicts.

        The expected input is the output of
        ``HRVRepository.load_training_sessions()`` — a list of dicts with
        at least ``date`` (``"YYYY-MM-DD"``) and ``trimp`` (float or None)
        keys, sorted ascending by date.

        Processing steps:

        1. Aggregate TRIMP by date — **sum** across all activities on the
           same day (multiple activities = multiple rows with the same date).
           Activities with ``trimp=None`` contribute ``0`` to the sum.
        2. Find the earliest and latest dates across all activities.
        3. Build a dense daily date range between them (inclusive), extended
           to ``until`` if it is later.
        4. Fill rest days (no activity logged) with ``0``.
        5. Compute ATL and CTL via :func:`compute_atl` / :func:`compute_ctl`.
        6. Compute TSB via :func:`compute_tsb`, and the relative form
           (TSB in % of CTL, ``nan`` for the first ``min_history`` days).

        Pass the **whole** history and crop with :meth:`between`: ATL and
        CTL start from 0 on the first day.

        Args:
            sessions: List of training session dicts, sorted by date ASC.
            tau_atl: ATL time constant in days (default 7).
            tau_ctl: CTL time constant in days (default 42).
            min_history: Days before the relative form is given (default 42).
            until: Extend the series to this day with rest days, e.g. today:
                the fatigue goes down after the last session. An earlier day
                does not shorten the series (use :meth:`between`). ``None`` →
                stop at the last session. Added in 0.17.0.

        Returns:
            A populated :class:`TrainingLoad` instance.
            Returns an empty instance when *sessions* is empty.

        Raises:
            ValueError: If ``until`` is not a valid date.

        """
        end = _as_date(until) if until is not None else None
        if not sessions:
            return cls()

        # Aggregate TRIMP by date — sum across multiple activities per day.
        # An activity with trimp=None contributes 0 (TRIMP not yet computed).
        # This correctly handles the one-row-per-activity storage model where
        # the same date may appear multiple times (morning run + evening cycling).
        trimp_by_date: dict[str, float] = {}
        all_dates_seen: set[str] = set()
        for s in sessions:
            d = str(s["date"])[:10]
            all_dates_seen.add(d)
            t = 0.0 if _is_missing(s["trimp"]) else float(s["trimp"])
            trimp_by_date[d] = trimp_by_date.get(d, 0.0) + t

        first = _date.fromisoformat(min(all_dates_seen))
        last = _date.fromisoformat(max(all_dates_seen))
        if end is not None:
            last = max(last, end)
        n = (last - first).days + 1

        dates: list[str] = []
        trimp_array = np.zeros(n)
        for i in range(n):
            d = str(first + timedelta(days=i))
            dates.append(d)
            trimp_array[i] = trimp_by_date.get(d, 0.0)

        atl = compute_atl(trimp_array, tau=tau_atl)
        ctl = compute_ctl(trimp_array, tau=tau_ctl)
        tsb = compute_tsb(ctl, atl)
        form = relative_form(tsb, ctl)
        form[:min_history] = np.nan

        return cls(dates=dates, trimp=trimp_array, atl=atl, ctl=ctl, tsb=tsb, form=form)

    # ======================
    # EXPORT
    # ======================

    def to_dataframe(self):
        """Return a pandas DataFrame with one row per day.

        Columns: ``date`` (str), ``trimp``, ``atl``, ``ctl``, ``tsb``,
        ``form_pct`` (all float).

        Returns:
            A ``pandas.DataFrame`` sorted by ascending date.
            Returns an empty DataFrame when the instance is empty.

        Raises:
            ImportError: If pandas is not installed.
                Install with ``pip install cardiolab[analysis]``.

        """
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError(
                "pandas is required for to_dataframe(). "
                "Install it with: pip install cardiolab[analysis]"
            ) from exc

        if not self.dates:
            return pd.DataFrame(
                columns=["date", "trimp", "atl", "ctl", "tsb", "form_pct"]
            )

        return pd.DataFrame(
            {
                "date": self.dates,
                "trimp": self.trimp,
                "atl": self.atl,
                "ctl": self.ctl,
                "tsb": self.tsb,
                "form_pct": self.form,
            }
        )


# ======================
# TOTALS
# ======================


@dataclass(frozen=True)
class LoadTotals:
    """Totals of a group of sessions.

    Attributes:
        load: Sum of the loads (pending sessions count as 0).
        duration_min: Total duration in minutes, pending sessions included.
        sessions: Number of sessions, pending ones included.
        pending: Number of sessions without a load.

    Added in 0.17.0.

    """

    load: float = 0.0
    duration_min: float = 0.0
    sessions: int = 0
    pending: int = 0

    def to_dict(self) -> dict:
        """Return the four totals, JSON-serialisable."""
        return asdict(self)


@dataclass(frozen=True)
class WeeklyLoad:
    """Totals of one week, Monday to Sunday.

    Attributes:
        week_start: Monday (ISO date).
        week_end: Sunday (ISO date).
        total: Totals of the week.
        by_sport: Totals per sport code, for the sports practised that week;
            sessions without a sport are under ``"other"``.

    Added in 0.17.0.

    """

    week_start: str
    week_end: str
    total: LoadTotals
    by_sport: dict[str, LoadTotals]

    def to_dict(self) -> dict:
        """Return the week and its totals, JSON-serialisable."""
        return asdict(self)


def _totals(sessions: list[dict]) -> LoadTotals:
    """Totals of these sessions (``nan`` values are missing ones)."""
    loads = [s.get("trimp") for s in sessions]
    durations = [s.get("duration_min") for s in sessions]
    return LoadTotals(
        load=math.fsum(float(v) for v in loads if not _is_missing(v)),
        duration_min=math.fsum(float(v) for v in durations if not _is_missing(v)),
        sessions=len(sessions),
        pending=sum(_is_missing(v) for v in loads),
    )


def load_totals(sessions: list[dict], day: str | _date, days: int = 7) -> LoadTotals:
    """Total the sessions of the last ``days`` days, ``day`` included.

    Added in 0.17.0.

    Args:
        sessions: Output of ``HRVRepository.load_training_sessions()``.
        day: Last day of the period (ISO string or ``date``).
        days: Length of the period.

    Returns:
        The totals; all 0 without a session in the period.

    Raises:
        ValueError: If ``day`` is not a valid date or ``days`` is below 1.

    """
    if days < 1:
        raise ValueError(f"days must be at least 1, got {days}")
    end = _as_date(day)
    start = end - timedelta(days=days - 1)
    return _totals([s for s in sessions if start <= _as_date(s["date"]) <= end])


def weekly_load(
    sessions: list[dict], start: str | _date, end: str | _date
) -> list[WeeklyLoad]:
    """Total the sessions per week, overall and per sport.

    Weeks are whole, Monday to Sunday: ``start`` goes back to its Monday and
    ``end`` forward to its Sunday. A week without a session is present, with
    totals of 0.

    Added in 0.17.0.

    Args:
        sessions: Output of ``HRVRepository.load_training_sessions()``.
        start: A day of the first week (ISO string or ``date``).
        end: A day of the last week.

    Returns:
        One :class:`WeeklyLoad` per week, in ascending order.

    Raises:
        ValueError: If a date is invalid or ``start`` is after ``end``.

    """
    first, last = _as_date(start), _as_date(end)
    if first > last:
        raise ValueError(f"start ({first}) must not be after end ({last})")
    monday = first - timedelta(days=first.weekday())
    by_week: dict[_date, list[dict]] = {}
    while monday <= last:
        by_week[monday] = []
        monday += timedelta(days=7)
    for s in sessions:
        day = _as_date(s["date"])
        week = by_week.get(day - timedelta(days=day.weekday()))
        if week is not None:
            week.append(s)

    weeks = []
    for monday, items in by_week.items():
        by_sport: dict[str, list[dict]] = {}
        for s in items:
            by_sport.setdefault(normalize_sport(s.get("sport_type")), []).append(s)
        weeks.append(
            WeeklyLoad(
                week_start=str(monday),
                week_end=str(monday + timedelta(days=6)),
                total=_totals(items),
                by_sport={
                    sport: _totals(by_sport[sport]) for sport in sorted(by_sport)
                },
            )
        )
    return weeks


# ======================
# EFFECT OF A SESSION
# ======================


@dataclass(frozen=True)
class TrainingState:
    """ATL, CTL, TSB and relative form of one day (not rounded).

    Attributes:
        atl: Acute Training Load (fatigue).
        ctl: Chronic Training Load (fitness).
        tsb: Training Stress Balance, CTL − ATL.
        form_pct: TSB in % of CTL; ``None`` during the first 42 days of the
            history, or when CTL is 0.
        zone: Zone of ``form_pct`` (:func:`form_zone`), ``None`` likewise.

    Added in 0.17.0.

    """

    atl: float
    ctl: float
    tsb: float
    form_pct: float | None
    zone: str | None


@dataclass(frozen=True)
class SessionEffect:
    """State of the day of a session, without it and with it.

    Attributes:
        date: Day of the session (ISO date).
        before: State without the session (its load set to 0).
        after: State with it, as in :class:`TrainingLoad`.

    Added in 0.17.0.

    """

    date: str
    before: TrainingState
    after: TrainingState

    def to_dict(self) -> dict:
        """Return the date and both states, JSON-serialisable (no ``nan``)."""
        return asdict(self)


def _state_on(sessions: list[dict], day: str) -> TrainingState:
    """State of one day, from the whole history."""
    tl = TrainingLoad.from_sessions(sessions)
    i = tl.dates.index(day)
    form = float(tl.form[i])
    return TrainingState(
        atl=float(tl.atl[i]),
        ctl=float(tl.ctl[i]),
        tsb=float(tl.tsb[i]),
        form_pct=form if math.isfinite(form) else None,
        zone=form_zone(form),
    )


def session_effect(sessions: list[dict], activity_id: str) -> SessionEffect | None:
    """Show what one session changes on its day: fatigue, fitness and form.

    Compares the **same day** without and with the session, which isolates its
    effect. Comparing with the day before would mix it with the daily decay
    and with the other sessions of the day.

    Without the session means a load of 0; the session is not removed, as
    removing the first one would move the start of the history, and the 42
    days before the form is given.

    Added in 0.17.0.

    Args:
        sessions: **Whole** history of the athlete, output of
            ``HRVRepository.load_training_sessions()``.
        activity_id: Session to study.

    Returns:
        The effect, or ``None`` when the session is pending (no load). Other
        pending sessions count as 0, as in :class:`TrainingLoad`.

    Raises:
        ValueError: If no session has this ``activity_id``.

    """
    session = next((s for s in sessions if s["activity_id"] == activity_id), None)
    if session is None:
        raise ValueError("No session with this activity_id in the history")
    if _is_missing(session["trimp"]):
        return None
    day = str(session["date"])[:10]
    without = [s | {"trimp": 0.0} if s is session else s for s in sessions]
    return SessionEffect(
        date=day, before=_state_on(without, day), after=_state_on(sessions, day)
    )
