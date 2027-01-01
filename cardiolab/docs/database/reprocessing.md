# Reprocessing the history — `reprocess_sessions()`

Added in v0.4.0. Module: `cardiolab.database.reprocess`.

v0.4.0 changes computed values: artefacts are corrected instead of deleted,
Lomb-Scargle is the default spectral method, every session gets a signal
quality index. Without reprocessing, the history would mix two pipelines and
distort baselines, scores and trends.

The raw RR intervals of every session are kept in `hrv_raw_sessions` (since
v0.1.0). `reprocess_sessions()` recomputes the stored results from them.

---

## Migration from v0.3.x

1. Upgrade cardiolab, then apply the migrations (V005 adds the `quality`
   column):

   ```python
   with HRVRepository.from_env() as repo:
       repo.run_migrations()
   ```

2. Dry run — see what would change:

   ```python
   from cardiolab.database import HRVRepository, reprocess_sessions

   with HRVRepository.from_env() as repo:
       report = reprocess_sessions(repo, user_id)
   print(report.summary())
   ```

3. Write:

   ```python
   with HRVRepository.from_env() as repo:
       report = reprocess_sessions(repo, user_id, dry_run=False)
   ```

Local pipeline: `python local/main_reprocess.py` (dry run), then `--apply`.
Example: `examples/16_reprocess_history.py`.

---

## Only the training loads — `recompute_training_loads()`

Added in v0.17.0. After a change of load method, main protocol, heart rates or sex in the
profile, every load must be recomputed — not the measurements. This function reads the
stored readiness scores and analyses no recording:

```python
from cardiolab.database import HRVRepository, recompute_training_loads

with HRVRepository.from_env() as repo:
    repo.update_user_profile(user_id, load_method="rpe")
    report = recompute_training_loads(repo, user_id)   # dry_run=True to count only
report.to_dict()
# {"method": "rpe", "changed": 40, "unchanged": 0, "pending": 12, "cleared": 12, "dry_run": False}
```

- **Writes by default**, unlike `reprocess_sessions()`, and never commits: in the caller's
  transaction, the profile and the loads change together or not at all.
- `pending`: sessions without the data of the method. `cleared`: those of them that lose a
  stored load.
- Without a profile, nothing is changed (`method` is `None`). An inconsistent profile
  (`hr_max` ≤ `hr_rest` with `banister`) raises `ValueError` before any write.

---

## What it does

For each session of `hrv_raw_sessions`, in chronological order:

1. The raw RR series is analysed with `analyse_session()` — the same pipeline
   as an import:

   | Protocol | Analysis |
   |----------|----------|
   | resting, orthostatic | `auto_clean=True` (artefact correction), `method="lomb"` |
   | coherence, VO2max | RR series corrected first (`correct_artifacts()`) |
   | HRR, cardiac drift | as recorded (heart-rate based) |

2. The score is recomputed with `session_score()`. The resting readiness
   score uses a baseline made of the **previous** sessions, already
   reprocessed (`poor` sessions excluded); the other protocols use absolute
   thresholds. Orthostatic sessions also get their **score de forme**
   (`readiness_score`, v0.5.0): the supine phase against the previous supine
   phases, already reprocessed.
3. The result replaces the stored one (upsert on `(user_id, date)`).

VO2max sessions keep the HRmax **provided** with their stored estimation (Uth
model); otherwise `hr_max=`, then the profile's `hr_max`, then the Tanaka
prediction from the profile's `birth_year` (a stored Tanaka value is predicted
again, never kept as a provided one). Categories and scores use the profile's age
and sex (FRIEND norms, v0.5.0) — fill them in before reprocessing.

---

## Guarantees

| Point | Behaviour |
|-------|-----------|
| Dry run | Default (`dry_run=True`): report only, nothing written |
| Transaction | Writes happen inside the caller's `with HRVRepository` block — committed together at the end, rolled back on any database error |
| Idempotence | A second run reports every session as `unchanged` and writes nothing |
| Failed analysis | Session reported `failed` (e.g. no orthostatic transition); its stored row is kept |
| No raw RR | Stored sessions without raw intervals (Apple Health import, SDNN only) are listed in `report.skipped`, left untouched — and still used in the resting baseline |
| `since=` | Only sessions on or after the date are reprocessed; earlier ones still feed the baseline |
| Training loads | Full run only (`protocol=None`): every load recomputed with the profile's `load_method`; a session without the data of that method becomes **pending** — its load is cleared, never kept from another method. No profile → loads untouched (`report.notes`) |

---

## Report

```python
report.summary()
# Reprocessing (dry run — nothing written, spectral method: lomb)
#   resting       42 sessions — 41 changed, 0 unchanged, 1 new, 0 failed, 2 without raw RR
#   orthostatic   12 sessions — 12 changed, 0 unchanged, 0 new, 0 failed, 0 without raw RR

report.sessions[0].deltas()     # {"rmssd": (78.5, 41.1), "score": (50.0, 61.2), …}
report.to_rows()                # one row per session and metric, with % change
report.count("changed"); report.written; report.skipped
```

Compared metrics per protocol: `KEY_METRICS` (e.g. resting: RMSSD, mean HR,
HF, LF/HF, DFA α1, SampEn, score) plus the quality grade.

---

## Parameters

| Parameter | Default | Effect |
|-----------|---------|--------|
| `protocol` | `None` (all) | One protocol only |
| `since` | `None` | First date reprocessed (ISO) |
| `dry_run` | `True` | `False` to write |
| `method` | `"lomb"` | Spectral method for resting and orthostatic |
| `auto_clean` | `True` | Artefact correction before analysis |
| `hr_max` | `None` | Maximal HR for VO2max estimations without one |
