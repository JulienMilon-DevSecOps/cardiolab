# Training adaptation monitoring — 7-day lnRMSSD (Plews)

Added in v0.5.0. Module: `cardiolab.analytics.monitoring`.

A single morning RMSSD is noisy: it moves from one day to the next with sleep,
hydration, stress or the measurement itself. Plews, Buchheit and colleagues
showed that training adaptation is better read from the **7-day rolling mean of
lnRMSSD**, its **day-to-day variability** (coefficient of variation, CV) and the
athlete's **smallest worthwhile change** (SWC).

```python
from cardiolab.analytics import Baseline, monitoring_series, swc_band

baseline = Baseline.from_features(history)       # poor-quality sessions left out
points = monitoring_series(baseline)
points[-1].mean_7d, points[-1].cv_7d, points[-1].state
# (4.18, 2.4, 'normal')
```

---

## Definitions

| Quantity | Definition |
|----------|------------|
| Daily value | lnRMSSD of each measurement day (mean if several sessions that day). `poor` sessions excluded |
| 7-day mean | Mean of the daily values over the calendar days `(d − 7, d]` — at least **3** measurements, otherwise `nan` |
| 7-day CV | SD / mean × 100 of the same daily values (%) |
| Baseline | Daily values of the **28 days preceding the 7-day window** — `(d − 35, d − 7]`, at least 6 measurements. With less history, every day before the window is used |
| SWC | **0.5 × SD** of the baseline (Buchheit 2014) |
| SWC band | Baseline mean ± SWC — the athlete's normal range |
| Elevated CV | 7-day CV above the mean + 1 SD of the 7-day CVs of the same baseline days (cardiolab's operational threshold) |

**The evaluated week is not part of its own reference**: a decline in progress
does not drag the band down with it. States appear after about 13 days of daily
measurements (6 baseline days + a 7-day window).

Windows are counted in **calendar days**, not in sessions: a missing day does not
stretch the window. Three measurements a week are enough for a valid 7-day mean
(Plews et al. 2014: the agreement with a full week plateaus after 3–4 randomly
chosen measurements; they recommend at least 3 valid measurements a week).

---

## Personal norm — `Baseline`

`Baseline` also gives the athlete's usual values over the last `window` sessions, `poor`
ones left out:

```python
baseline = Baseline(history=history, window=28)   # history in chronological order

baseline.mean_rmssd(), baseline.std_rmssd()       # ms
baseline.mean_ln_rmssd()                          # mean of the logarithms
baseline.mean_hr()                                # bpm
len(baseline.recent)                              # sessions actually used
baseline.recent[0].date, baseline.recent[-1].date # period they cover
```

`recent`, `std_rmssd()` and `mean_ln_rmssd()` were added in v0.16.0. `std_rmssd()` is `None`
with fewer than 2 sessions; both methods ignore a zero or missing RMSSD.

**Not the reference of the readiness score.** The two answer different questions and may
differ slightly:

| | Personal norm (`Baseline`) | Reference of the readiness score |
|---|---|---|
| Window | last `window` **sessions**, today's included if it is in the history | the 28 **days** before the session |
| After a break | reaches further back in time | fewer values, neutral (50) below 6 days |
| Several sessions a day | each one counts | averaged into one daily value (lnRMSSD, HR) |

---

## Interpreting the state

| 7-day mean | 7-day CV | State | Reading |
|------------|----------|-------|---------|
| Above the SWC band | — | `coping` | Parasympathetic activity rises: the athlete absorbs the training load well |
| Inside the band | — | `normal` | Usual fluctuation — nothing to read into day-to-day changes |
| Below the band | Normal | `maladaptation` | HRV drops steadily: accumulated fatigue, illness, life stress — lighten the load and watch the next days |
| Below the band | Elevated | `overreaching_risk` | HRV drops **and** becomes unstable: the pattern Plews et al. (2012) observed before non-functional overreaching — reduce the load |

This is a simplified version of the decision grid of Buchheit (2014). Read it
with context:

- **A rise is not always good news.** In very high-volume phases, some
  athletes show *parasympathetic saturation*: lnRMSSD rises while performance
  drops (Plews et al. 2013). If `coping` comes with fatigue and poor
  performance, trust the athlete.
- **Look at the trend over one to three weeks**, not at a single day's state.
- **Measure in the same conditions** every morning (position, time, duration);
  the orthostatic test supine phase and a resting measure are not interchangeable.

---

## In the readiness score

`readiness_score_multi()` (changed in v0.5.0) scores each component against the
athlete's own history:

| Component | Weight | Score |
|-----------|--------|-------|
| **lnRMSSD of the day** | 45 % | Today's lnRMSSD against the daily values of the previous 28 days (`ln_rmssd_day_score()`), higher is better |
| **Resting HR** | 25 % | Today's mean HR against the daily values of the previous 28 days (`resting_hr_score()`), **lower is better** |
| **Trend of the week** | 20 % | 7-day mean versus the previous week, in SWC units (`ln_rmssd_trend_score()`) |
| **DFA α1** | 10 % | Today's α1 against the previous 28 days (`dfa_alpha1_score()`), **lower is better** |

### Day components — individual reference band

Comparing the day's value with the athlete's usual range is the basis of
HRV-guided training — with HF power in Kiviniemi et al. (2007), with lnRMSSD in
later work (Plews et al. 2013):

```
score = 50 ± 50 × tanh(Δ / (2 × SD))      Δ = today − mean of the previous 28 days
```

| Deviation from the usual level | Score (higher is better) |
|--------------------------------|--------------------------|
| 0 | 50 |
| ±½ SD (±1 SWC) | 62 / 38 |
| ±1 SD | 73 / 27 |
| ±2 SD | 88 / 12 |

The deviation is measured in units of **the athlete's own variability**: the same
change in ms means more for a very stable athlete than for a naturally variable
one. The SD has a floor — 0.05 for lnRMSSD (≈ 5 % of RMSSD), 1.5 bpm for HR — so
that a few nearly identical previous values cannot turn a small change into an
extreme score. Neutral (50) with fewer than 6 previous measurement days; undated
sessions use the last 28 sessions.

**Resting HR — lower is better.** Same scale as lnRMSSD, mirrored: +1 SD of the
athlete's usual HR → 27, −1 SD → 73. An HR above the usual level points to
incomplete recovery (Buchheit 2014); +3 bpm weighs more for an athlete whose HR
varies by ±1 bpm than for one whose HR varies by ±4 bpm.

**DFA α1 — lower is better.** Vagal activity lowers the short-term exponent and
sympathetic activity raises it (Castiglioni et al. 2011): an α1 above the usual
level points to a less vagal state. Evidence for resting α1 as a recovery marker
is limited, hence its 10 % weight.

### Trend of the week

```
x = (7-day mean today − 7-day mean one week earlier) / SWC
trend = 50                                  if |x| ≤ 1  (normal fluctuation)
        50 ± 50 × tanh(|x| − 1)             otherwise   (+ for a rise, − for a decline)
```

| Change of the 7-day mean | Trend component |
|--------------------------|-----------------|
| within ±1 SWC | 50 |
| +2 SWC | ≈ 88 |
| −2 SWC | ≈ 12 |
| ±3 SWC | ≈ 98 / 2 |

Neutral (50) with less than 14 days since the first measurement, or when either
week has fewer than 3 measurements.

### Detail of the score — `readiness_components()`

Added in v0.16.0. The four components and their total, from the same calculation as
`readiness_score_multi()`:

```python
from cardiolab import READINESS_WEIGHTS, readiness_components

detail = readiness_components(today, baseline)
detail.ln_rmssd, detail.resting_hr, detail.trend, detail.dfa_alpha1   # 0–100 each
detail.score                 # the readiness score
detail.to_dict()             # JSON-serialisable
READINESS_WEIGHTS            # {'ln_rmssd': 0.45, 'resting_hr': 0.25, 'trend': 0.2, 'dfa_alpha1': 0.1}
```

- Each value is a **score**, not a measurement: `resting_hr=73` is a heart rate lower than
  usual, not 73 bpm.
- 50 means « as usual » **or** « not enough history »: the result does not tell which.
- `baseline` may hold the full history: sessions after the day of `today` have no effect.
- For an orthostatic test, pass the supine phase and the baseline of the supine phases.
- Nothing is stored: the components are computed again from the stored metrics.

### Zones of the score — `readiness_zone()`

```python
from cardiolab import READINESS_ZONES, readiness_zone

readiness_zone(58.0)   # 'good_recovery'
readiness_zone(None)   # None — also for nan
```

| Score | Zone |
|-------|------|
| ≥ 65 | `excellent_recovery` |
| 55 to 65 | `good_recovery` |
| 45 to 55 | `normal` |
| 35 to 45 | `light_fatigue` |
| < 35 | `high_fatigue` |

- Lower bounds are **inclusive**, and the zone is that of the **exact** score: 64.9 is
  `good_recovery` even where it is displayed as 65. An interface should show the
  returned code, not work it out again from the rounded score.
- The zones are centred on 50, the usual state. They apply to the resting score and to the
  `readiness_score` of the orthostatic test, not to the other protocol scores, which rate
  a result against absolute thresholds.
- The bounds are cardiolab's: no study validates a cut-off for this score.
- Display names: `labels["readiness_label_<zone>"]` in `LABELS_EN` and `LABELS_FR`.

### Early days

Components without enough history stay at 50 and their weight is **not
redistributed**: during the first two weeks the score moves within a narrower
range, then uses the full scale. Every day component needs 6 previous
measurement days, the trend about 14 days: **the first ~6 scores are 50**.

### What changed in v0.5.0

| | Before | From v0.5.0 |
|---|---|---|
| RMSSD | 35 %, ratio to the median of the last 7 sessions | 45 %, lnRMSSD against the previous 28 days, in SD units |
| Resting HR | 20 %, fixed 10 bpm scale vs the mean of the last 7 sessions | 25 %, against the previous 28 days, in SD units |
| Trend | 20 %, today's RMSSD vs the same median (no trend measured) | 20 %, 7-day mean vs previous week in SWC units |
| DFA α1 | 25 %, fixed 0.75 threshold, higher is better | 10 %, against the previous 28 days, lower is better |

### Non-linear score — `readiness_score_nonlinear()`

Not the stored score de forme: an alternative view, also against the athlete's
previous 28 days — **DFA α1** 50 % (lower is better) and **SD1/SD2** 50 % (higher
is better; a marker of autonomic balance correlated with LF/HF — Shaffer &
Ginsberg 2017). Changed in v0.5.0: it also counted SD1 (35 %), which is RMSSD / √2
— the RMSSD signal a second time — and scored SD1/SD2 on a fixed scale.
`readiness_score_composite()` averages it with `readiness_score_multi()`.

**Readiness values change**: reprocess the history (`reprocess_sessions()`, see
[reprocessing](../database/reprocessing.md)). The weights remain cardiolab's
heuristic — no study validates a precise weighting of these markers.

---

## Chart and table

```python
from cardiolab.visualization import plot_ln_rmssd_monitoring
from cardiolab.reporting import table_weekly_monitoring
from cardiolab.labels import LABELS_FR

plot_ln_rmssd_monitoring(baseline, labels=LABELS_FR)
table_weekly_monitoring(baseline, labels=LABELS_FR)
```

- **Chart** — grey dots: daily lnRMSSD; blue line: 7-day mean, its markers
  coloured by state (green coping, blue normal, orange maladaptation, red
  overreaching risk); green band: SWC band; orange dashed line (right axis):
  7-day CV.
- **Weekly table** — one row per ISO week with the values of its last
  measurement day: measurements, 7-day mean, CV, SWC band, state (coloured).

---

## API

| Function | Returns |
|----------|---------|
| `daily_ln_rmssd(baseline)` | `[(day, ln_rmssd), …]` |
| `rolling_ln_rmssd(baseline, window=7)` | `[(iso_date, mean), …]` per measurement day |
| `rolling_cv(baseline, window=7)` | `[(iso_date, cv_percent), …]` |
| `swc_band(baseline, factor=0.5, baseline_days=28, at=None)` | `SWCBand(mean, swc, low, high, n)` or `None` |
| `interpret_trend_state(mean_7d, band, cv_7d, cv_threshold)` | `"coping"`, `"normal"`, `"maladaptation"`, `"overreaching_risk"` or `None` |
| `monitoring_series(baseline)` | `[MonitoringPoint, …]` — everything above, per day |
| `ln_rmssd_trend_score(current, baseline)` | Trend component [0–100] |
| `ln_rmssd_day_score`, `resting_hr_score`, `dfa_alpha1_score`, `sd_ratio_score` | Day components [0–100], each against the previous 28 days |

`baseline` is a `Baseline` (its `sessions`: `poor` quality excluded) or a list of
`HRVFeatures`. Computed on the fly — no database change.

---

## References

Plews, D. J., Laursen, P. B., Kilding, A. E., & Buchheit, M. (2012). Heart rate
variability in elite triathletes, is variation in variability the key to effective
training? A case comparison. *European Journal of Applied Physiology*, 112(11),
3729–3741.

Plews, D. J., Laursen, P. B., Stanley, J., Kilding, A. E., & Buchheit, M. (2013).
Training adaptation and heart rate variability in elite endurance athletes:
opening the door to effective monitoring. *Sports Medicine*, 43(9), 773–781.

Plews, D. J., Laursen, P. B., Le Meur, Y., Hausswirth, C., Kilding, A. E., &
Buchheit, M. (2014). Monitoring training with heart-rate variability: how much
compliance is needed for valid assessment? *International Journal of Sports
Physiology and Performance*, 9(5), 783–790.

Buchheit, M. (2014). Monitoring training status with HR measures: do all roads
lead to Rome? *Frontiers in Physiology*, 5, 73.

Castiglioni, P., Parati, G., Di Rienzo, M., Carabalona, R., Cividjian, A., &
Quintin, L. (2011). Scale exponents of blood pressure and heart rate during
autonomic blockade as assessed by detrended fluctuation analysis. *The Journal of
Physiology*, 589(2), 355–369.

Shaffer, F., & Ginsberg, J. P. (2017). An overview of heart rate variability
metrics and norms. *Frontiers in Public Health*, 5, 258.

Kiviniemi, A. M., Hautala, A. J., Kinnunen, H., & Tulppo, M. P. (2007).
Endurance training guided individually by daily heart rate variability
measurements. *European Journal of Applied Physiology*, 101(6), 743–751.
