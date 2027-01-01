# Training Sessions

## Purpose

A training session record is the atomic unit of the training load model.
It links a workout to its physiological cost (TRIMP) so that the ATL/CTL/TSB
time series can be computed.

Without sessions there is no TRIMP. Without TRIMP there is no ATL/CTL/TSB.

---

## What is a training session?

A session captures the minimum information needed to compute training load:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `user_id` | `TEXT` | yes | UUID identifying the athlete |
| `date` | `DATE` | yes | Date of the session |
| `duration_min` | `FLOAT` | recommended | Session duration in **minutes**, pauses excluded |
| `sport_type` | `TEXT` | optional | Code of the sports reference list (`"running"`, `"cycling"`, `"strength"`…) — validated on save, see [sports.md](sports.md) |
| `trimp` | `FLOAT` | nullable | Training Impulse — computed separately, stored here |
| `notes` | `TEXT` | optional | Free text (perceived exertion, conditions, …) |
| `source` | `TEXT` | optional | `"manual"` (entered by hand) or `"file"` (imported) — v0.17.0 |
| `start_time` | `TIMESTAMPTZ` | optional | Start of the session, with its time zone — v0.17.0 |
| `created_at` | `TIMESTAMPTZ` | automatic | When the session was added; `NULL` before v0.17.0 |

Several sessions on the same day are separate rows, each with its `activity_id`.
A user cannot have two sessions with the same `start_time`; sessions without one are
never compared.

> **Why `trimp` is nullable at save time**  
> TRIMP requires the readiness score of the same day, which comes from the HRV
> protocol. In practice the workflow is:  
> 1. Log the session immediately after the workout (TRIMP not yet known).  
> 2. Run the morning HRV protocol the next day.  
> 3. Recompute and update TRIMP for yesterday's session.  
> The column stays `NULL` until the readiness is available.

---

## Database schema

```sql
CREATE TABLE hrv_training_sessions (
    activity_id  TEXT PRIMARY KEY,   -- UUID, one row per activity
    user_id      TEXT    NOT NULL,
    date         DATE    NOT NULL,
    duration_min FLOAT,
    sport_type   TEXT,               -- reference code (see sports.md)
    trimp        FLOAT,
    notes        TEXT,
    rpe          SMALLINT CHECK (rpe IS NULL OR rpe BETWEEN 0 AND 10),  -- v0.5.0
    hr_mean      FLOAT,              -- v0.5.0
    hr_peak      FLOAT,              -- v0.10.0
    hr_peak_optical BOOLEAN,         -- v0.10.0
    source       TEXT CHECK (source IS NULL OR source IN ('manual', 'file')),  -- v0.17.0
    start_time   TIMESTAMPTZ,                -- v0.17.0
    created_at   TIMESTAMPTZ DEFAULT NOW(),  -- v0.17.0
    UNIQUE (user_id, start_time)
);
```

The table name defaults to `hrv_training_sessions` and is configurable via the
`training_sessions_table_name` parameter of `HRVRepository`.

---

## Repository API

All database interactions go through `HRVRepository`.

### Create the table

```python
with HRVRepository.from_env() as repo:
    repo.run_migrations()
```

Creates or upgrades every table; safe to call on every startup (applied migrations are
skipped). `create_training_sessions_table()` is only for a custom table name (see the
[migration guide](../database/migration_guide.md#custom-table-names)).

### Save a session

```python
with HRVRepository.from_env() as repo:
    repo.save_training_session(
        user_id="550e8400-e29b-41d4-a716-446655440000",
        date="2026-05-29",
        duration_min=52.0,
        sport_type="running",
        trimp=41.6,        # pass None if readiness not yet available
        notes="Easy endurance run, legs felt heavy",
        rpe=4,             # perceived effort 0–10 (optional, v0.5.0)
    )
```

Each call inserts a **new activity** and returns its `activity_id`: two calls
create two rows. An `rpe` outside 0–10 raises `ValueError` before anything is
written.

### Import a file only once

```python
from cardiolab.database import DuplicateSessionError
from cardiolab.sensors_tools import extract_training_session_garmin

s = extract_training_session_garmin("run.fit")
try:
    repo.save_training_session(
        user_id, "2026-12-30", s["duration_min"], s["sport"], hr_mean=s["hr_mean"],
        source="file", start_time=s["start_time"],
    )
except DuplicateSessionError:
    print("Already imported")   # nothing written, the transaction stays usable
```

`duration_min` is the time of the watch's timer, pauses excluded, since v0.17.2: the load is
proportional to it. `s["elapsed_min"]` includes the pauses. Sessions imported with an earlier
version keep their duration; correct it with `update_training_session`, then recompute the load.

`start_time` must have a time zone (`ValueError` otherwise). Sessions imported before
v0.17.0 have no start time: importing their file again creates a second session. The same
workout recorded by two watches is not recognised either.

### Load sessions

```python
with HRVRepository.from_env() as repo:
    sessions = repo.load_training_sessions(
        user_id="550e8400-e29b-41d4-a716-446655440000"
    )
```

Returns a `list[dict]` sorted ascending by date. Each dict contains:
`activity_id`, `date`, `duration_min`, `sport_type`, `trimp`, `notes`, `rpe`, `hr_mean`,
`hr_peak`, `hr_peak_optical`, `source`, `start_time` and `created_at` (both in UTC).

`load_training_session(user_id, activity_id)` returns a single session, or `None` if this
user has no such session.

Missing `trimp` values are returned as `None` and must be handled before
computing ATL/CTL/TSB (fill with `0` for rest-day equivalence, or recompute
once the readiness becomes available).

### Change or delete a session

```python
with HRVRepository.from_env() as repo:
    repo.update_training_session(user_id, activity_id, rpe=5)   # True if updated
    repo.update_training_session(user_id, activity_id, date="2026-12-29")
    repo.delete_training_session(user_id, activity_id)          # True if deleted
```

After a change of date, the load is not recomputed: with the `hrv` method it depends on the
readiness of the day, so compute it again and update `trimp`. `source`, `start_time` and
`created_at` cannot be changed: a file stays recognised after its date is corrected.

Both act only on the activities of `user_id`. For an activity that does not exist **or
belongs to another user**, nothing changes and they return `False`. `user_id` is required
since v0.16.0.

---

## Custom table name

Useful for testing or multi-environment setups:

```python
repo = HRVRepository.from_env(training_sessions_table_name="hrv_training_sessions_dev")
```

The environment variable `TRAINING_SESSIONS_TABLE_NAME` (if defined) is picked
up automatically by `from_env()`.

---

## Typical daily workflow

```
Morning
  └── HRV protocol (resting or orthostatic)
          → readiness_score computed and stored in protocol table

After workout
  └── activity_id = save_training_session(date=today, duration_min=..., trimp=None)

Evening / next morning
  └── load_readiness_for_date(date=yesterday, protocol="resting")
  └── trimp = trimp_hrv_based(duration_min, readiness_score)
  └── update_training_session(user_id, activity_id, trimp=trimp)
```

`load_readiness_for_date()` scores the session with the same function as the
readiness displayed in reports — `readiness_score_multi()` for resting,
`orthostatic_readiness_score()` (supine phase) for orthostatic — so the TRIMP
is consistent with the score the athlete sees. Before 0.3.2 it used the legacy
`readiness_score_oura()`: TRIMP values saved with the `hrv` method before 0.3.2
differ and can be recomputed with `reprocess_sessions()`.

See [atl_ctl_tsb.md](atl_ctl_tsb.md) for the full TRIMP computation.
