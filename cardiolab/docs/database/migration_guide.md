# Database Migration Guide

cardiolab ships SQL migration files that evolve the PostgreSQL schema safely
across versions. Migrations are applied with a single call and are tracked in a
`schema_migrations` table so that they are never applied twice.

> **Upgrading to v0.4.0**: after `run_migrations()`, recompute stored sessions
> with the new pipeline — see [reprocessing.md](reprocessing.md).

---

## Quick start

```python
from cardiolab.database import HRVRepository

with HRVRepository.from_env() as repo:
    applied = repo.run_migrations()
    if applied:
        print("Applied:", applied)
    else:
        print("Database is up to date.")
```

Or with a bare psycopg2 connection:

```python
import psycopg2
from cardiolab.database import run_migrations

conn = psycopg2.connect(host="...", dbname="...", user="...", password="...")
applied = run_migrations(conn)
conn.close()
```

---

## How it works

1. On first call, `run_migrations` creates the `schema_migrations` table:

   ```sql
   CREATE TABLE IF NOT EXISTS schema_migrations (
       version    TEXT      PRIMARY KEY,
       applied_at TIMESTAMP DEFAULT NOW()
   );
   ```

2. It reads all `V*.sql` files bundled inside `cardiolab/database/migrations/`
   and compares them against the recorded versions.

3. Each pending migration is executed in its own transaction. On success its
   version is inserted into `schema_migrations`. If a migration fails, the
   database is left at the last successfully applied version and the exception
   propagates.

4. Re-running is always safe — already-applied migrations are skipped.

---

## Bundled migrations

| File | Version | Content |
|---|---|---|
| `V001__initial_schema.sql` | v0.1.0 | Creates all 7 base tables |
| `V002__add_apen_sampen_ortho_metrics.sql` | v0.1.x→v0.2.0 | Adds `apen`/`sampen` + orthostatic enrichment columns |
| `V003__add_training_sessions.sql` | v0.2.0 | Adds `hrv_training_sessions` table |
| `V004__add_user_profiles.sql` | v0.2.4 | Adds `user_profiles` table |
| `V005__add_signal_quality.sql` | v0.4.0 | Adds `quality JSONB` to `hrv_features`, `hrv_orthostatic`, `hrv_coherence`, `hrv_vo2max` ([signal quality](../features/signal_quality.md)) |
| `V006__training_load_and_ortho_readiness.sql` | v0.5.0 | Adds `rpe` (0–10) and `hr_mean` to `hrv_training_sessions` ([load methods](../training_load/atl_ctl_tsb.md)), `load_method` to `user_profiles`, `readiness_score` to `hrv_orthostatic` (score de forme of the supine phase) and `hr_max_source` to `hrv_vo2max` (`provided` / `tanaka`) |
| `V007__exercise_tests.sql` | v0.6.0 | Adds `hrv_dfa_thresholds` (DFA α1 thresholds or thresholds entered by hand — `source` `dfa` / `manual`, sport, intensity) and `hrv_lsct` (Lamberts submaximal cycle test, per-stage power / heart rate / RPE, HRR60) |
| `V008__autonomic_tests.sql` | v0.8.0 | Adds `hrv_autonomic_tests` (Ewing battery: deep breathing heart rate difference and E/I ratio, Valsalva ratio, 30:15 ratio, interpretations — one row per day, any test may be missing) |
| `V009__hr_max.sql` | v0.10.0 | Adds `hrv_hr_max_tests` (HRmax field test: highest heart rate held 5 s, sport, final effort, plateau, sensor, status) and `user_profiles.hr_max_source` (`provided` / `tanaka` / `field_test` / `observed`) |
| `V010__session_hr_peak.sql` | v0.10.0 | Adds `hr_peak` (highest heart rate held 5 s) and `hr_peak_optical` to `hrv_training_sessions` — the HRmax observed in sessions read from the database (`HRVRepository.observed_hr_max`) |
| `V011__session_source_start_time.sql` | v0.17.0 | Adds `source` (`manual` / `file`), `start_time` and `created_at` to `hrv_training_sessions`, and a unique index on `(user_id, start_time)` — a file already imported is recognised ([training sessions](../training_load/training_sessions.md)). Existing sessions keep `NULL`. **Required before using v0.17.0**, which reads these columns |

> **Development databases only** — the `hr_max_source` column was added to V006
> before the v0.5.0 release. A database that applied an earlier V006 (from the
> development branch) will not run it again; add the column once by hand:
>
> ```sql
> ALTER TABLE hrv_vo2max ADD COLUMN IF NOT EXISTS hr_max_source TEXT
>     CHECK (hr_max_source IS NULL OR hr_max_source IN ('provided', 'tanaka'));
> ```

---

## Reference schema and `create_*_table`

The **migrations are the reference schema**: create and upgrade a database with
`run_migrations()` only.

The `create_*_table()` methods build each table from the column registries of
`cardiolab/database/_schema.py`, at the latest schema. They exist for **custom table names** (below)
and for the integration tests. Since v0.11.0, the integration test
`TestSchemaConcordance` creates every table both ways in a temporary schema and fails
when a column or a type differs — a column added to a registry without its migration,
or the other way round.

## Custom table names

If you configured non-default table names when initialising `HRVRepository`,
the SQL migration files use the default names (`hrv_features`, `hrv_orthostatic`,
etc.). `create_*_table()` creates a missing custom table at the latest schema, but
does nothing on an existing one (`CREATE TABLE IF NOT EXISTS`): to upgrade it, run the
`ALTER TABLE` statements of the new migrations manually against your table names, or
subclass `HRVRepository` and override `run_migrations`.

---

## Writing your own migration

Create a file `V007__<description>.sql` (next free number) in `cardiolab/database/migrations/`
(or in a local copy of the migrations directory) and apply it via
`run_migrations`. Use `ADD COLUMN IF NOT EXISTS` to make alterations idempotent:

```sql
-- V007__add_my_column.sql
ALTER TABLE hrv_features ADD COLUMN IF NOT EXISTS my_column FLOAT;
```

> **Note:** only increment the version number — never modify an already-applied
> migration file. Changes to applied files are ignored by the runner.

---

## Adding a protocol table (contributors)

Since v0.3.3, every protocol table keyed by `UNIQUE(user_id, date)` is described
by a `_ProtocolTable` specification; the generic `HRVRepository._create`, `_upsert`
and `_select` methods do the SQL. Since v0.11.0 the code is split by role in
`cardiolab/database/`:

| File | Holds |
|---|---|
| `repository.py` | `HRVRepository`: connection, factory, migrations, generic operations |
| `_schema.py` | Column registries, `USER_DATA_TABLE_ATTRS`, identifier validation |
| `_rows.py` | `OrthostaticRecord`, conversions result ↔ row (`_*_from_row`) |
| `_tables.py` | `_ProtocolTable` specifications, query builders, psycopg2 adapters |
| `_protocols.py` | Methods of the protocol tables (`create_*` / `save_*` / `load_*`) |
| `_sessions.py` | Methods of the raw RR sessions and training sessions |
| `_profiles.py` | Methods of the user profiles and of the right to erasure |

Imports from `cardiolab.database.repository` are unchanged. Adding a protocol
takes five small steps:

1. **Column registry** (`_schema.py`) — `_MYPROTO_COLUMNS = {"user_id": "TEXT NOT NULL",
   "date": "DATE NOT NULL", ...}`. Name each metric column **exactly like the
   attribute of the result dataclass**: rows are written with
   `getattr(result, column)` and read back with `Result(**row)`.
2. **`from_row` function** (`_rows.py`) — `_myproto_from_row(r: dict) -> MyResult`, converting
   `date` to `str` and restoring the defaults of nullable columns (`NaN`, `0.0`…).
3. **Specification** (`_tables.py`) — `_MYPROTO = _ProtocolTable("myproto_table_name",
   _MYPROTO_COLUMNS, _myproto_from_row)`, plus a `myproto_table_name` argument in
   `HRVRepository.__init__` / `from_env`.
4. **Public methods** (`_protocols.py`) — one-liners: `create_myproto_table()` →
   `self._create(_MYPROTO)`, `save_myproto()` →
   `self._upsert(_MYPROTO, (user_id, date, *_MYPROTO.values(result)))`,
   `load_myproto()` → `self._select(_MYPROTO, user_id)`.
5. **User data list** (`_schema.py`) — add `"myproto_table_name"` to `USER_DATA_TABLE_ATTRS`,
   before `raw_sessions_table_name`: every table with a `user_id` column must be
   erased by `delete_user_data()` (right to erasure). The integration test
   `TestUserTablesGuard` runs all migrations in an empty schema and fails if a
   table with a `user_id` column is missing from the list.

Then ship the matching `V00N__add_myproto.sql` migration (one schema change per
version), add `create_myproto_table` to the list of `TestSchemaConcordance`, and
write integration tests for the round trip. The same applies to a new column: the
registry and a new migration, never one without the other.

## Erasing a user (right to erasure)

`HRVRepository.delete_user_data(user_id)` deletes every row of a user from all user
tables (`user_data_tables()`, built from `USER_DATA_TABLE_ATTRS`) and returns the
number of deleted rows per table:

```python
with HRVRepository.from_env() as repo:
    counts = repo.delete_user_data(user_id)   # {"hrv_features": 112, ..., "user_profiles": 1}
```

- **All or nothing** — one transaction, committed when the `with` block exits; on any
  error the deletions already made are undone (savepoint) and the exception is raised.
- **Idempotent** — a second call, or a user without data, returns 0 for every table; a
  table that does not exist on the database counts as 0.
- **Order** — derived results, then training sessions, raw intervals, and the profile
  last, so the order stays valid if foreign keys to the profile are added.
- **Logs** — only the counts (`User data deleted: N rows in 9 tables`), never the
  `user_id`.


## Updating the readiness of orthostatic tests

`HRVRepository.update_orthostatic_readiness(user_id, scores)` (v0.13.0) replaces only the
`readiness_score` of stored tests. Use it after adding, replacing or deleting a test: the
following ones are compared with it, but their other values do not change.

```python
with HRVRepository.from_env() as repo:
    repo.update_orthostatic_readiness(user_id, {"2026-12-18": 61.5})   # 1 test updated
```

Same transaction as the caller; a day without a test is ignored; a score outside 0–100
raises `ValueError` and nothing is written. The result is the one of
`reprocess_sessions(…, protocol="orthostatic")`, without analysing the recordings again.


## Deleting one measurement

`HRVRepository.delete_measurement(user_id, protocol, date)` (v0.12.0) deletes a single
measurement — for example a failed recording: the result row of that protocol on that
day, and the raw intervals stored under the same `(user_id, date, protocol)`.

```python
with HRVRepository.from_env() as repo:
    repo.delete_measurement(user_id, "resting", "2026-12-17")   # True; False if absent
```

| `protocol` | Result table |
|---|---|
| `resting`, `orthostatic`, `coherence`, `hrr`, `drift`, `vo2max` | `hrv_features`, `hrv_orthostatic`, `hrv_coherence`, `hrv_hrr`, `hrv_drift`, `hrv_vo2max` |
| `dfa_thresholds`, `lsct`, `autonomic_tests`, `hr_max_test` | `hrv_dfa_thresholds`, `hrv_lsct`, `hrv_autonomic_tests`, `hrv_hr_max_tests` |

The list is `cardiolab.database.MEASUREMENT_PROTOCOLS`; an unknown name raises
`ValueError`. Raw intervals are matched on the `protocol` given to `save_raw_session`,
so store them under these names.

- **Same transaction as the caller** — committed when the `with` block exits; on any
  error the part already deleted is undone (savepoint) and the exception is raised.
- **Nothing else changes** — other days, protocols and users are untouched; training
  sessions are not measurements and are not touched.
- **Later scores are not recomputed** — a resting or orthostatic score uses the
  previous days as its baseline: after deleting one, run
  `reprocess_sessions(repo, user_id, since=date)` (dry run first) — see
  [reprocessing](reprocessing.md).
