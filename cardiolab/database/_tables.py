"""Protocol table specifications, SQL query builders and psycopg2 adapters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from psycopg2 import sql
from psycopg2.extras import Json

from cardiolab.database._rows import (
    _autonomic_from_row,
    _coherence_from_row,
    _dfa_thresholds_from_row,
    _drift_from_row,
    _hr_max_test_from_row,
    _hrr_from_row,
    _lsct_from_row,
    _ortho_record_from_row,
    _resting_from_row,
    _vo2max_from_row,
)
from cardiolab.database._schema import (
    _AUTONOMIC_COLUMNS,
    _COHERENCE_COLUMNS,
    _DFA_THRESHOLDS_COLUMNS,
    _DRIFT_COLUMNS,
    _HR_MAX_TEST_COLUMNS,
    _HRR_COLUMNS,
    _HRV_COLUMNS,
    _LSCT_COLUMNS,
    _ORTHO_COLUMNS,
    _VO2MAX_COLUMNS,
    _data_columns,
)
from cardiolab.signals.quality import SignalQuality

# ======================
# PROTOCOL TABLE SPECIFICATIONS
# ======================


@dataclass(frozen=True)
class _ProtocolTable:
    """Storage specification of a protocol table keyed by ``UNIQUE(user_id, date)``.

    Drives the generic ``HRVRepository._create`` / ``_upsert`` / ``_select``
    methods, so adding a protocol table only takes a column registry and a
    ``from_row`` function.

    Attributes:
        table_attr: Name of the ``HRVRepository`` attribute holding the table
            name (table names are configurable per repository instance).
        columns: Column registry ``{name: sql_type}``, ``user_id`` and ``date``
            first; metric columns are named after the result attributes.
        from_row: Builds the result object from ``{"date": …, <metric>: …}``.

    """

    table_attr: str
    columns: dict[str, str]
    from_row: Callable[[dict], Any]

    @property
    def data_columns(self) -> list[str]:
        """Metric columns, in storage order."""
        return _data_columns(self.columns)

    def values(self, result: Any) -> tuple:
        """Read the metric column values from the same-named result attributes."""
        return tuple(getattr(result, c) for c in self.data_columns)


_RESTING = _ProtocolTable("table_name", _HRV_COLUMNS, _resting_from_row)
_ORTHOSTATIC = _ProtocolTable(
    "ortho_table_name", _ORTHO_COLUMNS, _ortho_record_from_row
)
_COHERENCE = _ProtocolTable(
    "coherence_table_name", _COHERENCE_COLUMNS, _coherence_from_row
)
_HRR = _ProtocolTable("hrr_table_name", _HRR_COLUMNS, _hrr_from_row)
_DRIFT = _ProtocolTable("drift_table_name", _DRIFT_COLUMNS, _drift_from_row)
_VO2MAX = _ProtocolTable("vo2max_table_name", _VO2MAX_COLUMNS, _vo2max_from_row)
_DFA_THRESHOLDS = _ProtocolTable(
    "dfa_thresholds_table_name", _DFA_THRESHOLDS_COLUMNS, _dfa_thresholds_from_row
)
_LSCT = _ProtocolTable("lsct_table_name", _LSCT_COLUMNS, _lsct_from_row)
_HR_MAX_TEST = _ProtocolTable(
    "hr_max_test_table_name", _HR_MAX_TEST_COLUMNS, _hr_max_test_from_row
)
_AUTONOMIC = _ProtocolTable(
    "autonomic_table_name", _AUTONOMIC_COLUMNS, _autonomic_from_row
)

MEASUREMENT_PROTOCOLS: dict[str, _ProtocolTable] = {
    "resting": _RESTING,
    "orthostatic": _ORTHOSTATIC,
    "coherence": _COHERENCE,
    "hrr": _HRR,
    "drift": _DRIFT,
    "vo2max": _VO2MAX,
    "dfa_thresholds": _DFA_THRESHOLDS,
    "lsct": _LSCT,
    "autonomic_tests": _AUTONOMIC,
    "hr_max_test": _HR_MAX_TEST,
}
"""Protocols stored once per user and day, by name.

The names are those of the ``save_*`` methods, and the ``protocol`` value of
their raw intervals in ``hrv_raw_sessions`` (:meth:`HRVRepository.save_raw_session`).
"""


# ======================
# QUERY BUILDERS
# ======================
# Table and column names always go through ``sql.Identifier``; column types
# come from the constant registries above (or validated ``extra_columns``).


def _create_table_query(table: str, columns: dict[str, str]) -> sql.Composed:
    """``CREATE TABLE IF NOT EXISTS`` with a serial id and ``UNIQUE(user_id, date)``."""
    columns_sql = ",\n    ".join(
        f"{name} {sql_type}" for name, sql_type in columns.items()
    )
    return sql.SQL(
        "CREATE TABLE IF NOT EXISTS {table} (\n"
        "    id SERIAL PRIMARY KEY,\n"
        "    {columns},\n"
        "    UNIQUE(user_id, date)\n"
        ");"
    ).format(table=sql.Identifier(table), columns=sql.SQL(columns_sql))


def _upsert_query(table: str, data_columns: list[str]) -> sql.Composed:
    """``INSERT … ON CONFLICT (user_id, date) DO UPDATE`` on every metric column."""
    all_cols = ["user_id", "date", *data_columns]
    return sql.SQL(
        "INSERT INTO {table} ({cols}) VALUES ({vals})\n"
        "ON CONFLICT (user_id, date) DO UPDATE SET {update};"
    ).format(
        table=sql.Identifier(table),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in all_cols),
        vals=sql.SQL(", ").join(sql.Placeholder() for _ in all_cols),
        update=sql.SQL(", ").join(
            sql.SQL("{col} = EXCLUDED.{col}").format(col=sql.Identifier(c))
            for c in data_columns
        ),
    )


def _select_query(
    table: str,
    data_columns: list[str],
    *,
    single_date: bool,
) -> sql.Composed:
    """Select ``date`` + metric columns for a user — whole history or one date."""
    if single_date:
        template = sql.SQL(
            "SELECT {cols}\nFROM {table}\nWHERE user_id = %s AND date::date = %s;"
        )
    else:
        template = sql.SQL(
            "SELECT {cols}\nFROM {table}\nWHERE user_id = %s\nORDER BY date ASC;"
        )
    return template.format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in ["date", *data_columns]),
        table=sql.Identifier(table),
    )


# ======================
# NUMPY ADAPTER (psycopg2 + NumPy 2.x)
# ======================


def _register_numpy_adapters() -> None:
    """Register psycopg2 adapters for NumPy scalar types.

    NumPy 2.0 changed the ``repr()`` of scalars: ``repr(np.float64(1.5))``
    now returns ``"np.float64(1.5)"`` instead of ``"1.5"``.  Without an
    explicit adapter, psycopg2 falls back to ``str()``/``repr()`` and
    PostgreSQL interprets ``np.float64`` as a schema name, raising::

        ProgrammingError: schema "np" does not exist

    Calling ``register_adapter`` multiple times with the same type is safe —
    each call simply overwrites the previous registration.

    This function is a no-op when NumPy is not installed.
    """
    try:
        import numpy as np
        from psycopg2.extensions import AsIs, register_adapter

        register_adapter(np.float64, lambda v: AsIs(float(v)))
        register_adapter(np.float32, lambda v: AsIs(float(v)))
        register_adapter(np.int64, lambda v: AsIs(int(v)))
        register_adapter(np.int32, lambda v: AsIs(int(v)))
        register_adapter(np.bool_, lambda v: AsIs(bool(v)))
    except ImportError:
        pass  # NumPy non installé — aucune action requise


def _register_quality_adapter() -> None:
    """Store :class:`SignalQuality` values as JSONB (``quality`` columns)."""
    from psycopg2.extensions import register_adapter

    register_adapter(SignalQuality, lambda q: Json(q.to_dict()))
