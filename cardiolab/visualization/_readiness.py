"""Zones of the readiness score on the charts: bands, names, point colours.

The bounds come from :data:`~cardiolab.analytics.scoring.READINESS_ZONES`; no
chart defines its own.
"""

from __future__ import annotations

import matplotlib.pyplot as plt

from cardiolab.analytics.scoring import (
    LOWEST_READINESS_ZONE,
    READINESS_ZONES,
    readiness_zone,
)
from cardiolab.visualization._common import GRAY, text

_BAND_COLORS: dict[str, str] = {
    "excellent_recovery": "#d5f5e3",
    "good_recovery": "#eafaf1",
    "normal": "#fef9e7",
    "light_fatigue": "#fdebd0",
    "high_fatigue": "#fadbd8",
}

_POINT_COLORS: dict[str, str] = {
    "excellent_recovery": "#27ae60",
    "good_recovery": "#52be80",
    "normal": "#d4ac0d",
    "light_fatigue": "#e67e22",
    "high_fatigue": "#e74c3c",
}


def readiness_bands() -> list[tuple[float, float, str]]:
    """Return ``(lower bound, upper bound, zone code)``, from 100 down to 0."""
    bands = []
    high = 100.0
    for low, zone in (*READINESS_ZONES, (0.0, LOWEST_READINESS_ZONE)):
        bands.append((low, high, zone))
        high = low
    return bands


def readiness_color(score: float) -> str:
    """Colour of a score according to its zone, grey without a score."""
    return _POINT_COLORS.get(readiness_zone(score), GRAY)


def draw_readiness_bands(
    ax: plt.Axes, labels: dict[str, str] | None = None, alpha: float = 0.40
) -> None:
    """Draw the five zones on a 0–100 score axis, named on the right of the frame."""
    for low, high, zone in readiness_bands():
        ax.axhspan(low, high, color=_BAND_COLORS[zone], alpha=alpha, zorder=0)
        if low > 0.0:
            ax.axhline(low, color=GRAY, linewidth=0.7, linestyle=":", alpha=0.8)
        ax.text(
            1.005,
            (low + high) / 2.0,
            text(labels, f"readiness_label_{zone}"),
            transform=ax.get_yaxis_transform(),
            ha="left",
            va="center",
            fontsize=8,
            color=GRAY,
        )
