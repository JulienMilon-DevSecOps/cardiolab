"""``HRVRepository`` methods of the raw RR sessions and the training sessions."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from datetime import date as date_type

from psycopg2 import sql
from psycopg2.extras import Json

from cardiolab.analytics.hr_max import (
    ObservedHRMax,
    observed_from_peaks,
)
from cardiolab.analytics.training_load import validate_rpe
from cardiolab.database._schema import (
    _TRAINING_SESSIONS_COLUMNS,
    _TRAINING_SESSIONS_DATA_COLUMNS,
    _TRAINING_SESSIONS_SELECT_COLUMNS,
    _TRAINING_SESSIONS_UPDATE_COLUMNS,
)
from cardiolab.signals.rr import RRSeries
from cardiolab.sports import validate_sport


def _check_user_id(user_id: str) -> None:
    """Raise ValueError unless ``user_id`` is a non-empty string."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("user_id must be a non-empty string")


#: Accepted values of ``source`` for a training session.
SESSION_SOURCES: tuple[str, ...] = ("manual", "file")


class DuplicateSessionError(ValueError):
    """The user already has a training session starting at the same time."""


def _check_source(source: str | None) -> None:
    """Raise ValueError unless ``source`` is ``None`` or a known origin."""
    if source is not None and source not in SESSION_SOURCES:
        raise ValueError(
            f"Unknown source: {source!r}. Accepted: {list(SESSION_SOURCES)}"
        )


def _check_start_time(start_time: datetime | None) -> None:
    """Raise ValueError unless ``start_time`` is ``None`` or has a time zone."""
    if start_time is None:
        return
    if not isinstance(start_time, datetime) or start_time.utcoffset() is None:
        raise ValueError("start_time must be a datetime with a time zone")


def _check_date(date) -> None:
    """Raise ValueError unless ``date`` is an ISO date string or a ``date``."""
    if isinstance(date, str):
        try:
            date_type.fromisoformat(date)
        except ValueError:
            raise ValueError(f"Invalid date: {date!r} (expected YYYY-MM-DD)") from None
    elif not isinstance(date, date_type) or isinstance(date, datetime):
        raise ValueError("date must be an ISO date string (YYYY-MM-DD)")


def _session_from_row(row: tuple) -> dict:
    """Training session as a dict: date as an ISO string, times in UTC."""
    session = dict(zip(_TRAINING_SESSIONS_SELECT_COLUMNS, row, strict=True))
    session["date"] = str(session["date"])
    for key in ("start_time", "created_at"):
        if session[key] is not None:
            session[key] = session[key].astimezone(UTC)
    return session


class _SessionsMixin:
    """Raw RR sessions and training sessions."""

    # ── Raw sessions — schema ────────────────────────────────────────────

    def create_raw_sessions_table(self) -> None:
        """Create the raw RR sessions table if it does not already exist.

        The table stores the raw RR interval array (in milliseconds) for every
        recorded session together with provenance metadata.  It is the
        **source of truth** for all protocol analyses: having the raw signal
        allows reprocessing with different parameters (spectral method, clean
        thresholds, …) without re-importing original files.

        Schema::

            hrv_raw_sessions (
                id           SERIAL PRIMARY KEY,
                user_id      TEXT      NOT NULL,
                session_date DATE      NOT NULL,
                protocol     TEXT      NOT NULL,
                rr_intervals FLOAT[]   NOT NULL,   -- ms, one value per beat
                source_file  TEXT,                  -- original filename
                device       TEXT DEFAULT 'hrv_elite',
                duration_sec FLOAT,                 -- total recording duration
                beat_count   INT,                   -- len(rr_intervals)
                created_at   TIMESTAMP DEFAULT NOW(),
                metadata     JSONB     DEFAULT '{}',
                UNIQUE(user_id, session_date, protocol)
            )

        The ``UNIQUE(user_id, session_date, protocol)`` constraint mirrors the
        key used by all protocol tables, enabling natural joins and safe
        upserts.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        query = sql.SQL(
            "CREATE TABLE IF NOT EXISTS {table} (\n"
            "    id           SERIAL PRIMARY KEY,\n"
            "    user_id      TEXT      NOT NULL,\n"
            "    session_date DATE      NOT NULL,\n"
            "    protocol     TEXT      NOT NULL,\n"
            "    rr_intervals FLOAT[]   NOT NULL,\n"
            "    source_file  TEXT,\n"
            "    device       TEXT      DEFAULT 'hrv_elite',\n"
            "    duration_sec FLOAT,\n"
            "    beat_count   INT,\n"
            "    created_at   TIMESTAMP DEFAULT NOW(),\n"
            "    metadata     JSONB     DEFAULT '{{}}',\n"
            "    UNIQUE(user_id, session_date, protocol)\n"
            ");"
        ).format(table=sql.Identifier(self.raw_sessions_table_name))

        with self._conn_or_raise().cursor() as cur:
            cur.execute(query)

    # ── Raw sessions — write ─────────────────────────────────────────────

    def save_raw_session(
        self,
        rr: RRSeries,
        user_id: str,
        date: str,
        protocol: str,
        source_file: str | None = None,
        device: str = "hrv_elite",
        metadata: dict | None = None,
    ) -> None:
        """Save raw RR intervals for a session (upsert).

        Stores the full RR interval array in milliseconds alongside provenance
        metadata.  An existing row for the same ``(user_id, date, protocol)``
        is overwritten so repeated imports are safe.

        Args:
            rr: RR interval series to persist.  ``rr.intervals`` is converted
                to a plain Python list before insertion so that NumPy arrays
                are handled transparently.
            user_id: User identifier (UUID or string).
            date: ISO-format date string (``"YYYY-MM-DD"``).
            protocol: Protocol name (``"resting"``, ``"orthostatic"``, etc.).
            source_file: Original filename for traceability. Optional.
            device: Acquisition device name. Defaults to ``"hrv_elite"``.
            metadata: Arbitrary key-value pairs serialised as JSONB — e.g.
                ``{"method": "ar", "hr_max": 185.0}``. Defaults to ``{}``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        rr_list = [float(v) for v in rr.intervals]
        meta = Json(metadata or {})

        query = sql.SQL(
            "INSERT INTO {table} "
            "(user_id, session_date, protocol, rr_intervals, source_file, "
            " device, duration_sec, beat_count, metadata)\n"
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)\n"
            "ON CONFLICT (user_id, session_date, protocol) DO UPDATE SET\n"
            "    rr_intervals = EXCLUDED.rr_intervals,\n"
            "    source_file  = EXCLUDED.source_file,\n"
            "    device       = EXCLUDED.device,\n"
            "    duration_sec = EXCLUDED.duration_sec,\n"
            "    beat_count   = EXCLUDED.beat_count,\n"
            "    metadata     = EXCLUDED.metadata,\n"
            "    created_at   = NOW();"
        ).format(table=sql.Identifier(self.raw_sessions_table_name))

        with self._conn_or_raise().cursor() as cur:
            cur.execute(
                query,
                (
                    user_id,
                    date,
                    protocol,
                    rr_list,
                    source_file,
                    device,
                    rr.duration,
                    len(rr_list),
                    meta,
                ),
            )

    # ── Raw sessions — read ──────────────────────────────────────────────

    def load_raw_session(
        self,
        user_id: str,
        date: str,
        protocol: str,
    ) -> RRSeries | None:
        """Load raw RR intervals for a specific session.

        Args:
            user_id: User identifier.
            date: ISO date string (``"YYYY-MM-DD"``).
            protocol: Protocol name.

        Returns:
            A :class:`~cardiolab.signals.rr.RRSeries` reconstructed from the
            stored intervals, or ``None`` if no record exists for the given
            ``(user_id, date, protocol)`` triplet.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        query = sql.SQL(
            "SELECT rr_intervals, metadata\n"
            "FROM {table}\n"
            "WHERE user_id = %s AND session_date = %s AND protocol = %s;"
        ).format(table=sql.Identifier(self.raw_sessions_table_name))

        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id, date, protocol))
            row = cur.fetchone()

        if row is None:
            return None

        rr_intervals, metadata = row
        return RRSeries(
            intervals=rr_intervals,
            metadata=metadata if isinstance(metadata, dict) else {},
        )

    def list_raw_sessions(
        self,
        user_id: str,
        protocol: str | None = None,
    ) -> list[dict]:
        """List stored raw sessions for a user.

        Args:
            user_id: User identifier.
            protocol: If provided, filter to sessions of that protocol only.

        Returns:
            List of dicts, one per session, sorted by ascending date.
            Each dict has keys: ``date``, ``protocol``, ``source_file``,
            ``device``, ``duration_sec``, ``beat_count``, ``created_at``,
            ``metadata``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        if protocol is not None:
            query = sql.SQL(
                "SELECT session_date, protocol, source_file, device,\n"
                "       duration_sec, beat_count, created_at, metadata\n"
                "FROM {table}\n"
                "WHERE user_id = %s AND protocol = %s\n"
                "ORDER BY session_date ASC;"
            ).format(table=sql.Identifier(self.raw_sessions_table_name))
            params = (user_id, protocol)
        else:
            query = sql.SQL(
                "SELECT session_date, protocol, source_file, device,\n"
                "       duration_sec, beat_count, created_at, metadata\n"
                "FROM {table}\n"
                "WHERE user_id = %s\n"
                "ORDER BY session_date ASC, protocol ASC;"
            ).format(table=sql.Identifier(self.raw_sessions_table_name))
            params = (user_id,)

        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

        return [
            {
                "date": str(row[0]),
                "protocol": row[1],
                "source_file": row[2],
                "device": row[3],
                "duration_sec": row[4],
                "beat_count": row[5],
                "created_at": str(row[6]) if row[6] else None,
                "metadata": row[7] if isinstance(row[7], dict) else {},
            }
            for row in rows
        ]

    # ── Training sessions — schema ────────────────────────────────────────

    def create_training_sessions_table(self) -> None:
        """Create the training sessions table if it does not already exist.

        Schema::

            activity_id  TEXT PRIMARY KEY   -- UUID generated in Python (uuid4)
            user_id      TEXT NOT NULL
            date         DATE NOT NULL
            duration_min FLOAT              -- duration in minutes
            sport_type   TEXT               -- e.g. "running", "cycling"
            trimp        FLOAT              -- nullable: computed later if readiness absent
            notes        TEXT               -- free-text notes
            rpe          SMALLINT           -- perceived effort 0–10 (v0.5.0), nullable
            hr_mean      FLOAT              -- mean HR of the session (v0.5.0), nullable

        Design rationale: one row per **activity**, not per day.  Multiple
        activities on the same day are each stored as independent rows, each
        with their own ``activity_id``.  ATL/CTL/TSB aggregation (TRIMP sum
        per day) is handled by :meth:`TrainingLoad.from_sessions
        <cardiolab.analytics.training_load.TrainingLoad.from_sessions>`.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        columns_sql = ",\n    ".join(
            f"{k} {v}" for k, v in _TRAINING_SESSIONS_COLUMNS.items()
        )
        query = sql.SQL(
            "CREATE TABLE IF NOT EXISTS {table} (\n"
            "    activity_id TEXT PRIMARY KEY,\n"
            "    {columns},\n"
            "    UNIQUE (user_id, start_time)\n"
            ");"
        ).format(
            table=sql.Identifier(self.training_sessions_table_name),
            columns=sql.SQL(columns_sql),
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query)

    # ── Training sessions — write ─────────────────────────────────────────

    def save_training_session(
        self,
        user_id: str,
        date: str,
        duration_min: float | None = None,
        sport_type: str | None = None,
        trimp: float | None = None,
        notes: str | None = None,
        rpe: int | None = None,
        hr_mean: float | None = None,
        hr_peak: float | None = None,
        hr_peak_optical: bool | None = None,
        source: str | None = None,
        start_time: datetime | None = None,
    ) -> str:
        """Insert a new training activity and return its ``activity_id``.

        Each call always inserts a **new row** — there is no upsert.  Multiple
        activities on the same day are each stored independently and identified
        by their ``activity_id``.  A session with a ``start_time`` is accepted
        once per user, so a file imported twice is refused; without one, the
        caller is responsible for not inserting duplicates when that matters
        (e.g. an interface should confirm before logging a second activity of
        the same sport on the same day).

        Args:
            user_id: User identifier.
            date: ISO date string (e.g. ``"2026-05-29"``).
            duration_min: Duration of the training session in minutes.
            sport_type: Sport — a code of :data:`cardiolab.sports.SPORTS`
                (``"running"``, ``"cycling"``…) or any name
                :func:`cardiolab.sports.validate_sport` recognises
                (« Course à pied », ``"vélo"``…). Always stored as the code.
                ``None`` means no sport.
            trimp: Pre-computed TRIMP value. May be ``None`` when the
                readiness score for the day is not available yet.
            notes: Free-text notes about the session.
            rpe: Perceived effort of the whole session, whole number 0–10
                (CR-10, Foster 2001). ``None`` = not entered. Added in 0.5.0.
            hr_mean: Mean heart rate of the session (bpm), for the Banister
                load. ``None`` = unknown. Added in 0.5.0.
            hr_peak: Highest heart rate held 5 s in the session (bpm) —
                ``extract_training_session_garmin(...)["hr_peak"]``. Feeds
                :meth:`observed_hr_max`. ``None`` = unknown. Added in 0.10.0.
            hr_peak_optical: ``True`` when the session was recorded with an
                optical (wrist) sensor — a less reliable peak. Added in 0.10.0.
            source: ``"manual"`` (entered by hand) or ``"file"`` (imported).
                ``None`` = unknown. Added in 0.17.0.
            start_time: Start of the session, a ``datetime`` **with a time
                zone** — ``extract_training_session_garmin(...)["start_time"]``.
                ``None`` = unknown. Added in 0.17.0.

        Returns:
            The ``activity_id`` (UUID string) of the newly created row.

        Raises:
            ValueError: If ``sport_type`` is not a known sport (the message
                suggests the closest one), ``rpe`` is not 0–10, ``source`` is
                unknown or ``start_time`` has no time zone — nothing is
                written.
            DuplicateSessionError: If this user already has a session with the
                same ``start_time``. Nothing is written and the transaction
                stays usable.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        sport_type = validate_sport(sport_type)
        rpe = validate_rpe(rpe)
        _check_source(source)
        _check_start_time(start_time)
        activity_id = str(uuid.uuid4())
        all_cols = ["activity_id", "user_id", "date"] + _TRAINING_SESSIONS_DATA_COLUMNS
        col_identifiers = sql.SQL(", ").join(sql.Identifier(c) for c in all_cols)
        placeholders = sql.SQL(", ").join(
            sql.Placeholder() for _ in range(len(all_cols))
        )
        query = sql.SQL(
            "INSERT INTO {table} ({cols}) VALUES ({vals})\n"
            "ON CONFLICT (user_id, start_time) DO NOTHING;"
        ).format(
            table=sql.Identifier(self.training_sessions_table_name),
            cols=col_identifiers,
            vals=placeholders,
        )
        row = (
            activity_id,
            user_id,
            date,
            duration_min,
            sport_type,
            trimp,
            notes,
            rpe,
            hr_mean,
            hr_peak,
            hr_peak_optical,
            source,
            start_time,
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, row)
            if cur.rowcount == 0:
                raise DuplicateSessionError(
                    "A training session with the same start_time already exists"
                )
        return activity_id

    def update_training_session(self, user_id: str, activity_id: str, **fields) -> bool:
        """Update fields of an existing training activity (e.g. its recomputed load).

        The load is not recomputed: after a change of date, duration or heart
        rate, the caller computes it again and updates ``trimp``.

        Changed in 0.16.0: ``user_id`` is required, first argument.
        Changed in 0.17.0: ``date`` can be changed.

        Args:
            user_id: Owner of the activity.
            activity_id: Identifier returned by :meth:`save_training_session`.
            **fields: Among ``date``, ``duration_min``, ``sport_type``,
                ``trimp``, ``notes``, ``rpe``, ``hr_mean``, ``hr_peak``,
                ``hr_peak_optical``. ``sport_type`` and ``rpe`` are validated
                as in :meth:`save_training_session`. ``source``,
                ``start_time`` and ``created_at`` cannot be changed: an
                imported file stays recognised after its date is corrected.

        Returns:
            ``True`` if the activity was updated, ``False`` if this user has no
            such activity (nothing is changed, even if it exists for another
            user).

        Raises:
            ValueError: If ``user_id`` or ``fields`` is empty, a field is
                unknown, or a value is invalid.
            RuntimeError: If called outside a ``with`` block.

        """
        _check_user_id(user_id)
        if not fields:
            raise ValueError("At least one field must be provided.")
        unknown = set(fields) - set(_TRAINING_SESSIONS_UPDATE_COLUMNS)
        if unknown:
            raise ValueError(
                f"Unknown field(s): {sorted(unknown)}. "
                f"Accepted: {sorted(_TRAINING_SESSIONS_UPDATE_COLUMNS)}"
            )
        if "date" in fields:
            _check_date(fields["date"])
        if "sport_type" in fields:
            fields["sport_type"] = validate_sport(fields["sport_type"])
        if "rpe" in fields:
            fields["rpe"] = validate_rpe(fields["rpe"])
        query = sql.SQL(
            "UPDATE {table} SET {set_clause} WHERE user_id = %s AND activity_id = %s;"
        ).format(
            table=sql.Identifier(self.training_sessions_table_name),
            set_clause=sql.SQL(", ").join(
                sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields
            ),
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (*fields.values(), user_id, activity_id))
            return cur.rowcount > 0

    def update_training_loads(
        self, user_id: str, loads: Mapping[str, float | None]
    ) -> int:
        """Replace only the stored load of several activities, in one statement.

        Added in 0.17.0.

        Args:
            user_id: Owner of the activities.
            loads: New ``trimp`` per ``activity_id``; ``None`` clears it
                (pending). An activity that does not exist or belongs to
                another user is ignored.

        Returns:
            Number of activities updated.

        Raises:
            ValueError: If ``user_id`` is empty.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the update fails.

        """
        _check_user_id(user_id)
        conn = self._conn_or_raise()
        if not loads:
            return 0
        query = sql.SQL(
            "UPDATE {table} AS t SET trimp = s.load\n"
            "FROM unnest(%s::text[], %s::float8[]) AS s(id, load)\n"
            "WHERE t.user_id = %s AND t.activity_id = s.id;"
        ).format(table=sql.Identifier(self.training_sessions_table_name))
        with conn.cursor() as cur:
            cur.execute(query, (list(loads), list(loads.values()), user_id))
            return cur.rowcount

    def delete_training_session(self, user_id: str, activity_id: str) -> bool:
        """Delete a training activity of a user.

        Changed in 0.16.0: ``user_id`` is required, first argument.

        Args:
            user_id: Owner of the activity.
            activity_id: UUID string identifying the activity to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` if this user has no such
            activity (nothing is deleted, even if it exists for another user).

        Raises:
            ValueError: If ``user_id`` is empty.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the delete fails.

        """
        _check_user_id(user_id)
        query = sql.SQL(
            "DELETE FROM {table} WHERE user_id = %s AND activity_id = %s;"
        ).format(table=sql.Identifier(self.training_sessions_table_name))
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id, activity_id))
            return cur.rowcount == 1

    # ── Training sessions — read ──────────────────────────────────────────

    def load_training_session(self, user_id: str, activity_id: str) -> dict | None:
        """Load one training activity of a user. Added in 0.17.0.

        Args:
            user_id: Owner of the activity.
            activity_id: Identifier returned by :meth:`save_training_session`.

        Returns:
            The activity (same keys as :meth:`load_training_sessions`), or
            ``None`` if this user has no such activity, even if it exists for
            another user.

        Raises:
            ValueError: If ``user_id`` is empty.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        _check_user_id(user_id)
        query = sql.SQL(
            "SELECT {sel} FROM {table} WHERE user_id = %s AND activity_id = %s;"
        ).format(
            sel=sql.SQL(", ").join(
                sql.Identifier(c) for c in _TRAINING_SESSIONS_SELECT_COLUMNS
            ),
            table=sql.Identifier(self.training_sessions_table_name),
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id, activity_id))
            row = cur.fetchone()
        return _session_from_row(row) if row is not None else None

    def load_training_sessions(self, user_id: str) -> list[dict]:
        """Load all training activities for a user, sorted by date then activity_id.

        Args:
            user_id: User identifier.

        Returns:
            List of dicts, one per activity, sorted ascending by date.
            Each dict has keys: ``activity_id``, ``date``, ``duration_min``,
            ``sport_type``, ``trimp``, ``notes``, ``rpe``, ``hr_mean``,
            ``hr_peak``, ``hr_peak_optical``, ``source``, ``start_time``,
            ``created_at`` (``None`` if not entered). The last two are
            ``datetime`` objects in UTC.
            Multiple activities on the same day appear as distinct rows.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        sel = sql.SQL(", ").join(
            sql.Identifier(c) for c in _TRAINING_SESSIONS_SELECT_COLUMNS
        )
        query = sql.SQL(
            "SELECT {sel}\n"
            "FROM {table}\n"
            "WHERE user_id = %s\n"
            "ORDER BY date ASC, activity_id ASC;"
        ).format(
            sel=sel,
            table=sql.Identifier(self.training_sessions_table_name),
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id,))
            rows = cur.fetchall()
        return [_session_from_row(row) for row in rows]

    def observed_hr_max(
        self,
        user_id: str,
        *,
        sport: str | None = None,
        include_optical: bool = True,
    ) -> dict[str, ObservedHRMax]:
        """Return the HRmax observed in the stored sessions, per sport (V010).

        Reads the ``hr_peak`` of each session (highest heart rate held 5 s,
        stored at import); sessions without it are skipped. Same result as
        :func:`~cardiolab.analytics.hr_max.observed_hr_max` on the original
        files, without them.

        Args:
            user_id: User identifier.
            sport: Only this sport (``None`` → every sport, separately).
            include_optical: ``False`` to ignore sessions recorded with an
                optical sensor.

        Returns:
            ``{sport: ObservedHRMax}`` (``session_id`` = ``activity_id``).
            Propose an update with
            :func:`~cardiolab.analytics.hr_max.propose_hr_max_update` — never
            applied here.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return observed_from_peaks(
            self.load_training_sessions(user_id),
            sport=sport,
            include_optical=include_optical,
        )

    def find_training_sessions(
        self,
        user_id: str,
        date: str,
        sport_type: str | None = None,
    ) -> list[dict]:
        """Find activities for a user on a given date, optionally filtered by sport.

        Intended for the delete workflow: look up which activities exist before
        asking the user to confirm or choose by ``activity_id``.

        Args:
            user_id: User identifier.
            date: ISO date string (``"YYYY-MM-DD"``).
            sport_type: Optional sport filter (code or any name
                :func:`cardiolab.sports.validate_sport` recognises). When
                ``None``, all activities on the date are returned regardless
                of sport type.

        Returns:
            List of matching activity dicts (same keys as
            :meth:`load_training_sessions`), ordered by sport_type then
            activity_id.  Empty list when nothing matches.

        Raises:
            ValueError: If ``sport_type`` is not a known sport.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        sel = sql.SQL(", ").join(
            sql.Identifier(c) for c in _TRAINING_SESSIONS_SELECT_COLUMNS
        )
        sport_type = validate_sport(sport_type)
        if sport_type is not None:
            query = sql.SQL(
                "SELECT {sel} FROM {table}\n"
                "WHERE user_id = %s AND date = %s AND sport_type = %s\n"
                "ORDER BY sport_type ASC, activity_id ASC;"
            ).format(sel=sel, table=sql.Identifier(self.training_sessions_table_name))
            params: tuple = (user_id, date, sport_type)
        else:
            query = sql.SQL(
                "SELECT {sel} FROM {table}\n"
                "WHERE user_id = %s AND date = %s\n"
                "ORDER BY sport_type ASC, activity_id ASC;"
            ).format(sel=sel, table=sql.Identifier(self.training_sessions_table_name))
            params = (user_id, date)
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        return [_session_from_row(row) for row in rows]
