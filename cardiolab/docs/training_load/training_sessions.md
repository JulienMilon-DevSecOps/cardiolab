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
| `date` | `DATE` | yes | Date of the session (one per day maximum) |
| `duration_min` | `FLOAT` | recommended | Session duration in **minutes** |
| `sport_type` | `TEXT` | optional | Code of the sports reference list (`"running"`, `"cycling"`, `"strength"`…) — validated on save, see [sports.md](sports.md) |
| `trimp` | `FLOAT` | nullable | Training Impulse — computed separately, stored here |
| `notes` | `TEXT` | optional | Free text (perceived exertion, conditions, …) |

The pair `(user_id, date)` is unique — one session per user per day.
An upsert strategy is used: saving a session for an existing `(user_id, date)`
overwrites the previous values.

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
    rpe          SMALLINT CHECK (rpe IS NULL OR rpe BETWEEN 0 AND 10)  -- v0.5.0
);
```

Several activities on the same day are separate rows.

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

### Load all sessions

```python
with HRVRepository.from_env() as repo:
    sessions = repo.load_training_sessions(
        user_id="550e8400-e29b-41d4-a716-446655440000"
    )
```

Returns a `list[dict]` sorted ascending by date. Each dict contains:
`activity_id`, `date`, `duration_min`, `sport_type`, `trimp`, `notes`, `rpe`.

Missing `trimp` values are returned as `None` and must be handled before
computing ATL/CTL/TSB (fill with `0` for rest-day equivalence, or recompute
once the readiness becomes available).

### Change or delete a session

```python
with HRVRepository.from_env() as repo:
    repo.update_training_session(user_id, activity_id, rpe=5)   # True if updated
    repo.delete_training_session(user_id, activity_id)          # True if deleted
```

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
  └── save_training_session(date=today, duration_min=..., sport_type=..., trimp=None)

Evening / next morning
  └── load_readiness_for_date(date=yesterday, protocol="resting")
  └── trimp = trimp_hrv_based(duration_min, readiness_score)
  └── save_training_session(date=yesterday, trimp=trimp)   # upsert updates the value
```

`load_readiness_for_date()` scores the session with the same function as the
readiness displayed in reports — `readiness_score_multi()` for resting,
`orthostatic_readiness_score()` (supine phase) for orthostatic — so the TRIMP
is consistent with the score the athlete sees. Before 0.3.2 it used the legacy
`readiness_score_oura()`: TRIMP values saved with the `hrv` method before 0.3.2
differ and can be recomputed with the same upsert.

See [atl_ctl_tsb.md](atl_ctl_tsb.md) for the full TRIMP computation.
