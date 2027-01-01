"""Load of one session: the three methods, missing data and explanation.

* :func:`trimp_hrv_based` — HRV-readiness-weighted TRIMP (cardiolab
  heuristic).
* :func:`trimp_banister` — Banister (1991), from the mean HR of the session.
* :func:`trimp_session_rpe` — session RPE (Foster et al. 2001).
* :func:`session_load` — the athlete's method; ``None`` while data is missing
  (:func:`missing_load_data`), detailed by :func:`explain_session_load`.
* :func:`load_readiness_for_date` — readiness of a day, read in the database.

Everything public here is also exported by
:mod:`cardiolab.analytics.training_load`, the module to import from.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Literal

from cardiolab._values import is_missing
from cardiolab.analytics.baseline import Baseline
from cardiolab.analytics.scoring import (
    orthostatic_readiness_score,
    readiness_score_multi,
)

if TYPE_CHECKING:
    from cardiolab.database.repository import HRVRepository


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
        if is_missing(values[name]) or (name == "duration_min" and values[name] <= 0)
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
