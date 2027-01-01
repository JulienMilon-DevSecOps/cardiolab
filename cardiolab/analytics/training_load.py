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

The load methods are in :mod:`cardiolab.analytics.load_methods` and the totals
in :mod:`cardiolab.analytics.load_summaries`; both are exported here, which
remains the module to import from.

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

import numpy as np
from scipy.signal import lfilter

from cardiolab._values import is_missing, iso_day, to_day
from cardiolab.analytics.load_methods import (
    LOAD_METHOD_REQUIREMENTS,
    LOAD_METHODS,
    RPE_SCALE,
    SEX_COEFFICIENTS,
    LoadExplanation,
    explain_session_load,
    load_readiness_for_date,
    missing_load_data,
    session_load,
    trimp_banister,
    trimp_hrv_based,
    trimp_session_rpe,
    validate_load_method,
    validate_rpe,
)
from cardiolab.analytics.load_summaries import (
    LoadTotals,
    WeeklyLoad,
    load_totals,
    weekly_load,
)

__all__ = [
    "CTL_TREND_PCT",
    "FORM_ZONES",
    "LOAD_METHODS",
    "LOAD_METHOD_REQUIREMENTS",
    "LoadExplanation",
    "LoadTotals",
    "MIN_HISTORY_DAYS",
    "RPE_SCALE",
    "SEX_COEFFICIENTS",
    "SessionEffect",
    "TrainingLoad",
    "TrainingState",
    "WeeklyLoad",
    "compute_atl",
    "compute_ctl",
    "compute_tsb",
    "explain_session_load",
    "form_zone",
    "load_readiness_for_date",
    "load_totals",
    "missing_load_data",
    "relative_form",
    "session_effect",
    "session_load",
    "trimp_banister",
    "trimp_hrv_based",
    "trimp_session_rpe",
    "validate_load_method",
    "validate_rpe",
    "weekly_load",
]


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
        end = to_day(until) if until is not None else None
        if not sessions:
            return cls()

        # Aggregate TRIMP by date — sum across multiple activities per day.
        # An activity with trimp=None contributes 0 (TRIMP not yet computed).
        # This correctly handles the one-row-per-activity storage model where
        # the same date may appear multiple times (morning run + evening cycling).
        trimp_by_date: dict[str, float] = {}
        all_dates_seen: set[str] = set()
        for s in sessions:
            d = iso_day(s["date"])
            all_dates_seen.add(d)
            t = 0.0 if is_missing(s["trimp"]) else float(s["trimp"])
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
    if is_missing(session["trimp"]):
        return None
    day = iso_day(session["date"])
    without = [s | {"trimp": 0.0} if s is session else s for s in sessions]
    return SessionEffect(
        date=day, before=_state_on(without, day), after=_state_on(sessions, day)
    )
