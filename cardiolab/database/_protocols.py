"""``HRVRepository`` methods of the protocol tables (one row per user and date)."""

from __future__ import annotations

import contextlib
import math
from collections.abc import Mapping
from datetime import date as _date

from psycopg2 import sql

from cardiolab._values import iso_day, to_day
from cardiolab.database._rows import (
    OrthostaticRecord,
    _build_ortho_row,
    _Flat,
)
from cardiolab.database._schema import (
    _HRV_COLUMNS,
    _validate_identifier,
)
from cardiolab.database._tables import (
    _AUTONOMIC,
    _COHERENCE,
    _DFA_THRESHOLDS,
    _DRIFT,
    _HR_MAX_TEST,
    _HRR,
    _LSCT,
    _ORTHOSTATIC,
    _RESTING,
    _VO2MAX,
    MEASUREMENT_PROTOCOLS,
    _upsert_query,
)
from cardiolab.protocols.autonomic_tests import (
    AutonomicTestsResult,
)
from cardiolab.protocols.cardiac_coherence import CoherenceResult
from cardiolab.protocols.cardiac_drift import DriftResult
from cardiolab.protocols.dfa_thresholds import ThresholdRecord
from cardiolab.protocols.hr_max_test import HRMaxTestResult
from cardiolab.protocols.hrr import HRRResult
from cardiolab.protocols.lsct import LSCTResult
from cardiolab.protocols.orthostatic import OrthostaticResult
from cardiolab.protocols.resting import HRVFeatures
from cardiolab.protocols.vo2max import VO2maxResult


class _ProtocolsMixin:
    """Create / save / load of the protocol tables."""

    # ── Resting ───────────────────────────────────────────────────────────

    def create_table(
        self,
        include_fields: list[str] | None = None,
        exclude_fields: list[str] | None = None,
        extra_columns: dict[str, str] | None = None,
    ) -> None:
        """Create the resting HRV features table if it does not already exist.

        Adds a ``UNIQUE(user_id, date)`` constraint so that
        :meth:`save_features` can upsert without creating duplicates.
        ``user_id`` and ``date`` are always kept regardless of
        ``include_fields`` / ``exclude_fields``.

        Args:
            include_fields: If provided, only these fields from the default
                column set are included.
            exclude_fields: Field names to drop from the default column set.
            extra_columns: Additional columns as ``{column_name: sql_type}``.

        Raises:
            ValueError: If an extra column name is not a valid SQL identifier.
            psycopg2.Error: If the SQL statement is rejected.

        """
        fields = _HRV_COLUMNS.copy()

        if include_fields:
            mandatory = {"user_id", "date"}
            fields = {
                k: v for k, v in fields.items() if k in include_fields or k in mandatory
            }
        if exclude_fields:
            for f in exclude_fields:
                if f not in ("user_id", "date"):
                    fields.pop(f, None)
        if extra_columns:
            for k in extra_columns:
                _validate_identifier(k)
            fields.update(extra_columns)

        self._create(_RESTING, fields)

    def save_features(
        self,
        features: HRVFeatures | list[HRVFeatures],
        user_id: str,
    ) -> None:
        """Insert or update resting HRV session records for a user.

        Uses ``INSERT … ON CONFLICT (user_id, date) DO UPDATE`` (upsert): if
        a record already exists for the same ``user_id`` + ``date``, all
        metric columns are overwritten with the new values.

        Args:
            features: A single ``HRVFeatures`` or a list. All records are
                associated with ``user_id``.
            user_id: Identifier of the user who owns the sessions.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        if isinstance(features, HRVFeatures):
            features = [features]

        query = _upsert_query(self.table_name, _RESTING.data_columns)
        rows = [(user_id, f.date, *_RESTING.values(f)) for f in features]

        with self._conn_or_raise().cursor() as cur:
            cur.executemany(query, rows)

    def load_features(self, user_id: str) -> list[HRVFeatures]:
        """Load all resting HRV session records for a user, sorted by date.

        The returned list can be passed directly to
        ``Baseline.from_features()`` to reconstruct the user's baseline.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of ``HRVFeatures`` sorted by ascending date. Empty if no
            records exist for ``user_id``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_RESTING, user_id)

    def load_features_for_date(self, user_id: str, date: str) -> HRVFeatures | None:
        """Load the resting HRV session recorded on a specific date, or None.

        Issues a targeted ``WHERE date::date = %s`` query instead of loading
        the full history, making it O(1) rather than O(N).

        Args:
            user_id: Athlete identifier.
            date: ISO date string (``"YYYY-MM-DD"`` or ``"YYYY-MM-DDTHH:MM:SS"``);
                only the date part is used.

        Returns:
            The matching :class:`~cardiolab.protocols.resting.HRVFeatures`, or
            ``None`` when no record exists for that date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select_one(_RESTING, user_id, date)

    # ── Orthostatic ───────────────────────────────────────────────────────

    def create_orthostatic_table(self) -> None:
        """Create the orthostatic HRV table if it does not already exist.

        The table stores all 19 HRV metrics for three phases (supine,
        transition, standing) as prefixed columns, plus transition timing
        and derived metrics. A ``UNIQUE(user_id, date)`` constraint supports
        safe upserts.

        Column layout (73 data columns after user_id + date):

        * ``supine_*`` — 19 HRV metrics + ``supine_duration_sec``
        * ``transition_start_sec``, ``transition_end_sec``,
          ``transition_duration_sec``, ``transition_delta_hr``,
          ``transition_peak_hr``
        * ``transition_*`` — 19 HRV metrics (short window, ≈ 20–60 s)
        * ``standing_*`` — 19 HRV metrics + ``standing_duration_sec``
        * ``hr_response``, ``lf_hf_ratio_change``, ``hf_response_pct``,
          ``hf_hr_pct_change``, ``lf_hr_pct_change``, ``delta_rmssd``,
          ``interpretation``
        * ``spectral_method``, ``score``

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_ORTHOSTATIC)

    def save_orthostatic(
        self,
        result: OrthostaticResult,
        user_id: str,
        date: str,
    ) -> None:
        """Insert or update one orthostatic session record.

        Uses the same upsert strategy as :meth:`save_features`: if a row
        already exists for ``(user_id, date)``, all metric columns are
        overwritten.

        Args:
            result: Protocol output from ``orthostatic_hrv()``.
            user_id: User identifier.
            date: ISO date string for the session (e.g. ``"2026-05-15"``).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(_ORTHOSTATIC, _build_ortho_row(result, user_id, date))

    def load_orthostatic(self, user_id: str) -> list[OrthostaticRecord]:
        """Load all orthostatic session records for a user, sorted by date.

        Reconstructs ``HRVFeatures`` objects for each phase from the stored
        column values so that ``record.supine.rmssd`` etc. work identically
        to the live protocol output.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of :class:`OrthostaticRecord` sorted by ascending date.
            Empty if no records exist for ``user_id``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_ORTHOSTATIC, user_id)

    def load_orthostatic_for_date(
        self, user_id: str, date: str
    ) -> OrthostaticRecord | None:
        """Load the orthostatic session recorded on a specific date, or None.

        Issues a targeted ``WHERE date::date = %s`` query instead of loading
        the full history, making it O(1) rather than O(N).

        Args:
            user_id: Athlete identifier.
            date: ISO date string (``"YYYY-MM-DD"`` or ``"YYYY-MM-DDTHH:MM:SS"``);
                only the date part is used.

        Returns:
            The matching :class:`~cardiolab.database.repository.OrthostaticRecord`,
            or ``None`` when no record exists for that date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select_one(_ORTHOSTATIC, user_id, date)

    def update_orthostatic_readiness(
        self, user_id: str, scores: Mapping[str | _date, float]
    ) -> int:
        """Replace only the score de forme of stored orthostatic tests.

        Adding, replacing or deleting a test changes the ``readiness_score`` of
        the following ones, not their other values: this method stores the new
        scores without analysing the raw intervals again. One statement, inside
        the caller's transaction.

        Added in 0.13.0.

        Args:
            user_id: Owner of the tests.
            scores: New score (0–100) per day — ISO string (only ``[:10]`` is
                used) or :class:`datetime.date`. A day without a test is
                ignored.

        Returns:
            Number of tests updated.

        Raises:
            ValueError: Invalid day, or score outside 0–100 (nothing is written).
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the update fails.

        Example::

            history = []
            scores = {}
            for test in repo.load_orthostatic(user_id):
                scores[test.date] = orthostatic_readiness_score(
                    test.supine, Baseline.from_features(history)
                )
                history.append(test.supine)
            repo.update_orthostatic_readiness(user_id, scores)

        """
        by_day: dict[_date, float] = {}
        for day, score in scores.items():
            value = float(score)
            if not math.isfinite(value) or not 0.0 <= value <= 100.0:
                raise ValueError(f"Readiness score must be in [0, 100], got {value}")
            by_day[to_day(day)] = value
        conn = self._conn_or_raise()
        if not by_day:
            return 0
        query = sql.SQL(
            "UPDATE {table} AS t SET readiness_score = s.score\n"
            "FROM unnest(%s::date[], %s::float8[]) AS s(day, score)\n"
            "WHERE t.user_id = %s AND t.date::date = s.day;"
        ).format(table=sql.Identifier(self.ortho_table_name))
        with conn.cursor() as cur:
            cur.execute(query, (list(by_day), list(by_day.values()), user_id))
            return cur.rowcount

    # ── Readiness scores ──────────────────────────────────────────────────

    def load_readiness_scores(self, user_id: str, protocol: str) -> dict[str, float]:
        """Load only the stored readiness score of each day.

        One light query, without the other values of the measurements.

        Added in 0.17.0.

        Args:
            user_id: Owner of the measurements.
            protocol: ``"resting"`` (``score``) or ``"orthostatic"``
                (``readiness_score``, supine phase).

        Returns:
            ``{ISO date: score}`` in ascending order, days without a score
            left out.

        Raises:
            ValueError: If ``protocol`` has no readiness score.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        sources = {
            "resting": (self.table_name, "score"),
            "orthostatic": (self.ortho_table_name, "readiness_score"),
        }
        if protocol not in sources:
            raise ValueError(
                f"No readiness score for protocol {protocol!r}. "
                f"Choose from {', '.join(sources)}."
            )
        table, column = sources[protocol]
        query = sql.SQL(
            "SELECT date, {column} FROM {table}\n"
            "WHERE user_id = %s AND {column} IS NOT NULL ORDER BY date ASC;"
        ).format(column=sql.Identifier(column), table=sql.Identifier(table))
        with self._conn_or_raise().cursor() as cur:
            cur.execute(query, (user_id,))
            rows = cur.fetchall()
        return {
            iso_day(day): float(score) for day, score in rows if math.isfinite(score)
        }

    # ── Cardiac coherence ─────────────────────────────────────────────────

    def create_coherence_table(self) -> None:
        """Create the cardiac coherence session table if it does not exist.

        Stores results from paced-breathing coherence sessions (5-5 protocol).
        A ``UNIQUE(user_id, date)`` constraint supports safe upserts.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_COHERENCE)

    def save_coherence(
        self,
        result: CoherenceResult,
        user_id: str,
        date: str,
    ) -> None:
        """Insert or update one cardiac coherence session record.

        Args:
            result: Protocol output from ``cardiac_coherence()``.
            user_id: User identifier.
            date: ISO date string for the session.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(_COHERENCE, (user_id, date, *_COHERENCE.values(result)))

    def load_coherence(self, user_id: str) -> list[CoherenceResult]:
        """Load all cardiac coherence session records for a user.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of ``CoherenceResult`` sorted by ascending date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_COHERENCE, user_id)

    # ── Heart Rate Recovery ───────────────────────────────────────────────

    def create_hrr_table(self) -> None:
        """Create the Heart Rate Recovery session table if it does not exist.

        Stores HRR1 and HRR2 values from post-exercise recordings.
        A ``UNIQUE(user_id, date)`` constraint supports safe upserts.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_HRR)

    def save_hrr(
        self,
        result: HRRResult,
        user_id: str,
        date: str,
    ) -> None:
        """Insert or update one Heart Rate Recovery session record.

        Args:
            result: Protocol output from ``heart_rate_recovery()``.
            user_id: User identifier.
            date: ISO date string for the session.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(_HRR, (user_id, date, *_HRR.values(result)))

    def load_hrr(self, user_id: str) -> list[HRRResult]:
        """Load all Heart Rate Recovery session records for a user.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of ``HRRResult`` sorted by ascending date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_HRR, user_id)

    # ── Cardiac drift ─────────────────────────────────────────────────────

    def create_drift_table(self) -> None:
        """Create the cardiac drift session table if it does not exist.

        Stores progressive HR drift analysis from constant-load exercise.
        A ``UNIQUE(user_id, date)`` constraint supports safe upserts.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_DRIFT)

    def save_drift(
        self,
        result: DriftResult,
        user_id: str,
        date: str,
    ) -> None:
        """Insert or update one cardiac drift session record.

        Args:
            result: Protocol output from ``cardiac_drift()``.
            user_id: User identifier.
            date: ISO date string for the session.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(_DRIFT, (user_id, date, *_DRIFT.values(result)))

    def load_drift(self, user_id: str) -> list[DriftResult]:
        """Load all cardiac drift session records for a user.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of ``DriftResult`` sorted by ascending date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_DRIFT, user_id)

    # ── VO2max ────────────────────────────────────────────────────────────

    def create_vo2max_table(self) -> None:
        """Create the VO2max estimation session table if it does not exist.

        Stores VO2max estimates (Uth, deprecated Esco-Flatt,
        ln-RMSSD). A ``UNIQUE(user_id, date)`` constraint supports safe upserts.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_VO2MAX)

    def save_vo2max(
        self,
        result: VO2maxResult,
        user_id: str,
        date: str,
    ) -> None:
        """Insert or update one VO2max estimation session record.

        Args:
            result: Protocol output from ``vo2max_from_hrv()``.
            user_id: User identifier.
            date: ISO date string for the session.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(_VO2MAX, (user_id, date, *_VO2MAX.values(result)))

    def load_vo2max(self, user_id: str) -> list[VO2maxResult]:
        """Load all VO2max estimation session records for a user.

        Args:
            user_id: Identifier of the user whose sessions are retrieved.

        Returns:
            List of ``VO2maxResult`` sorted by ascending date.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_VO2MAX, user_id)

    # ── DFA α1 thresholds (V007) ──────────────────────────────────────────

    def create_dfa_thresholds_table(self) -> None:
        """Create the DFA α1 thresholds table if it does not exist (V007).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_DFA_THRESHOLDS)

    def save_dfa_thresholds(self, record: ThresholdRecord, user_id: str) -> None:
        """Insert or update the thresholds of ``record.date`` (test or manual entry).

        Args:
            record: ``ThresholdRecord.from_result(...)`` for a DFA α1 test, or
                ``ThresholdRecord.manual(...)`` for values entered by hand.
            user_id: User identifier.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        self._upsert(
            _DFA_THRESHOLDS,
            (user_id, record.date, *_DFA_THRESHOLDS.values(record)),
        )

    def load_dfa_thresholds(self, user_id: str) -> list[ThresholdRecord]:
        """Load all thresholds of a user, by ascending date (the last one sets the zones).

        Args:
            user_id: Identifier of the user.

        Returns:
            List of ``ThresholdRecord``.

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_DFA_THRESHOLDS, user_id)

    # ── Lamberts submaximal cycle test (V007) ─────────────────────────────

    def create_lsct_table(self) -> None:
        """Create the LSCT table if it does not exist (V007).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_LSCT)

    def save_lsct(
        self, result: LSCTResult, user_id: str, date: str | None = None
    ) -> None:
        """Insert or update one LSCT.

        Args:
            result: Output of :func:`~cardiolab.protocols.lsct.lsct`.
            user_id: User identifier.
            date: ISO date; defaults to ``result.date``.

        Raises:
            ValueError: If neither ``date`` nor ``result.date`` is set.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        date = date or result.date
        if not date:
            raise ValueError("date is required (result.date is not set)")
        self._upsert(_LSCT, (user_id, date, *_LSCT.values(_Flat(result.to_dict()))))

    def load_lsct(self, user_id: str) -> list[LSCTResult]:
        """Load all LSCTs of a user, by ascending date.

        Args:
            user_id: Identifier of the user.

        Returns:
            List of ``LSCTResult`` (targets recomputed from the stored HRmax).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_LSCT, user_id)

    # ── Autonomic tests — Ewing battery (V008) ────────────────────────────

    def create_autonomic_tests_table(self) -> None:
        """Create the autonomic tests table if it does not exist (V008).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_AUTONOMIC)

    def save_autonomic_tests(
        self, result: AutonomicTestsResult, user_id: str, date: str | None = None
    ) -> None:
        """Insert or update the autonomic tests of one day.

        A test missing from ``result`` is stored as ``NULL`` (an update of the
        same day replaces the whole row: pass every test done that day).

        Args:
            result: ``AutonomicTestsResult`` (deep breathing, Valsalva, 30:15).
            user_id: User identifier.
            date: ISO date; defaults to ``result.date``.

        Raises:
            ValueError: If neither ``date`` nor ``result.date`` is set.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        date = date or result.date
        if not date:
            raise ValueError("date is required (result.date is not set)")
        self._upsert(
            _AUTONOMIC, (user_id, date, *_AUTONOMIC.values(_Flat(result.to_dict())))
        )

    def load_autonomic_tests(self, user_id: str) -> list[AutonomicTestsResult]:
        """Load all autonomic tests of a user, by ascending date.

        Args:
            user_id: Identifier of the user.

        Returns:
            List of ``AutonomicTestsResult`` (without the breathing cycles).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_AUTONOMIC, user_id)

    # ── HRmax field test (V009) ───────────────────────────────────────────

    def create_hr_max_tests_table(self) -> None:
        """Create the HRmax field test table if it does not exist (V009).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the SQL statement is rejected.

        """
        self._create(_HR_MAX_TEST)

    def save_hr_max_test(
        self, result: HRMaxTestResult, user_id: str, date: str | None = None
    ) -> None:
        """Insert or update one HRmax field test.

        Saving a test never changes the profile: offer the new value with
        :func:`~cardiolab.analytics.hr_max.propose_hr_max_update`, then call
        :meth:`update_user_profile` (``hr_max``, ``hr_max_source="field_test"``)
        only if the athlete accepts.

        Args:
            result: Output of :func:`~cardiolab.protocols.hr_max_test.hr_max_test`.
            user_id: User identifier.
            date: ISO date; defaults to ``result.date``.

        Raises:
            ValueError: If neither ``date`` nor ``result.date`` is set.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the insert fails.

        """
        date = date or result.date
        if not date:
            raise ValueError("date is required (result.date is not set)")
        self._upsert(
            _HR_MAX_TEST,
            (user_id, date, *_HR_MAX_TEST.values(_Flat(result.to_dict()))),
        )

    def load_hr_max_tests(self, user_id: str) -> list[HRMaxTestResult]:
        """Load all HRmax field tests of a user, by ascending date.

        Args:
            user_id: Identifier of the user.

        Returns:
            List of ``HRMaxTestResult`` (without warnings).

        Raises:
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If the query fails.

        """
        return self._select(_HR_MAX_TEST, user_id)

    # ── One measurement — deletion ────────────────────────────────────────

    def delete_measurement(
        self, user_id: str, protocol: str, date: str | _date
    ) -> bool:
        """Delete one measurement: the result of ``protocol`` on ``date`` and its raw RR.

        Removes the row of the protocol table and the raw intervals stored under
        the same ``(user_id, date, protocol)`` in the raw sessions table, for
        example a failed recording. Both deletions happen inside the caller's
        transaction (committed when the ``with`` block exits); on any error, the
        part already deleted is undone (savepoint) and the exception is raised.
        A table that does not exist on this database is skipped.

        The other days, protocols and users are not touched. Scores computed
        later from this measurement (resting / orthostatic baselines) are not
        recomputed: use ``reprocess_sessions(..., since=date)``.

        Args:
            user_id: Owner of the measurement.
            protocol: One of :data:`MEASUREMENT_PROTOCOLS` — ``"resting"``,
                ``"orthostatic"``, ``"coherence"``, ``"hrr"``, ``"drift"``,
                ``"vo2max"``, ``"dfa_thresholds"``, ``"lsct"``,
                ``"autonomic_tests"``, ``"hr_max_test"``.
            date: Day of the measurement — ISO string (only ``[:10]`` is used)
                or :class:`datetime.date`.

        Returns:
            ``True`` if something was deleted (result or raw intervals),
            ``False`` if the measurement does not exist.

        Raises:
            ValueError: Unknown protocol, or empty ``user_id``.
            RuntimeError: If called outside a ``with`` block.
            psycopg2.Error: If a deletion fails (nothing is deleted).

        Example::

            with HRVRepository.from_env() as repo:
                repo.delete_measurement(user_id, "resting", "2026-12-17")

        """
        if protocol not in MEASUREMENT_PROTOCOLS:
            raise ValueError(
                f"Unknown protocol {protocol!r}. "
                f"Choose from {', '.join(MEASUREMENT_PROTOCOLS)}."
            )
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        day = iso_day(date)  # ISO string, date or datetime
        result_table = getattr(self, MEASUREMENT_PROTOCOLS[protocol].table_attr)
        deletions = (
            (result_table, "date = %s", (user_id, day)),
            (
                self.raw_sessions_table_name,
                "session_date = %s AND protocol = %s",
                (user_id, day, protocol),
            ),
        )
        deleted = 0
        with self._conn_or_raise().cursor() as cur:
            cur.execute("SAVEPOINT cardiolab_delete_measurement;")
            try:
                for table, condition, params in deletions:
                    cur.execute("SELECT to_regclass(%s) IS NOT NULL;", (table,))
                    if not cur.fetchone()[0]:
                        continue
                    cur.execute(
                        sql.SQL("DELETE FROM {table} WHERE user_id = %s AND ").format(
                            table=sql.Identifier(table)
                        )
                        + sql.SQL(condition + ";"),
                        params,
                    )
                    deleted += cur.rowcount
            except BaseException:
                # Undo the part already deleted; keep the original error
                with contextlib.suppress(Exception):
                    cur.execute("ROLLBACK TO SAVEPOINT cardiolab_delete_measurement;")
                raise
            cur.execute("RELEASE SAVEPOINT cardiolab_delete_measurement;")
        return deleted > 0
