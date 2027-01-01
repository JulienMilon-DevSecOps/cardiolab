"""Small conversions shared by the modules of the package (private)."""

from __future__ import annotations

import math
from datetime import date


def is_missing(value: float | None) -> bool:
    """Whether a value is absent: ``None``, ``nan`` or infinite."""
    return value is None or not math.isfinite(value)


def iso_day(value: str | date) -> str:
    """Day of an ISO date or datetime string, ``date`` or ``datetime``, as ``YYYY-MM-DD``."""
    return str(value)[:10]


def to_day(value: str | date) -> date:
    """Day of an ISO date or datetime string, ``date`` or ``datetime``, as a ``date``."""
    return date.fromisoformat(iso_day(value))
