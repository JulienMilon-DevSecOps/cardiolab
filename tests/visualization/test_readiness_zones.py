"""The charts of the readiness score share the zones of READINESS_ZONES."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402

from cardiolab.analytics.scoring import (  # noqa: E402
    LOWEST_READINESS_ZONE,
    READINESS_ZONES,
)
from cardiolab.labels import LABELS_EN, LABELS_FR  # noqa: E402
from cardiolab.protocols.resting import resting_hrv  # noqa: E402
from cardiolab.signals.rr import RRSeries  # noqa: E402
from cardiolab.visualization import (  # noqa: E402
    plot_readiness_evolution,
    plot_resting_evolution,
    plot_resting_evolution_rolling,
    plot_resting_mini,
    plot_score_evolution,
)
from cardiolab.visualization._common import GRAY  # noqa: E402
from cardiolab.visualization._readiness import (  # noqa: E402
    _BAND_COLORS,
    _POINT_COLORS,
    readiness_bands,
    readiness_color,
)
from cardiolab.visualization.orthostatic_plots import (  # noqa: E402
    plot_orthostatic_dual_score_evolution,
)

ZONES = [zone for _, zone in READINESS_ZONES] + [LOWEST_READINESS_ZONE]
SCORES = [70.0, 60.0, 50.0, 40.0, 20.0]


@pytest.fixture(autouse=True)
def close_figures():
    """Close all figures after each test."""
    yield
    plt.close("all")


@pytest.fixture(scope="module")
def rr() -> RRSeries:
    """Five minutes of rest around 60 bpm."""
    rng = np.random.default_rng(0)
    return RRSeries(rng.normal(1000.0, 40.0, 300))


@pytest.fixture(scope="module")
def sessions(rr: RRSeries) -> list:
    """One resting session per zone."""
    out = []
    for i, score in enumerate(SCORES):
        features = resting_hrv(rr)
        features.score = score
        features.date = date(2026, 5, 1 + i)
        out.append(features)
    return out


def _charts(sessions: list, labels: dict[str, str]) -> dict:
    """Score axis of each chart of the readiness score."""
    ortho = [SimpleNamespace(score=60.0, date=s.date) for s in sessions]
    return {
        "resting": plot_resting_evolution(sessions, SCORES, labels=labels).axes[1],
        "rolling": plot_resting_evolution_rolling(
            sessions, SCORES, [None] * 5, labels=labels
        ).axes[1],
        "readiness": plot_readiness_evolution(sessions, labels=labels).axes[0],
        "orthostatic": plot_orthostatic_dual_score_evolution(
            ortho, SCORES, labels=labels
        ).axes[0],
    }


def _band_limits(ax: plt.Axes) -> list[tuple[float, float]]:
    """Vertical limits of the background bands, from the top down."""
    limits = [
        patch.get_extents().transformed(ax.transData.inverted()) for patch in ax.patches
    ]
    return sorted(((round(b.y0, 6), round(b.y1, 6)) for b in limits), reverse=True)


class TestSharedZones:
    """Bands, names and colours."""

    def test_bands_cover_the_scale(self) -> None:
        """The five bands follow each other from 100 down to 0."""
        assert readiness_bands() == [
            (65.0, 100.0, "excellent_recovery"),
            (55.0, 65.0, "good_recovery"),
            (45.0, 55.0, "normal"),
            (35.0, 45.0, "light_fatigue"),
            (0.0, 35.0, "high_fatigue"),
        ]

    def test_every_zone_has_colours_and_names(self) -> None:
        """No zone is missing from the palettes or the labels."""
        for zone in ZONES:
            assert zone in _BAND_COLORS
            assert zone in _POINT_COLORS
            assert LABELS_EN[f"readiness_label_{zone}"]
            assert LABELS_FR[f"readiness_label_{zone}"]

    def test_colour_without_score(self) -> None:
        """A missing score is grey."""
        assert readiness_color(float("nan")) == GRAY

    @pytest.mark.parametrize("labels", [LABELS_EN, LABELS_FR])
    def test_charts_show_the_five_zones(self, sessions: list, labels: dict) -> None:
        """Each chart draws and names the five zones."""
        expected = [(low, high) for low, high, _ in readiness_bands()]
        for name, ax in _charts(sessions, labels).items():
            assert _band_limits(ax) == expected, name
            texts = [t.get_text() for t in ax.texts]
            for zone in ZONES:
                assert labels[f"readiness_label_{zone}"] in texts, name

    def test_points_take_the_colour_of_their_zone(self, sessions: list) -> None:
        """The points of the timelines are coloured by zone."""
        charts = _charts(sessions, LABELS_EN)
        for name in ("readiness", "orthostatic"):
            colours = {
                to_hex(c.get_facecolor()[0])
                for c in charts[name].collections
                if len(c.get_facecolor())
            }
            assert set(_POINT_COLORS.values()) <= colours, name

    def test_score_bar_of_the_mini_dashboard(
        self, rr: RRSeries, sessions: list
    ) -> None:
        """The score bar takes the colour of the zone."""
        for features, zone in zip(sessions, ZONES, strict=True):
            ax = plot_resting_mini(rr, features).axes[3]
            assert to_hex(ax.patches[1].get_facecolor()) == _POINT_COLORS[zone]

    def test_generic_chart_keeps_three_levels(self, sessions: list) -> None:
        """The chart of any protocol score does not use the readiness zones."""
        assert len(plot_score_evolution(sessions).axes[0].patches) == 3
