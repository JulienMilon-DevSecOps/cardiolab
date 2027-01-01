"""Tabular reporting for the Training Load (ATL / CTL / TSB) model.

Public functions:

* :func:`table_training_load_history` — dense ATL/CTL/TSB history table with
  gradient colouring and TSB zone highlighting.
* :func:`summary_training_load` — scalar summary of the latest training load
  state: ATL, CTL, TSB, relative form and its zone, and CTL trend.

Changed in 0.5.0: the zone is read on the relative form (TSB in % of CTL,
:func:`~cardiolab.analytics.training_load.form_zone`), no longer on TSB
against fixed thresholds (+25 / +5 / −10 / −30) that only suit one load scale.
"""

from __future__ import annotations

import pandas as pd

from cardiolab.analytics.training_load import TrainingLoad, form_zone
from cardiolab.reporting._core import (
    _TSB_ZONE_COLORS,
    apply_labels,
    caption,
    fmt_float,
    gradient_bad,
    gradient_good,
    highlight_category,
)

# ── Public functions ───────────────────────────────────────────────────────────


def table_training_load_history(
    training_load: TrainingLoad,
    labels: dict[str, str] | None = None,
    caption_text: str = "Training load history — ATL / CTL / TSB",
) -> pd.Styler:
    """Build a daily ATL / CTL / TSB history table.

    One row per day.  CTL (fitness) is highlighted green when high; ATL
    (fatigue) is highlighted red when high; ``form_pct`` is TSB in % of CTL
    and the ``tsb_zone`` column its zone (empty during the first 42 days).

    Args:
        training_load: A populated
            :class:`~cardiolab.analytics.training_load.TrainingLoad` instance.
        labels: Translation dict (:data:`~cardiolab.labels.LABELS_EN` or
            :data:`~cardiolab.labels.LABELS_FR`). Pass ``None`` for no translation.
        caption_text: Caption shown below the table.

    Returns:
        A :class:`~pandas.io.formats.style.Styler` ready for ``display()``.

    Raises:
        ValueError: If ``training_load`` contains no data.

    """
    if not training_load.dates:
        raise ValueError("TrainingLoad must contain at least one day of data.")

    rows = []
    for i, date in enumerate(training_load.dates):
        form = float(training_load.form[i])
        rows.append(
            {
                "date": date,
                "trimp": float(training_load.trimp[i]),
                "atl": float(training_load.atl[i]),
                "ctl": float(training_load.ctl[i]),
                "tsb": float(training_load.tsb[i]),
                "form_pct": form,
                "tsb_zone": form_zone(form),
            }
        )

    df = pd.DataFrame(rows)

    fmt: dict = {
        "trimp": fmt_float(1),
        "atl": fmt_float(2),
        "ctl": fmt_float(2),
        "tsb": fmt_float(2),
        "form_pct": fmt_float(0),
    }

    styler = df.style.format(fmt, na_rep="n/a")
    styler = gradient_good(styler, ["ctl"], vmin=0)
    styler = gradient_bad(styler, ["atl"], vmin=0)
    styler = highlight_category(styler, "tsb_zone", _TSB_ZONE_COLORS)
    styler = apply_labels(styler, labels)

    return caption(styler, caption_text)


def summary_training_load(training_load: TrainingLoad) -> dict:
    """Return a scalar summary of the latest training load state.

    Same as :meth:`TrainingLoad.summary
    <cardiolab.analytics.training_load.TrainingLoad.summary>`, which does not
    need pandas.

    Args:
        training_load: A populated
            :class:`~cardiolab.analytics.training_load.TrainingLoad` instance.

    Returns:
        A dict with keys ``atl``, ``ctl``, ``tsb``, ``form_pct``,
        ``load_ratio``, ``tsb_zone`` and ``ctl_trend``.

    Raises:
        ValueError: If ``training_load`` contains no data.

    """
    return training_load.summary()
