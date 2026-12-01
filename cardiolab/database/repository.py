"""PostgreSQL repository for HRV feature storage and retrieval.

Manages the cardiolab tables through a single class, :class:`HRVRepository`:

* **Raw sessions** (``hrv_raw_sessions``): raw RR intervals in ms for every
  recorded session — the source of truth that allows reprocessing.
* **Protocol results**, one row per user and date: resting (``hrv_features``),
  orthostatic (``hrv_orthostatic``), cardiac coherence (``hrv_coherence``),
  heart rate recovery (``hrv_hrr``), cardiac drift (``hrv_drift``), VO2max
  (``hrv_vo2max``), DFA α1 thresholds (``hrv_dfa_thresholds``), LSCT
  (``hrv_lsct``), autonomic tests (``hrv_autonomic_tests``), HRmax field test
  (``hrv_hr_max_tests``).
* **Training sessions** (``hrv_training_sessions``) and **user profiles**
  (``user_profiles``).

Typical usage::

    with HRVRepository.from_env() as repo:
        repo.run_migrations()  # creates / upgrades every table
        repo.save_features(features, user_id="alice")
        history = repo.load_features(user_id="alice")
        repo.save_orthostatic(result, user_id="alice", date="2026-05-15")

Layout (v0.11.0):
    This module holds the connection, the factory and the generic protocol-table
    operations. The other methods come from mixins: ``_protocols`` (create /
    save / load of the protocol tables), ``_sessions`` (raw and training
    sessions), ``_profiles`` (profiles and erasure). Column registries are in
    ``_schema``, row conversions in ``_rows``, table specifications and query
    builders in ``_tables``. Names that lived here before (``OrthostaticRecord``,
    ``USER_DATA_TABLE_ATTRS``, column registries…) are re-exported, so imports
    from ``cardiolab.database.repository`` keep working.

Schema migrations:
    The SQL migrations are the reference schema: use
    :meth:`HRVRepository.run_migrations` (or the standalone
    :func:`cardiolab.database.migrator.run_migrations`). ``create_*_table``
    methods are for custom table names; see
    ``docs/database/migration_guide.md``.

"""

from __future__ import annotations

import os

from psycopg2 import connect

from cardiolab.database._profiles import _ProfilesMixin
from cardiolab.database._protocols import _ProtocolsMixin
from cardiolab.database._rows import OrthostaticRecord as OrthostaticRecord
from cardiolab.database._rows import _autonomic_from_row as _autonomic_from_row
from cardiolab.database._rows import _build_ortho_row as _build_ortho_row
from cardiolab.database._rows import _features_from_row as _features_from_row
from cardiolab.database._rows import _hr_max_test_from_row as _hr_max_test_from_row
from cardiolab.database._schema import _DATA_COLUMNS as _DATA_COLUMNS
from cardiolab.database._schema import _HRV_COLUMNS as _HRV_COLUMNS
from cardiolab.database._schema import _ORTHO_COLUMNS as _ORTHO_COLUMNS
from cardiolab.database._schema import _ORTHO_DATA_COLUMNS as _ORTHO_DATA_COLUMNS
from cardiolab.database._schema import USER_DATA_TABLE_ATTRS as USER_DATA_TABLE_ATTRS
from cardiolab.database._schema import _hrv_fields as _hrv_fields
from cardiolab.database._schema import _validate_identifier as _validate_identifier
from cardiolab.database._sessions import _SessionsMixin
from cardiolab.database._tables import (
    _create_table_query,
    _ProtocolTable,
    _register_numpy_adapters,
    _register_quality_adapter,
    _select_query,
    _upsert_query,
)


class HRVRepository(_ProtocolsMixin, _SessionsMixin, _ProfilesMixin):
    """PostgreSQL repository for storing and loading HRV session records.

    Groups schema management, upsert, and query under a single object that
    holds one open connection per context-manager block. All writes are
    committed atomically when the ``with`` block exits without error; any
    exception triggers a rollback before the connection is closed.

    Args:
        host: Database server hostname or IP address.
        database: Name of the target PostgreSQL database.
        user: PostgreSQL username.
        password: PostgreSQL password.
        table_name: Name of the resting HRV table. Defaults to
            ``"hrv_features"``.
        ortho_table_name: Name of the orthostatic HRV table. Defaults to
            ``"hrv_orthostatic"``.
        port: PostgreSQL server port. Defaults to 5432.

    Raises:
        ValueError: If either table name is not a valid SQL identifier.

    Example::

        with HRVRepository.from_env() as repo:
            repo.run_migrations()
            repo.save_features(features, user_id="alice")
            repo.save_orthostatic(result, user_id="alice", date="2026-05-15")

    """

    def __init__(
        self,
        host: str,
        database: str,
        user: str,
        password: str,
        table_name: str = "hrv_features",
        ortho_table_name: str = "hrv_orthostatic",
        coherence_table_name: str = "hrv_coherence",
        hrr_table_name: str = "hrv_hrr",
        drift_table_name: str = "hrv_drift",
        vo2max_table_name: str = "hrv_vo2max",
        raw_sessions_table_name: str = "hrv_raw_sessions",
        training_sessions_table_name: str = "hrv_training_sessions",
        user_profiles_table_name: str = "user_profiles",
        dfa_thresholds_table_name: str = "hrv_dfa_thresholds",
        lsct_table_name: str = "hrv_lsct",
        autonomic_table_name: str = "hrv_autonomic_tests",
        hr_max_test_table_name: str = "hrv_hr_max_tests",
        port: int = 5432,
    ) -> None:
        """Store connection parameters and validate table names."""
        self._dsn = {
            "host": host,
            "database": database,
            "user": user,
            "password": password,
            "port": port,
        }
        self.table_name = table_name
        self.ortho_table_name = ortho_table_name
        self.coherence_table_name = coherence_table_name
        self.hrr_table_name = hrr_table_name
        self.drift_table_name = drift_table_name
        self.vo2max_table_name = vo2max_table_name
        self.raw_sessions_table_name = raw_sessions_table_name
        self.training_sessions_table_name = training_sessions_table_name
        self.user_profiles_table_name = user_profiles_table_name
        self.dfa_thresholds_table_name = dfa_thresholds_table_name
        self.lsct_table_name = lsct_table_name
        self.autonomic_table_name = autonomic_table_name
        self.hr_max_test_table_name = hr_max_test_table_name
        for name in self.user_data_tables():
            _validate_identifier(name)
        self._conn = None

    # ── Factory ──────────────────────────────────────────────────────────

    @classmethod
    def from_env(
        cls,
        table_name: str = "hrv_features",
        ortho_table_name: str = "hrv_orthostatic",
        coherence_table_name: str = "hrv_coherence",
        hrr_table_name: str = "hrv_hrr",
        drift_table_name: str = "hrv_drift",
        vo2max_table_name: str = "hrv_vo2max",
        raw_sessions_table_name: str = "hrv_raw_sessions",
        training_sessions_table_name: str = "hrv_training_sessions",
        user_profiles_table_name: str = "user_profiles",
        dfa_thresholds_table_name: str = "hrv_dfa_thresholds",
        lsct_table_name: str = "hrv_lsct",
        autonomic_table_name: str = "hrv_autonomic_tests",
        hr_max_test_table_name: str = "hrv_hr_max_tests",
    ) -> HRVRepository:
        """Build a repository from environment variables.

        Reads the following variables from the process environment (or a
        ``.env`` file loaded beforehand with ``python-dotenv``):

        * ``DB_HOST`` — server hostname
        * ``DB_NAME`` — database name
        * ``DB_USER`` — PostgreSQL username
        * ``DB_PASSWORD`` — PostgreSQL password
        * ``DB_PORT`` — server port (optional, defaults to 5432)

        Args:
            table_name: Resting HRV table name. Defaults to
                ``"hrv_features"``.
            ortho_table_name: Orthostatic HRV table name. Defaults to
                ``"hrv_orthostatic"``.
            coherence_table_name: Cardiac coherence table name. Defaults to
                ``"hrv_coherence"``.
            hrr_table_name: Heart Rate Recovery table name. Defaults to
                ``"hrv_hrr"``.
            drift_table_name: Cardiac drift table name. Defaults to
                ``"hrv_drift"``.
            vo2max_table_name: VO2max estimation table name. Defaults to
                ``"hrv_vo2max"``.
            raw_sessions_table_name: Raw RR intervals table name. Defaults to
                ``"hrv_raw_sessions"``.
            training_sessions_table_name: Training sessions table name.
                Defaults to ``"hrv_training_sessions"``.
            user_profiles_table_name: User profiles table name. Defaults to
                ``"user_profiles"``.
            dfa_thresholds_table_name: DFA α1 thresholds table name. Defaults
                to ``"hrv_dfa_thresholds"``.
            lsct_table_name: LSCT table name. Defaults to ``"hrv_lsct"``.
            autonomic_table_name: Autonomic tests table name. Defaults to
                ``"hrv_autonomic_tests"``.
            hr_max_test_table_name: HRmax field test table name. Defaults to
                ``"hrv_hr_max_tests"``.

        Returns:
            A configured ``HRVRepository`` instance (not yet connected).

        Raises:
            KeyError: If a required environment variable is missing.

        """
        return cls(
            host=os.environ["DB_HOST"],
            database=os.environ["DB_NAME"],
            user=os.environ["DB_USER"],
            password=os.environ["DB_PASSWORD"],
            port=int(os.environ.get("DB_PORT", 5432)),
            table_name=table_name,
            ortho_table_name=ortho_table_name,
            coherence_table_name=coherence_table_name,
            hrr_table_name=hrr_table_name,
            drift_table_name=drift_table_name,
            vo2max_table_name=vo2max_table_name,
            raw_sessions_table_name=raw_sessions_table_name,
            training_sessions_table_name=training_sessions_table_name,
            user_profiles_table_name=user_profiles_table_name,
            dfa_thresholds_table_name=dfa_thresholds_table_name,
            lsct_table_name=lsct_table_name,
            autonomic_table_name=autonomic_table_name,
            hr_max_test_table_name=hr_max_test_table_name,
        )

    # ── Connection lifecycle ──────────────────────────────────────────────

    def __enter__(self) -> HRVRepository:
        """Open the database connection and register NumPy type adapters."""
        self._conn = connect(**self._dsn)
        _register_numpy_adapters()
        _register_quality_adapter()
        return self

    def __exit__(self, exc_type, _exc_val, _exc_tb) -> None:
        """Commit on success, rollback on exception, then close."""
        if self._conn is None:
            return
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        self._conn.close()
        self._conn = None

    def _conn_or_raise(self):
        """Return the active connection or raise if outside a ``with`` block."""
        if self._conn is None:
            raise RuntimeError(
                "HRVRepository must be used as a context manager: "
                "'with HRVRepository(...) as repo:'"
            )
        return self._conn

    # ── Migrations ───────────────────────────────────────────────────────

    def run_migrations(self) -> list[str]:
        """Apply all pending SQL migrations to the database.

        Convenience wrapper around
        :func:`cardiolab.database.migrator.run_migrations` that uses the
        repository's open connection.

        Returns:
            List of migration version strings applied during this call
            (e.g. ``["V001__initial_schema", "V002__add_apen_sampen_ortho_metrics"]``).
            Empty list if the database is already up to date.

        Raises:
            RuntimeError: If called outside a ``with`` block.

        Example::

            with HRVRepository.from_env() as repo:
                applied = repo.run_migrations()

        """
        from cardiolab.database.migrator import run_migrations as _run

        return _run(self._conn_or_raise())

    # ── Generic protocol-table operations ────────────────────────────────

    def _create(
        self, spec: _ProtocolTable, columns: dict[str, str] | None = None
    ) -> None:
        """Create a protocol table (``CREATE TABLE IF NOT EXISTS``).

        Args:
            spec: Table specification.
            columns: Column registry overriding ``spec.columns`` (custom
                resting schemas).

        """
        query = _create_table_query(
            getattr(self, spec.table_attr), columns or spec.columns
        )
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query)

    def _upsert(self, spec: _ProtocolTable, row: tuple) -> None:
        """Insert or update one ``(user_id, date, *metrics)`` row."""
        query = _upsert_query(getattr(self, spec.table_attr), spec.data_columns)
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, row)

    def _select(
        self,
        spec: _ProtocolTable,
        user_id: str,
        date: str | None = None,
    ) -> list:
        """Load a user's sessions — all of them by ascending date, or those of ``date``.

        Args:
            spec: Table specification.
            user_id: Identifier of the user whose sessions are retrieved.
            date: ISO date string; only the date part (``[:10]``) is matched.
                ``None`` loads the whole history.

        Returns:
            Result objects built by ``spec.from_row``.

        """
        query = _select_query(
            getattr(self, spec.table_attr),
            spec.data_columns,
            single_date=date is not None,
        )
        params = (user_id,) if date is None else (user_id, date[:10])
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        columns = ["date", *spec.data_columns]
        return [spec.from_row(dict(zip(columns, row, strict=True))) for row in rows]

    def _select_one(self, spec: _ProtocolTable, user_id: str, date: str):
        """Return the session of ``date`` (unique per user and date), or ``None``."""
        rows = self._select(spec, user_id, date)
        return rows[0] if rows else None
