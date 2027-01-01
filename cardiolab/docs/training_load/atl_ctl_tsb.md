# ATL / CTL / TSB — Training Load Model

## Purpose

The ATL/CTL/TSB model quantifies three interdependent physiological states:

| Metric | Full name | Represents | Tau |
|--------|-----------|------------|-----|
| **ATL** | Acute Training Load | Short-term fatigue | 7 days |
| **CTL** | Chronic Training Load | Long-term fitness | 42 days |
| **TSB** | Training Stress Balance | Current form = CTL − ATL | — |

The model was introduced by Banister et al. (1975, 1991) and refined by
Morton et al. (1990) under the name "impulse-response model".  
It is widely used in endurance sports (cycling, running, triathlon) to plan
training blocks and predict performance readiness.

---

## The TRIMP — Training Impulse

TRIMP is the daily load unit. It translates a training session into a single
dimensionless number that feeds ATL and CTL. cardiolab offers three methods —
**use one method consistently for a given athlete**: their scales differ, and
ATL / CTL built from a mix of them are meaningless (see
[Which method?](#which-method)).

### HRV-based TRIMP (primary method in cardiolab)

```
TRIMP = duration_min × (1 − readiness / 100)
```

| Variable | Source | Meaning |
|----------|--------|---------|
| `duration_min` | `training_sessions.duration_min` | Workout duration in minutes |
| `readiness` | HRV protocol score (0–100) | Athlete's recovery state that day |

**Interpretation of the formula:**

- If `readiness = 100` (fully recovered) → `TRIMP = 0`: same effort, minimal
  physiological cost.
- If `readiness = 0` (severely stressed) → `TRIMP = duration_min`: maximum cost.
- A 60-minute run with readiness 70 → `TRIMP = 60 × 0.30 = 18`.
- The same 60-minute run with readiness 30 → `TRIMP = 60 × 0.70 = 42`.

This approach captures the insight that the same external load has a very
different physiological impact depending on the athlete's recovery state.
It is **cardiolab's heuristic**, not a published method: it weighs the session
by the morning state, not by the intensity of the effort itself. Published
individualised loads (e.g. the iTRIMP of Manzi et al. 2009) weigh the effort
heart rate instead — see Banister below.

### Banister TRIMP (heart rate of the session)

When an HR sensor provides effort heart rate but no HRV readiness is available:

```
TRIMP = duration_min × HRR_ratio × e^(b × HRR_ratio)
```

Where:
- `HRR_ratio = (HR_mean − HR_rest) / (HR_max − HR_rest)` — heart rate reserve fraction
- `b = 1.92` for men, `1.67` for women (sex-specific weighting from Banister 1991)

> Reference: Banister EW. (1991). *Modeling elite athletic performance.*  
> In: Green HJ, McDougal JD, Wenger HA (Eds.), Physiological Testing of the
> High-Performance Athlete. Champaign: Human Kinetics, pp. 403–424.

### Session RPE (all sports, no heart rate) — added in v0.5.0

```
load = duration_min × RPE
```

The athlete rates the **whole session** about 30 minutes after it ends, on the
CR-10 scale (Foster et al. 2001):

| RPE | Effort |
|-----|--------|
| 0 | Rest |
| 1 | Very, very easy |
| 2 | Easy |
| 3 | Moderate |
| 4 | Somewhat hard |
| 5–6 | Hard |
| 7–9 | Very hard |
| 10 | Maximal |

#### Rating guide — equivalents in running and cycling

Session RPE relates to the ventilatory thresholds: a session rated **4 or less**
is mostly below the first threshold (VT1), **5–6** between VT1 and VT2, **7 or
more** above VT2 (Seiler & Kjerland 2006, as used by Pind et al. 2021). The
grouping of usual training zones below is cardiolab's, built on these bounds:

| RPE | Running | Cycling (Coggan power zones / HR zones) | Physiology |
|-----|---------|------------------------------------------|------------|
| 1–2 | Recovery jog | Z1 active recovery (< 55 % FTP) | well below VT1 |
| **2–4** | **Easy run (« endurance fondamentale »)**, long run | **Z2 endurance** (56–75 % FTP) | **below VT1** |
| 5 | Marathon pace, tempo | Z3 tempo (76–90 % FTP) | between VT1 and VT2 |
| 6–7 | Half-marathon / 10 km pace, threshold | Z4 threshold (91–105 % FTP) | around VT2 |
| 7–9 | VO2max intervals (30/30, 400 m, 1 000 m) | Z5 VO2max (106–120 % FTP), Z6 | above VT2 |
| 9–10 | All-out race, short competition | Sprints, Z7 | maximal |

How to rate:

1. **Rate the whole session**, not its hardest part: 5 × 3 min in Z5 with 20 min of
   warm-up and cool-down is usually 6–7, not 9.
2. **Duration counts in the perceived effort**: a 4-hour Z2 ride may be a 4 rather
   than a 3 — accepted by the method, which rates the overall difficulty.
3. **Rate about 30 minutes after the end**, not during or right after the effort.

A 60-minute session rated 5 gives 300 arbitrary units (AU). `trimp_session_rpe()`
validates the RPE (whole number 0–10); `save_training_session(..., rpe=)` stores
it (column `rpe`, migration V006).

> Reference: Foster C, Florhaug JA, Franklin J, et al. (2001). A new approach to
> monitoring exercise training. *J Strength Cond Res*, 15(1), 109–115.
>
> Seiler KS, Kjerland GØ (2006). Quantifying training intensity distribution in
> elite endurance athletes: is there evidence for an "optimal" distribution?
> *Scand J Med Sci Sports*, 16(1), 49–56.
>
> Pind R, Hofmann P, Mäestu E, et al. (2021). Increases in RPE rating predict
> fatigue accumulation without changes in heart rate zone distribution after
> 4-week low-intensity high-volume training period in high-level rowers.
> *Front Physiol*, 12, 735565.

### Which method?

| | HRV-based | Banister | Session RPE |
|---|---|---|---|
| Formula | duration × (1 − readiness / 100) | duration × HRR × e^(b × HRR) | duration × RPE (0–10) |
| Needs | Morning HRV measurement | Effort heart rate, HR max, HR rest | The athlete's rating after the session |
| Sports | All | Endurance (steady efforts) | **All** — strength, intervals, team sports |
| Weighs | The athlete's state that morning | The intensity of the effort | The perceived intensity of the effort |
| 60 min session | 0 – 60 | ≈ 50 – 200 | 0 – 600 AU |
| Limits | Ignores the intensity of the session; cardiolab heuristic | Underestimates strength work and short intervals (HR lags behind) | Subjective; needs a rating every session |
| Evidence | — | Banister 1991 | Foster et al. 2001 — widely validated across sports |

Choose the method from the data the athlete will provide **every session**, and
keep it: changing method changes the scale of ATL / CTL / TSB.

### One method per athlete — `user_profiles.load_method`

The method is a setting of the athlete's profile (since v0.5.0), like the main
protocol, and is applied to **every** session:

| `load_method` | Minimum data per session | Other data | Without them |
|---------------|--------------------------|------------|--------------|
| `hrv` (default for existing profiles) | duration | the morning measurement of the same day (score de forme of the main protocol) | load pending |
| `banister` | duration + mean heart rate of the session | profile: maximal HR, resting HR (sex: male coefficient if missing) | load pending |
| `rpe` | duration + perceived effort 0–10, rated about 30 min after the session | — | load pending |

```python
from cardiolab.analytics.training_load import session_load, LOAD_METHOD_REQUIREMENTS

session_load("rpe", 60, rpe=5)                                   # 300.0
session_load("banister", 52, hr_mean=125, hr_max=185, hr_rest=50)
session_load("hrv", 60, readiness=None)                          # None — pending
```

A session missing the data of its method is **pending** (`None`): its load is
never computed with another method. Pending sessions count as no load in
ATL / CTL until the data arrives (e.g. the RPE is entered later).

**What is missing, and how the load was obtained** (since v0.17.0), with the same
parameters as `session_load`:

```python
from cardiolab import explain_session_load, missing_load_data

missing_load_data("banister", 52, hr_max=185)        # ['hr_mean', 'hr_rest']

e = explain_session_load("banister", 52, hr_mean=125, hr_max=185, hr_rest=56, sex="female")
e.load                # 67.95 — same value as session_load
e.hr_reserve_share    # 0.535 — 53 % of the heart rate reserve
e.sex_coefficient     # 1.67
e.to_dict()           # JSON-serialisable
```

| Method | Possible codes | Intermediate values |
|---|---|---|
| `hrv` | `duration_min`, `readiness` | `load_factor` = 1 − readiness / 100 |
| `banister` | `duration_min`, `hr_mean`, `hr_max`, `hr_rest` | `hr_reserve_share` (0–1), `sex_coefficient`, `sex_assumed` (no sex given: male coefficient) |
| `rpe` | `duration_min`, `rpe` | — |

- `None`, `nan` and infinite values are missing data, and so is a duration of 0 or less.
- An out-of-range value (readiness of 120, RPE of 11, unknown sex) is not missing: it raises
  `ValueError`.
- The explanation uses the values it is given. If the profile or the readiness of the day has
  changed since, its load may differ from the stored one.

**Changing method** changes the scale: `recompute_training_loads()` (v0.17.0, see
[reprocessing](../database/reprocessing.md)) recomputes every stored load with the profile's
method, and so does `reprocess_sessions()`. A session without the data of the new
method becomes **pending**: its stored load is cleared, never kept from the former
method (changed in v0.5.0 — it was kept, which mixed two scales). The heart rate (`hr_mean`) and the RPE
of each session are stored (migration V006) so that the loads can always be
recomputed.

**Pros and cons, for the athlete:**

| Method | For | Against |
|--------|-----|---------|
| Score de forme of the day (`hrv`) | Nothing to enter after the session; uses the morning measurement already taken | Ignores how hard the session was; load and recovery come from the same measurement, so the fatigue curves add little to the score; cardiolab heuristic |
| Session heart rate (`banister`) | Objective; read automatically from `.fit` files; classic endurance reference | Needs a heart-rate sensor and the profile's maximal and resting HR; underestimates strength work, short intervals and team sports |
| Perceived effort (`rpe`) | Every sport, no sensor; the most widely validated method; measures the effort independently of the morning measurement | A rating to give after every session; subjective (learn the 0–10 scale) |

---

## Protocol consistency rule

**The readiness score feeding TRIMP must come from a single, stable protocol.**

| Rule | Reason |
|------|--------|
| Choose `"resting"` **or** `"orthostatic"` at setup | Each protocol builds a personal baseline (rolling mean ± SD of RMSSD). Mixing two baselines pollutes the distribution and produces wrong readiness scores. |
| Never cross-use the two protocols | A resting RMSSD of 52 ms is not comparable to an orthostatic supine RMSSD of 52 ms without re-normalisation. |
| Switching protocol resets the readiness series | Historical TRIMP values remain valid; new values start a fresh baseline. |

When `"orthostatic"` is the primary protocol, the **supine phase**
(not the ΔHR orthostatic score) is used as the readiness input; its score de
forme is stored with the session (`readiness_score`, migration V006 — v0.5.0)
and read back by `load_readiness_for_date(..., baseline=None, ...)`. The supine
phase is physiologically equivalent to a resting measurement and preserves
day-to-day variability. The orthostatic score (ΔHR) is stable in healthy
athletes and is a poor fatigue indicator.

---

## ATL — Acute Training Load (7-day EMA)

```
ATL(t) = TRIMP(t) × k_a  +  ATL(t-1) × (1 − k_a)
```

```
k_a = 1 − e^(−1/τ_a)    with  τ_a = 7
```

`k_a ≈ 0.1331` — each day contributes ~13 % of the new value;
the previous ATL carries ~87 %.

ATL rises quickly after intense training blocks and decays fast during rest.
It represents short-term fatigue accumulated over the past ~7 days.

**Initial condition:** `ATL(0) = 0` (or the last known value when resuming
from a saved state).

---

## CTL — Chronic Training Load (42-day EMA)

```
CTL(t) = TRIMP(t) × k_c  +  CTL(t-1) × (1 − k_c)
```

```
k_c = 1 − e^(−1/τ_c)    with  τ_c = 42
```

`k_c ≈ 0.0235` — the 42-day filter responds slowly to day-to-day changes.

CTL rises over training blocks lasting weeks or months and decays slowly during
detraining. It represents the accumulated fitness (aerobic capacity, structural
adaptations) built by consistent training.

**Important:** CTL does not become meaningful until ~6 weeks of data (one time
constant). Interpret CTL values from a short history with caution.

---

## TSB — Training Stress Balance

```
TSB(t) = CTL(t) − ATL(t)
```

TSB is the difference between fitness and fatigue on any given day.

TSB is in the **unit of the load**: about ±20 with the HRV method, ±200 with
session RPE. It cannot be read against fixed thresholds.

### Relative form and zones (changed in v0.5.0)

```
form (%) = TSB / CTL × 100 = (1 − ATL / CTL) × 100
```

The form compares today's fatigue with the fitness built up over the previous
weeks: the same reading whatever the load method (×10 loads give the same form).
Zones (`FORM_ZONES`, `form_zone()`):

| Form | ATL / CTL | Zone | Reading |
|------|-----------|------|---------|
| > +20 % | < 0.8 | Fresh / detraining | Load well below the usual level — tapering, or detraining if it lasts |
| +5 to +20 % | 0.8 – 0.95 | Optimal | Rested while keeping the usual load — ready for a competition or a test |
| −30 to +5 % | 0.95 – 1.3 | Neutral | Load in line with the usual level |
| −50 to −30 % | 1.3 – 1.5 | Accumulated fatigue | Load rising fast compared with the usual level |
| < −50 % | ≥ 1.5 | Overload | Load spike — e.g. a very long session after a light period |

The bounds come from the **acute:chronic workload ratio** (ACWR = ATL / CTL):
Gabbett (2016) calls 0.8–1.3 the training « sweet spot » and ≥ 1.5 the « danger
zone », from session-RPE and distance data in team sports and cricket; Williams et
al. (2017) proposed computing it with exponentially weighted averages, as ATL and
CTL are here. The +5 % split on the fresh side is cardiolab's. **These thresholds
are debated** — Impellizzeri et al. (2020) question the ACWR's construction and
its link with injuries: read the zones as markers of a rapid change of load, not
as injury predictions.

**First 42 days**: no form and no zone (`nan` / `None`) — CTL, a 42-day average
starting from 0, is still building up: dividing by it gives meaningless values
(−300 %, « overload » from the second session).

**On the charts** (`plot_atl_ctl_tsb()`, `plot_tsb_zones()`): ATL and CTL are drawn
from the first session, the form only from day 42. The days without form are
**shaded grey** and labelled « Fitness building up (first 42 days) », so that the
shorter form curve is not mistaken for missing data. With less than 42 days of
history, the whole panel is shaded with « Form zones after 42 days of history ».
A period cropped after day 42 (`between()`) has no shading.

**Compute on the whole history, then crop**: `TrainingLoad.from_sessions(all)`
then `.between(start, end)`. Filtering the sessions first restarts ATL and CTL at
0 at the start of the period, and the first weeks look like an overload.

> Changed in v0.5.0: zones were read on TSB against +25 / +5 / −10 / −30
> (Coggan's power-based TSS scale); with session RPE (≈ ×10) nearly every
> training day fell in « Overload ». The earlier note that these zones were
> « validated for HRV-based load » (Plews et al. 2013) had no support.

---

## Rest days

On days with no training session, `TRIMP = 0`.

The EMA formulas still apply:

```
ATL(t) = 0 × k_a + ATL(t-1) × (1 − k_a)  =  ATL(t-1) × (1 − k_a)
CTL(t) = CTL(t-1) × (1 − k_c)
```

Because `τ_a < τ_c`, ATL decays **faster** than CTL during rest. TSB therefore
rises automatically on recovery days — which is the intended physiological
interpretation (fatigue clears faster than fitness is lost).

The TRIMP time series must be **dense** (one value per day, even if zero) for
the EMA to be correct. Gaps in the series must be filled with zeros before
computing ATL and CTL.

---

By default the series stops at the **last session**. To know the state today, after a few
days of rest, extend it with `until` (v0.17.0):

```python
tl = TrainingLoad.from_sessions(sessions, until="2026-12-31")
tl.between(end="2026-12-31").summary()
# {"atl": 25.5, "ctl": 32.5, "tsb": 7.0, "form_pct": 21.5, "load_ratio": 0.78,
#  "tsb_zone": "fresh_detraining", "ctl_trend": "stable"}
```

`until` never shortens the series; `between(end=…)` leaves out the sessions dated after the day.

**Trend of CTL** (`ctl_trend`): change over 7 days, `increasing` or `decreasing` beyond ±2 %
(`CTL_TREND_PCT`), otherwise `stable`. This threshold is a cardiolab choice, not a published
value. Before v0.17.0 it was ±1 point, which read differently for each load method: the same
week could be « stable » with `hrv` and « increasing » with `rpe`.

---

## Totals and weekly load

Added in v0.17.0.

```python
from cardiolab import load_totals, weekly_load

load_totals(sessions, "2026-12-31")            # the 7 days ending on 31 December
# LoadTotals(load=212.0, duration_min=245.0, sessions=5, pending=1)

for week in weekly_load(sessions, "2026-12-01", "2026-12-31"):
    print(week.week_start, week.total.load, week.by_sport)
```

- Weeks are whole, **Monday to Sunday**; a week without a session is present, at 0.
- A **pending** session counts in the duration and the number of sessions, not in the load.
- A session without a sport is under `other`.

---

## Effect of a session

Added in v0.17.0. What a session changes on its day, without it and with it:

```python
from cardiolab import session_effect

effect = session_effect(sessions, activity_id)   # whole history of the athlete
effect.before.atl, effect.after.atl              # 16.5 → 25.5 (load 68)
effect.before.form_pct, effect.after.form_pct    # 47 % → 21 %
effect.to_dict()                                 # JSON-serialisable, no nan
```

- Both states are those of the **same day**. Comparing with the day before would mix the
  session with the daily decay and with the other sessions of the day.
- Without the session = its load set to 0. Two sessions on the same day each have their own
  effect.
- A **pending** session gives `None`: its effect is not known. An unknown one raises
  `ValueError`.
- During the first 42 days, or when CTL is 0, `form_pct` and `zone` are `None`.
- Values are not rounded.

---

## Full computation flow

```
1. Load training sessions from DB → list[dict] (sorted by date ASC)
2. Build a daily TRIMP series:
   - Fill gaps between first and last session with TRIMP = 0
   - Replace NULL trimp with 0 (session logged but readiness not yet available)
3. Compute ATL:   ATL[0] = 0; ATL[i] = TRIMP[i] * k_a + ATL[i-1] * (1 - k_a)
4. Compute CTL:   CTL[0] = 0; CTL[i] = TRIMP[i] * k_c + CTL[i-1] * (1 - k_c)
5. Compute TSB:   TSB[i] = CTL[i] - ATL[i]
6. Return DataFrame: date | trimp | atl | ctl | tsb
```

The `TrainingLoad` class (v0.2.0 — Phase 3) encapsulates steps 2–6.

---

## Numerical example

Starting from zero, training daily with TRIMP = 40 for 14 days:

| Day | TRIMP | ATL | CTL | TSB |
|-----|-------|-----|-----|-----|
| 1 | 40 | 5.3 | 0.9 | −4.4 |
| 7 | 40 | 24.9 | 6.1 | −18.8 |
| 14 | 40 | 33.4 | 11.7 | −21.7 |

Then 7 rest days (TRIMP = 0):

| Day | TRIMP | ATL | CTL | TSB |
|-----|-------|-----|-----|-----|
| 15 | 0 | 29.0 | 11.5 | −17.5 |
| 18 | 0 | 19.0 | 11.0 | −8.0 |
| 21 | 0 | 12.4 | 10.6 | −1.8 |

After 7 rest days, ATL drops by ~63 % while CTL drops by only ~15 % —
TSB moves from −21.7 to −1.8, approaching the optimal zone.

---

## Data requirements

| Requirement | Minimum | Recommended |
|-------------|---------|-------------|
| History to interpret ATL | 2 weeks | 4 weeks |
| History to interpret CTL | 6 weeks | 3 months |
| History for TSB planning | 2 months | 6 months |
| Session frequency | ≥ 3 sessions/week | Daily logging |

---

## References

- Banister EW et al. (1975). A systems model of training for athletic performance.  
  *Aust J Sports Med*, 7, 57–61.
- Banister EW. (1991). Modeling elite athletic performance. In: *Physiological
  Testing of the High-Performance Athlete*. Human Kinetics, pp. 403–424.
- Morton RH et al. (1990). Modeling human performance in running.  
  *J Appl Physiol*, 69(3), 1171–1177.
- Manzi V et al. (2009). Dose–response relationship of autonomic nervous system
  responses to individualized training impulse in marathon runners.
  *J Strength Cond Res*, 23(9), 2722–2729.
- Plews DJ et al. (2012). Heart rate variability in elite triathletes, is variation
  in variability the key to effective training? A case comparison.
  *Eur J Appl Physiol*, 112(11), 3729–3741.
- Foster C et al. (2001). A new approach to monitoring exercise training.
  *J Strength Cond Res*, 15(1), 109–115.
- Coggan A. (2003). *Training and racing using a power meter* (internal
  TrainingPeaks document — widely cited in endurance sport literature).
- Gabbett TJ (2016). The training—injury prevention paradox: should athletes be
  training smarter and harder? *Br J Sports Med*, 50(5), 273–280.
- Williams S, West S, Cross MJ, Stokes KA (2017). Better way to determine the
  acute:chronic workload ratio? *Br J Sports Med*, 51(3), 209–210.
- Impellizzeri FM, Tenan MS, Kempton T, Novak A, Coutts AJ (2020). Acute:chronic
  workload ratio: conceptual issues and fundamental pitfalls. *Int J Sports Physiol
  Perform*, 15(6), 907–913.
