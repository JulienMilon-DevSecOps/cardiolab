"""Column registries of the cardiolab tables and SQL identifier validation.

The SQL migrations (``migrations/V*.sql``) are the reference schema; these
registries drive the generic queries and ``create_*_table`` (custom table
names), and ``TestSchemaConcordance`` checks that both agree.
"""

from __future__ import annotations

import re

# ======================
# VALIDATION
# ======================


def _validate_identifier(name: str) -> None:
    """Raise if ``name`` is not a safe SQL identifier.

    Accepts only names composed of ASCII letters, digits, and underscores,
    starting with a letter or underscore. This prevents SQL injection when
    an identifier must be interpolated into a query.

    Args:
        name: The SQL identifier to validate.

    Raises:
        ValueError: If ``name`` contains characters outside ``[a-zA-Z0-9_]``
            or starts with a digit.

    """
    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")


# ======================
# COLUMN REGISTRIES
# ======================
#
# Each protocol table is described by an ordered ``{column_name: sql_type}``
# registry starting with the ``user_id`` / ``date`` key. Metric column names
# are the attribute names of the protocol result dataclass, so rows can be
# written and read by name (see ``_ProtocolTable`` below).


def _data_columns(columns: dict[str, str]) -> list[str]:
    """Return the metric columns of a registry (everything but ``user_id`` / ``date``)."""
    return [c for c in columns if c not in ("user_id", "date")]


# The 19 HRV indicators stored for a resting session and for each orthostatic
# phase, in storage order: time domain, frequency domain, non-linear.
_HRV_METRICS: tuple[str, ...] = (
    "rmssd",
    "ln_rmssd",
    "sdnn",
    "pnn50",
    "mean_hr",
    "vlf",
    "lf",
    "hf",
    "lf_hf",
    "hf_pct",
    "lf_nu",
    "hf_nu",
    "hf_hr",
    "sd1",
    "sd2",
    "sd_ratio",
    "dfa_alpha1",
    "apen",
    "sampen",
)

# ── Resting ──────────────────────────────────────────────────────────────────

_HRV_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    **dict.fromkeys(_HRV_METRICS, "FLOAT"),
    "duration": "FLOAT",
    "score": "FLOAT",
    "method": "TEXT",
    "quality": "JSONB",
}

_DATA_COLUMNS: list[str] = _data_columns(_HRV_COLUMNS)


# ── Orthostatic ──────────────────────────────────────────────────────────────


def _hrv_fields(prefix: str) -> dict[str, str]:
    """Return the 19 HRV metric column definitions for a phase prefix.

    Covers the time-domain (RMSSD, ln_RMSSD, SDNN, pNN50, mean HR),
    frequency-domain (VLF, LF, HF, LF/HF, HF%, LF_nu, HF_nu, HF/FC) and
    non-linear (SD1, SD2, SD1/SD2, DFA α1, ApEn, SampEn) indicators from
    ``HRVFeatures``, without the ``duration`` field (stored separately per
    phase).

    Args:
        prefix: Column name prefix, e.g. ``"supine"``, ``"standing"`` or
            ``"transition"``.

    Returns:
        Ordered dict ``{column_name: sql_type}``.

    """
    return {f"{prefix}_{metric}": "FLOAT" for metric in _HRV_METRICS}


_ORTHO_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    # ── Supine phase ──────────────────────────────────────────────────────
    **_hrv_fields("supine"),
    "supine_duration_sec": "FLOAT",
    # ── Transition ────────────────────────────────────────────────────────
    "transition_start_sec": "FLOAT",
    "transition_end_sec": "FLOAT",
    "transition_duration_sec": "FLOAT",
    "transition_delta_hr": "FLOAT",
    "transition_peak_hr": "FLOAT",
    # Transition HRV — short window (≈ 20–60 s); frequency-domain metrics
    # may be unreliable but are stored for completeness.
    **_hrv_fields("transition"),
    # ── Standing phase ────────────────────────────────────────────────────
    **_hrv_fields("standing"),
    "standing_duration_sec": "FLOAT",
    # ── Derived metrics ───────────────────────────────────────────────────
    "hr_response": "FLOAT",
    "lf_hf_ratio_change": "FLOAT",
    "hf_response_pct": "FLOAT",
    "hf_hr_pct_change": "FLOAT",
    "lf_hr_pct_change": "FLOAT",
    "delta_rmssd": "FLOAT",
    "interpretation": "TEXT",
    # ── Methodological metadata ───────────────────────────────────────────
    # Single column for all phases: all three calls to resting_hrv() use the
    # same spectral method, so storing it once avoids redundancy.
    "spectral_method": "TEXT",
    # ── Autonomic score ───────────────────────────────────────────────────
    "score": "FLOAT DEFAULT 0.0",
    # ── Score de forme from the supine phase (v0.5.0) ────────────────────
    "readiness_score": "FLOAT",
    # ── Signal quality (v0.4.0) ───────────────────────────────────────────
    # {"overall": …, "supine": …, "transition": …, "standing": …}
    "quality": "JSONB",
}

_ORTHO_DATA_COLUMNS: list[str] = _data_columns(_ORTHO_COLUMNS)

# ── Cardiac coherence ────────────────────────────────────────────────────────

_COHERENCE_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "coherence_score": "FLOAT",
    "resonance_freq": "FLOAT",
    "peak_power": "FLOAT",
    "total_power_resonance": "FLOAT",
    "rmssd": "FLOAT",
    "sdnn": "FLOAT",
    "mean_hr": "FLOAT",
    "duration": "FLOAT",
    "score": "FLOAT DEFAULT 0.0",
    "quality": "JSONB",
}

# ── Heart Rate Recovery ──────────────────────────────────────────────────────

_HRR_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "hr_peak": "FLOAT",
    "hr_at_60s": "FLOAT",
    "hr_at_120s": "FLOAT",
    "hrr_60": "FLOAT",
    "hrr_120": "FLOAT",
    "hrr_60_category": "TEXT",
    "hrr_120_category": "TEXT",
    "duration": "FLOAT",
    "score": "FLOAT DEFAULT 0.0",
}

# ── Cardiac drift ────────────────────────────────────────────────────────────

_DRIFT_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "drift_rate": "FLOAT",
    "drift_magnitude": "FLOAT",
    "r_squared": "FLOAT",
    "drift_detected": "BOOLEAN",
    "initial_hr": "FLOAT",
    "final_hr": "FLOAT",
    "n_windows": "INTEGER",
    "interpretation": "TEXT",
    "duration": "FLOAT",
    "score": "FLOAT DEFAULT 0.0",
}

# ── VO2max ───────────────────────────────────────────────────────────────────

_VO2MAX_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "vo2max_uth": "FLOAT",
    "vo2max_esco_flatt": "FLOAT",
    "vo2max_ln_rmssd": "FLOAT",
    "hr_rest": "FLOAT",
    "hr_max": "FLOAT",
    "hr_max_source": "TEXT",
    "rmssd_used": "FLOAT",
    "ln_rmssd_used": "FLOAT",
    "fitness_category": "TEXT",
    "score": "FLOAT DEFAULT 0.0",
    "quality": "JSONB",
}


# ======================
# EXERCISE TESTS (V007) — COLUMN REGISTRIES
# ======================

_DFA_THRESHOLDS_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "sport": "TEXT",
    "source": "TEXT NOT NULL DEFAULT 'dfa'",
    "vt1_hr": "FLOAT",
    "vt2_hr": "FLOAT",
    "vt1_status": "TEXT",
    "vt2_status": "TEXT",
    "vt1_intensity": "FLOAT",
    "vt2_intensity": "FLOAT",
    "intensity_unit": "TEXT",
    "vt1_r_squared": "FLOAT",
    "vt2_r_squared": "FLOAT",
    "hr_max_observed": "FLOAT",
    "quality": "JSONB",
}

_LSCT_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "hr_max": "FLOAT",
    "start_sec": "FLOAT",
    "hrr_60": "FLOAT",
    **{
        f"stage{n}_{field}": sql_type
        for n in (1, 2, 3)
        for field, sql_type in (
            ("power", "FLOAT"),
            ("hr", "FLOAT"),
            ("hr_end", "FLOAT"),
            ("target_reached", "BOOLEAN"),
            ("rpe", "FLOAT"),
        )
    },
}


# ======================
# AUTONOMIC TESTS — COLUMN REGISTRY (V008)
# ======================

_AUTONOMIC_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "age": "FLOAT",
    "db_hr_difference": "FLOAT",
    "db_ei_ratio": "FLOAT",
    "db_n_cycles": "INTEGER",
    "db_breathing_rate": "FLOAT",
    "db_interpretation": "TEXT",
    "db_reference": "TEXT",
    "db_status": "TEXT",
    "valsalva_ratio": "FLOAT",
    "valsalva_max_hr": "FLOAT",
    "valsalva_min_hr": "FLOAT",
    "valsalva_strain_sec": "FLOAT",
    "valsalva_interpretation": "TEXT",
    "valsalva_status": "TEXT",
    "ratio_30_15": "FLOAT",
    "ratio_30_15_stand_sec": "FLOAT",
    "ratio_30_15_stand_estimated": "BOOLEAN",
    "ratio_30_15_interpretation": "TEXT",
}


# ======================
# HRMAX FIELD TEST — COLUMN REGISTRY (V009)
# ======================

_HR_MAX_TEST_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "sport": "TEXT",
    "hr_max": "FLOAT",
    "peak_time_sec": "FLOAT",
    "raw_max": "FLOAT",
    "final_effort_sec": "FLOAT",
    "plateau_reached": "BOOLEAN",
    "sensor": "TEXT",
    "status": "TEXT",
}


# ======================
# TRAINING SESSIONS — COLUMN REGISTRY
# ======================

_TRAINING_SESSIONS_COLUMNS: dict[str, str] = {
    "user_id": "TEXT NOT NULL",
    "date": "DATE NOT NULL",
    "duration_min": "FLOAT",
    "sport_type": "TEXT",
    "trimp": "FLOAT",
    "notes": "TEXT",
    # Perceived effort of the session, CR-10 (v0.5.0) — NULL = not entered
    "rpe": "SMALLINT CHECK (rpe IS NULL OR rpe BETWEEN 0 AND 10)",
    # Mean heart rate of the session (v0.5.0) — Banister load
    "hr_mean": "FLOAT",
    # Highest heart rate held 5 s (v0.10.0, V010) — HRmax observed in sessions
    "hr_peak": "FLOAT",
    "hr_peak_optical": "BOOLEAN",
    # Origin and start time (v0.17.0, V011) — NULL = unknown
    "source": "TEXT CHECK (source IS NULL OR source IN ('manual', 'file'))",
    "start_time": "TIMESTAMPTZ",
    # Filled by the database; NULL for the sessions saved before V011
    "created_at": "TIMESTAMPTZ DEFAULT NOW()",
}

# Columns written by save_training_session() after activity_id, user_id and date
_TRAINING_SESSIONS_DATA_COLUMNS: list[str] = [
    c for c in _TRAINING_SESSIONS_COLUMNS if c not in ("user_id", "date", "created_at")
]

# Columns update_training_session() may change. The origin and the start time are
# fixed: they recognise a file already imported, even after its date is corrected.
_TRAINING_SESSIONS_UPDATE_COLUMNS: list[str] = ["date"] + [
    c for c in _TRAINING_SESSIONS_DATA_COLUMNS if c not in ("source", "start_time")
]

# All columns returned by load/find (activity_id first, then data columns)
_TRAINING_SESSIONS_SELECT_COLUMNS: list[str] = [
    "activity_id",
    "date",
    "duration_min",
    "sport_type",
    "trimp",
    "notes",
    "rpe",
    "hr_mean",
    "hr_peak",
    "hr_peak_optical",
    "source",
    "start_time",
    "created_at",
]


# ======================
# USER PROFILES — COLUMN REGISTRY
# ======================

_USER_PROFILES_COLUMNS: dict[str, str] = {
    "primary_protocol": "TEXT NOT NULL DEFAULT 'resting'",
    "sex": "TEXT",
    "birth_year": "INT",
    "height_cm": "FLOAT",
    "hr_max": "INT",
    "hr_rest": "INT",
    "weight_kg": "FLOAT",
    # Load method of every session (v0.5.0): hrv / banister / rpe
    "load_method": "TEXT NOT NULL DEFAULT 'hrv' CHECK (load_method IN ('hrv', 'banister', 'rpe'))",
    # Where hr_max comes from (v0.10.0): provided / tanaka / field_test / observed
    "hr_max_source": "TEXT CHECK (hr_max_source IS NULL OR hr_max_source IN "
    "('provided', 'tanaka', 'field_test', 'observed'))",
}

# Fields that can be updated via update_user_profile() — excludes user_id and timestamps
_USER_PROFILES_UPDATABLE: frozenset[str] = frozenset(_USER_PROFILES_COLUMNS.keys())

# All columns returned by load / list queries
_USER_PROFILES_SELECT_COLUMNS: list[str] = [
    "user_id",
    *_USER_PROFILES_COLUMNS.keys(),
    "created_at",
    "updated_at",
]


USER_DATA_TABLE_ATTRS: tuple[str, ...] = (
    "table_name",
    "ortho_table_name",
    "coherence_table_name",
    "hrr_table_name",
    "drift_table_name",
    "vo2max_table_name",
    "dfa_thresholds_table_name",
    "lsct_table_name",
    "autonomic_table_name",
    "hr_max_test_table_name",
    "training_sessions_table_name",
    "raw_sessions_table_name",
    "user_profiles_table_name",
)
"""Attributes of :class:`HRVRepository` naming every table that holds user data.

Single list used to validate the table names and to erase a user
(:meth:`HRVRepository.delete_user_data`): **a new user table must be added
here** — ``tests/database/test_repository.py`` fails if a migration creates a
table with a ``user_id`` column that is not listed. Order = deletion order:
derived results first, then raw intervals, the profile last (the table other
tables would reference if foreign keys were added).
"""
