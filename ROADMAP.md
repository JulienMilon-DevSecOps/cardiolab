# cardiolab — Roadmap

Last updated: 2026-12-01 — released history is in [CHANGELOG.md](CHANGELOG.md).

Versions are ordered by **priority**: each one builds on the previous. A version only
starts once the previous one is tagged. Each item maps to one GitLab issue
(milestone = target version).

| Priority | Meaning |
|----------|---------|
| **P0** | In progress — blocks everything else |
| **P1** | Correctness of the numbers cardiolab produces, or a prerequisite for what follows |
| **P2** | New value for athletes, built on reliable P1 foundations |
| **P3** | Useful, but needs data volume or hardware not yet available |

## Guiding rules

* **Toolbox, not application** — workflows belong to the API / local scripts; cardiolab ships composable functions.
* **One schema change per version at most** — each one is a versioned SQL migration (`V00N__*.sql`).
* **A change that alters computed values is a minor version** (`0.x.0`), never a patch, and comes with a way to reprocess history from `hrv_raw_sessions`.
* Every implementation updates README + CHANGELOG + `cardiolab/docs/`.

## Overview

| Version | Priority | Theme | DB change | Changes computed values |
|---------|----------|-------|-----------|-------------------------|
| [v0.3.1](#v031--ci-pipeline-090-p0) | P0 | CI pipeline 0.9.0, TestPyPI pre-release — **released 2026-10-12** | — | No |
| [v0.3.2](#v032--fixes-and-hygiene-p1) | P1 | Readiness consistency fix, hygiene, entropy speed-up, sample datasets — **released 2026-10-13** | — | TRIMP only |
| [v0.3.3](#v033--generic-repository-p1) | P1 | Generic `HRVRepository` (prerequisite for new tables) — not published separately, **shipped in v0.3.4** | — | No |
| [v0.3.4](#v034--sports-p1) | P1 | Sports reference list, sport validated on save, sport read from `.fit` files — **released 2026-10-16** (includes v0.3.3) | — | No |
| [v0.4.0](#v040--signal-reliability-p1) | P1 | Artefact correction, spectral fixes, signal quality, reprocessing — **released 2026-10-18** | V005 | **Yes** |
| [v0.5.0](#v050--athlete-longitudinal-monitoring-p2) | P2 | 7-day lnRMSSD + CV + SWC, trend analysis, real trend component, effort-based load (session RPE), load method per athlete, calculation review — **ready 2026-10-19** | V006 | **Yes** (readiness trend) |
| [v0.6.0](#v060--exercise-protocols-p2) | P2 | DFA α1 thresholds (VT1/VT2), submaximal test, merging two FIT files, zones from HRmax — **ready 2026-11-09** (DFA thresholds not yet validated on a real test) | V007 | No (new protocols) |
| [v0.6.1](#v061--merging-fixes-p2) | P2 | Clock correction when merging two FIT files (MyWhoosh drift) — **ready 2026-11-12** | — | No |
| [v0.7.0](#v070--statistical-intelligence-p3) | P3 | Multivariate anomaly, statistical plots — **ready 2026-11-13** (not yet tried on a real history) | — | No |
| [v0.8.0](#v080--autonomic-function-tests-p3) | P3 | Ewing battery (E/I, Valsalva, 30:15) — **ready 2026-11-13** (age-corrected values for deep breathing only; not yet tried on a real test) | V008 | No (new protocol) |
| [v0.9.0](#v090--ppg--prv-p3) | P3 | PPG signals / pulse rate variability — **ready 2026-11-13** (checked on synthetic pulse waves; not yet compared with a chest strap) | — | No |
| [v0.10.0](#v0100--hrmax-field-test-p3) | P3 | HRmax field test, observed HRmax — **ready 2026-11-13** (checked on synthetic sessions; observed HRmax tried on the author's files; no real field test yet) | V009 | No (new protocol; HRmax-based values change only if the athlete adopts the measured HRmax) |
| [v0.11.0](#v0110--code-maintenance-p2) | P2 | Code maintenance: shared helpers, single schema (migrations only), repository split — **ready 2026-12-01** (no public API change) | — | No |
| [v0.12.0](#v0120--needs-of-the-api-p1) | P1 | Needs of cardioanalysis-api: delete one measurement, recognise a file and suggest its type, chart data without matplotlib — **ready 2026-12-17** (type suggestion checked on the sample recordings; no real FIT, coherence or Ewing file tried) | — | No |
| v0.12.1 | P2 | Bounded memory of the Lomb-Scargle spectrum and faster artefact detection (#74); nine more orthostatic sample recordings, a series over two weeks (#75) — **ready 2026-12-20** | — | No |
| v0.13.0 | P1 | Orthostatic test: sign of the HF response and end of the 60 % limit (#76); readiness of stored tests updated alone, for cardioanalysis-api (#77) — **ready 2026-12-20** | — | Yes — orthostatic sessions |
| v0.14.0 | P2 | FIT files read with fitdecode instead of fitparse, CRC checked (#78) — **ready 2026-12-21** (identical results on ten real files) | — | No |
| v0.14.1 | P1 | Absurd RR values dropped on reading, artefact correction without error (#79); Apple Health XML read with defusedxml (#80) — **ready 2026-12-21** | — | No |
| v0.15.0 | P1 | `inspect_recording(max_beats=…)`: a recording with too many beats is refused once read, before any analysis (#81) — **ready 2026-12-21** | — | No |
| v0.16.0 | P1 | Needs of cardioanalysis-api V-0.5.0: zones of the readiness score (#85), personal norm in `Baseline` (#86), components of the score (#87), matplotlib as an extra, `cardiolab[plots]` (#82), mandatory `user_id` to change or delete a session (#83) — **ready 2026-12-31** | — | No |
| v0.17.0 | P1 | Needs of cardioanalysis-api V-0.6.0: date, origin and start time of training sessions (#88), missing data and explanation of a load (#89), public recalculation of loads (#90), load up to a given day and per week (#91), effect of a session (#92) — **ready 2027-01-01** | V011 | No (loads of `nan` values only) |
| v0.17.1 | P3 | Code maintenance: training load module split, duplicates removed, examples and notebooks fixed (#93) — **ready 2027-01-01** | — | No |
| v0.17.2 | P1 | Duration of a `.fit` session without its pauses, before the release of cardioanalysis-api V-0.6.0 (#94) — **ready 2027-01-01** | — | No (sessions already saved keep their duration) |
| v0.17.3 | P1 | Mean heart rate and power of a `.fit` session weighted by time, before the release of cardioanalysis-api V-0.6.0 (#95) — **ready 2027-01-01** | — | No (sessions already saved keep their means) |

---

## v0.3.1 — CI pipeline 0.9.0 (P0)

Released 2026-10-12. No functional change.

* **CI — Pipeline 0.9.0 and publication 0.3.1rc1 → 0.3.1**: `ref: 0.9.0`, integration tests on a throwaway PostgreSQL, Trusted Publishing, `V-0.3.1-rc1` on TestPyPI then `V-0.3.1` on PyPI, revoke the old `PYPI_TOKEN`.

## v0.3.2 — Fixes and hygiene (P1)

Released 2026-10-13. No schema change. Only the TRIMP values change (bug fix).

* ✅ **Bug — `load_readiness_for_date` uses the legacy score**: it calls `readiness_score_oura` (RMSSD 70 % + HR 30 %), whereas the score stored and displayed for resting comes from `readiness_score_multi`, and orthostatic has a dedicated `orthostatic_readiness_score`. The TRIMP is therefore built from a different score than the one the athlete sees.
* **Hygiene — single source of version, dead code, test isolation**: ✅ `__version__` from `importlib.metadata`; ✅ the local Supabase auto-start in `conftest.py` is skipped in CI (`CI` set — same rule as `cardioanalysis-api`); ✅ `cardiolab/scripts/import_rr.py` removed (no entry point); examples read raw files with `parse_rr_file()`; broken `docs/sensors/polar.md` snippet fixed.
* ✅ **Performance — SampEn / ApEn with a KD-tree**: replace the O(N²) Python loops with `scipy.spatial.KDTree` (Chebyshev metric); identical results, speed-up for long recordings (drift, HRR).
* ✅ **Sample datasets — `cardiolab.datasets`**: the author's real recordings (6 resting, 1 orthostatic) as raw `.txt` + manifest, loadable after `pip install` with `list_samples()` / `load_sample()`; former JSON files and `exports/` removed (they were shipped in the wheel but unreachable).

## v0.3.3 — Generic repository (P1)

Prepared 2026-10-13, not published separately: shipped in v0.3.4. No API change. Prerequisite for v0.4.0, v0.6.0 and v0.8.0, which all add tables or columns.

* ✅ **Refactor — Generic `HRVRepository`**: one `_ProtocolTable` specification per protocol table, generic `_create` / `_upsert` / `_select`, public methods as one-line wrappers. Code −31 % (1 448 → 993 lines, docstrings kept); SQL and loaded objects verified identical before / after. Adding a table is documented in `docs/database/migration_guide.md`.

## v0.3.4 — Sports (P1)

Released 2026-10-16 — also ships v0.3.3. No schema change (`sport_type` stays a `TEXT` column, now holding normalised codes). No change to computed values. Needed by the cardioanalysis site (activity list of « Saisir une séance », colours of the weekly load chart).

* ✅ **Sports reference list**: one module (`cardiolab/sports.py`) defining each sport once — code (`running`, `cycling`, `swimming`, `trail`, `strength`, `rowing`, `hiking`, `skiing`, team sports…), FR / EN labels, colour, family (endurance, strength, team sports, other) — plus `normalize_sport()` mapping free text and import names (« Course à pied », `run`, Garmin FIT sport / sub-sport codes) to a code. `_DEFAULT_SPORT_COLORS` of `training_load_plots.py` and the labels read from it.
* ✅ **Sport validated on save**: `save_training_session()` stores the reference code and rejects unknown sports with a suggestion (`validate_sport()`), so typos never reach the database.
* ✅ **Sport read from `.fit` files**: `extract_training_session_garmin()` also returns the activity sport (FIT `sport` / `sub_sport` fields), normalised with the reference list.

## v0.4.0 — Signal reliability (P1)

Ready 2026-10-18. **Changes computed values** — the most important scientific version. DB: migration V005 (signal quality).

* ✅ **Artefact correction by replacement (Lipponen & Tarvainen 2019)**: `RRSeries.correct_artifacts()` — extra beats merged, missed beats split, ectopic / long-short beats interpolated; used by `auto_clean`. One pass (as published) and a 20 % amplitude gate on ectopic / long-short beats, so that the respiratory arrhythmia of trained athletes is not corrected. Validated against injected artefacts (100 % detected, RMSSD within 3 %), clean signals (0 correction) and NeuroKit2 (identical classifications without the gate).
* ✅ **Entropy convention**: `sampen` counted B over the N−m+1 m-length templates, whereas Richman & Moorman (2000) use the first N−m templates for both A and B. Small bias, but values change: align with the reference definition here (kept identical in v0.3.2, where only speed changed).
* ✅ **Spectral analysis — Welch window, single interpolation, Lomb-Scargle**: Welch window 64 s → 256 s with 50 % overlap (resolution 0.016 → 0.004 Hz); merge `RRSeries.interpolate` and `frequency_domain._interpolate` (cubic spline, 4 Hz); add `method="lomb"` (no interpolation, suited to irregular / PPG data); `VLF_reliable` flag. Also fixed: the AR PSD grid (0.016 Hz) missed most of the power of narrow peaks — AR band powers and the coherence score were underestimated.
* ✅ **Signal quality index per session**: share of corrected beats, effective duration, quality grade; stored (V005), shown in reports, and low-quality sessions excluded from the baseline by default. Orthostatic phases graded separately; uncorrected artefacts → `poor`; evolution charts flag `poor` sessions.
* ✅ **Bug — VO2max RMSSD model (Esco & Flatt)** — model removed (the cited paper has no VO2max equation); category / score from Uth, otherwise the indicative ln-RMSSD estimate (no verified source either — see the follow-up idea below). `vo2_ef = 18.37 + 0.054 × RMSSD` returns 19.5–23.8 mL/kg/min over the whole normal RMSSD range (20–100 ms), versus ~50 for the ln-RMSSD and Uth models on the same athlete — every user without `hr_max` is classed « poor » / « fair ». Check the coefficients against Esco & Flatt (2014) and fix (or drop the model); test that the three models agree within a plausible range on realistic profiles.
* ✅ **Reprocess history from `hrv_raw_sessions`**: recompute features and scores of past sessions with the new pipeline, plus a migration note for users. `reprocess_sessions()` (dry run by default, chronological resting scores, idempotent) and `analyse_session()` — the single analysis pipeline shared with imports.

## v0.5.0 — Athlete longitudinal monitoring (P2)

DB: migration V006 (`rpe` and `hr_mean` on training sessions, `load_method` on user profiles, `readiness_score` on orthostatic sessions). Monitoring metrics are computed from the existing history; the real trend component changes readiness values (reprocessing note).

* ✅ **7-day rolling lnRMSSD, CV and smallest worthwhile change (Plews, Buchheit)**: the reference approach for monitoring training adaptation. Rolling mean lnRMSSD, coefficient of variation, SWC band (±0.5 SD of the baseline) and interpretation (coping / maladaptation / overreaching).
* ✅ **Readiness — a real trend component**: the 20 % « trend » of `readiness_score_multi` compares today's RMSSD with the median of the last 7 sessions — the same reference as the main RMSSD component (35 %), so RMSSD actually weighs ~55 % and no trend is measured. Replace it with the **change of the 7-day rolling mean of lnRMSSD versus the previous week**, scaled by the athlete's smallest worthwhile change (SWC): stable within ±SWC → ≈ 50, sustained rise → up to 100, sustained decline → down to 0; neutral (50) until 14 days of data. Changes readiness values → reprocessing note. Already described this way on the cardioanalysis site.
* ✅ **VO2max — age- and sex-adjusted categories**: `_fitness_category()` and `vo2max_score()` use one fixed ACSM scale for everyone; use the ACSM norms by age and sex from the user profile (`birth_year`, `sex` already stored in `user_profiles`). The site already says the categories « do not yet take age and sex into account ». Same item: **VO2max without a measured HRmax** — use the Uth model with an age-predicted HRmax (Tanaka 2001, `208 − 0.7 × age`, from `birth_year`) instead of the ln-RMSSD estimate, whose equation has no verified source (kept as indicative since v0.4.0). Done with the FRIEND registry norms (Kaminsky et al. 2015, the standards adopted by ACSM 2022); `hr_max_source` column in V006.
* ✅ **Scoring review — remaining limits**: resting HR component against the athlete's own variability (28 days, SD units) instead of a fixed 10 bpm scale; `readiness_score_nonlinear()` without SD1 (= RMSSD / √2), DFA α1 + SD1/SD2 against the history; trend p-values corrected for autocorrelation (effective sample size, Santer et al. 2000); coherence score recalibrated on the HeartMath definition (peak / whole spectrum, McCraty & Shaffer 2015) with a real peak instead of the band edge — resting recordings scored ≈ 55 % as « moderate / good ». Readiness and coherence values change → reprocessing.
* ✅ **Effort-based load — session RPE (Foster 2001)**: load = duration × perceived effort (0–10 scale), for every sport and without heart rate. Heart-rate load (`trimp_banister`) suits endurance but underestimates strength and short intervals; the HRV method needs a morning measure. Adds `trimp_session_rpe()` and an `rpe` column on training sessions (migration V006); the site's « Saisir une séance » gets an effort field.
* ✅ **Trend analysis**: refactor `trends.py` — slope, r², p-value over a sliding window, relative threshold, sustained-decline detection, trend report.

## v0.6.0 — Exercise protocols (P2)

Ready 2026-11-09. DB: migration V007 (exercise test results). Requires v0.4.0 (DFA α1 is very sensitive to artefacts).

* ✅ **DFA α1 during exercise — ventilatory thresholds (VT1 / VT2)** (shipped, **not yet validated on a real test** — the incremental test goes to exhaustion and is left out of the first version of the interface; done: calculation and training zones (2026-11-05), power / heart rate from FIT files, indoor set-ups doc, charts, storage V007 with manual thresholds, reporting (2026-11-06), merging two files (2026-11-08); to do: validation on a real ramp test, in a later version): windowed DFA α1 (2 min, rolling) on an incremental test; HR and power at α1 = 0.75 (aerobic threshold) and α1 = 0.5 (anaerobic threshold). Garmin `.fit` and Polar H10 already provide the RR data.
* ✅ **Submaximal fitness test (LSCT, Lamberts 2011)** (shipped — done 2026-11-06: protocol, comparison, charts, storage V007, reporting, merging of a watch file and an app file (2026-11-08); first real test 2026-11-09 — chain validated (MyWhoosh FIT, chest strap, analysis), stages 1 and 3 off target because of a hilly route, procedure completed (ERG or flat route); to do: a clean reference test, 2026-11-12 — any fix goes in a patch release): standardised 3-stage test; HR at each stage + HRR60; weekly monitoring without a maximal test.

## v0.6.1 — Merging fixes (P2)

Ready 2026-11-12. No DB change, no change to computed values (new options only).

* ✅ **Clock correction when merging two FIT files** (ready 2026-11-12 — done: `align_from_anchors`, `merge_fit_records(second_time_scale, clock, span)`, doc set-up C, local script `--watch-file` / `--anchor`): found on the first reference LSCT (MyWhoosh 35 s behind the watch over 15 min). To consider: piecewise correction with more than two landmarks (the drift was irregular), automatic detection of the landmarks.

## v0.7.0 — Statistical intelligence (P3)

Ready 2026-11-13. No DB change, no change to existing computed values (new functions only).

Most useful with ~100+ sessions per user.

* ✅ **Multivariate anomaly (Mahalanobis)** (ready 2026-11-13 — done: `mahalanobis_distance`, `robust_covariance` (MCD + screening), `prediction_threshold` (Hotelling T²), `is_multivariate_anomaly`, `anomaly_report`, doc `analytics/anomaly.md`; guard raised to 40 sessions after calibration; not yet tried on the author's real history): unusual days on lnRMSSD, resting HR, DFA α1 and SD1/SD2 together, with the metric that deviates most.
* ✅ **Statistical plots** (ready 2026-11-13 — done: `plot_anomaly_timeline`, `plot_trend_overlay`, `trend_line` (confidence band corrected for autocorrelation), EN/FR labels, docs `analytics/anomaly.md` and `analytics/trends.md`): `visualization/statistical_plots.py` — anomaly timeline, trend overlay with 95 % CI.

## v0.8.0 — Autonomic function tests (P3)

Ready 2026-11-13. DB: migration V008 (new table `hrv_autonomic_tests`, nothing changed in the existing ones).

* ✅ **Ewing battery** (ready 2026-11-13 — done: `deep_breathing_test`, `valsalva_ratio`, `ratio_30_15`, Ewing 1985 cut-offs, age-corrected deep breathing limits (May 1999), migration V008 `hrv_autonomic_tests`, doc `protocols/autonomic_tests.md`; still to do: age-specific values for Valsalva and 30:15 (Low 1997, Gelber 1997 tables not integrated), a real test of the author): deep breathing (6 breaths/min, E/I ratio), Valsalva ratio, 30:15 ratio on standing (reuses orthostatic phase detection).

## v0.9.0 — PPG / PRV (P3)

Ready 2026-11-13. No DB change, no change to computed values (new signal type; the quality grade only changes for PPG intervals).

* ✅ **PPG signals and pulse rate variability** (ready 2026-11-13 — done: `PPGSignal` (band-pass, motion, Elgendi peaks with sub-sample timing, pulse regularity), `to_rr()`, `parse_ppg_csv`, `is_ppg`, PPG-aware signal quality, doc `sensors/ppg.md`; still to do: compare with a chest strap on a real recording — phone camera or optical sensor — before relying on it): `PPGSignal` (filtering, systolic peak detection), conversion to an RR-like series, PRV vs HRV limits (documented), Lomb-Scargle by default.

## v0.10.0 — HRmax field test (P3)

Ready 2026-11-13 (planned last, decided 2026-10-30). DB: migrations V009 (`hr_max_source` accepts `field_test` and `observed`; HRmax test results) and V010 (per-session peak held 5 s). Today HRmax is either entered (`provided`) or predicted from age (`tanaka`, ±10 bpm for an individual); it feeds the « FC de séance » load method and the Uth VO2max model. A **field test** is chosen over a laboratory test: it needs no equipment beyond a chest strap, and field values are close to — often slightly above — laboratory values.

* ✅ **HRmax field test and observed HRmax** (ready 2026-11-13 — done: `hr_max_test` (held 5 s, final effort, plateau, chest strap, status), `observed_hr_max` (per sport), `propose_hr_max_update` (never lowered, never applied, lists zones / LSCT / VO2max / reprocessing changes), migration V009 (`hrv_hr_max_tests`, `user_profiles.hr_max_source`), V010 (per-session peak `hr_peak`, `HRVRepository.observed_hr_max`), 1-Hz resampling for smart recording, charts, doc `protocols/hr_max_test.md`; tried on the author's files (bike: 170 bpm observed, below the profile → nothing proposed); still to do: a real test of the author, report tables / exports): see the details below.
* **HRmax field test protocol**: Olympiatoppen's test (intensity scale 2024) — 15 min warm-up, then 3 × 3 min of increasing intensity (uphill or 6–10 % treadmill incline) with 2 min of easy jogging between, the last one +0.5 km/h every minute to exhaustion; HRmax = highest heart rate sustained ≥ 5 s, after artefact correction. Checks: chest strap required (optical sensors lose the signal at high intensity), plateau / final-effort criteria, sport stored with the result (HRmax is usually 5–10 bpm lower on the bike than running). Result offered to update the profile (`hr_max_source = 'field_test'`), never applied silently.
* **Observed HRmax**: highest sustained heart rate across imported `.fit` sessions (per sport, artefact-filtered); when it exceeds the profile value, suggest an update (`hr_max_source = 'observed'`).
* **Safety**: maximal effort — documented pre-participation advice (medical opinion after 35–40 or with risk factors / symptoms, ACSM screening), stated on the site with the « not a medical tool » line.
* **Reprocessing**: adopting a new HRmax changes « FC de séance » loads and VO2max → offered through `reprocess_sessions`.
* Note: if the v0.6.0 incremental threshold test is run to exhaustion, its peak HR is also an HRmax measurement (`field_test`) — to wire once both exist.

## v0.11.0 — Code maintenance (P2)

Ready 2026-12-01 (planned 2026-11-13, after a review of the whole package). No DB change, no change to computed values, no public API removed or deprecated.

* ✅ **Shared helpers**: the validation functions copied across `reporting/` (`_validate_list`, 7 copies) and `visualization/` (`_default_labels`, `_validate_rr`, `_validate_result`…, 2 to 6 copies) and the repeated colour constants move to `reporting/_core.py` and `visualization/_common.py`; error messages unchanged.
* ✅ **Single schema**: the SQL migrations are the reference schema. The 13 `create_*_table` methods are **kept, not deprecated** (decided 2026-11-13: they are the only way to create tables under custom names, and the integration tests use them); the integration test `TestSchemaConcordance` checks that they produce the same columns and types as the migrations.
* ✅ **Repository split**: `database/repository.py` (2 980 lines) split into seven modules (`repository.py` 350 lines; `_schema`, `_rows`, `_tables`; mixins `_protocols`, `_sessions`, `_profiles`); code moved unchanged, imports and logger name kept.
* ✅ **Review of examples, notebooks and docs**: two broken snippets (`repo.conn`, `compute_time_domain`), broken links and out-of-date text fixed.

Later, with the first cardioanalysis-api endpoints: chart data as JSON-ready series, separated from the matplotlib drawing (backlog).

## v0.12.0 — Needs of the API (P1)

Ready 2026-12-17. Three issues opened from `cardioanalysis-api` (V-0.4.0). No DB change, no change to computed values, charts identical.

* ✅ **Delete one measurement (#71)**: `HRVRepository.delete_measurement(user_id, protocol, date)` removes the protocol result and the raw intervals of that day, in the caller's transaction; `MEASUREMENT_PROTOCOLS` lists the 10 protocols stored once per day. Later scores are recomputed with `reprocess_sessions(since=…)`.
* ✅ **Recognise a file (#72)**: `inspect_recording(path)` recognises the format from the content (RR text or CSV, HRV4Training, FIT), lists the recordings and suggests `resting`, `orthostatic`, `workout` or `unknown` with the reason. Only the morning measurement and the orthostatic test are recognised from RR intervals; efforts, coherence and deep breathing give `unknown` and the user chooses. Distinct errors (unknown format, unreadable, no RR intervals).
* ✅ **Chart data (#73)**: `power_spectrum(rr)` and `poincare_points(rr)`, with `to_dict()` for JSON — first part of the chart-data backlog; `frequency_domain()` and the existing charts use them.
* To check on real files: a running `.fit`, a coherence session and an Ewing test through `inspect_recording`.

---

## Out of scope — parallel repositories

| Project | Depends on |
|---------|-----------|
| `cardioanalysis-api` (FastAPI) | cardiolab via PyPI |
| `cardioanalysis-web` (interface) | `cardioanalysis-api` |

## References

* Lipponen, J. A., & Tarvainen, M. P. (2019). A robust algorithm for heart rate variability time series artefact correction using novel beat classification. *Journal of Medical Engineering & Technology*, 43(3), 173–181.
* Plews, D. J., Laursen, P. B., Kilding, A. E., & Buchheit, M. (2012). Heart rate variability in elite triathletes: is variation in variability the key to effective training? *European Journal of Applied Physiology*, 112(11), 3729–3741.
* Buchheit, M. (2014). Monitoring training status with HR measures: do all roads lead to Rome? *Frontiers in Physiology*, 5, 73.
* Foster, C., et al. (2001). A new approach to monitoring exercise training. *Journal of Strength and Conditioning Research*, 15(1), 109–115.
* Rogers, B., Giles, D., Draper, N., Hoos, O., & Gronwald, T. (2021). A new detection method defining the aerobic threshold for endurance exercise and training prescription based on fractal correlation properties of heart rate variability. *Frontiers in Physiology*, 11, 596567.
* Lamberts, R. P., Swart, J., Noakes, T. D., & Lambert, M. I. (2011). A novel submaximal cycle test to monitor fatigue and predict cycling performance. *British Journal of Sports Medicine*, 45(10), 797–804.
* Ewing, D. J., Martyn, C. N., Young, R. J., & Clarke, B. F. (1985). The value of cardiovascular autonomic function tests: 10 years experience in diabetes. *Diabetes Care*, 8(5), 491–498.
* Tanaka, H., Monahan, K. D., & Seals, D. R. (2001). Age-predicted maximal heart rate revisited. *Journal of the American College of Cardiology*, 37(1), 153–156.
* Robergs, R. A., & Landwehr, R. (2002). The surprising history of the « HRmax = 220 − age » equation. *Journal of Exercise Physiology Online*, 5(2), 1–10.
* Riebe, D., et al. (2015). Updating ACSM's recommendations for exercise preparticipation health screening. *Medicine & Science in Sports & Exercise*, 47(11), 2473–2479.
* Olympiatoppen (2024). *Olympiatoppen's intensity scale*, version 2. https://olt-skala.nif.no/olt_2024_en.pdf
* Gillinov, S., et al. (2017). Variable accuracy of wearable heart rate monitors during aerobic exercise. *Medicine & Science in Sports & Exercise*, 49(8), 1697–1703.
* Lomb, N. R. (1976). Least-squares frequency analysis of unequally spaced data. *Astrophysics and Space Science*, 39(2), 447–462.
