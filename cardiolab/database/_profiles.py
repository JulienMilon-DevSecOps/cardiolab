"""``HRVRepository`` methods of the user profiles and of the right to erasure."""

from __future__ import annotations

import contextlib
import logging

from psycopg2 import sql

from cardiolab.analytics.hr_max import (
    validate_hr_max_source,
)
from cardiolab.analytics.training_load import validate_load_method
from cardiolab.database._schema import (
    _USER_PROFILES_COLUMNS,
    _USER_PROFILES_SELECT_COLUMNS,
    _USER_PROFILES_UPDATABLE,
    USER_DATA_TABLE_ATTRS,
)

logger = logging.getLogger("cardiolab.database.repository")


class _ProfilesMixin:
    """User profiles, user data listing and erasure."""

    # ── User profiles — schema ────────────────────────────────────────────

    def create_user_profiles_table(self) -> None:
        """Create the user profiles table if it does not already exist.

        Schema::

            user_profiles (
                user_id          TEXT      PRIMARY KEY,
                primary_protocol TEXT      NOT NULL DEFAULT 'resting',
                sex              TEXT,
                birth_year       INT,
                height_cm        FLOAT,
                hr_max           INT,
                hr_rest          INT,
                weight_kg        FLOAT,
                load_method      TEXT      NOT NULL DEFAULT 'hrv',  -- v0.5.0
                created_at       TIMESTAMP DEFAULT NOW(),
                updated_at       TIMESTAMP DEFAULT NOW()
            )

        ``primary_protocol`` drives the readiness source for TRIMP computation
        (``"resting"`` or ``"orthostatic"``). Physical fields are used by
        specific formulas: ``sex`` for Banister TRIMP, ``hr_max``/``hr_rest``
        for Banister and Uth VO2max, ``birth_year`` for ACSM age-based norms.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        columns_sql = ",\n    ".join(
            f"{k} {v}" for k, v in _USER_PROFILES_COLUMNS.items()
        )
        query = sql.SQL(
            "CREATE TABLE IF NOT EXISTS {table} (\n"
            "    user_id   TEXT PRIMARY KEY,\n"
            "    {columns},\n"
            "    created_at TIMESTAMP DEFAULT NOW(),\n"
            "    updated_at TIMESTAMP DEFAULT NOW()\n"
            ");"
        ).format(
            table=sql.Identifier(self.user_profiles_table_name),
            columns=sql.SQL(columns_sql),
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query)

    # ── User profiles — write ─────────────────────────────────────────────

    def save_user_profile(
        self,
        user_id: str,
        primary_protocol: str = "resting",
        sex: str | None = None,
        birth_year: int | None = None,
        height_cm: float | None = None,
        hr_max: int | None = None,
        hr_rest: int | None = None,
        weight_kg: float | None = None,
        load_method: str = "hrv",
        hr_max_source: str | None = None,
    ) -> None:
        """Insert or update a user profile (upsert on ``user_id``).

        On conflict, all provided fields are overwritten and ``updated_at``
        is refreshed.  ``created_at`` is never modified by an update.

        Args:
            user_id: Unique user identifier (UUID string).
            primary_protocol: ``"resting"`` or ``"orthostatic"``. Determines
                which HRV table feeds the readiness score used for TRIMP.
            sex: ``"male"``, ``"female"``, or ``None``. Selects the Banister
                TRIMP weighting coefficient (``b``).
            birth_year: Year of birth. Used for ACSM VO2max age norms.
            height_cm: Height in centimetres.
            hr_max: Maximal heart rate (bpm). Required for Banister TRIMP
                and Uth VO2max estimation.
            hr_rest: Resting heart rate (bpm). Required for Banister TRIMP.
            weight_kg: Body weight in kilograms.
            load_method: Load method applied to every session — ``"hrv"``
                (score de forme of the day, default), ``"banister"`` (session
                heart rate) or ``"rpe"`` (perceived effort). One method per
                athlete keeps ATL / CTL / TSB on one scale. Added in 0.5.0.
            hr_max_source: Where ``hr_max`` comes from — ``"provided"``,
                ``"tanaka"``, ``"field_test"`` or ``"observed"`` (``None`` =
                unknown). Added in 0.10.0.

        Raises:
            ValueError: If ``load_method`` or ``hr_max_source`` is unknown.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the upsert fails.

        """
        validate_load_method(load_method)
        validate_hr_max_source(hr_max_source)
        cols = ["user_id", *_USER_PROFILES_COLUMNS.keys()]
        values = (
            user_id,
            primary_protocol,
            sex,
            birth_year,
            height_cm,
            hr_max,
            hr_rest,
            weight_kg,
            load_method,
            hr_max_source,
        )
        placeholders = sql.SQL(", ").join(sql.Placeholder() * len(cols))
        col_ids = sql.SQL(", ").join(sql.Identifier(c) for c in cols)
        update_set = sql.SQL(", ").join(
            sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(c), sql.Identifier(c))
            for c in _USER_PROFILES_COLUMNS
        )
        query = sql.SQL(
            "INSERT INTO {table} ({cols}, created_at, updated_at)\n"
            "VALUES ({vals}, NOW(), NOW())\n"
            "ON CONFLICT (user_id) DO UPDATE SET\n"
            "    {update_set},\n"
            "    updated_at = NOW();"
        ).format(
            table=sql.Identifier(self.user_profiles_table_name),
            cols=col_ids,
            vals=placeholders,
            update_set=update_set,
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, values)

    def update_user_profile(self, user_id: str, **fields) -> bool:
        """Update specific fields of an existing user profile.

        Only fields whose names are in :data:`_USER_PROFILES_UPDATABLE` are
        accepted; any other key raises ``ValueError`` before touching the DB.

        Args:
            user_id: Unique user identifier.
            **fields: Field names and their new values. Accepted keys:
                ``primary_protocol``, ``sex``, ``birth_year``,
                ``height_cm``, ``hr_max``, ``hr_rest``, ``weight_kg``,
                ``load_method``, ``hr_max_source``.

        Returns:
            ``True`` if a profile with ``user_id`` existed and was updated,
            ``False`` if no such profile was found.

        Raises:
            ValueError: If any key in ``fields`` is not a known updatable
                field, or if ``fields`` is empty.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the UPDATE fails.

        """
        if not fields:
            raise ValueError("At least one field must be provided.")
        unknown = set(fields) - _USER_PROFILES_UPDATABLE
        if unknown:
            raise ValueError(
                f"Unknown field(s): {sorted(unknown)}. "
                f"Accepted: {sorted(_USER_PROFILES_UPDATABLE)}"
            )
        if "load_method" in fields:
            validate_load_method(fields["load_method"])
        if "hr_max_source" in fields:
            validate_hr_max_source(fields["hr_max_source"])
        set_clause = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields
        )
        query = sql.SQL(
            "UPDATE {table} SET {set_clause}, updated_at = NOW() WHERE user_id = %s;"
        ).format(
            table=sql.Identifier(self.user_profiles_table_name),
            set_clause=set_clause,
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (*fields.values(), user_id))
            return cur.rowcount > 0

    def delete_user_profile(self, user_id: str) -> bool:
        """Delete the profile for ``user_id``.

        Args:
            user_id: Unique user identifier.

        Returns:
            ``True`` if a profile was deleted, ``False`` if not found.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the DELETE fails.

        """
        query = sql.SQL("DELETE FROM {table} WHERE user_id = %s;").format(
            table=sql.Identifier(self.user_profiles_table_name)
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id,))
            return cur.rowcount > 0

    # ── User profiles — read ──────────────────────────────────────────────

    # ── User data — erasure (GDPR art. 17) ───────────────────────────────

    def user_data_tables(self) -> list[str]:
        """Return the names of every table holding user data, in deletion order.

        Built from :data:`USER_DATA_TABLE_ATTRS` with this repository's table
        names (custom names included).

        Returns:
            Table names, derived results first, user profile last.

        """
        return [getattr(self, attr) for attr in USER_DATA_TABLE_ATTRS]

    def delete_user_data(self, user_id: str) -> dict[str, int]:
        """Delete every row of ``user_id`` from all user tables (right to erasure).

        Deletes from each table of :meth:`user_data_tables`, in that order,
        inside one transaction: the deletions are committed together when the
        ``with`` block exits, or not at all. On any error the deletions already
        made are undone (savepoint) and the exception is raised — even if the
        caller catches it and goes on in the same block. A table that does not
        exist on this database counts as 0.

        Idempotent: a second call, or a ``user_id`` without data, returns 0 for
        every table. Only the row counts are logged — never the ``user_id``.

        Args:
            user_id: User whose data is erased.

        Returns:
            Number of deleted rows per table name, in deletion order.

        Raises:
            ValueError: If ``user_id`` is not a non-empty string.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If a deletion fails (nothing is deleted).

        Example::

            with HRVRepository.from_env() as repo:
                counts = repo.delete_user_data(user_id)

        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        counts: dict[str, int] = {}
        with self._conn_or_raise().cursor() as cur:
            cur.execute("SAVEPOINT cardiolab_delete_user_data;")
            try:
                for table in self.user_data_tables():
                    cur.execute("SELECT to_regclass(%s) IS NOT NULL;", (table,))
                    if not cur.fetchone()[0]:
                        counts[table] = 0
                        continue
                    cur.execute(
                        sql.SQL("DELETE FROM {table} WHERE user_id = %s;").format(
                            table=sql.Identifier(table)
                        ),
                        (user_id,),
                    )
                    counts[table] = cur.rowcount
            except BaseException:
                # Undo the deletions already made; keep the original error
                with contextlib.suppress(Exception):
                    cur.execute("ROLLBACK TO SAVEPOINT cardiolab_delete_user_data;")
                raise
            cur.execute("RELEASE SAVEPOINT cardiolab_delete_user_data;")
        logger.info(
            "User data deleted: %d rows in %d tables",
            sum(counts.values()),
            len(counts),
        )
        return counts

    def table_exists(self, table_name: str) -> bool:
        """Return ``True`` when ``table_name`` exists (current ``search_path``).

        Lets optional steps (user profile, training loads) be skipped on a
        database where their table was never created, instead of failing —
        a failed query would also abort the whole transaction.

        Args:
            table_name: Table name, e.g. ``repo.user_profiles_table_name``.

        Returns:
            ``True`` if the table exists.

        Raises:
            RuntimeError: If called outside a ``with`` block.

        """
        with self._conn_or_raise().cursor() as cur:
            cur.execute("SELECT to_regclass(%s) IS NOT NULL;", (table_name,))
            return bool(cur.fetchone()[0])

    def load_user_profile(self, user_id: str) -> dict | None:
        """Return the profile for ``user_id``, or ``None`` if not found.

        Args:
            user_id: Unique user identifier.

        Returns:
            Dictionary with keys matching :data:`_USER_PROFILES_SELECT_COLUMNS`,
            or ``None`` if no profile exists for ``user_id``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SELECT fails.

        """
        sel = sql.SQL(", ").join(
            sql.Identifier(c) for c in _USER_PROFILES_SELECT_COLUMNS
        )
        query = sql.SQL("SELECT {sel} FROM {table} WHERE user_id = %s;").format(
            sel=sel, table=sql.Identifier(self.user_profiles_table_name)
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id,))
            row = cur.fetchone()
        if row is None:
            return None
        return dict(zip(_USER_PROFILES_SELECT_COLUMNS, row, strict=False))

    def list_user_profiles(self) -> list[dict]:
        """Return all user profiles sorted by ``user_id``.

        Returns:
            List of dicts, each with keys matching
            :data:`_USER_PROFILES_SELECT_COLUMNS`.  Empty list when no
            profiles exist.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SELECT fails.

        """
        sel = sql.SQL(", ").join(
            sql.Identifier(c) for c in _USER_PROFILES_SELECT_COLUMNS
        )
        query = sql.SQL("SELECT {sel} FROM {table} ORDER BY user_id ASC;").format(
            sel=sel, table=sql.Identifier(self.user_profiles_table_name)
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()
        return [
            dict(zip(_USER_PROFILES_SELECT_COLUMNS, row, strict=False)) for row in rows
        ]
