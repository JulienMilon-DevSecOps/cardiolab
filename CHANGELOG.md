# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.17.3] - 2027-01-01

### Fixed — mean heart rate and power of a `.fit` session (#95)

* `extract_training_session_garmin()`: `hr_mean` and `power_mean` are weighted by time. With
  smart recording, a watch writes more records while the values change, and the plain mean of
  the records was off (1.4 bpm too low on a real ride), as was the Banister load. Pauses
  (more than 30 s without a record) do not count. Files with regular records give the same
  means as before. Sessions already saved are not changed.

## [0.17.2] - 2027-01-01

### Fixed — duration of a `.fit` session without its pauses (#94)

* `extract_training_session_garmin()`: `duration_min` is now the time of the watch's timer
  (`total_timer_time`), no longer the time between the first and the last record. Pauses are
  not counted any more, so the load of a session with pauses is lower. Without a usable
  timer, the duration is the same as before. Sessions already saved are not changed.
* New key `elapsed_min`: time between the first and the last record, pauses included.
* `FitRecords.timer_sec`: time of the timer, `None` without a usable value.

## [0.17.1] - 2027-01-01

### Changed — code maintenance, same results (#93)

* `analytics/training_load.py` split into three modules: `load_methods`, `load_summaries` and
  `training_load`, which still exports every public name. No import to change.
* Duplicates removed: date conversions, queries reading the training sessions, gradients of the
  tables, and best VO2max estimate (plots now use `VO2maxResult.best_estimate`).

### Fixed — examples and notebooks (#93)

* `02_feed_database.py`: files named `YYYY-MM-DD HH-MM-SS.txt` were refused by PostgreSQL.
* `03_load_and_analyze.py`: no longer stops when there are too few sessions for a trend.
* Notebooks 01, 03, 04, 05 and 08 use the sample recordings of the package when
  `datasets/raw/` holds no file of yours, instead of failing.

## [0.17.0] - 2027-01-01

### Added — date, origin and start time of training sessions (#88)

* **Migration V011, required before using this version**: `source` (`manual` / `file`),
  `start_time` and `created_at` in `hrv_training_sessions`. Existing sessions are kept, with
  `NULL` in the new columns.
* `save_training_session(…, source=, start_time=)`. A user cannot have two sessions with the
  same `start_time`: the second raises `DuplicateSessionError`, nothing is written and the
  transaction stays usable.
* `update_training_session(user_id, activity_id, date=…)`: the date can be corrected. The load
  is not recomputed.
* `load_training_session(user_id, activity_id)`: one session, or `None`.
* `load_training_sessions` and `find_training_sessions` return the three new fields, times in
  UTC.
* `extract_training_session_garmin()` returns `start_time` (UTC, with its time zone).

### Added — missing data and explanation of a session load (#89)

* `missing_load_data(method, …)`: codes of the data a pending session still needs.
* `explain_session_load(method, …)` → `LoadExplanation`: load, data used, data missing and
  intermediate values (load factor, share of the heart rate reserve, sex coefficient), with
  `to_dict()`. Same load as `session_load`, now exported by `cardiolab`.

### Added — effect of a session (#92)

* `session_effect(sessions, activity_id)` → `SessionEffect`: ATL, CTL, TSB, relative form and
  zone of the day of the session, without it and with it. `None` for a pending session.

### Added — training state on a given day, totals and weekly load (#91)

* `TrainingLoad.from_sessions(…, until=day)`: extends the series with rest days, so that the
  fatigue goes down after the last session. Without it, the series is unchanged.
* `load_totals(sessions, day, days=7)` and `weekly_load(sessions, start, end)`: load, duration,
  number of sessions and of pending ones, per week (Monday to Sunday) and per sport.
* `TrainingLoad.summary()`: same as `summary_training_load()`, without pandas.

### Changed — trend of CTL (#91)

* `ctl_trend` is now relative: ±2 % of CTL over 7 days (`CTL_TREND_PCT`) instead of ±1 point,
  which depended on the scale of the load method. The displayed word may change; no stored
  value does.

### Added — recompute the training loads of a user (#90)

* `recompute_training_loads(repo, user_id, dry_run=False)` → `TrainingLoadReport`: applies the
  stored profile (load method, main protocol, heart rates, sex) to every session, from the
  stored readiness scores. Nothing is analysed again and nothing is committed.
* `HRVRepository.update_training_loads(user_id, loads)` and
  `load_readiness_scores(user_id, protocol)`: one query each.

### Fixed — loads cleared by a reprocessing (#90)

* `reprocess_sessions` cleared the `hrv` loads of a user **without any raw recording** of the
  main protocol (Apple Health import only): the stored scores are now used.

### Fixed — training load of a `nan` value (#89)

* **A `nan` heart rate gave the maximal Banister load.** `session_load` now treats `nan` and
  infinite values as missing data: the load is pending. Other loads are identical to 0.16.0.
* `trimp_banister` called directly raises `ValueError` for a `nan` heart rate, and the three
  load functions for a `nan` duration.
* `trimp_banister` and `session_load` raise `ValueError` for an unknown `sex`: any value other
  than `"male"` silently used the female coefficient.

## [0.16.0] - 2026-12-31

### Security — `user_id` required to change or delete a session (#83)

* **Signatures changed**: `update_training_session(user_id, activity_id, **fields)` and
  `delete_training_session(user_id, activity_id)`. They filtered on `activity_id` only, so
  a call could change the session of another user.
* For a session of another user, nothing changes and they return `False`, as for a session
  that does not exist. An empty `user_id` raises `ValueError`.
* A call with the former arguments raises `TypeError` before any query.
* No migration, no reprocessing needed.

### Changed — matplotlib is optional: `cardiolab[plots]` (#82)

* **`pip install cardiolab` no longer installs matplotlib nor Pillow.** To draw charts:

  ```bash
  pip install "cardiolab[plots]"
  ```

* `cardiolab.visualization` raises an `ImportError` with this command when matplotlib is
  missing. Everything else works without it.
* The `analysis` extra includes matplotlib: the report tables use it for the cell colours.
* Upgrading an existing environment does not remove matplotlib.

### Added — Components of the readiness score (#87)

* `readiness_components(current, baseline)` returns a `ReadinessComponents`: `ln_rmssd`,
  `resting_hr`, `trend`, `dfa_alpha1` (0–100 each), their total `score`, and `to_dict()`.
  Also for the supine phase of the orthostatic test.
* `READINESS_WEIGHTS`: the weights of the components, public.
* `readiness_score_multi()` uses this function: the detail always matches the total.
  Scores are identical to 0.15.0, no reprocessing needed.

### Added — Personal norm in `Baseline` (#86)

* `Baseline.std_rmssd()`: sample standard deviation of RMSSD over the window; `None` with
  fewer than 2 sessions.
* `Baseline.mean_ln_rmssd()`: mean of the lnRMSSD values over the window.
* `Baseline.recent`: the sessions of the window, to know how many were used and the period
  they cover. It replaces the private `_get_recent()`.
* The window counts sessions, `poor` ones left out. Existing values do not change.

### Added — Zones of the readiness score (#85)

* `readiness_zone(score)` names the zone of a readiness score: `excellent_recovery` (≥ 65),
  `good_recovery` (≥ 55), `normal` (≥ 45), `light_fatigue` (≥ 35), `high_fatigue` below;
  `None` without a score. The bounds are public: `READINESS_ZONES`.

### Changed — One definition of the readiness zones (#85)

* Charts: `plot_resting_evolution`, `plot_resting_evolution_rolling` (four bands at
  40/60/80), `plot_readiness_evolution` and the score bar of `plot_resting_mini` (three
  levels at 33/66) use the five zones. A score of 50, the usual state, no longer reads as
  « moderate fatigue ». Zone names are written in the right margin.
* `plot_score_evolution`, generic for all protocols, keeps its three levels.
* **Codes renamed** in the `readiness_label` column of the orthostatic tables:
  `slight_fatigue` → `light_fatigue`, `excellent` → `excellent_recovery`. Same for the label
  keys `readiness_label_*`.
* **Label keys removed**: `zone_score_very_good`, `zone_score_normal`,
  `zone_score_moderate_fatigue`, `zone_score_fatigued`; use `readiness_label_<zone>`.
* Examples 03, 10 and 15 use the five zones; figures of example 10 redrawn from the sample
  recordings.
* No score changes: no migration, no reprocessing needed.

### Fixed — Orthostatic tables (#85)

* A session without a stored readiness score (`nan`) was labelled `excellent`; it now
  shows `n/a`.

### Changed — Contact address

* The author of the package gives `contact@cardioanalysis.fr`, also on PyPI from the next
  release.

### Changed — Dependencies

* Locked versions updated, including numpy 2.6.0 and pandas 3.1.2. The values computed on
  the sample recordings are identical. The minimum versions required do not change.

### Changed — CI

* Shared pipeline 1.1.1 (`python-package@1.1.1`): secret detection now comes from
  `pipeline-commune-centralisee`. Same jobs, same inputs, no change in behaviour.

### Security — Dependency scan

* The dependency scan of the CI is blocking again (shared pipeline 1.0.1).
  `.pip-audit-ignore` accepts GHSA-rr9w-vmjp-9cg9 (Pillow, `ImageMath`), published on
  2026-12-22 with no fixed version: Pillow comes with matplotlib, and
  `cardiolab.visualization` never opens an image nor calls `ImageMath`.

## [0.15.0] - 2026-12-21

### Added — Limit of beats when reading a file (#81)

* `inspect_recording(path, max_beats=None)`: above `max_beats` RR intervals, a recording
  raises the new `RecordingTooLongError` (a `RecordingError`) once the file is read and
  before any analysis (type, quality, phases), whose cost grows with the number of beats.
  Every format; for an HRV4Training export, any day over the limit. `None` keeps the
  behaviour of 0.14.1.
* A FIT file of 816 KB with 380,000 beats is refused in about 2 s instead of analysed in
  about 4 s.
* No reprocessing needed.

## [0.14.1] - 2026-12-21

### Fixed — absurd RR values (#79)

* `inspect_recording` drops values above `MAX_RR_MS` (10 000 ms), as it already dropped
  zero and negative ones: ten seconds never separate two beats, such a value is a damaged
  file. Values between 2 000 and 10 000 ms are kept for artefact correction.
* `correct_artifacts` no longer raises `ValueError` when a huge value makes the cumulative
  time lose precision: it keeps the linear interpolation instead of the cubic spline. Series
  without such values give the same results.
* No reprocessing needed.

### Security — Apple Health XML read with defusedxml (#80)

* `parse_apple_health_export` reads the file with `defusedxml`, a new core dependency (pure
  Python, no dependency of its own). Entity declarations and external references raise
  `ValueError`, whatever the version of expat installed; the DTD of a real export is still
  accepted. Python 3.13 with a recent expat already resisted these files: this makes it
  explicit and independent of the system.

## [0.14.0] - 2026-12-21

### Changed — FIT files read with fitdecode (#78)

* The `garmin` extra now installs `fitdecode` (MIT, maintained) instead of `fitparse`, which
  has had no release since 2020 and calls a deprecated function of Python. Garmin's own FIT
  SDK was not used: its licence does not allow distribution under the AGPL.
* Same results: on ten real files (indoor cycling, a watch with a chest strap), beat
  intervals, per-second records, suggested type, dates and session summary are identical.
  Reading is about 30 % faster.
* A FIT file is read once, and its CRC is checked: a truncated or corrupted file raises
  `ValueError` (`UnreadableFileError` in `inspect_recording`) instead of giving part of its
  content. Times stay in UTC without a time zone, as before.
* `sport_raw` gives the name of sports recent in the FIT profile (`"meditation"`) where it
  gave a number (`"67"`). The sport code does not change (`"other"`).
* Tests read real FIT files built by a small encoder (`tests/sensors_tools/fit_files.py`)
  instead of mocks.
* No reprocessing needed. Projects that import `fitparse` through cardiolab must install it
  themselves.

## [0.13.0] - 2026-12-20

### Fixed — HF response on standing (#76)

* `hf_response_pct` had the wrong sign: a drop of HF power on standing was stored as a
  positive value, while the documentation and `orthostatic_score()` expect a negative one.
  The HF part of the score (20 points) was therefore always 0 for a normal response.
* A drop beyond 60 % no longer lowers the score, and `interpretation` no longer gives
  `excessive_vagal_withdrawal`: no source supports that limit, and the ten sample
  recordings drop by 92 to 99 %. Labels are kept for sessions stored before.
* Effect: the score of a test with a drop of 30 % or more rises by up to 20 points (+20 on
  the ten samples). The readiness score does not change.
* Documentation: `hf_hr_pct_change` is positive when HF/HR drops, as computed.
* **To do**: `reprocess_sessions(repo, user_id, protocol="orthostatic", dry_run=False)`.

### Added — update the readiness of orthostatic tests (#77)

* `HRVRepository.update_orthostatic_readiness(user_id, scores)` replaces only the
  `readiness_score` of stored tests, in one statement: after a test is added in the past,
  the following scores change without analysing the recordings again.

## [0.12.1] - 2026-12-20

### Changed — bounded memory for long recordings (#74)

* Lomb-Scargle spectrum (default method): frequencies computed in blocks of 64. The memory
  now grows with the number of beats, not its square: 1,455 MB → 15 MB for 4,000 beats, in
  half the time. Same values (relative difference ≤ 1e-12).
* Artefact detection: rolling quartile deviation vectorised, 0.81 s → 0.04 s for 10,000
  beats. Identical values.
* No reprocessing needed.

### Added — orthostatic sample recordings (#75)

* `cardiolab.datasets`: nine more orthostatic recordings of the author, from 2026-07-13 to
  2026-07-28 (Polar H10, raw files, CC BY 4.0). There are now 6 resting and 10 orthostatic
  samples. `load_sample("orthostatic", 0)` is still the recording of 2026-05-17;
  `load_sample("orthostatic", -1)` is now that of 2026-07-28.

## [0.12.0] - 2026-12-17

### Added — spectrum and Poincaré data without matplotlib (#73)

* `cardiolab.features.power_spectrum(rr, method="lomb", fs, order, window_sec) ->
  PowerSpectrum`: frequencies, PSD, VLF/LF/HF limits, `band_power(band)`,
  `band_powers`, `to_dict(fmax)` (JSON). `frequency_domain()` now integrates this
  spectrum: its VLF, LF and HF equal the band powers of `power_spectrum()` with the same
  arguments.
* `cardiolab.features.poincare_points(rr) -> PoincarePoints`: RR(n), RR(n+1), SD1, SD2
  (from `sd1()` / `sd2()`), centre, `ratio`, `to_dict()` (JSON, ratio `None` instead of
  NaN).
* `FREQUENCY_BANDS` (band limits) and `SPECTRUM_METHODS`, public.
* Charts unchanged (checked pixel by pixel): `spectral_plots`, `coherence_plots`,
  `nonlinear_plots` and `dashboard_plots` use these two functions instead of the private
  `_interpolate`, `_welch_psd`, `_ar_psd` and their own SD1/SD2 computation.
* Tests: band powers and SD1/SD2 compared to the metrics on every sample recording, for
  the three methods; no matplotlib import.
* Docs: `docs/features/frequency_domain.md`, `docs/features/nonlinear.md`, README.

### Added — recognise a file and suggest its type (#72)

* `cardiolab.sensors_tools.inspect_recording(path) -> RecordingInfo`: recognises the
  format from the content, whatever the extension (`rr_text`, `rr_csv` — Polar and Garmin
  CSV share it, `,` `;` or tab — `hrv4training_csv`, `garmin_fit`), lists the recordings
  (date when the file gives it, RR intervals, beats, duration, signal quality) and
  suggests their type with the reason: `workout` (FIT activity with a sport),
  `orthostatic` (rise found by `detect_phases`, lying and standing phases ≥ 4 min,
  standing HR ≤ 110 bpm), `resting` (1–30 min, mean HR ≤ 100 bpm, drift ≤ 10 bpm between
  the first and the last third, no slow paced breathing — coherence score < 40 % or peak
  outside 4–8 breaths/min, so that a coherence session or a deep-breathing test is not
  taken for a morning measurement) or `unknown`. Only these two protocols are recognised
  from RR intervals: a recording with an effort gives `unknown`, its reason says so, and
  the user chooses the protocol. HRV4Training: one recording per day, days without RR
  intervals kept and flagged.
* `suggest_type(rr)`: the same rules on an `RRSeries`.
* Distinct errors, all `ValueError`: `UnknownFormatError`, `UnreadableFileError`,
  `NoRRIntervalsError` (base `RecordingError`).
* Internal: `garmin._read_hrv` shared by `parse_garmin_fit` and the inspection (the FIT
  file is opened once).
* Docs: `docs/sensors/inspect.md`.

### Added — delete one measurement (#71)

* `HRVRepository.delete_measurement(user_id, protocol, date) -> bool`: deletes the result
  of one protocol on one day and its raw intervals (`hrv_raw_sessions`, same
  `(user_id, date, protocol)`), inside the caller's transaction, all or nothing
  (savepoint). `False` when the measurement does not exist; `ValueError` for an unknown
  protocol. Other days, protocols, users and training sessions are untouched; later
  scores are recomputed with `reprocess_sessions(since=…)`.
* `cardiolab.database.MEASUREMENT_PROTOCOLS`: the 10 protocols stored once per day
  (`resting` … `hr_max_test`), names of the `save_*` methods, with their table.
* Tests: unit (statements, savepoint, dates) and integration for each of the 10 protocols.
* Docs: migration guide, « Deleting one measurement ».

### Changed — tests use the local Postgres of the identity/ stack

* `tests/conftest.py`: integration tests now start only the `postgres` service of the
  `identity/` stack (Postgres + Keycloak, which replaces the self-hosted Supabase) instead
  of Supabase's `db` + `supavisor`; it is stopped at the end only if this session started
  it. Direct connection, no pooler: `DB_USER_TEST` is the plain role name (no
  `.<tenant>` suffix). `IDENTITY_DIR` / `IDENTITY_ENV_FILE` replace `SUPABASE_DIR` /
  `SUPABASE_ENV_FILE`.
* `.env.example`: new template of the `.env` (fictitious values only).

## [0.11.0] - 2026-12-01

### Changed — shared helpers (internal, no change for users)

* `cardiolab.visualization._common`: the argument checks copied in the plotting modules
  (`_validate_rr`, `_validate_result`, `_validate_results_list`, `_validate_features_list`,
  2 to 4 copies each) become `check_type`, `check_list` and `check_rr`; `_default_labels`
  (6 copies) becomes `default_labels`; the label helper `_t` (2 copies) becomes `text`; the
  colours `_DARK` and `_GRAY`, redefined in 14 and 13 modules, become `DARK` and `GRAY`.
  Error messages are unchanged.
* `cardiolab.reporting._core.validate_list` replaces the 7 copies of `_validate_list` in
  the table modules (the one in `reporting/orthostatic.py` was never called).
* Tests: the 6 identical `_validate_list` test blocks become `tests/reporting/test_core.py`;
  new `tests/visualization/test_common.py`.
* About 150 lines less in the package and 50 in the tests; above all, one definition of each
  check instead of up to seven.

### Changed — migrations as the reference schema

* The SQL migrations are the reference schema. The `create_*_table()` methods stay (they
  are the only way to create tables under custom names, and the integration tests use
  them), but are now **checked against the migrations**: the integration test
  `TestSchemaConcordance` runs every migration and every `create_*_table()` in a temporary
  schema and fails when a column or a type differs (checked: a column added to a registry
  without a migration is reported with its table). Both agree today.
* Docs: migration guide (reference schema, upgrading custom-named tables), training
  sessions page (`run_migrations()` instead of `create_training_sessions_table()`).

### Changed — `database/repository.py` split by role (internal, no change for users)

* The 2 980-line module is split into sibling modules of `cardiolab/database/`:
  `repository.py` (connection, factory, migrations, generic operations — 350 lines),
  `_schema.py` (column registries), `_rows.py` (row conversions, `OrthostaticRecord`),
  `_tables.py` (table specifications, query builders, adapters), and three mixins of
  `HRVRepository`: `_protocols.py`, `_sessions.py`, `_profiles.py`. No file is over 670 lines.
* Code moved, not changed: the 62 methods of `HRVRepository` and the 59 module-level names
  were checked identical to the previous version. Imports from
  `cardiolab.database.repository` (including `OrthostaticRecord` and
  `USER_DATA_TABLE_ATTRS`) and the logger name `cardiolab.database.repository` are kept.
* Module and class docstrings now use `run_migrations()`; migration guide: where each part
  lives.

### Fixed — examples and documentation

* `examples/01_setup_database.py` failed (`repo.conn` does not exist): now
  `repo.run_migrations()`; lists the 13 tables.
* `docs/sensors/garmin.md`, `docs/sensors/hrv4training.md`: the snippets imported
  `compute_time_domain`, which does not exist — now `rmssd()` / `sdnn()` from
  `cardiolab.features`.
* Broken links: `docs/visualization/` → `examples/` scripts, `examples/README.md` →
  `cardiolab/docs/visualization/`; `example/` renamed `examples/` in the examples README.
* Out-of-date text: README (ten protocols, plot modules of the exercise tests and of the
  anomaly / trend charts, PPG in the sensors table), `features/frequency_domain.md` (PPG no
  longer « planned »), `training_load/sports.md` (session RPE no longer « planned »; HRmax
  stored per sport), `protocols/lsct.md` (its two charts).
* Checked: every `cardiolab` name used in the examples, notebooks, docs and README exists;
  the 11 examples without a database and notebooks 01 and 05 run without error.

## [0.10.0] - 2026-11-13

### Added — HRmax field test and HRmax observed in sessions

* `cardiolab.analytics.hr_max`:
  * `sustained_peak()` / `held_heart_rate()`: the highest heart rate **held 5 s** — values
    outside 30–230 bpm and drop-out jumps removed, 3-sample median, then the minimum over
    each 5-s window (a 1–4 s spike never passes; a raw spike > 5 bpm above is reported).
  * `observed_hr_max(sessions, sport=)` → `{sport: ObservedHRMax}`: per sport, date and
    session; optical sessions flagged or left out.
  * `propose_hr_max_update(current, candidate, source=, current_source=, hr_rest=,
    load_method=)` → `HRMaxProposal`: offered when the profile is empty or age-predicted,
    or the value is higher — **never lowered, never applied**; lists the changes (zone 5
    top, general zones, LSCT targets and comparability, Uth VO2max, loads to reprocess).
  * `HR_MAX_SOURCES` (`provided` / `tanaka` / `field_test` / `observed`), `round_bpm()`
    (half up: 166.5 → 167).
* `cardiolab.protocols.hr_max_test.hr_max_test(time_sec, heart_rate | records=, sport=,
  sensor=)` → `HRMaxTestResult` (Olympiatoppen protocol): final effort ≥ 60 s at ≥ 90 % of
  the peak, plateau within 3 bpm for ≥ 20 s; status `valid` / `doubtful` / `invalid`
  (optical sensor); sport and date read from a FIT file.
* Charts `plot_hr_max_test` (heart rate, held 5 s, final effort, peak retained, spike set
  aside, profile line) and `plot_hr_max_history` (tests and observed values per sport);
  EN / FR labels.
* Migration **V009**: table `hrv_hr_max_tests` (`save_hr_max_test` / `load_hr_max_tests`,
  listed in `USER_DATA_TABLE_ATTRS`) and column `user_profiles.hr_max_source`
  (`save_user_profile(hr_max_source=)`, `update_user_profile`, validated).
* Doc `docs/protocols/hr_max_test.md` (why, safety and ACSM screening, chest strap,
  procedure, computation, observed HRmax, proposal rules); migration guide, README.

### Added — HRmax observed from the stored sessions

* Migration **V010**: `hrv_training_sessions.hr_peak` (highest heart rate held 5 s) and
  `hr_peak_optical`. `save_training_session(hr_peak=, hr_peak_optical=)`,
  `update_training_session`, `load_training_sessions` return them.
* `extract_training_session_garmin()` returns `hr_peak`.
* `HRVRepository.observed_hr_max(user_id, sport=, include_optical=)` and
  `analytics.observed_from_peaks(rows)`: the HRmax observed per sport without the original
  files.
* `heart_rate_1hz()`: the held-5-s rule now resamples the heart rate to 1 s first (gaps up
  to 10 s interpolated) — files written with « smart recording » (a sample every few
  seconds) found no complete 5-s window before.
* Tried on the author's files (8 indoor cycling sessions, 2026-11): observed HRmax on the bike
  170 bpm (LSCT of 2026-11-09), below the 180 bpm of the profile → nothing proposed, as
  intended (an observed HRmax is a lower bound).

## [0.9.0] - 2026-11-13

### Added — PPG signals and pulse rate variability (PRV)

* New `cardiolab.signals.ppg.PPGSignal(data, sampling_rate | timestamps, source=,
  invert=)`: band-pass 0.5–8 Hz, motion windows set aside, systolic peaks (two moving
  averages, Elgendi et al. 2013) with sub-sample timing (parabola — usable at 30 Hz from a
  phone camera), `to_rr()` → `RRSeries` of pulse intervals, artefacts corrected, metadata
  `signal_type = "ppg"`, source, sampling rate, motion share, pulse regularity.
  Uneven timestamps resampled; under 20 Hz refused, under 50 Hz a warning.
* `pulse_regularity()`: autocorrelation at one beat, median over 10-s windows (pulse
  ≈ 0.7–0.8, noise ≈ 0.15). `signal_quality()` grades PPG intervals `poor` below 0.4 — a
  sensor off the skin no longer gives "good" intervals made of noise.
* `cardiolab.signals.is_ppg(rr)` to keep PPG and chest-strap sessions apart.
* `cardiolab.sensors_tools.parse_ppg_csv(path, value_column, time_column= | sampling_rate=)`:
  any CSV (delimiter detected, decimal commas, time in s / ms / µs / ns).
* Lomb-Scargle stays the default spectral method (since 0.4.0) — suited to pulse intervals.
* Doc `docs/sensors/ppg.md`: PRV vs HRV, rest only, one sensor type per baseline, which
  devices export a raw PPG, how to record (finger on the camera, wrist). Checked on
  synthetic pulse waves: largest interval error 3.4 ms at 100 Hz, 6.8 ms at 30 Hz; not yet
  compared with a chest strap on a real recording.

## [0.8.0] - 2026-11-13

### Added — Autonomic reflex tests (Ewing battery)

* New module `cardiolab.protocols.autonomic_tests` — a check-up of the nervous control of
  the heart, once or twice a year:
  * `deep_breathing_test(rr, age=)` → `DeepBreathingResult`: breathing cycles found on the
    heart rate filtered around 0.1 Hz; mean heart rate difference and E/I ratio over the
    complete cycles, breathing rate; fewer than 3 cycles → `unreliable`.
  * `valsalva_ratio(rr, strain_start_sec)` → `ValsalvaResult`: longest RR in the 30 s after
    the strain / shortest RR during it; warnings for a weak strain (no heart rate rise) or a
    recording that stops too early.
  * `ratio_30_15(orthostatic_result or rr, stand_sec=)` → `Ratio3015Result`: longest RR of
    beats 20–40 / shortest of beats 5–25 after standing; the moment of standing is estimated
    from the heart rate rise when not given.
  * `normal` / `borderline` / `abnormal` against the adult values of Ewing et al. (1985);
    for deep breathing with `age=`, the age-corrected 5th percentile of May et al. (1999)
    (`deep_breathing_limits`). No age-corrected values for Valsalva and 30:15 (adult values
    at every age, documented). Reference values, not a diagnosis.
  * `AutonomicTestsResult` groups the tests of one day.
* Migration **V008**: table `hrv_autonomic_tests` (one row per day, any test may be
  missing), `HRVRepository.create_autonomic_tests_table` / `save_autonomic_tests` /
  `load_autonomic_tests`; listed in `USER_DATA_TABLE_ATTRS` (`delete_user_data`).
* Doc `docs/protocols/autonomic_tests.md` (conditions, procedure of each test, Valsalva
  contraindications and manometer, reference tables by age, limits); orthostatic doc points
  to the 30:15 ratio. Tests on synthetic signals with known responses.

## [0.7.0] - 2026-11-13

### Added — Multivariate anomaly detection (robust Mahalanobis distance)

* New module `cardiolab.analytics.multivariate`: a session is compared with the previous
  90 days on several metrics at once — by default the readiness-score components
  `ln_rmssd`, `mean_hr`, `dfa_alpha1`, `sd_ratio`.
  * `is_multivariate_anomaly(current, baseline)` → `MultivariateAnomaly` (`status`
    `normal` / `anomaly` / `insufficient_data` / `missing_features` / `no_variability`,
    distance, threshold, z-score per metric, `main_driver`). At least 40 reference sessions.
  * `anomaly_report(history)` → DataFrame `date | zscore | mahalanobis | threshold |
    is_anomaly | status | main_driver | z_<metric>`, each session against the previous ones
    only.
  * `robust_covariance(data)` → `RobustEstimate`: FAST-MCD core (Rousseeuw & Van Driessen
    1999), then the sessions beyond the 99.9 % χ² quantile are set aside and the classical
    estimate of the others is used. Implemented with numpy/scipy, no new dependency;
    fixed seed.
  * `mahalanobis_distance(reference, point)`, `prediction_threshold(n, p)` (Hotelling T²
    prediction law: 3.75 with 40 sessions and 4 metrics, 3.51 with 90),
    `chi2_threshold(p)` (asymptotic, 3.34).
* Calibrated by simulation: false alarms 4.3 % / 2.7 % / 2.6 % with 40 / 60 / 90 sessions
  (nominal 2.5 %), unchanged with 15 % of outliers in the reference — where a classical
  covariance stops detecting anything. The plain MCD + χ² threshold gave 46 % false alarms with
  30 sessions, hence the screened estimate, the F threshold and the minimum of 40 (the issue
  proposed 30 and a fixed threshold of 3.0, still available with `threshold=`).
* `docs/analytics/anomaly.md`. 21 tests.

### Added — Statistical plots

* `trend_line(series, window_days)` → `TrendLine`: the fitted line of `linear_trend()` and
  its confidence band (95 % by default), with the same autocorrelation correction as the
  p-value (effective sample size).
* New module `cardiolab.visualization.statistical_plots`:
  * `plot_anomaly_timeline(report)` — distance of each session against its threshold,
    unusual sessions (purple diamonds), period without enough reference, sessions not
    checked; bottom panel with the deviation of each metric (SD).
  * `plot_trend_overlay(series, windows=(30,))` — values, one trend line per window
    coloured by its label, confidence band, slope per week and p-value in the legend,
    sustained decline highlighted.
* EN / FR labels (`anomaly_*`, `trend_*`). Docs: `analytics/anomaly.md` and
  `analytics/trends.md`. 23 tests.

### Changed

* `linear_trend()`: the window selection moved to a shared helper (no change of results).

## [0.6.1] - 2026-11-12

### Added — Clock correction when merging two FIT files

* `align_from_anchors(first, second, anchors)` — offset and time scale of the second
  recording from landmarks seen in both (first pedal stroke, stopping pedalling), in seconds
  since the start of each file; one landmark gives the offset only, two or more the scale too.
* `merge_fit_records` gains `second_time_scale` (real seconds per recorded second),
  `clock="first" | "second"` (clock of the result: the watch's real time or the app's time,
  on which LSCT stages are timed) and `span="overlap" | "first" | "all"` (keep the part only
  one file recorded, e.g. the seated recovery after the app stopped). Defaults unchanged.
* Found on the author's reference LSCT (2026-11-12): MyWhoosh wrote its start 40 s late and
  drifted about 35 s behind the watch over 15 min, irregularly. Without correction the end of
  stage 3 fell 35 s after the heart rate started to drop: stage 3 read « not reached » and the
  test « overreaching possible ». `docs/sensors/indoor_cycling.md` (set-up C) explains how to
  check and correct the alignment. 11 tests.

## [0.6.0] - 2026-11-09

### Added — Lamberts submaximal cycle test (LSCT)

* New protocol `cardiolab.protocols.lsct` (Lamberts et al. 2011): 6 min at 60 %, 6 min at
  80 %, 3 min at 90 % of HRmax, then 90 s seated. `lsct(time_sec, heart_rate, power, hr_max,
  start_sec=, rpe=)` and `lsct_from_records(FitRecords, ...)` → `LSCTResult`: mean power and
  heart rate per stage, heart rate over the last minute, target reached (≥ target − 2 bpm),
  RPE, HRR60 (5-s medians).
* Warnings: recovery not recorded, stage 3 target not reached, stage held more than 5 bpm
  away from its target (`stage<n>_off_target`: not ridden as prescribed, not comparable).
* `compare_lsct(current, reference)` — against one test or the mean of several: change of the
  stages 2–3 power and RPE, HRR60; reading `improving` / `fatigue_possible` /
  `overreaching_possible` / `stable` (power ±5 %, RPE +1 — cardiolab heuristics after
  Lamberts 2011 and Decroix et al. 2017).
* `docs/protocols/lsct.md`. 20 tests on synthetic 1-Hz sessions. Procedure completed after a
  first real test (2026-11-09): ERG mode or flat route, never gradients; no power bursts at
  the start of a stage; check the app keeps recording during the seated recovery.

### Added — Storage of the exercise tests (migration V007)

* `V007__exercise_tests.sql`: tables `hrv_dfa_thresholds` and `hrv_lsct`.
* `ThresholdRecord` — stored thresholds: `from_result(DFAThresholdsResult, date, sport)` or
  `manual(date, vt1_hr, vt2_hr, sport)` for thresholds measured elsewhere (laboratory),
  `zones(hr_max, model)`, `to_dict()`. Zones are sport-specific.
* `HRVRepository`: `create_` / `save_` / `load_dfa_thresholds`, `create_` / `save_` /
  `load_lsct`; table names `dfa_thresholds_table_name`, `lsct_table_name` (constructor and
  `from_env`); both tables in `USER_DATA_TABLE_ATTRS` (erased by `delete_user_data`, checked
  by the guard test).

### Added — Charts, reports and exports of the exercise tests

* `cardiolab.visualization.dfa_threshold_plots`: `plot_dfa_alpha1` (α1 and heart rate over
  the test, both thresholds, power at each), `plot_alpha1_vs_hr`, `plot_training_zones`
  (3 or 5 zones as a coloured scale), `plot_threshold_evolution`.
* `cardiolab.visualization.lsct_plots`: `plot_lsct_session` (heart rate with the stage
  targets, power with the stage means, recovery), `plot_lsct_evolution` (stages 2–3 power,
  HRR60, tests whose stage 3 target was missed).
* `cardiolab.reporting`: `table_dfa_thresholds_history`, `table_lsct_history` (each test
  compared with the 3 previous ones). `cardiolab.io`: `dfa_thresholds_to_csv` / `_json`,
  `lsct_to_csv` / `_json`. English and French labels (`LABELS_EN` / `LABELS_FR`).
* `five_zones_from_hr_max(hr_max)` / `three_zones_from_hr_max(hr_max)` — generic zones at
  the fixed I-scale percentages of HRmax (55 / 72 / 82 / 87 / 92 / 100 %), for athletes
  without a threshold test.
* `time_in_zones(heart_rate, zones, sample_sec=1.0)` — time spent in each zone from a 1-Hz
  heart rate (e.g. `FitRecords.heart_rate`); below zone 1 counts in zone 1, above HRmax in the
  last zone.

### Added — Power and heart rate from FIT activity files

* `parse_fit_records(path) -> FitRecords` — per-second samples of any FIT activity (Garmin,
  indoor apps such as MyWhoosh): heart rate, power, cadence, speed (`enhanced_speed` when
  present), time from the first record, sport. Missing fields are `nan`; a heart rate of 0
  (drop-out) is `nan`, a power or cadence of 0 is kept. `FitRecords.intensity("power")` gives
  the `(time_sec, values)` expected by `dfa_thresholds(intensity=...)`.
* `docs/sensors/indoor_cycling.md` — recording set-ups on an indoor trainer: A (everything
  through the app: power + heart rate, no beat intervals), B (the watch also records, with the
  chest strap and the trainer as ANT+ power sensor: heart rate + RR + power — needed for the
  DFA thresholds), C (merging two files — planned). Linked from the sensors index, the Garmin
  page and the DFA thresholds page.
* `merge_fit_records(first, second, second_offset_sec=0, max_gap_sec=30)` — set-up C: two
  recordings of the same session (heart rate from the watch, power from the app) aligned on
  their timestamps and resampled at 1 Hz over the period both cover. Each series comes from
  the first file that has it; gaps up to 30 s (watch "smart recording") are interpolated,
  longer ones stay `nan`. Tested on a real Garmin + MyWhoosh session (1 h 58 in common).
  The indoor set-ups page explains how to turn on HRV logging and 1-s recording on Garmin
  watches.

### Documentation — Equipment for every protocol

* Each protocol page (`docs/protocols/`) has an **Equipment** section: chest strap, watch with
  HRV logging, watch alone, camera app, indoor set-ups — what is usable for that protocol
  and why (HRR, drift and DFA thresholds need a chest strap; indoors, set-up B of
  `sensors/indoor_cycling.md`). Summary table « Which equipment for which protocol » in
  `docs/sensors/README.md`.
* Fixed: the examples of the coherence, HRR, drift and VO2max pages called
  `RRSeries.from_csv()`, which does not exist — they now read files with `parse_rr_file()` /
  `parse_garmin_fit()`. Drift page: the procedure said to leave the warm-up out of the
  recording, whereas cardiolab removes the first 10 minutes itself since 0.5.0 — record from
  the start. HRR page: do not stop the watch activity at the end of the effort.

### Changed — Training session summary from FIT files

* `extract_training_session_garmin()`: the heart rate is **optional** — a file without it
  (indoor app recording power only) gives `hr_mean` / `hr_max = None` instead of raising
  `ValueError`; it raises only when the file has no timestamped record. Heart rate values of
  0 (sensor drop-outs) are ignored — they lowered `hr_mean` (127.7 → 128.1 bpm on a real
  83-min indoor session with 15 s of drop-outs). New keys `power_mean`, `power_max`.

### Added — Erasing a user's data (GDPR art. 17)

* `HRVRepository.delete_user_data(user_id) -> dict[str, int]` — deletes every row of a user
  from all user tables (`hrv_features`, `hrv_orthostatic`, `hrv_coherence`, `hrv_hrr`,
  `hrv_drift`, `hrv_vo2max`, `hrv_dfa_thresholds`, `hrv_lsct`, `hrv_training_sessions`,
  `hrv_raw_sessions`, `user_profiles`) and returns the deleted rows per table. Needed by cardioanalysis-api
  for the right to erasure (`DELETE /v1/me`, `DELETE /v1/admin/accounts/{id}`), which
  writes no cardiolab SQL.
  * one transaction, all or nothing: on error the deletions are undone (savepoint) and
    the exception is raised;
  * idempotent: a second call, a user without data or a missing table give 0;
  * deletion order compatible with future foreign keys (profile last);
  * only the counts are logged, never the `user_id`; empty or non-string `user_id`
    refused (`ValueError`).
* `USER_DATA_TABLE_ATTRS` — single list of the user tables (deletion order), also used to
  validate the table names; `HRVRepository.user_data_tables()` gives the actual names.
  Guard test: all migrations are run in an empty schema and every table with a `user_id`
  column must be listed — a future table (LSCT…) cannot be forgotten.
* `docs/database/migration_guide.md`: « Erasing a user », and step 5 of « Adding a
  protocol table ».

### Added — DFA α1 thresholds (HRVT1 / HRVT2)

* **Not yet validated on a real incremental test** (synthetic recordings only): thresholds
  are indicative — status note at the top of `docs/protocols/dfa_thresholds.md`.
* New protocol `cardiolab.protocols.dfa_thresholds` — aerobic and anaerobic thresholds from
  an incremental test recorded with a chest strap (Rogers et al. 2021):
  * `dfa_alpha1_series(rr)` — time-varying DFA α1: 2-minute window centred on each time
    point, every 5 s, box sizes 4–16 beats, with the mean heart rate of each window;
  * `dfa_thresholds(rr, intensity=None, intensity_unit=None)` → `DFAThresholdsResult`:
    heart rate where α1 crosses **0.75 (HRVT1 ≈ VT1)** and **0.5 (HRVT2 ≈ VT2)**, from a
    linear regression of α1 against heart rate over the decline (α1 1.0–0.5 for HRVT1 as
    published; 0.75–0.25 for HRVT2, cardiolab choice), moment of each threshold and the
    power or speed at that moment when provided;
  * analysis stops at the peak heart rate (recovery ignored); a threshold is never
    extrapolated — `status` is `detected`, `not_reached` or `unreliable`;
  * artefacts corrected first (`auto_clean=True`); `PhysiologicalWarning` above 5 % of
    corrected beats.
* **Training zones** — `cardiolab.analytics.zones`: `three_zones()` (Seiler: below HRVT1,
  between, above HRVT2) and `five_zones()` — the five-zone scale of Olympiatoppen's
  intensity scale (2024), with boundaries **anchored on the measured thresholds** (HRVT1
  tops zone 2, HRVT2 tops zone 3, I-scale proportions for the inner splits); `zone_of()`.
  `DFAThresholdsResult.zones(hr_max=None, model=5)`, and `hr_max_observed` — the highest
  heart rate held for 5 s during the test, used as HRmax by default. No 0–100 score for
  this test: a threshold is neither good nor bad, progress is read on the power or speed
  at the threshold.
* Exported from `cardiolab` (`dfa_thresholds`, `DFAThresholdsResult`) and
  `cardiolab.protocols` (also `ThresholdEstimate`, `dfa_alpha1_series`).
* Documentation: `docs/protocols/dfa_thresholds.md` (procedure, method, limits — individual
  limits of agreement −12 to +8 bpm for HRVT1; training zones). 23 tests on synthetic
  incremental tests with a controlled α1 decline, 9 tests on the zones.

### Changed — Licence metadata (PEP 639) and README badges

* **Licence declared as an SPDX expression (PEP 639)**: `license = "AGPL-3.0-or-later"` and
  `license-files = ["LICENCE"]` replace `license = {file = "LICENCE"}`, which copied the
  whole licence text into the `License` metadata field. The wheel now carries
  `License-Expression: AGPL-3.0-or-later` and `License-File: LICENCE`. The
  `License :: OSI Approved :: … (AGPLv3+)` classifier is removed (PEP 639 forbids it next
  to a licence expression). Build backend: `hatchling>=1.27` (first version supporting
  PEP 639). The licence itself is unchanged.
* **README badges**: PyPI version, supported Python versions, pipeline and coverage of
  `main`, licence. The licence badge reads PyPI, so it shows `AGPL-3.0-or-later` only after
  the next release.

### Changed — README rewritten for a public package

* The README is now an entry point for users (1 295 → about 400 lines): what cardiolab
  does, features, installation with pip or uv and the optional extras, a quick start on
  the sample data, the analysis workflow explained step by step (the « pipeline » is the
  data-processing chain), a protocols table with one worked example (orthostatic test),
  scores and follow-up, visualization (one example), reports, storage, supported sensors,
  examples and notebooks, a documentation index, versions and upgrades, development.
* Release history and per-version upgrade notes removed from the README: they live in
  CHANGELOG.md (and the forward roadmap in ROADMAP.md). The detailed API listings and
  calibration tables now point to `cardiolab/docs/`; the README copies were partly out of
  date (coherence and VO2max score calibrations, non-linear readiness weights, test count).
* Links are absolute GitLab URLs so that they also work on the PyPI project page (relative
  links do not); scientific references folded in a `<details>` block.

### Changed — Python 3.13 and uv

* **Python 3.13 minimum** (`requires-python = ">=3.13"`, Ruff `target-version = "py313"`).
  The full suite (1 997 tests) passes on 3.13 with the newly resolved dependencies
  (numpy 2.5, scipy 1.18, matplotlib 3.11, **pandas 3.1**, psycopg2-binary 2.9.13).
* **uv** manages the project: `uv.lock` committed, `.python-version` = 3.13. Development
  tools moved from the `dev` **extra** to the `dev` **dependency group** (PEP 735) — they
  are no longer published as `cardiolab[dev]`; contributors run `uv sync --all-extras`.
  The `analysis`, `database` and `garmin` extras are unchanged.
* **CI**: component `python-package` 0.11.1 → **0.12.0**, `python_version: "3.13"`,
  `package_manager: uv`, `uv_sync_args: "--all-extras"` (the `project_extras` input of the
  pip mode is gone), `UV_VERSION` 0.13.6.
* Ruff pinned to **0.15.17** (dev group and pre-commit hook, previously v0.15.12), the
  version of the CI ruff image: Ruff ≥ 0.17 also formats code blocks in Markdown files,
  so an unpinned local Ruff would disagree with `ruff-format` in the CI.

## [0.5.0] - 2026-10-19

Athlete longitudinal monitoring and a full review of the calculations. **Computed values change**
(score de forme, coherence, VO2max, HRR, cardiac drift, training loads): see the migration note
at the end of this section.

### Added — Training adaptation monitoring (`cardiolab.analytics.monitoring`)

- 7-day rolling lnRMSSD and CV (`rolling_ln_rmssd`, `rolling_cv`), smallest worthwhile change band
  (`swc_band`: 28-day baseline ± 0.5 SD) and adaptation state (`interpret_trend_state` →
  `coping` / `normal` / `maladaptation` / `overreaching_risk`, after Plews et al. 2012, 2013 and
  Buchheit 2014). Windows in calendar days, at least 3 measurements per week (Plews et al. 2014);
  `poor`-quality sessions excluded. `monitoring_series()` gives everything per measurement day
  (`MonitoringPoint`). Computed on the fly — no database change.
- `plot_ln_rmssd_monitoring()` (7-day mean coloured by state, SWC band, CV on a second axis) and
  `table_weekly_monitoring()` (one row per ISO week). Labels EN / FR.
- `docs/analytics/monitoring.md` — definitions and interpretation guide.

### Added — Load methods, session RPE and orthostatic score de forme — migration V006

- **Migration `V006__training_load_and_ortho_readiness.sql`** (idempotent): `rpe` SMALLINT 0–10 and
  `hr_mean` FLOAT on `hrv_training_sessions`; `load_method` TEXT (`hrv` / `banister` / `rpe`,
  default `hrv`) on `user_profiles`; `readiness_score` FLOAT on `hrv_orthostatic`. Apply with
  `repo.run_migrations()` before saving new sessions.
- **One load method per athlete** — `user_profiles.load_method`, applied to every session so that
  ATL / CTL / TSB stay on one scale (the three methods differ by up to ×10).
  `session_load(method, duration, …)` returns the load, or `None` (pending) when the data of the
  method is missing — never another method. `LOAD_METHODS`, `LOAD_METHOD_REQUIREMENTS`,
  `validate_load_method()`. `save_user_profile(..., load_method=)` / `update_user_profile()`
  validate it; `save_training_session(..., hr_mean=)`; `update_training_session(activity_id, …)`.
- `reprocess_sessions()` (full run) **recomputes the training loads** with the profile's method,
  `hrv` loads with the score de forme of the day just reprocessed; a session missing the data of its
  method becomes **pending** — its stored load is cleared, never kept from another method (status
  `pending`, counted in `written`). Report: `training` line, `notes`.
- `local/main_training_load.py`: the profile's method by default, warning when another one is
  forced; stores the session heart rate.
- **Fixed `examples/14_user_profiles.py`**: it called a non-existent API (`first_name`, `email`,
  `birth_date`, attribute access on the returned dict) and **deleted the profile of the `.env`
  `USER_ID`** at the end. Rewritten with the real API and a temporary demo id.
- `trimp_session_rpe(duration_min, rpe)` — load = duration × perceived effort on the CR-10 scale
  (Foster et al. 2001): every sport, no heart rate. `validate_rpe()`, `RPE_SCALE`.
  `save_training_session(..., rpe=None)` validates and stores it; `load_training_sessions()` /
  `find_training_sessions()` return it.
- **Orthostatic `readiness_score`** — score de forme of the supine phase against the previous
  supine phases, stored with the session (`OrthostaticResult` / `OrthostaticRecord`): computed by
  `reprocess_sessions()` and at import, read by `table_orthostatic_history()` /
  `table_orthostatic_comparison()` when no scores are passed, and by
  `load_readiness_for_date(..., baseline=None, ...)` (stored value, both protocols). It used to be
  recomputed on every display. `score` keeps the autonomic response to standing.
- Reprocessing ignores dates when comparing stored fields (phase dates are not stored values).
- Docs: method comparison table (`docs/training_load/atl_ctl_tsb.md`), two orthostatic scores
  (`docs/protocols/orthostatic.md`), V006 (`migration_guide.md`). Fixed: the HRV-based TRIMP was
  attributed to Manzi et al. (2009), who use a heart-rate-based individualised TRIMP — it is
  cardiolab's heuristic; Plews et al. reference corrected (2012, 112:3729);
  `training_sessions.md` described a `UNIQUE(user_id, date)` upsert instead of one row per activity.

### Fixed — Reprocessing without profile / training tables

- `reprocess_sessions()` read the user profile (VO2max norms, load method) and the training
  sessions without checking that their tables exist: on a database without `user_profiles` (e.g.
  a fresh test database) it failed with `UndefinedTable`. Both steps are now skipped when the table
  is missing. New `HRVRepository.table_exists(table_name)`.

### Docs — Rating guide for session RPE

- `docs/training_load/atl_ctl_tsb.md`: RPE equivalents in running and cycling (≤ 4 below VT1, 5–6
  between thresholds, ≥ 7 above VT2 — Seiler & Kjerland 2006, Pind et al. 2021) and three rating
  rules (whole session, duration counts, ~30 min after).

### Fixed — HRR, cardiac drift, RMSSD anomaly (calculation review)

- **HRR** (`heart_rate_recovery()`): `hr_peak` was the HR of the **first beat** and `hr_at_60s` /
  `hr_at_120s` single interpolated points — one ectopic or missed beat (the series is analysed as
  recorded) shifted HRR1 by 10 bpm or more. Now 5-s medians: peak = highest 5-s median of the first
  15 s, HR at 60 s / 120 s = median of 57.5–62.5 s / 117.5–122.5 s. The docstring announced a
  « 10-beat rolling average » that did not exist. `fs` is ignored (kept for compatibility).
- **Cardiac drift** (`cardiac_drift()`): the regression started at 0 min and included the initial HR
  rise towards steady state, inflating the drift. The first 10 minutes are left out (`warmup_sec`,
  default 600 s; `0` for the former behaviour); too short a recording is analysed from the start with
  a `PhysiologicalWarning`. The bpm/min thresholds are documented as cardiolab markers (not found in
  Coyle & González-Alonso 2001).
- **`detect_rmssd_anomaly(method="zscore")`**: z-score of **lnRMSSD** against the previous 28 days
  (≥ 6 days, sample SD) — the reference of the score de forme. It used raw RMSSD of the last 7
  sessions, population SD, from 3 sessions.
- Orthostatic: `hr_response` documented as the mean standing − mean supine HR, not the highest
  sustained rise of the clinical POTS criterion.
- **HRR and drift values change** — reprocess.

### Changed — Training load zones: relative form instead of absolute TSB

- TSB is in the unit of the load (≈ ×10 with session RPE): its zones (+25 / +5 / −10 / −30, Coggan's
  TSS scale) put nearly every training day of a session-RPE athlete in « Overload ». Zones are now
  read on the **relative form** `TSB / CTL × 100` = `(1 − ATL / CTL) × 100`, the same for every
  load method: > +20 % fresh / detraining, +5 to +20 % optimal, −30 to +5 % neutral, −50 to −30 %
  accumulated fatigue, < −50 % overload — bounds after the acute:chronic workload ratio (« sweet
  spot » 0.8–1.3, « danger zone » ≥ 1.5, Gabbett 2016; EWMA, Williams et al. 2017; debated,
  Impellizzeri et al. 2020).
- `relative_form()`, `form_zone()`, `FORM_ZONES`, `MIN_HISTORY_DAYS`; `TrainingLoad.form` (`nan` for
  the first 42 days), `.zones`, `.load_ratio`, `.between(start, end)`; `to_dataframe()` gains
  `form_pct`. `table_training_load_history()` gains `form_pct`; `summary_training_load()` gains
  `form_pct` and `load_ratio`; `tsb_zone` is `None` before 42 days. `plot_atl_ctl_tsb()` and
  `plot_tsb_zones()` plot the relative form with the new bands; the first 42 days (no form yet)
  are shaded grey and labelled « fitness building up », as ATL / CTL already start there. `_tsb_zone_label()` removed.
- **Cold start**: compute on the whole history and crop with `.between()` — filtering the sessions of
  a period first restarted ATL / CTL at 0 (the local report and plots did, so the start of every
  period looked like an overload).
- Docs: the claim that these zones were « validated for HRV-based load » (Plews et al. 2013) had no
  support — removed.

### Changed — VO2max: HRmax from the age, categories by age and sex

- **Tanaka HRmax** — without a provided `hr_max`, `vo2max_from_hrv(rr, age=…)` predicts it with
  `208 − 0.7 × age` (Tanaka et al. 2001, `tanaka_hr_max()`) and keeps the sourced Uth model; the
  unsourced ln-RMSSD estimate is used only without HRmax **and** age. New `hr_max_source`
  (`provided` / `tanaka` / `None`), stored in `hrv_vo2max` (column added to V006).
- **Categories and score by age and sex** — FRIEND registry percentiles (Kaminsky et al. 2015,
  10th/25th/50th/75th/90th per sex and decade, `FRIEND_PERCENTILES`): `vo2max_percentile()`,
  `vo2max_category(vo2max, age, sex)` (< 10th poor, 10–25th fair, 25–75th good, 75–90th very
  good, ≥ 90th excellent) and `vo2max_score(vo2max, age, sex)` = the percentile. Without age or
  sex: the former fixed scale. `VO2maxResult.age` / `.sex` (not stored), `.best_estimate`,
  `.percentile`; `age_at(birth_year, date)`.
- `analyse_session()` takes `age` and `sex`; `reprocess_sessions()` reads `birth_year`, `sex` and
  `hr_max` from the user profile (a stored Tanaka HRmax is predicted again, never kept as
  provided). `table_vo2max_session()` shows the HRmax source and the percentile.
- Docs: `docs/protocols/vo2max.md` — the unsourced "ACSM men" table replaced by the FRIEND table.

### Changed — Cardiac coherence score (McCraty & Shaffer 2015)

- `coherence_score` = share of the **whole spectrum** (0.0033–0.4 Hz) in the 0.030 Hz window of the
  resonance peak — the HeartMath coherence ratio `CR = peak / (total − peak)` as a percentage
  (`CoherenceResult.coherence_ratio`). The denominator was the 0.04–0.26 Hz band only.
- The peak is the highest **local maximum** of 0.04–0.26 Hz: it could be the lower edge of the band
  (VLF power decreasing above 0.04 Hz). On 24 real resting recordings (spontaneous breathing) the
  former score gave ≈ 50–60 %, the new one 5–21 % (median 12 %); regular 6/min breathing scores
  60–90 %.
- Thresholds (cardiolab — no validated cut-off exists): good ≥ 50 % (CR ≥ 1), moderate 30–50 %,
  low < 30 % — in `coherence_score_100()` (sigmoid centred at 40 %), plots, tables and labels
  (were 60 / 40 %). **Coherence scores change** — reprocess.
- Docs: 0.1 Hz resonance is in the LF band (was described as HF).

### Added — Statistically qualified trends (`cardiolab.analytics.trends`)

- `linear_trend(series, window_days=None, *, end, min_points=5, alpha=0.05, min_change_pct=5.0)` →
  `TrendResult` (slope per calendar day, intercept, r², p-value, n, fitted change in % of the
  mean, label). `increasing` / `decreasing` only when the slope is significant **and** the change
  reaches 5 % of the mean — a relative threshold instead of an absolute one.
- The p-value accounts for **autocorrelation**: effective sample size `n_eff = n (1 − r1)/(1 + r1)`
  from the lag-1 autocorrelation of the residuals (Santer et al. 2000), `TrendResult.n_eff`. On
  autocorrelated noise (r = 0.7, 30 values), false trends fall from ≈ 39 % to ≈ 13 %.
- `detect_sustained_decline(scores, min_sessions=5, threshold=-0.5)` → `SustainedDecline`: the
  last values all below mean − 0.5 SD of the preceding ones.
- `trend_report(history, metric="score")` → DataFrame `date | <metric> | slope_7d | slope_30d |
  change_30d_pct | p_30d | trend_label` (`poor` sessions excluded).
- `docs/analytics/trends.md`.

### Changed — `trend_rmssd()`

- Kept with the same keys (`slope` in ms per session, `trend`) plus `p_value`, `r2`, `change_pct`.
  The label now requires a significant slope (p < 0.05) and a change of at least 5 % of the mean
  RMSSD; it used a fixed ±1 ms/session threshold, so noise alone often produced a "trend".
  `_interpret_trend()` removed.

### Changed — Readiness score: every component against the athlete's own history

`readiness_score_multi()` — **readiness values change**, reprocess the history
(`reprocess_sessions()`).

| Component | Before | From 0.5.0 |
|-----------|--------|------------|
| RMSSD | 35 %, ratio to the median of the last 7 sessions (`tanh(2 × (ratio − 1))`) | **45 %**, today's lnRMSSD against the previous 28 days, `50 + 50 × tanh(Δ / 2 SD)` (`ln_rmssd_day_score()`, Kiviniemi et al. 2007, Plews et al. 2013) |
| Resting HR | 20 %, `50 − 50 × tanh((HR − mean of 7 sessions) / 10)` — fixed 10 bpm scale | **25 %**, against the previous 28 days in SD units, **lower is better**, SD floor 1.5 bpm (`resting_hr_score()`) |
| Trend | 20 %, today's RMSSD vs the same median — no trend measured | 20 %, 7-day lnRMSSD mean vs previous week, in SWC units (`ln_rmssd_trend_score()`) |
| DFA α1 | 25 %, fixed 0.75 threshold (an exercise threshold), higher is better | **10 %**, against the previous 28 days, **lower is better** — vagal activity lowers α1, sympathetic activity raises it (Castiglioni et al. 2011) (`dfa_alpha1_score()`) |

- `baseline_relative_score(value, reference, higher_is_better, min_count=6, min_sd=0.05)`: shared
  scale (±½ SD → 62 / 38, ±1 SD → 73 / 27, ±2 SD → 88 / 12); SD floor so that a few nearly
  identical values cannot give extreme scores; neutral with fewer than 6 previous values; undated
  sessions use the last 28 sessions.
- Components without enough history stay at 50; their weight is not redistributed. Every day
  component (lnRMSSD, HR, DFA α1) needs 6 previous measurement days: the first ~6 scores are 50
  (the HR component used to move from the second session).
- `readiness_score_nonlinear()` (and so `readiness_score_composite()`): **DFA α1 50 % + SD1/SD2
  50 %**, each against the previous 28 days (`dfa_alpha1_score()`, lower is better; new
  `sd_ratio_score()`, higher is better — Shaffer & Ginsberg 2017). It was DFA α1 40 % (fixed 0.75
  threshold), SD1 35 % — RMSSD / √2, the RMSSD signal a second time — and SD1/SD2 25 % on a fixed
  scale. `_dfa_score()` and `_sd_ratio_score()` removed.
- **SWC band baseline**: the 28 days **preceding** the 7-day window `(d − 35, d − 7]` (it included
  the evaluated week, so a decline dragged its own band down). Applies to the monitoring states,
  the trend component and `swc_band()` (new `window` parameter).
- lnRMSSD is taken as `log(rmssd)` (the `ln_rmssd` field only as a fallback).
- Docs: DFA α1 interpretation corrected (`docs/features/nonlinear.md`, `reading_charts.md`) — the
  claim that a resting α1 < 0.75 is a validated overreaching marker had no support. Same
  correction in the `dfa_alpha1()` docstring and the labels of `plot_dfa_fluctuation()`
  (« Usual resting range », « Low — strong vagal modulation »…), and in the
  `readiness_score_composite()` docstring (DFA α1 is not an "earliest fatigue marker").
- `trimp_hrv_based()`: documented as a cardiolab heuristic (the Manzi et al. 2009 reference,
  about an HR-based individualised TRIMP, was removed); `trimp_banister()` is no longer
  described as a fallback — one load method per athlete.

### Tests

- Session RPE (formula, validation), V006 (rpe and readiness_score round trips, migration re-run on
  pre-0.5.0 tables), orthostatic `readiness_score` in reprocessing (baseline of previous supine
  phases, idempotent), stored value read by tables and `load_readiness_for_date`.
- `tests/analytics/test_trends_stats.py` (23): known slope recovered exactly, pure noise not
  significant (fixed seeds) and ≈ 5 % false positives over 300 series, relative threshold, windows
  in calendar days, sustained decline, report, `trend_rmssd()` wrapper.
- `tests/analytics/test_monitoring.py` (37): exact rolling mean / CV / SWC on known histories,
  calendar windows, poor sessions excluded, decision grid, designed histories (coping,
  maladaptation, overreaching risk), trend score (exact value, neutral cases, sign) and its weight
  in the readiness score, chart and weekly table.
- VO2max FRIEND percentiles and Tanaka HRmax, HR and SD1/SD2 components, autocorrelated trends,
  coherence ratio on real resting recordings, relative form and cropping, HRR robustness to one bad
  beat, drift warm-up, pending loads in reprocessing, lnRMSSD z-score — 1 996 tests.

### Migration note — from 0.4.x

1. `repo.run_migrations()` — applies **V006**: `rpe` and `hr_mean` on training sessions,
   `load_method` on user profiles, `readiness_score` on orthostatic sessions, `hr_max_source` on
   VO2max estimations. A development database that applied an earlier V006 needs the
   `hr_max_source` column once by hand (`docs/database/migration_guide.md`).
2. Fill in the **user profile**: `birth_year` and `sex` (VO2max norms and Tanaka HRmax),
   `load_method` (`hrv` by default — `rpe` recommended, see `docs/training_load/atl_ctl_tsb.md`),
   `hr_max` / `hr_rest` if known (`banister` method, VO2max).
3. `reprocess_sessions(repo, user_id)` — dry run: check the report, including the `training` line.
4. `reprocess_sessions(repo, user_id, dry_run=False)` — stored scores and loads follow the 0.5.0
   calculations. Without a profile, training loads are left untouched.

---

## [0.4.0] - 2026-10-18

> **Changes computed values.** Artefacts are corrected instead of deleted, Lomb-Scargle is the
> default spectral method, every session gets a signal quality index (migration V005), SampEn
> follows the reference convention and the faulty VO2max model is removed. After upgrading:
> `repo.run_migrations()`, then `reprocess_sessions()` — see the migration note below.

### Added — Artefact correction (`cardiolab.signals.artifacts`)

- `RRSeries.correct_artifacts(method="lipponen2019", max_passes=1, min_deviation=0.20)` →
  `(RRSeries, ArtifactReport)`: classifies abnormal beats (Lipponen & Tarvainen 2019 — time-varying
  thresholds on successive differences and on the deviation from an 11-beat median) and **corrects**
  them instead of deleting them: extra beats merged with the next interval, missed beats split in
  two, ectopic and long / short beats replaced by cubic-spline interpolation. Timestamps follow
  added / removed beats; the report is stored in `metadata["artifact_correction"]`.
- **Amplitude gate** (`min_deviation=0.20`): ectopic / long-short beats are only corrected beyond
  20 % of the local median. The published rules alone also flag the sharp physiological swings of a
  strong respiratory arrhythmia (trained athletes at rest); `0` restores them unchanged.
- `ArtifactReport` (counts per type, `corrected_pct`, `is_reliable`, `to_dict()`), exported from
  `cardiolab` and `cardiolab.signals`. More than 5 % corrected → `PhysiologicalWarning`.
- Validation: 100 % of injected artefacts detected, corrected RMSSD within 3 % of the truth,
  0 correction on clean signals; classifications identical to NeuroKit2 (`signal_fixpeaks`,
  method « kubios », one pass) without the gate. On the sample recordings: 0–1 % corrected.
- `docs/features/artefact_correction.md`.

### Added — Spectral analysis

- `frequency_domain(method="lomb")`: Lomb-Scargle periodogram (`scipy.signal.lombscargle`) on the
  beat times, without interpolation, linearly detrended, scaled to a one-sided PSD in ms²/Hz.
  Accepted by `resting_hrv()` and `orthostatic_hrv()`.
- `frequency_domain(..., window_sec=256.0)`: Welch window length in seconds.
- `"VLF_reliable"` key in the `frequency_domain()` result: `False` below 5 minutes
  (`VLF_MIN_DURATION_SEC`).
- `RRSeries.beat_times()`: recorded timestamps when strictly increasing, else cumulated RR.

### Changed — Spectral analysis

- **Default spectral method: `"lomb"`** (was `"welch"`) for `frequency_domain()`, `resting_hrv()`,
  `orthostatic_hrv()` and `HRVFeatures.method`. On 5-minute synthetic recordings with a known
  spectrum, Lomb-Scargle is nearly unbiased with LF/HF ± 15 % across recordings, versus ± 33 % for
  Welch (a single 256 s window, no averaging) and a + 15 to + 57 % bias for AR (VLF leakage).
  Rows stored before 0.4.0 keep `spectral_method = "welch"`. Charts keep Welch.
- **Welch**: 256 s windows (was 256 samples = 64 s), 50 % overlap, linear detrend per window —
  resolution 0.016 → 0.004 Hz (Kubios standard).
- **Single interpolation**: `RRSeries.interpolate(fs=4.0, kind="cubic")` (cubic spline, was linear)
  on `beat_times()`; `frequency_domain._interpolate`, `cardiac_coherence()` and the dashboard PSD
  use it — three separate linear interpolations removed.
- **Computed values change**: HF power rises by 10–80 % on the sample recordings (linear
  interpolation attenuated the HF band), LF/HF changes accordingly. Before / after table in
  `docs/features/frequency_domain.md`. Time-domain, non-linear metrics and scores are unchanged.

### Added — Signal quality (`cardiolab.signals.quality`) — migration V005

- `SignalQuality` (`grade`, `artifact_pct`, `corrected`, `n_beats`, `effective_duration`) and
  `signal_quality(rr, good_max=2.0, acceptable_max=5.0)`, exported from `cardiolab` and
  `cardiolab.signals`. Corrected recordings: `good` < 2 %, `acceptable` < 5 %, `poor` ≥ 5 %
  corrected beats; uncorrected recordings: `poor` as soon as one artefact is detected (one missed
  beat in sample 2026-04-24 nearly doubles RMSSD).
- `quality` attribute on `HRVFeatures`, `OrthostaticResult`, `CoherenceResult`, `VO2maxResult`,
  set by `resting_hrv()`, `orthostatic_hrv()`, `cardiac_coherence()`, `vo2max_from_hrv()`.
  Orthostatic phases are graded on the artefacts within their own time window — a movement
  artefact when standing up does not downgrade the supine phase.
- **Migration `V005__add_signal_quality.sql`**: `quality JSONB` on `hrv_features`,
  `hrv_orthostatic` (one object per phase), `hrv_coherence`, `hrv_vo2max`; idempotent. Existing
  rows keep `NULL` = unknown. Apply with `repo.run_migrations()` **before saving new sessions**.
  HRR and cardiac drift (heart-rate based) are not graded.
- `Baseline(include_poor=False)`: `poor` sessions are left out of every statistic by default;
  `Baseline.sessions` / `Baseline.excluded`; `from_features(..., include_poor=)`. `trend_rmssd()`
  and `detect_rmssd_anomaly()` use the same sessions. Sessions without quality are kept.
- Reports: `quality_grade` column (coloured, translated, `n/a` when unknown) in the resting,
  orthostatic, coherence and VO2max history tables. Charts: red cross on `poor` sessions in the
  resting, readiness, generic score, coherence, VO2max and orthostatic dual-score evolutions.
- `to_dict()` / CSV exports: `quality_grade`, `quality_artifact_pct`, `quality_corrected`,
  `quality_n_beats`, `quality_effective_duration`. Labels `quality_*` (EN / FR).
- `docs/features/signal_quality.md`.

### Added — Reprocessing the history (`cardiolab.database.reprocess`)

- `reprocess_sessions(repo, user_id, protocol=None, since=None, dry_run=True, *, method="lomb",
  auto_clean=True, hr_max=None)` → `ReprocessReport`: recomputes stored sessions from
  `hrv_raw_sessions` with the current pipeline, in chronological order — resting readiness scores
  against the previous sessions, already reprocessed. Dry run by default; writes in the caller's
  transaction; idempotent (a second run reports every session `unchanged`). A session is rewritten
  as soon as any stored field changes (e.g. the SampEn of an orthostatic phase), not only the key
  metrics shown in the report (`SessionChange.changed_fields`). Failed analyses keep
  their stored row; sessions without raw RR are listed in `report.skipped`.
- `analyse_session(protocol, rr, *, method, auto_clean, hr_max)`: the single definition of how a
  session is computed (coherence and VO2max RR series corrected first when `auto_clean`).
- `session_score(protocol, result, baseline=None)` (`cardiolab.analytics.scoring`): the [0–100]
  score stored with a session, one entry point for the six protocols.
- `ReprocessReport` (`summary()`, `to_rows()`, `count()`, `written`, `skipped`) and
  `SessionChange` (`deltas()`), exported from `cardiolab.database`.
- `examples/16_reprocess_history.py`; `docs/database/reprocessing.md`.

### Migration note — from 0.3.x

1. `repo.run_migrations()` — applies V005 (`quality` column) before any new session is saved.
2. `reprocess_sessions(repo, user_id)` — dry run: check the before / after report.
3. `reprocess_sessions(repo, user_id, dry_run=False)` — stored values follow the 0.4.0 pipeline.

Without step 3, the history mixes two pipelines (artefact deletion vs correction, Welch vs
Lomb-Scargle) and baselines, scores and trends are distorted.

### Changed

- **Minimum dependency versions** (`pyproject.toml`): `numpy>=2.0` (`np.trapezoid`), `scipy>=1.13`
  and `matplotlib>=3.9` (numpy 2 binaries); `analysis` extra: `pandas>=2.2.2` (first release built
  for numpy 2 — pandas 2.1 crashes on import with numpy 2) and `jinja2>=3.1.2` (pandas Styler).
  Older versions installed without error, then failed at run time. Unit suite run on exactly
  these minimum versions: all tests pass. `requirements.txt` removed —
  the extras of `pyproject.toml` are the only dependency list (`pip install -e ".[dev,analysis,database,garmin]"`).
- **`auto_clean=True`** (`resting_hrv`, `orthostatic_hrv`) now runs `correct_artifacts()` then
  removes any remaining value outside 300–2000 ms; it only applied `remove_outliers()` before.
  **Computed values change** for recordings analysed with `auto_clean=True`.
- `PhysiologicalWarning` messages suggest `correct_artifacts()`.
- Documentation (features, sensors, README) recommends `correct_artifacts()` instead of
  `remove_outliers()`; example 07 compares deletion and correction. README no longer claims that
  every protocol has `auto_clean` (only resting and orthostatic).

### Fixed — Sample entropy convention

- `sampen()` counted B over the N − m + 1 m-length templates and A over N − m: both now use the
  same N − m starting points (Richman & Moorman 2000). Values are 0.05–1 % lower on the sample
  recordings; a perfectly periodic series now gives SampEn = 0 (it gave log 2). No score uses
  SampEn. Reference oracle of the tests updated accordingly.

### Fixed — VO2max (issue v0.4.0-05)

- **"Esco & Flatt (2014)" RMSSD model removed**: `18.37 + 0.054 × RMSSD` returned 20–24 mL/kg/min
  over the whole normal RMSSD range, so every user without `hr_max` was classed "poor" / "fair"
  (sample recordings of a trained athlete: ≈ 21 mL/kg/min, versus 47–54 with the other models).
  The cited paper studies ultra-short HRV recordings and contains no VO2max equation.
  `vo2max_esco_flatt` is kept for storage compatibility and is always `nan`; removed from the
  reports and charts.
- **Fitness category and score**: Uth when `hr_max` is known, otherwise the ln-RMSSD estimate,
  now documented as **indicative** — no published source could be verified for its equation
  either; resting HRV adds little to heart rate for predicting VO2max (Grant et al. 2013).
- False references removed (Esco & Flatt 2014 "Sensors", Nunan et al. 2010 as source of a VO2max
  equation); Tanaka HRmax formula corrected to `208 − 0.7 × age`.
- Tests: plausible estimates and categories without `hr_max` on the six sample recordings; Uth
  and ln-RMSSD within 25 % on an athlete profile.

### Fixed — Spectral analysis

- **AR PSD**: evaluated on a 256-point grid (0.016 Hz at 4 Hz); AR peaks are narrow and the band
  integration missed most of their power (synthetic 0.1 Hz oscillation of 800 ms² → LF 277 ms²).
  Now a 4 096-point grid (≈ 0.001 Hz) with linear detrend: 792 ms². A flat signal returns a zero
  spectrum instead of numerical noise.
- **Coherence score** (`cardiac_coherence()`, AR-based): underestimated for the same reason — a
  regular 0.1 Hz breathing pattern scored ≈ 47 %, now ≈ 88 %; spontaneous breathing at rest gives
  ≈ 50–60 % (was ≈ 30 %). Scores from earlier versions are not comparable.

### Fixed — Notebooks

- Notebooks 01, 02, 03, 05, 08, 09 use `correct_artifacts()` instead of `remove_outliers()`;
  notebook 01 section 5 presents the correction (it wrongly described `remove_outliers()` as an
  interpolation) and compares raw vs corrected signals.
- Notebook 02 stored the **cleaned** series in `hrv_raw_sessions`: the raw series is now saved
  unchanged (the raw table is the source for reprocessing), the corrected one is used for analysis.
- Notebook 05 (never executed): `vo2max_from_hrv()` was called with a non-existent `hr_rest`
  argument; the VO2max score now uses the Uth model (the RMSSD model is being fixed).
- Notebook 09 (never executed): called functions that do not exist (`compute_time_domain`,
  `compute_frequency_domain`, `RestingProtocol`, `cardiolab.storage.database`) and
  `parse_rr_file(...).remove_outliers()` on a dict. Rewritten with the real API; the Polar demo
  uses a real sample recording; saving to the database is off by default (`SAVE_TO_DB = False`).
- Notebooks 01, 05 and 09 executed end to end, outputs saved.

### Tests

- `tests/database/test_reprocess.py` (19): pipeline, dry run, writes, idempotency, chronological
  scores, `since`, sessions without raw RR, new / failed sessions, VO2max `hr_max`, report;
  PostgreSQL run (dry run → apply → second apply unchanged).
- `tests/signals/test_quality.py` (27): thresholds, uncorrected rule, serialisation, corrected /
  uncorrected series, real sample, protocols (per-phase orthostatic grading), baseline exclusion.
- Integration (PostgreSQL): quality round trips on the four tables, `NULL` = unknown, migration
  V005 re-run on pre-0.4.0 tables. Charts and tables: `test_quality_marker.py`,
  `test_quality_column.py`.
- `tests/features/test_spectral_accuracy.py` (25): default method (bias and dispersion of the
  three methods on 5-minute series with a known spectrum); peaks at 0.10 / 0.25 Hz within ±0.005 Hz and
  band powers within 10 % of theory for welch, ar and lomb; Parseval within 10 %; methods agree;
  `window_sec` resolution; `VLF_reliable`; flat AR spectrum; real sample.
- `tests/signals/test_rr.py`: `beat_times()`, cubic interpolation.
- `tests/signals/test_artifacts.py` (61): acceptance criteria, classification, corrections,
  timestamps, edge cases, report, `RRSeries` wrapper, real sample with a missed beat.
- `auto_clean` tests now compare with `correct_artifacts()` + `remove_outliers()`; new test:
  a missed beat is corrected, not deleted (RMSSD within 5 % of the truth).

---

## [0.3.4] - 2026-10-16

> Version 0.3.3 was prepared (generic repository) but not published: its changes ship in 0.3.4,
> together with the sports reference list.

### Added — Sports reference list (`cardiolab.sports`)

- `Sport` (code, English / French label, colour, family), `SPORTS`, `FAMILIES`,
  `get_sport()`, `list_sports(family=None)` and `normalize_sport(value, sub_sport=None)`,
  also exported from the package root. 17 sports in 4 families (endurance, strength & fitness,
  team & racket sports, other).
- `normalize_sport()` maps codes, English / French labels, common synonyms (« Course à pied »,
  `run`, `VTT`, `musculation`…) and Garmin FIT `sport` / `sub_sport` values to a code
  (`running` + `trail` → `trail`); unknown or empty → `"other"`. `sport_type` stays a free
  `TEXT` column — no schema change.
- `labels.py`: keys `sport_<code>` and `sport_family_<code>` in `LABELS_EN` / `LABELS_FR`.
- `validate_sport(value)`: strict variant — known names give their code, `None` / empty gives
  `None`, anything else raises `ValueError` with the closest sport suggested
  (« runing » → « Did you mean 'running'? »).
- `docs/training_load/sports.md`.

### Changed

- **`HRVRepository.save_training_session()` validates `sport_type`** and stores the reference
  code (« Course à pied » → `running`); an unknown sport raises `ValueError` before anything is
  written, so typos can no longer break charts and filters. `find_training_sessions()` accepts
  the same names for its sport filter. Sessions saved before 0.3.4 keep their text; charts
  still colour them through `normalize_sport()`.

- `extract_training_session_garmin()` also returns `"sport"` (normalised code) and
  `"sport_raw"` (FIT value), read from the FIT `session` then `sport` messages.
- `plot_trimp_history()`: colours come from the reference list (the six previous colours are
  unchanged); a stored name that is not a code (« Course à pied ») gets its sport colour, an
  unknown sport the `other` colour, a session without sport keeps the default colour;
  `sport_colors` still overrides. With `labels=LABELS_FR` the legend shows French sport names.
- Package docstring lists the `sports` and `datasets` submodules.

### Tests

- `tests/test_sports.py` (64): reference list, normalisation, strict validation, labels, chart
  colours and legend.
- `tests/database/test_repository.py`: sport validated and stored as a code on save, filter
  converted (4); the save/load round trip now expects the code.
- `tests/sensors_tools/test_garmin.py`: sport read from FIT files (10), keys of
  `extract_training_session_garmin()` updated.

No change to the public API nor to the stored data — internal refactoring of the database
layer.

### Changed — Generic `HRVRepository` (`database/repository.py`)

- The six protocol tables keyed by `UNIQUE(user_id, date)` (resting, orthostatic, coherence,
  HRR, drift, VO2max) are now described by `_ProtocolTable` specifications — column registry +
  row → result function — and handled by three generic methods (`_create`, `_upsert`,
  `_select`) built on three query builders. The 18 public `create_* / save_* / load_*`
  methods are one-line wrappers with unchanged signatures and docstrings.
- Metric columns are written and read **by name** (they match the result dataclass
  attributes) instead of hand-maintained positional tuples; `_build_ortho_row` gathers its
  73 values by column name, so a row can no longer drift out of sync with the schema.
  The 19 HRV metrics are defined once (`_HRV_METRICS`) for resting and the three orthostatic
  phases.
- Code size: 1 448 → 993 lines of code (−31 %, docstrings kept); `repository.py`
  2 590 → ~2 180 lines. Raw sessions, training sessions and user profiles (different keys)
  are unchanged.
- Verified: the SQL (statements and parameters) emitted by the 21 public table calls is
  identical before / after on PostgreSQL 17, and rows written by 0.3.2 — including NULL
  columns — are read back into identical objects.

### Documentation

- README: TSB zone table aligned with the code (5 zones: > +25 fresh / detraining, +5…+25
  optimal, −10…+5 neutral, −30…−10 accumulated fatigue, < −30 overload); it still showed
  the 4 zones of an early draft with other thresholds.
- ROADMAP: new v0.3.4 « Sports » (reference list of sports, sport read from `.fit` files);
  v0.4.0 bug — VO2max RMSSD model (Esco & Flatt) returns ~21 mL/kg/min where the other
  models give ~50; v0.5.0 session-RPE load (migration V006) and age/sex-adjusted VO2max
  categories; later migrations renumbered (V007 v0.6.0, V008 v0.8.0).
- `docs/database/migration_guide.md`: new section *Adding a protocol table*; bundled
  migrations list completed with `V004__add_user_profiles.sql`.

---

## [0.3.2] - 2026-10-13

### Added — Sample datasets (`cardiolab.datasets`)

- `list_samples(protocol=None)` and `load_sample(protocol="resting", index=0)`: seven real
  Polar H10 recordings of the author (6 resting 2026-04-24 → 04-30, 1 orthostatic
  2026-05-17), returned as raw `RRSeries` with the manifest entry in `metadata`. Usable right
  after `pip install cardiolab`, read through `importlib.resources` and `parse_rr_file()`.
- Stored as raw Polar `.txt` files (one RR interval in ms per line) + `samples.json` manifest
  (date, time, beats, duration) + `README.md` (provenance, voluntary publication, licence
  CC BY 4.0 for the data). Converted from the former JSON files with no value changed.
- `pyproject.toml`: coverage now measures `cardiolab/datasets/` (only `datasets/raw/` — your
  own files, ignored by git and never packaged — stays excluded).

### Fixed — Readiness used for the HRV TRIMP

- `load_readiness_for_date()` now scores the session with the same function as the readiness
  stored and displayed in reports: `readiness_score_multi()` for resting,
  `orthostatic_readiness_score()` (supine phase) for orthostatic. It previously used the legacy
  `readiness_score_oura()` (RMSSD 70 % + HR 30 %, no DFA α1 nor trend), so the TRIMP was built
  from a different score than the one the athlete sees (e.g. 63.0 vs 54.5 on the same session).
  **TRIMP values saved with the `hrv` method before 0.3.2 differ**; re-saving the session
  (upsert) recomputes them.
- Notebooks `02_import_pipeline` and `08_full_pipeline`, and the `reading_charts.md` example,
  scored sessions with `readiness_score_oura()` too — now `readiness_score_multi()`, consistent
  with the local pipeline. Re-run the notebooks to refresh their saved outputs.

### Changed

- `cardiolab.__version__` is read from the installed distribution metadata
  (`importlib.metadata`) — `pyproject.toml` is the single source of truth. It was hard-coded and
  still reported `0.3.0` in the published 0.3.1 package. With an editable install, run
  `pip install -e . --no-deps` after a version bump (enforced by `tests/test_version.py`).
- `apen()` / `sampen()`: template matching uses a k-d tree (`scipy.spatial.cKDTree`, Chebyshev
  metric) instead of O(N²) Python loops. **Results are identical** (checked against the former
  implementation to 1e-12, including integer-ms series with ties at `r`); ×10 faster at
  300 beats, ×30 at 3 000 beats (ApEn 1.4 s → 43 ms).
- CI: the centralised pipeline is now included as a CI/CD component
  (`python-package@0.11.1`) configured through `inputs:`; Ruff security rules (SAST) are
  blocking.

### Removed

- `cardiolab/scripts/import_rr.py` (`import_all()`): it had no entry point, so the documented
  `python cardiolab/scripts/import_rr.py` did nothing, and it only converted raw files to an
  intermediate JSON format. Raw files are now read directly with `parse_rr_file()`, as the
  local pipeline already did.
- `cardiolab/datasets/{resting,orthostatic}/*.json` (replaced by the `.txt` samples above) and
  `cardiolab/datasets/exports/` (derived CSV / JSON outputs, out of date and regenerable).
  Both were shipped in the wheel without any way to load them once installed.

### Changed — Examples and documentation

- Examples 02, 09, 10 and 11 read your raw RR files (`.txt` / `.csv` / `.rr`) from
  `cardiolab/datasets/raw/resting/` with `parse_rr_file()` instead of the intermediate JSON
  files; the session date is the file name without extension. When that folder is empty,
  09 / 10 / 11 now use the shipped sample recordings instead of synthetic data. Example 10 scores sessions with
  `readiness_score_multi()`. Examples 04 / 05 notes updated; `example/` → `examples/` paths.
- `docs/sensors/polar.md`: the import snippet called a non-existent `compute_time_domain()` and
  treated the `dict` returned by `parse_rr_file()` as an `RRSeries` — fixed and verified.
- README project structure brought up to date (no `preprocessing/` nor `scripts/`, sensors,
  9 tables, notebooks, test count).

### Tests

- `tests/conftest.py`: the local Supabase stack is never started when `CI` is set — in the
  pipeline the database is the `pytest-postgres` service (same rule as `cardioanalysis-api`).
  Locally, integration tests still start and stop it automatically.
- New: `TestLoadReadinessForDateScorer` (4, no database), `TestEntropyKDTreeEquivalence` (52),
  entropy benchmarks on 3 000 beats (2, `slow`), `tests/test_version.py` (2),
  `tests/datasets/test_datasets.py` (18 — manifest, loading, every file packaged, samples
  run through the resting and orthostatic protocols).

---

## [0.3.1] - 2026-10-12

No functional change to the `cardiolab` package — CI, packaging and test tooling only.

### Changed — CI (centralised pipeline `0.3.0` → `0.9.0`)

- `.gitlab-ci.yml` now includes `pipeline-python-centralisee` at `ref: 0.9.0`:
  - blocking `version-check` on release tags (`V-x.y.z` ↔ `[project].version`);
  - `twine check --strict` during `build-package`;
  - pre-release tags `V-x.y.z-rcN` (`V-0.3.1-rc1` ↔ `version = "0.3.1rc1"`) are
    published to **TestPyPI** only; `V-x.y.z` tags publish to PyPI + GitLab Package Registry;
  - PyPI / TestPyPI publication through **Trusted Publishing** (`PYPI_AUTH_METHOD: "trusted"`),
    no API token stored in GitLab;
  - non-blocking `dependency-scan` (pip-audit).
- `PYTHON_VERSION: "3.12"` (image `python:3.12-slim`) instead of `3.12.0`.
- `PYTHON_PROJECT_EXTRAS: "dev,analysis,database,garmin"` — cardiolab has no `test` extra
  (the pipeline default).
- `PYTEST_COV_SOURCE: "cardiolab"` — coverage measured on the package only (the pipeline
  default `.` also counted `tests/`).
- **Integration tests now run in CI**: `PYTEST_DATABASE: "postgres"` starts a throwaway
  PostgreSQL 17 service; `DB_*_TEST` variables point to it. The 55 `@pytest.mark.integration`
  tests were previously always skipped in CI.

### Fixed — Tests and packaging

- Coverage under-reported (83.6 % → 91.7 % on unit tests, no test added): the
  `filterwarnings` entries referenced `cardiolab.signals.rr.PhysiologicalWarning` by dotted
  path, which made pytest import `cardiolab` before `pytest-cov` started — every module-level
  line (imports, `def`, `class`) was counted as missed. Warnings are now filtered by message.
- sdist: `/example` → `/examples` in `[tool.hatch.build.targets.sdist]` (the folder was
  renamed in v0.2.4, so examples were silently missing from the source distribution).

### Removed

- `pystest.ini` — misspelled, never read by pytest; the configuration lives in
  `pyproject.toml`.
- Generated files untracked and ignored: `coverage.json`, `output/*.png`
  (also ignored: `coverage.xml`, `pytest-report.xml`, `.benchmarks/`).

---

## [0.3.0] - 2026-06-12

### Added — Sensor integrations (issues #42, #43, #44)

#### `sensors_tools/hrv4training.py` (issue #44)

- `parse_hrv4training_csv(filepath)` — parses HRV4Training CSV exports (semicolon-separated
  RR intervals). Returns `list[dict]` with keys `date`, `rmssd`, `rr_intervals`.
  Case-insensitive column detection via `_find_col()`. Filters zero/negative intervals.
- `to_rrseries(record)` — converts a parsed HRV4Training record to `RRSeries`.

#### `sensors_tools/apple_health.py` (issue #43)

- `parse_apple_health_export(filepath)` — parses Apple Health `export.xml` for
  `HKQuantityTypeIdentifierHeartRateVariabilitySDNN` and
  `HKQuantityTypeIdentifierRestingHeartRate` records. Returns `list[dict]` with
  `date`, `sdnn`, `rmssd` (always `None` — Apple Health does not export raw RR), `source`.
  Raises `ValueError` on malformed XML or wrong root element.
- `extract_hrv_samples(filepath)` — groups by date, averages SDNN, returns
  `list[dict]` sorted by date.

> **Note:** Apple Health XML exports contain only SDNN (pre-computed by watchOS).
> Raw RR intervals are not available; `rmssd` is always `None`.

#### `sensors_tools/garmin.py` (issue #42)

- `parse_garmin_fit(filepath)` — extracts RR intervals from Garmin FIT `hrv` messages.
  Converts seconds → milliseconds. Requires optional `fitparse` dependency
  (`pip install cardiolab[garmin]`).
- `parse_garmin_csv(filepath)` — parses beat-to-beat CSV exports (e.g. from Kubios HRV).
  Auto-detects the RR column by scanning headers for `"rr"` (case-insensitive).
- `extract_training_session_garmin(filepath)` — reads `record` messages from a FIT file
  to compute `duration_min`, `hr_mean`, and `hr_max`.

#### `pyproject.toml`

- New `[garmin]` optional extra: `fitparse>=1.2`.

#### `sensors_tools/__init__.py`

- All new functions exported: `parse_hrv4training_csv`, `to_rrseries`,
  `parse_apple_health_export`, `extract_hrv_samples`,
  `parse_garmin_fit`, `parse_garmin_csv`, `extract_training_session_garmin`.

### Added — Sensor documentation

- `cardiolab/docs/sensors/hrv4training.md` — HRV4Training measurement protocol and import guide.
- `cardiolab/docs/sensors/apple_health.md` — Apple Health export workflow and lossy-export warning.
- `cardiolab/docs/sensors/garmin.md` — Garmin FIT/CSV import guide and measurement protocol.
- `cardiolab/docs/sensors/polar.md` — Polar H10 measurement protocol and import guide (EN + FR).
- `cardiolab/docs/sensors/README.md` — sensor compatibility table and quick-start snippets.

### Added — Notebook

- `notebooks/09_sensors.ipynb` — end-to-end workflow: sensor import → RR cleaning →
  HRV feature extraction → readiness scoring → optional DB save. Covers all four
  supported sources with embedded synthetic demo data.

### Added — Dataset structure

- `cardiolab/datasets/raw/polar/` — raw Polar H10 `.txt` files.
- `cardiolab/datasets/raw/hrv4training/` — HRV4Training CSV exports.
- `cardiolab/datasets/raw/apple_health/` — Apple Health `export.xml`.
- `cardiolab/datasets/raw/garmin/` — Garmin `.fit` files and beat-to-beat CSV.

### Changed

- `visualization/plot.py` — removed (dead backward-compatibility shim; zero usages).
- `docs/` (project root) — removed; content moved to `cardiolab/docs/` inside the package.
  `docs/database/migration_guide.md` → `cardiolab/docs/database/migration_guide.md`.
- `pyproject.toml` sdist include: removed `/docs` (no longer at project root).
- `notebooks/README.md` — updated dataset structure, added notebook 09, updated sensor
  integration section.

### Tests

- `tests/sensors_tools/test_hrv4training.py` — 22 new tests (100 % pass).
- `tests/sensors_tools/test_apple_health.py` — 23 new tests.
- `tests/sensors_tools/test_garmin.py` — 24 new tests; FIT parsing uses `unittest.mock`
  (no binary FIT fixtures required).
- Additional coverage for `signals/rr.py` and `signals/ecg.py` (new edge-case tests).

---

## [0.2.4] - 2026-06-10

### Changed — Licence

- Licence changed from **MIT** to **GNU Affero General Public License v3 or later
  (AGPLv3+)**. The AGPLv3 closes the SaaS loophole present in GPLv3: when a modified
  version of cardiolab is used to power a network service, the operator must provide the
  corresponding source to users of that service. The `LICENCE` file (full AGPLv3 text) is
  included in the source distribution.

### Added — Dual orthostatic scoring (issue #16)

The orthostatic protocol now produces two complementary, independent scores for each
session:

- **`readiness_score`** (relative, baseline-dependent) — applies
  `readiness_score_multi()` to the supine-phase HRV features, compared against the
  user's personal supine baseline built from all previous sessions. Returns 50 (neutral)
  on the first session. Score interpretation: `< 35` high fatigue → `35–45` slight
  fatigue → `45–55` normal → `55–65` good recovery → `≥ 65` excellent.
- **`autonomic_score`** (absolute, no baseline required) — unchanged from v0.1.0:
  80 % ΔHR component + 20 % HF vagal-withdrawal component. Now renamed from the
  ambiguous `score` field to `autonomic_score` in all reporting outputs.

#### `analytics/scoring.py`

- `orthostatic_readiness_score(supine, baseline) → float` — new public function.
  Wraps `readiness_score_multi()` for the supine phase. Returns 50.0 when baseline is
  empty (first session).
- `orthostatic_score()` — unchanged; now explicitly documented as the *autonomic
  response* score (absolute, ΔHR + HF).
- Both functions exported in `analytics/__init__.py` and `__all__`.

#### `reporting/orthostatic.py`

- `table_orthostatic_comparison()` — gains an optional `readiness_scores` parameter
  (`list[float]`). When provided, adds `readiness_score`, `readiness_label`,
  `autonomic_score`, and `autonomic_label` columns to the `"Autonomic response"` MultiIndex
  group. Colour-coded cells: green for high readiness/autonomic score, labelled zones
  translated via `labels` dict.
- `table_orthostatic_history()` — gains an optional `readiness_scores` parameter.
  Adds `readiness_score` / `readiness_label` alongside the renamed `autonomic_score` /
  `autonomic_label` columns. Both scores use a green gradient; label cells use the
  appropriate colour palette.
- New internal helpers `_readiness_label()` and `_autonomic_label()` map raw scores to
  internal English keys translated at display time via the `labels` dict.

#### `reporting/_core.py`

- `_READINESS_LABEL_COLORS` — colour palette for the 5 readiness zones
  (red / orange / yellow / light-green / green, matching the visualization module).
- `_AUTONOMIC_LABEL_COLORS` — colour palette for the 5 autonomic zones.

#### `visualization/orthostatic_plots.py`

- `plot_orthostatic_dual_score_evolution(results, readiness_scores, ...)` — new
  function, 2-panel figure:
  - **Panel 1 — Readiness score**: 5 coloured zone bands (< 35 red, 35–45 orange,
    45–55 yellow, 55–65 light-green, ≥ 65 green); neutral reference line at 50;
    blue dashed rolling mean ± 5-point band (shown when n ≥ 3 sessions); coloured
    dots per zone; right-margin zone labels.
  - **Panel 2 — Autonomic score**: 5 zone bands (< 30 red, 30–50 orange, 50–70
    yellow, 70–85 light-green, ≥ 85 green); coloured dots (red < 30, orange < 70,
    green ≥ 70); right-margin zone labels.
  - Rolling window constant `_ROLLING_WIN = 3`.
- `plot_orthostatic_dual_score_evolution` exported in `visualization/__init__.py`
  and `__all__`.

#### `labels.py`

- Added `"ortho_dual_score_title"` key in both `LABELS_EN` and `LABELS_FR`.
- Added 5 readiness label keys (`readiness_label_high_fatigue` … `readiness_label_excellent`)
  and 5 autonomic label keys (`autonomic_label_impaired` … `autonomic_label_excellent`)
  in both language dicts.

#### Tests

- `tests/analytics/test_scoring.py` — new `TestOrthostaticReadinessScore` class
  (empty baseline → 50, non-empty baseline, delegates to `readiness_score_multi`).
- `tests/visualization/test_orthostatic_plots.py` — 36 tests for the full
  `orthostatic_plots.py` module, including `TestPlotOrthostaticDualScoreEvolution`
  (18 tests): all 5 readiness zones, all 3 autonomic dot colours, rolling mean
  activation, error paths.

---

### Added — SQL migration framework (issue #11)

- `cardiolab/database/migrations/` — versioned, idempotent SQL migration files:
  - `V001__initial_schema.sql` — all 7 base tables
  - `V002__add_apen_sampen_ortho_metrics.sql` — `apen`, `sampen`, `lf_hr_pct_change`,
    `delta_rmssd` columns
  - `V003__add_training_sessions.sql` — `hrv_training_sessions` table
  - `V004__add_user_profiles.sql` — `hrv_user_profiles` table
- `schema_migrations` tracking table (applied automatically by `main_init_db.py`).
  Migrations are idempotent: re-running `main_init_db.py` on an up-to-date DB is a no-op.

---

### Added — User profiles table (issue #9)

- `hrv_user_profiles` table — stores the primary HRV protocol per user
  (`"resting"` or `"orthostatic"`), plus optional demographic fields used for
  TRIMP computation (age, sex, HRmax, HRrest).
- `HRVRepository.create_user_profiles_table()`, `save_user_profile()`,
  `load_user_profile(user_id) → dict | None` — idempotent CRUD.
- `local/main_init_db.py` updated to create the table on first run.

---

### Added — Public API audit (issue #10)

- All previously private helpers in `analytics/anomaly.py` that were being accessed via
  `_` names from outside the module are now either promoted to public symbols or
  properly encapsulated. The public interface is stable across `analytics/`, `reporting/`,
  and `visualization/` packages.
- `cardiolab/__init__.py` — top-level imports audited; all public-API functions and
  classes are directly importable from `cardiolab` without navigating subpackages.

---

### Added — Restructured `examples/` (issue #12)

- `examples/` reorganised from a flat list to a 15-file numbered sequence covering the
  full pipeline:
  - `01_setup_database.py` → `07_auto_clean.py` — database setup, ingestion, analysis,
    protocols
  - `08_to_dict_export.py`, `09_rr_signal_plots.py` → `12_other_protocols.py` — I/O
    and visualisation
  - `13_training_load.py`, `14_user_profiles.py`, `15_full_daily_pipeline.py` — advanced
    workflows
- `examples/README.md` — index with one-line description per file.
- `examples/figures/` — pre-rendered PNG outputs for each visualisation example.

---

### Performance — `_ema()` vectorisation and `load_readiness_for_date` O(1) (issue #13)

#### `analytics/training_load.py`

- `_ema(trimp, tau)` — rewritten using `scipy.signal.lfilter([k], [1.0, -(1-k)], trimp)`.
  Mathematically identical to the original Python loop (1st-order IIR filter, initial
  condition = 0); eliminates the explicit `for` loop, vectorising computation over NumPy
  arrays.
- `load_readiness_for_date(user_id, date, repo, baseline, protocol)` — now O(1): delegates
  to `repo.load_features_for_date()` (resting) or `repo.load_orthostatic_for_date()`
  (orthostatic) instead of loading all rows and scanning in Python.

#### `database/repository.py`

- `HRVRepository.load_features_for_date(user_id, date) → HRVFeatures | None` — targeted
  `WHERE date::date = %s` query; returns the session for the specified calendar day, or `None`.
- `HRVRepository.load_orthostatic_for_date(user_id, date) → OrthostaticRecord | None` —
  same pattern for the orthostatic table.

#### Tests

- `tests/analytics/test_training_load.py` — new `TestEmaVectorised` class (8 tests):
  matches the reference Python loop for constant τ = 7 and τ = 42, variable TRIMP, sparse
  TRIMP; zero input → zero output; initial condition = 0; returns `ndarray`; length
  preserved.

---

### Fixed — `plot_trimp_history` multi-activity stacked bars

`plot_trimp_history()` previously assigned one sport colour per date, silently overwriting
earlier activities when a day contained multiple sessions. The last activity's sport type
was shown and all TRIMPs were summed into a single unsegmented bar — the individual
activities were invisible.

#### `visualization/training_load_plots.py`

- When `sessions` is provided, activities are now grouped by calendar date using
  `collections.defaultdict`. Days with a single active session render as before. Days with
  two or more active sessions render **stacked bars**: each segment represents one activity,
  height = individual TRIMP, colour = its sport type, with a thin white edge between
  segments.
- The legend now lists every unique sport type present across all sessions (not only the last
  one per day).

#### Tests

- `tests/visualization/test_training_load_plots.py` — new `TestPlotTrimpHistoryMultiActivity`
  class (7 tests): returns a Figure; 5 patches for a 5-day fixture with 2 activities on day 0;
  stacked bars have correct `y` origins (0.0 and 30.0); total height = 70.0 (sum of both
  activities); legend lists both sport types; single-activity days unaffected; rest day
  produces no bar.

---

### Improved — Test coverage and quality

- Overall coverage raised from **83.6 % → 87.6 %** (`fail_under = 80`). **1 458 tests**, 0 failures.
- `tests/visualization/test_orthostatic_plots.py` — new file, 36 tests;
  brings `orthostatic_plots.py` from 13.2 % to 100 % coverage.
- Deterministic seeds — three uses of unseeded `np.random` replaced with
  `np.random.default_rng(42)`:  `test_trends.py`, `test_baseline.py`,
  `test_frequency_domain.py`.
- Zone-boundary tests — `tests/analytics/test_scoring.py`:
  `TestOrthostaticScoreZoneBoundaries` (11 tests), `TestDriftScoreZoneBoundaries` (3),
  `TestCoherenceScore100ZoneBoundaries` (3).
- Dual-score reporting tests — `tests/reporting/test_orthostatic.py`:
  `TestDualScoreColumnsComparison` (7), `TestDualScoreColumnsHistory` (7).

---

## [0.2.3] - 2026-06-03

### Fixed — Packaging

- Fixed PyPI sdist size (was 113 MB, exceeding the 100 MB limit) by switching from an
  exclusion list to an explicit inclusion list in `[tool.hatch.build.targets.sdist]`.
  The sdist is now ~316 KB. No functional changes.

*Versions 0.2.1 and 0.2.2 were intermediate attempts to resolve the same packaging issue
and contain no functional changes relative to 0.2.0.*

---

## [0.2.2] - 2026-06-03

### Fixed — Packaging

- Partial fix for sdist size: added `[tool.hatch.build.targets.sdist]` exclusion list.
  Reduced from 113 MB to 109 MB — still above the PyPI 100 MB limit. Superseded by 0.2.3.

---

## [0.2.1] - 2026-06-03

### Fixed — Packaging

- First attempt to fix sdist size by bumping the version after identifying the root cause
  (no sdist configuration in `pyproject.toml`). Superseded by 0.2.3.

---

## [0.2.0] - 2026-06-03

### Fixed — Post-review bugfixes (2026-06-03)

- `signals/rr.py` — `remove_outliers(method="zscore")` no longer crashes when all
  intervals are identical (std = 0). Previously, dividing by zero produced NaN z-scores,
  the filter mask became all-False, and the resulting empty array raised
  `ValueError: RRSeries must contain at least 2 intervals`. The series is now returned
  unchanged when std = 0.
- `signals/rr.py` — `segment()` now propagates timestamps to each produced segment.
  Previously, segments were always created without timestamps even when the source
  `RRSeries` had an explicit timestamp array.
- `visualization/rr_plots.py` — `plot_rr_tachogram()` no longer emits
  `UserWarning: No artists with labels found` when `show_mean=False` and no coloured band
  is displayed. `ax.legend()` is now called only when at least one labelled artist exists.
- `tests/conftest.py` — `baseline_30days` fixture generated invalid date strings
  (`"2026-04-31"` through `"2026-04-42"`). Dates are now computed with `timedelta` from a
  fixed start date.

### Added — v0.2.0 Pre-release improvements

#### Bilingual label system — `cardiolab/labels.py`

A new shared module provides human-readable display strings for all metrics, clinical
zones, and protocol names, usable by both reporting and visualization layers:

- `LABELS_EN` — English labels (default in the package).
- `LABELS_FR` — French labels, intended for `local/` scripts.
- `lbl(labels, key, default)` — lookup helper with safe fallback.
- **Metrics covered:** all HRV time-domain, frequency-domain, non-linear, orthostatic
  response, coherence, HRR, drift, VO2max, training load, and protocol name keys.
- **Clinical zones covered:** readiness score bands, coherence zones, HRR zones, drift
  zones, VO2max zones, TSB zones — all translatable via `zone_*` keys.
- All 8 reporting functions (`table_*_history`) and all visualization functions accept a
  `labels: dict[str, str] | None = None` parameter; session-axis labels are now passed via
  the distinct `session_labels` parameter.
- `apply_labels()` in `reporting/_core.py` uses `Styler.format_index()` to rename column
  headers for display without touching the underlying data or breaking gradient styles.

#### Orthostatic protocol — enriched metrics and new visualisation

- `OrthostaticResult` gains two new computed fields:
  - `lf_hr_pct_change` — LF/FC relative change supine → standing (%), positive = normal
    sympathetic activation; < 10 % signals blunted response (chronic fatigue marker).
  - `delta_rmssd` — absolute RMSSD drop supine → standing (ms), complementary to
    `hf_hr_pct_change`; useful for day-to-day within-individual tracking.
- `table_orthostatic_comparison` completely redesigned:
  - Three-phase MultiIndex layout: **Supine | Transition | Standing | Autonomic response**
  - Each phase shows the same HRV indicators as a resting session table.
  - Phase group names are translatable via `_phase_*` keys in the labels dict.
  - `cols` parameter to select or exclude specific flat column names.
- `table_orthostatic_history` enriched with `delta_rmssd`, `hf_hr_pct_change`,
  `lf_hr_pct_change`; filterable via `cols`.
- `visualization/orthostatic_plots.py` — new module with:
  - `plot_orthostatic_phases_evolution(results, ...)` — 4-panel plot showing RMSSD/HR per
    phase across sessions, plus autonomic response magnitudes (ΔHR, ΔRMSSD) and balance
    indicators (HF/HR%, LF/HR%) as a function of time.
- DB: `hrv_orthostatic` gains two columns (`lf_hr_pct_change`, `delta_rmssd`); existing
  tables must be recreated (`DROP TABLE hrv_orthostatic; python local/main_init_db.py`).
- `load_orthostatic()` refactored from positional column offsets to named dict access.
- Documentation on all three new orthostatic response metrics:
  - `hf_hr_pct_change` (> 40 % = healthy vagal withdrawal),
  - `lf_hr_pct_change` (> 30 % = healthy sympathetic activation),
  - `delta_rmssd` (> 15 ms = good vagal reactivity).

#### File-based report/visualisation scripts

- `local/main_report_files.py` — read `.txt` files → HTML report without database:
  - `--protocol` is now **optional** (default: all protocols with available files).
  - Without `--protocol`, produces a single multi-section HTML report
    (`<user>_rapport_complet_<ts>.html`).
  - All tables rendered with `LABELS_FR`.
- `local/main_visualize_files.py` — read `.txt` files → PNG plots without database:
  - Corrected 4 silent bugs: missing `scores` arg for resting, missing `rr_list` for HRR
    comparison, wrong argument type for VO2max comparison, missing `rolling_rmssd` for
    rolling evolution.
  - `_process_files()` now also returns `rr_list` (RRSeries per session).
  - All plots rendered with `LABELS_FR`.

#### `training_load_report.py` — labels support

- `table_training_load_history()` accepts `labels` dict; ATL/CTL/TSB column headers are
  now translatable.

#### Robustness — test fixtures

- `_test_table_drop()` added to **all** integration test fixtures — forces DROP+recreate
  before each test class to prevent schema drift failures when column structures change.

---

### Changed — v0.2.0 Multi-activity schema refactor (training_sessions)

**Why this change?**

The initial schema (Phase 1) used a `UNIQUE(user_id, date)` constraint with an upsert on
`(user_id, date)`. This prevented recording multiple activities on the same day: if a user
went for a morning run and an evening strength session, the second insert would silently
overwrite the first — irreversible data loss.

The correct model is **one row per activity, not one row per day**. The constraint has
therefore been dropped in favour of an `activity_id TEXT PRIMARY KEY` (UUID generated in
Python via `uuid.uuid4()`, to avoid a dependency on the PostgreSQL `uuid-ossp` extension).

**Where does aggregation responsibility sit?**

Daily aggregation is handled by the analytics layer, not the database. The DB stores raw
facts (each activity as it happened); `TrainingLoad.from_sessions()` sums TRIMP values per
date before building the dense series. This is mathematically equivalent:
`(d₁ + d₂) × (1 − r/100) = d₁ × (1 − r/100) + d₂ × (1 − r/100)`. Separating the
concerns keeps the DB schema open to future uses (web interface, API) without touching the
analytics logic.

**Compatibility** — Tables created with the old schema (`UNIQUE(user_id, date)`) must be
recreated: `python local/main_init_db.py --reset` (⚠️ all existing data will be lost) or
`DROP TABLE hrv_training_sessions;` followed by `python local/main_init_db.py`.

#### DB — `database/repository.py`

- `hrv_training_sessions` schema revised:
  - `activity_id TEXT PRIMARY KEY` — UUID primary key (one row = one activity)
  - `UNIQUE(user_id, date)` removed — multiple activities on the same day are now allowed
- `save_training_session(...) → str` — pure INSERT (no more upsert), returns the generated `activity_id`
- `delete_training_session(activity_id: str) → bool` — DELETE by `activity_id`, returns `True` if deleted
- `find_training_sessions(user_id, date, sport_type=None) → list[dict]` — lookup primitive for the interactive deletion workflow
- `load_training_sessions()` — each returned dict now includes `activity_id`

#### Analytics — `analytics/training_load.py`

- `TrainingLoad.from_sessions()` — aggregates TRIMP by date (sum) instead of overwriting; activities with `trimp=None` contribute 0 to the sum

#### Local scripts

- `local/main_training_load.py` — interactive `--delete` mode added:
  - Looks up activities by `(user, date, optional sport)` via `find_training_sessions()`
  - 0 matches → error message
  - 1 match → activity details displayed + `y/N` confirmation
  - N > 1 matches → numbered table (`activity_id`, sport, duration, TRIMP) + number prompt (same interaction pattern planned for the future web interface)
- `local/main_init_db.py` — bug fix: `hrv_training_sessions` was missing from `_TABLES`; `python local/main_init_db.py` was never creating the training sessions table

#### Tests

- `tests/database/test_repository.py` — 7 new tests: two activities on the same day (allowed), `save` returns a UUID `activity_id`, `delete_activity`, `delete_only_one_of_two`, `delete_nonexistent_returns_false`, `find_by_date`, `find_by_date_and_sport`
- `tests/analytics/test_training_load.py` — 6 new multi-activity tests: single date entry for two activities, TRIMP summed (30+20=50), higher ATL with two activities, `trimp=None` contributes 0, other dates not shifted, gap between two multi-activity days

---

### Added — v0.2.0 Phase 6 — Local scripts for Training load

- `local/main_training_load.py` — log a session → TRIMP → save → ATL/CTL/TSB plots:
  - Three TRIMP methods: `hrv` (readiness from the day's HRV measurement via `load_readiness_for_date`), `banister` (HR-reserve formula, requires `--hr-mean/max/rest`), `manual` (readiness entered via `--readiness`)
  - Readiness protocol selectable from the command line (`--protocol resting|orthostatic`)
  - `--readiness` fallback when no HRV measurement exists for the target date
  - `--dry-run` — simulation with no database writes
  - `--save-plot` — saves the 3 ATL/CTL/TSB plots as PNG files under `local/reports/`
- `local/main_training_load_report.py` — HTML ATL/CTL/TSB report over a period:
  - Period filter: `--from / --to` or `--last N` days
  - KPI summary (ATL, CTL, TSB, zone, CTL trend) + history table + 3 base64-encoded plots
  - `--open` — opens the report in the browser after generation
  - Output: `local/reports/<user>_training_load_<ts>.html`

---

### Added — v0.2.0 Phase 5 — Reporting Training load

- `reporting/training_load_report.py` — new module:
  - `table_training_load_history(training_load, caption_text) → pd.Styler` — dense daily ATL/CTL/TSB history table (one row per day); columns: `date | trimp | atl | ctl | tsb | tsb_zone`; CTL gradient green (high fitness = good); ATL gradient red (high fatigue = bad); `tsb_zone` cell coloured by physiological band using `_TSB_ZONE_COLORS`. Raises `ValueError` on empty input.
  - `summary_training_load(training_load) → dict` — scalar summary of the latest state; keys: `atl`, `ctl`, `tsb` (rounded to 2 d.p.), `tsb_zone` (string label), `ctl_trend` (`"increasing"` / `"stable"` / `"decreasing"` from 7-day CTL delta; default threshold 1.0 AU).
- `reporting/_core.py` — added `_TSB_ZONE_COLORS` palette (fresh_detraining / optimal / neutral / accumulated_fatigue / overload) matching the zone colour scheme in `training_load_plots.py`.
- `reporting/__init__.py` — exports `table_training_load_history`, `summary_training_load`
- Unit tests `TestTsbZoneLabel` (12), `TestCtlTrend` (6), `TestTableTrainingLoadHistory` (15), `TestSummaryTrainingLoad` (12) in `tests/reporting/test_training_load_report.py`

---

### Added — v0.2.0 Phase 4 — Visualisation ATL / CTL / TSB

- `visualization/training_load_plots.py` — new module:
  - `plot_atl_ctl_tsb(training_load, title, figsize) → Figure` — 2-panel figure: ATL (red) + CTL (blue) with shaded fill on top; TSB (purple) with 5 coloured zone bands and zero-reference line on bottom. Raises `ValueError` on empty input.
  - `plot_trimp_history(training_load, sessions, sport_colors, title, figsize) → Figure` — daily TRIMP bar chart coloured by sport type (optional sessions lookup); 7-day rolling mean line when ≥ 7 days of data; built-in palette for running/cycling/swimming/strength/trail/rowing; fallback colour for unknown types.
  - `plot_tsb_zones(training_load, title, figsize) → Figure` — TSB line with 5 physiological zone backgrounds (Fresh / Optimal / Neutral / Accumulated fatigue / Overload) from Coggan 2003 / Plews 2013; fill between TSB and zero.
- `visualization/__init__.py` — exports `plot_atl_ctl_tsb`, `plot_trimp_history`, `plot_tsb_zones`
- Unit tests `TestPlotAtlCtlTsb` (8), `TestPlotTrimpHistory` (10), `TestPlotTsbZones` (9) in `tests/visualization/test_training_load_plots.py`

---

### Added — v0.2.0 Phase 3 — ATL / CTL / TSB model

- `analytics/training_load.py` — additions to the training load module:
  - `compute_atl(trimp, tau=7) → np.ndarray` — 7-day EMA of TRIMP (acute fatigue). Initial condition: 0. Converges to TRIMP at steady state.
  - `compute_ctl(trimp, tau=42) → np.ndarray` — 42-day EMA of TRIMP (chronic fitness). Decays ~6× slower than ATL.
  - `compute_tsb(ctl, atl) → np.ndarray` — TSB = CTL − ATL (form / freshness). Negative = accumulated fatigue.
  - `class TrainingLoad` — end-to-end container built from session dicts:
    - `from_sessions(sessions, tau_atl=7, tau_ctl=42) → TrainingLoad` — builds a dense daily date range from the first to last session; gaps filled with TRIMP=0; `trimp=None` treated as 0.
    - `to_dataframe() → pd.DataFrame` — columns: `date | trimp | atl | ctl | tsb` (requires `pip install cardiolab[analysis]`).
- `analytics/__init__.py` — exports `compute_atl`, `compute_ctl`, `compute_tsb`, `TrainingLoad`
- Unit tests `TestComputeAtl` (8), `TestComputeCtl` (5), `TestComputeTsb` (5), `TestTrainingLoad` (12) in `tests/analytics/test_training_load.py`

---

### Added — v0.2.0 Phase 2 — TRIMP calculation

- `analytics/training_load.py` — new module for training load computation
  - `trimp_hrv_based(duration_min, readiness_score) → float` — primary TRIMP: `duration × (1 − readiness/100)`. Validates input strictly (raises `ValueError` on invalid range). Reference: Manzi V et al. (2009).
  - `trimp_banister(duration_min, hr_mean, hr_max, hr_rest, sex) → float` — Banister (1991) HR-reserve formula; `b=1.92` (male) / `b=1.67` (female); HRR clamped to [0, 1]. Fallback for HR-sensor data.
  - `load_readiness_for_date(user_id, date, repo, baseline, protocol) → float | None` — strict single-protocol lookup; `"resting"` reads resting table, `"orthostatic"` reads orthostatic table and uses the **supine phase** RMSSD. Returns `None` when no session found for the date. Never falls back to the other protocol.
- `analytics/__init__.py` — exports `trimp_hrv_based`, `trimp_banister`, `load_readiness_for_date`
- Unit tests `TestTrimpHrvBased` (12 tests) and `TestTrimpBanister` (10 tests) in `tests/analytics/test_training_load.py`
- Integration tests `TestLoadReadinessForDateIntegration` (6 tests: resting round-trip, neutral baseline, date not found, orthostatic round-trip, date not found, protocol isolation)

---

### Added — v0.2.0 Documentation — Training load

- `docs/training_load/index.md` — overview and navigation for the training load module
- `docs/training_load/training_sessions.md` — purpose, DB schema, repository API (`create`, `save`, `load`), daily workflow, custom table name
- `docs/training_load/atl_ctl_tsb.md` — full model documentation: TRIMP formulas (HRV-based and Banister), protocol consistency rule, ATL/CTL/TSB EMA formulas with tau constants, TSB zones table, rest-day handling, numerical example, data requirements, references (Banister 1975/1991, Morton 1990, Manzi 2009, Plews 2013)

---

### Added — v0.2.0 Phase 1 — Training sessions (DB layer)

- `database/repository.py` — `_TRAINING_SESSIONS_COLUMNS` column registry for the new `training_sessions` table (`user_id | date | duration_min | sport_type | trimp | notes`, UNIQUE `(user_id, date)`)
- `HRVRepository.create_training_sessions_table()` — idempotent table creation (`CREATE TABLE IF NOT EXISTS`)
- `HRVRepository.save_training_session(user_id, date, duration_min, sport_type, trimp, notes)` — upsert on `(user_id, date)`; `trimp` nullable (computed later when readiness is available)
- `HRVRepository.load_training_sessions(user_id) → list[dict]` — sessions sorted ascending by date; keys: `date`, `duration_min`, `sport_type`, `trimp`, `notes`
- `training_sessions_table_name` parameter added to `HRVRepository.__init__()` and `HRVRepository.from_env()` (default `"hrv_training_sessions"`)
- Integration tests `TestTrainingSessionsIntegration` (4 tests: round-trip, upsert, date ordering, `trimp=None` accepted)

---

### Planned — v0.2.0 Training load (ATL / CTL / TSB)

**DB change:** one new table `training_sessions` — zero modification to the existing 7 tables.

**Protocol consistency rule:** the readiness score feeding TRIMP is drawn from a single primary protocol chosen at setup (`"resting"` or `"orthostatic"`), never mixed. Switching protocol resets the readiness series; the two series are never crossed in baseline or TRIMP computation. When `"orthostatic"` is chosen, the supine-phase HRV (not the ΔHR score) feeds the baseline.

#### Phase 2 — TRIMP calculation
- `analytics/training_load.py`
  - `trimp_hrv_based(duration_min, readiness_score) → float` — `duration × (1 − readiness/100)`. References: Manzi V et al. (2009)
  - `trimp_banister(duration_min, hr_mean, hr_max, hr_rest) → float` — classical Banister 1991 formula for sensors providing effort HR
- `load_readiness_for_date(user_id, date, repo, baseline, protocol: Literal["resting", "orthostatic"]) → float | None` — strict, no cross-protocol fallback

#### Phase 3 — ATL / CTL / TSB
- `compute_atl(sessions_df, tau=7) → pd.Series` — 7-day EMA (acute fatigue). References: Banister EW et al. (1991); Morton RH et al. (1990)
- `compute_ctl(sessions_df, tau=42) → pd.Series` — 42-day EMA (chronic fitness)
- `compute_tsb(ctl, atl) → pd.Series` — TSB = CTL − ATL (form)
- `class TrainingLoad` with `.from_sessions()` and `.to_dataframe()` — `date | trimp | atl | ctl | tsb`
- Rest days contribute TRIMP = 0 — ATL decays faster than CTL naturally

#### Phase 4 — Visualization
- `visualization/training_load_plots.py`
  - `plot_atl_ctl_tsb()` — dual-axis: CTL + ATL top, TSB zones bottom
  - `plot_trimp_history()` — TRIMP bars coloured by sport type
  - `plot_tsb_zones()` — coloured zone bands (overload / optimal / fresh / detraining)

#### Phase 6 — Local scripts ✅
- `local/main_training_load.py` — log session → TRIMP → save → ATL/CTL/TSB plots
- `local/main_training_load_report.py` — HTML ATL/CTL/TSB report over a period

---

### Planned — v0.3.0 Additional sensors

**DB change:** none — new data maps to existing `training_sessions` and `hrv_raw_sessions`.

#### Phase 1 — Garmin
- `sensors_tools/garmin.py` — `parse_garmin_fit()`, `parse_garmin_csv()`, `extract_training_session_garmin()`
- Optional dependency: `fitparse` as `[garmin]` extra in `pyproject.toml`

#### Phase 2 — Apple Health
- `sensors_tools/apple_health.py` — `parse_apple_health_export()`, `extract_hrv_samples()`

#### Phase 3 — HRV4Training
- `sensors_tools/hrv4training.py` — `parse_hrv4training_csv()`, `to_rrseries()`

#### Phase 4 — Sensor documentation
- `docs/sensors/polar.md`, `garmin.md`, `apple_health.md`, `hrv4training.md`

---

### Planned — v0.4.0 Statistical intelligence

**DB change:** optional `anomaly_score FLOAT` column on protocol tables via `ALTER TABLE` — not required.

> GMM / HMM and ARIMA excluded: biological variance of HRV makes short-term prediction unreliable; clustering requires data volumes unlikely before 100+ longitudinal sessions.

#### Phase 1 — Multivariate anomaly detection (Mahalanobis)
- `analytics/anomaly.py` additions — `mahalanobis_distance()`, `is_multivariate_anomaly()`, `anomaly_report()`

#### Phase 2 — Trend analysis
- `analytics/trends.py` — `linear_trend()`, `detect_sustained_decline()`, `trend_report()`

#### Phase 3 — Statistical visualisation
- `visualization/statistical_plots.py` — `plot_anomaly_timeline()`, `plot_trend_overlay()`

---

### Out of scope — parallel repositories

| Project | Depends on | Can start |
|---------|-----------|-----------|
| `cardioanalysis-api` (FastAPI, new repo) | cardiolab ≥ v0.2.0 via PyPI | After v0.2.0 published |
| Web interface (new repo) | `cardioanalysis-api` stable | After API v1 stable |

---

## [0.1.0] - 2026-05-28

First release. The package covers the full analysis pipeline from raw RR
intervals to clinical reporting, across six validated physiological protocols.

### Added — Core signals

- `signals/rr.py` — `RRSeries`: typed representation of RR intervals with
  input validation (range, length), heart-rate conversion, and filtering helpers.
- `signals/ecg.py` — `ECGSignal`: ECG signal loader with R-peak detection and
  RR extraction via `scipy`.

### Added — HRV feature extraction

- `features/time_domain.py` — RMSSD, SDNN, SD1, SD2, SD1/SD2 ratio, pNN50,
  mean HR. Fully vectorised via NumPy.
- `features/frequency_domain.py` — Power spectral density (VLF, LF, HF, LF/HF
  ratio) computed by FFT and Lomb-Scargle. Named physiological band constants.
- `features/nonlinear.py` — DFA α1 (log-log slope), approximate entropy (ApEn),
  sample entropy (SampEn), Poincaré SD1/SD2.

### Added — Clinical protocols

- `protocols/resting.py` — Resting HRV analysis. Computes a multi-domain score
  and fitness category from a `RRSeries` and user demographics.
- `protocols/orthostatic.py` — Active orthostatic test (supine → standing).
  Computes HR delta, vagal reactivity index, and clinical interpretation.
- `protocols/cardiac_coherence.py` — Cardiac coherence analysis. Resonance
  frequency, peak power, coherence score (McCraty / HeartMath standard).
- `protocols/hrr.py` — Heart Rate Recovery. HRR60 and HRR120 with Cole et al.
  1999 clinical categories.
- `protocols/cardiac_drift.py` — Cardiac drift by linear regression over sliding
  windows. Drift rate (bpm/min), magnitude, R², and clinical interpretation.
- `protocols/vo2max.py` — VO2max estimation via three validated models: Uth
  (requires HRmax), Esco-Flatt (HRV-derived), and ln-RMSSD (Nunan). ACSM 2022
  fitness categories.

### Added — Protocol-specific scores

Five scoring functions in `analytics/scoring.py`, each mapping a protocol's
primary metric to a normalised [0–100] scale using published clinical
thresholds. No personal baseline required.

- `hrr_score(hrr_60)` — maps HRR1 (bpm drop at 60 s) to [0–100]. Inflection
  at 18 bpm (mid-normal range). Reference: Cole et al. (1999), *NEJM* 341(18).
- `coherence_score_100(coherence_score)` — remaps the raw coherence percentage
  with amplified discrimination around 60 % (good coherence threshold).
  Reference: Lehrer & Gevirtz (2014), *Front. Psychol.* 5:756.
- `drift_score(drift_rate)` — inverted exponential score from drift rate
  (bpm/min); 0 bpm/min → 100 pts, ≥ 3 bpm/min → ~17 pts.
  Reference: Coyle & González-Alonso (2001), *Exerc. Sport Sci. Rev.* 29(2).
- `vo2max_score(vo2max)` — sigmoid centred at 43 mL/kg/min (average adult
  "Good" ACSM category). Reference: ACSM (2022), *Guidelines for Exercise
  Testing and Prescription*, 11th ed.
- `orthostatic_score(hr_response, hf_response_pct)` — composite autonomic
  score: 80 % ΔHR (U-shaped, optimal 10–25 bpm, POTS threshold at 30 bpm) +
  20 % HF vagal-withdrawal (normal range −30 % to −60 %).
  References: Brignole et al. (2018), ESC Guidelines, *Eur. Heart J.*; Sheldon
  et al. (2015), HRS expert consensus on POTS, *Heart Rhythm* 12(6);
  Task Force ESC/NASPE (1996), *Circulation* 93(5).

`score: float = 0.0` field present on all six protocol result dataclasses
(`HRVFeatures`, `HRRResult`, `CoherenceResult`, `DriftResult`, `VO2maxResult`,
`OrthostaticResult`, `OrthostaticRecord`).

### Added — Analytics

- `analytics/baseline.py` — User baseline computation from longitudinal history
  (rolling statistics).
- `analytics/anomaly.py` — Z-score anomaly detection on HRV indicators.
- `analytics/scoring.py` — Composite multi-domain HRV readiness score
  (`readiness_score_multi`, `readiness_score_nonlinear`,
  `readiness_score_composite`, `readiness_score_oura`) + five protocol-specific
  absolute scores (see above).
- `analytics/trends.py` — Longitudinal trend analysis (slope, direction).

### Added — Visualization

- `visualization/rr_plots.py` — Time-series plot of RR intervals with ectopic
  beat markers.
- `visualization/spectral_plots.py` — Power spectral density plots (FFT /
  Lomb-Scargle) with physiological band overlays (VLF, LF, HF).
- `visualization/nonlinear_plots.py` — Poincaré scatter plot and DFA log-log
  regression.
- `visualization/resting_plots.py` — Longitudinal evolution of resting HRV
  indicators across sessions.
- `visualization/coherence_plots.py` — Coherence spectrogram and session score
  timeline.
- `visualization/hrr_plots.py` — HR recovery curve with HRR60/HRR120 markers
  and reference bands.
- `visualization/drift_plots.py` — Drift trajectory with linear regression
  overlay and magnitude annotation.
- `visualization/vo2max_plots.py` — Side-by-side comparison of three VO2max
  model estimates with ACSM category bands.
- `visualization/dashboard_plots.py` — Global dashboard functions and
  per-protocol mini-dashboards (resting, orthostatic, coherence, HRR, drift,
  VO2max) plus `plot_score_evolution()`: generic [0–100] score timeline
  compatible with any protocol result carrying a `.score` attribute. Includes
  coloured zone backgrounds, per-session coloured dots, numeric annotations,
  and a rolling-average band (≥ 3 sessions).

### Added — Tabular reporting

Nine `pd.Styler`-based functions exportable to HTML, Excel, or Jupyter display:

- `reporting/resting.py` — `table_resting_history`, `table_resting_session`.
- `reporting/orthostatic.py` — `table_orthostatic_comparison` (supine vs.
  standing with deltas), `table_orthostatic_history`.
- `reporting/hrr.py` — `table_hrr_history`.
- `reporting/drift.py` — `table_drift_history`.
- `reporting/coherence.py` — `table_coherence_history` (derived category column:
  low / moderate / high).
- `reporting/vo2max.py` — `table_vo2max_history`, `table_vo2max_session`.
- Shared colour helpers in `reporting/_core.py`: green-to-red gradients for
  every clinical indicator, category palette highlighting.

### Added — Database persistence

- `database/repository.py` — Named-query repository pattern for all six
  protocols; upsert-safe inserts and fetch by user. Seven tables:
  `hrv_features`, `hrv_orthostatic`, `hrv_coherence`, `hrv_hrr`, `hrv_drift`,
  `hrv_vo2max`, `hrv_raw_sessions`.
- `hrv_raw_sessions` — stores the full RR interval array (PostgreSQL `FLOAT[]`)
  alongside provenance metadata (device, source file, JSONB). Unique key:
  `(user_id, session_date, protocol)`. Enables protocol reprocessing without
  original files and powers mini-dashboard visualisations from the database.

### Added — I/O and sensors

- `io/export.py` — Export protocol results to CSV and JSON.
- `sensors_tools/polar.py` — Parser for Polar RR export format (`.txt`).
- `scripts/import_rr.py` — CLI script to import RR data files into PostgreSQL.

### Fixed

- `analytics/scoring.py` — `readiness_score_multi()` now guarantees output in
  [0, 100]. The previous implementation could yield values slightly outside
  this range in pathological inputs due to unclamped sub-score arithmetic.
- `database/repository.py` — `_register_numpy_adapters()` called in
  `__enter__()` to fix a `psycopg2` serialisation failure with NumPy 2.x
  (`numpy.int64` / `numpy.float64` are no longer transparently coerced to
  Python scalars by the adapter).
- `protocols/resting.py` — `PhysiologicalWarning` raised when recording
  duration falls below the 300 s recommended minimum for resting HRV analysis
  (Task Force 1996). Consistent with similar guards in coherence, HRR, and
  drift protocols.
- `protocols/orthostatic.py` — `OrthostaticRecord.to_flat_dict()` and
  `to_reporting_row()` now mirror `OrthostaticResult` field-for-field, enabling
  duck-typed reporting and CSV/JSON export from DB-loaded records.

### Added — Quality and tooling

- **1 190 unit tests** (pytest); integration tests auto-activate when
  `DB_HOST_TEST` is set in the environment, auto-skip in GitLab CI.
- Full PostgreSQL integration test suite for all seven repository protocols:
  resting, orthostatic, coherence, HRR, drift, VO2max, and raw sessions.
  Each class exercises round-trip persistence, upsert idempotency, `score`
  preservation, and type-specific edge cases (NaN, `bool`, string categories).
- `tests/conftest.py` — `.env` loading via `python-dotenv` at pytest start-up,
  allowing integration tests to pick up database credentials without manual
  environment exports.
- **Zero ruff errors** — rules E, F, I, B, UP, SIM, D, N, S enforced.
- `pipeline-notebook.ipynb` — end-to-end Jupyter pipeline covering all six
  protocols: acquisition → features → analysis → visualisation → reporting.
- Full API documentation under `docs/` (signal, protocol, visualization,
  reporting layers).
- `pyproject.toml` configured for `hatchling` build, `ruff` lint, `pytest`.

### DevOps

- Secret detection stage added to the centralised GitLab CI pipeline.
