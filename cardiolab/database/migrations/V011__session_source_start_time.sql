-- V011 — Origin and start time of training sessions (cardiolab v0.17.0)
-- Three optional columns in hrv_training_sessions and a unique index, nothing else
-- changed: existing sessions keep NULL in the new columns. Safe to re-run.

-- source: 'manual' (entered by hand) or 'file' (imported); NULL = unknown.
ALTER TABLE hrv_training_sessions ADD COLUMN IF NOT EXISTS source TEXT
    CHECK (source IS NULL OR source IN ('manual', 'file'));

-- start_time: start of the session; recognises a file that was already imported.
ALTER TABLE hrv_training_sessions ADD COLUMN IF NOT EXISTS start_time TIMESTAMPTZ;

-- created_at: when the row was added. The default is set afterwards, so that the
-- existing sessions stay NULL instead of taking the date of this migration.
ALTER TABLE hrv_training_sessions ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ;
ALTER TABLE hrv_training_sessions ALTER COLUMN created_at SET DEFAULT NOW();

-- One session per user and start time. NULL values never conflict: any number of
-- sessions without a start time is accepted.
CREATE UNIQUE INDEX IF NOT EXISTS hrv_training_sessions_user_start_key
    ON hrv_training_sessions (user_id, start_time);
