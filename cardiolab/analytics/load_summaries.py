"""Totals of training sessions over a period and per week.

* :func:`load_totals` — the last days, 7 by default.
* :func:`weekly_load` — whole weeks, overall and per sport.

Everything public here is also exported by
:mod:`cardiolab.analytics.training_load`, the module to import from.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date as _date
from datetime import timedelta

from cardiolab._values import is_missing, to_day
from cardiolab.sports import normalize_sport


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
        load=math.fsum(float(v) for v in loads if not is_missing(v)),
        duration_min=math.fsum(float(v) for v in durations if not is_missing(v)),
        sessions=len(sessions),
        pending=sum(is_missing(v) for v in loads),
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
    end = to_day(day)
    start = end - timedelta(days=days - 1)
    return _totals([s for s in sessions if start <= to_day(s["date"]) <= end])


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
    first, last = to_day(start), to_day(end)
    if first > last:
        raise ValueError(f"start ({first}) must not be after end ({last})")
    monday = first - timedelta(days=first.weekday())
    by_week: dict[_date, list[dict]] = {}
    while monday <= last:
        by_week[monday] = []
        monday += timedelta(days=7)
    for s in sessions:
        day = to_day(s["date"])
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
