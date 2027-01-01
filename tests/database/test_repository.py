"""Unit tests for the HRV repository module.

All tests in this file are pure Python — no PostgreSQL required. The database
connection is replaced by ``unittest.mock`` patches so that:

* SQL construction and parameter binding logic is exercised.
* Column-to-field mapping is verified.
* Guard rails (bad identifiers, outside-context-manager calls) are tested.

Integration tests (full DB round-trip) are in a separate class, marked with
``@pytest.mark.integration`` and skipped by default.
"""

from __future__ import annotations

import math
import os
from datetime import UTC, date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from psycopg2.extras import Json

from cardiolab.database.repository import (
    _DATA_COLUMNS,
    _HRV_COLUMNS,
    _ORTHO_COLUMNS,
    _ORTHO_DATA_COLUMNS,
    USER_DATA_TABLE_ATTRS,
    HRVRepository,
    OrthostaticRecord,
    _build_ortho_row,
    _features_from_row,
    _hrv_fields,
    _validate_identifier,
)
from cardiolab.protocols.cardiac_coherence import CoherenceResult
from cardiolab.protocols.cardiac_drift import DriftResult
from cardiolab.protocols.dfa_thresholds import ThresholdRecord
from cardiolab.protocols.hrr import HRRResult
from cardiolab.protocols.resting import HRVFeatures
from cardiolab.protocols.vo2max import VO2maxResult
from cardiolab.signals.rr import RRSeries

# ======================
# FIXTURES & HELPERS
# ======================


@pytest.fixture
def sample_features():
    """Minimal HRVFeatures instance for save/load tests."""
    return HRVFeatures(
        date="2026-05-15",
        rmssd=60.0,
        ln_rmssd=4.09,
        sdnn=80.0,
        pnn50=25.0,
        mean_hr=70.0,
        vlf=500.0,
        lf=1500.0,
        hf=2000.0,
        lf_hf=0.75,
        hf_pct=0.4,
        lf_nu=0.4,
        hf_nu=0.6,
        hf_hr=2000.0 / 70.0,
        sd1=42.43,
        sd2=104.88,
        sd_ratio=0.405,
        dfa_alpha1=1.05,
        duration=300.0,
        score=72.5,
    )


def _mock_hrv_features() -> MagicMock:
    """Return a MagicMock with all HRVFeatures numeric attributes set."""
    f = MagicMock()
    f.rmssd = 60.0
    f.ln_rmssd = 4.09
    f.sdnn = 80.0
    f.pnn50 = 25.0
    f.mean_hr = 70.0
    f.vlf = 500.0
    f.lf = 1500.0
    f.hf = 2000.0
    f.lf_hf = 0.75
    f.hf_pct = 0.4
    f.lf_nu = 0.4
    f.hf_nu = 0.6
    f.hf_hr = 2857.1
    f.sd1 = 42.43
    f.sd2 = 104.88
    f.sd_ratio = 0.405
    f.dfa_alpha1 = 1.05
    f.apen = 1.5
    f.sampen = 1.3
    f.method = "welch"
    return f


def _mock_ortho_result() -> MagicMock:
    """Return a minimal OrthostaticResult mock for row-building tests."""
    feat = _mock_hrv_features()

    supine = MagicMock()
    supine.features = feat
    supine.duration_sec = 305.0

    transition = MagicMock()
    transition.features = feat
    transition.start_sec = 305.0
    transition.end_sec = 342.0
    transition.duration_sec = 37.0
    transition.delta_hr = 20.0
    transition.peak_hr = 90.0

    standing = MagicMock()
    standing.features = feat
    standing.duration_sec = 310.0

    phases = MagicMock()
    phases.supine = supine
    phases.transition = transition
    phases.standing = standing

    result = MagicMock()
    result.phases = phases
    result.hr_response = 20.0
    result.lf_hf_ratio_change = 1.5
    result.hf_response_pct = 40.0
    result.hf_hr_pct_change = 65.0
    result.lf_hr_pct_change = 30.0
    result.delta_rmssd = 12.0
    result.interpretation = "normal"
    result.score = 0.0

    return result


def _mock_repo_conn(repo: HRVRepository):
    """Inject a mock connection and cursor into an HRVRepository instance.

    Returns the mock cursor so callers can inspect what was executed.
    """
    mock_cursor = MagicMock()
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    repo._conn = mock_conn
    return mock_cursor


# ======================
# _validate_identifier
# ======================


class TestValidateIdentifier:
    """Tests for the SQL injection guard."""

    @pytest.mark.parametrize(
        "name",
        [
            "hrv_features",
            "hrv_orthostatic",
            "_private",
            "table1",
            "MyTable",
            "a",
        ],
    )
    def test_valid_identifiers_do_not_raise(self, name):
        """Valid SQL identifiers must not raise."""
        _validate_identifier(name)  # no exception

    @pytest.mark.parametrize(
        "name",
        [
            "1table",  # starts with digit
            "table name",  # space
            "table; DROP",  # injection attempt
            "table-name",  # hyphen
            "",  # empty
            "tàble",  # non-ASCII
            "table.name",  # dot
        ],
    )
    def test_invalid_identifiers_raise_value_error(self, name):
        """Invalid identifiers must raise ValueError."""
        with pytest.raises(ValueError, match="Invalid SQL identifier"):
            _validate_identifier(name)


# ======================
# _hrv_fields
# ======================


class TestHrvFields:
    """Tests for the per-phase column name generator."""

    def test_returns_twelve_columns(self):
        """_hrv_fields must return exactly 19 columns."""
        assert len(_hrv_fields("supine")) == 19  # noqa: PLR2004

    def test_all_values_are_float(self):
        """All SQL types must be FLOAT."""
        for sql_type in _hrv_fields("standing").values():
            assert sql_type == "FLOAT"

    def test_keys_start_with_prefix(self):
        """Every key must begin with the given prefix."""
        prefix = "transition"
        for key in _hrv_fields(prefix):
            assert key.startswith(f"{prefix}_")

    def test_expected_metric_names(self):
        """The 19 expected metric names must be present (prefix stripped)."""
        expected_suffixes = {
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
        }
        fields = _hrv_fields("supine")
        actual_suffixes = {k.removeprefix("supine_") for k in fields}
        assert actual_suffixes == expected_suffixes

    def test_different_prefixes_produce_distinct_keys(self):
        """Column sets for different phases must not overlap."""
        supine_keys = set(_hrv_fields("supine"))
        standing_keys = set(_hrv_fields("standing"))
        assert supine_keys.isdisjoint(standing_keys)


# ======================
# Column registry invariants
# ======================


class TestColumnRegistries:
    """Structural checks on the column registries to prevent silent mismatches."""

    def test_hrv_columns_contains_mandatory_keys(self):
        """user_id and date must always be present in _HRV_COLUMNS."""
        assert "user_id" in _HRV_COLUMNS
        assert "date" in _HRV_COLUMNS

    def test_data_columns_excludes_user_id_and_date(self):
        """_DATA_COLUMNS must not include the conflict-target columns."""
        assert "user_id" not in _DATA_COLUMNS
        assert "date" not in _DATA_COLUMNS

    def test_data_columns_is_subset_of_hrv_columns(self):
        """Every column in _DATA_COLUMNS must exist in _HRV_COLUMNS."""
        assert set(_DATA_COLUMNS).issubset(_HRV_COLUMNS)

    def test_ortho_columns_contains_mandatory_keys(self):
        """user_id and date must always be present in _ORTHO_COLUMNS."""
        assert "user_id" in _ORTHO_COLUMNS
        assert "date" in _ORTHO_COLUMNS

    def test_ortho_data_columns_excludes_user_id_and_date(self):
        """_ORTHO_DATA_COLUMNS must not include the conflict-target columns."""
        assert "user_id" not in _ORTHO_DATA_COLUMNS
        assert "date" not in _ORTHO_DATA_COLUMNS

    def test_ortho_data_columns_count(self):
        """_ORTHO_DATA_COLUMNS must have the expected count.

        3 phases × 19 HRV metrics = 57
        + supine_duration_sec, standing_duration_sec = 2
        + transition timing (start, end, duration, delta_hr, peak_hr) = 5
        + derived (hr_response, lf_hf_ratio_change, hf_response_pct,
                   hf_hr_pct_change, lf_hr_pct_change, delta_rmssd,
                   interpretation) = 7
        + spectral_method = 1
        + score = 1
        + readiness_score (v0.5.0) = 1
        + quality (JSONB, v0.4.0) = 1
        Total = 75
        """
        assert len(_ORTHO_DATA_COLUMNS) == 75  # noqa: PLR2004

    def test_ortho_data_columns_is_subset_of_ortho_columns(self):
        """Every column in _ORTHO_DATA_COLUMNS must exist in _ORTHO_COLUMNS."""
        assert set(_ORTHO_DATA_COLUMNS).issubset(_ORTHO_COLUMNS)

    def test_ortho_columns_has_all_three_phase_prefixes(self):
        """All three phase prefixes must appear in _ORTHO_COLUMNS."""
        for prefix in ("supine", "transition", "standing"):
            assert any(k.startswith(f"{prefix}_") for k in _ORTHO_COLUMNS)

    def test_no_duplicate_column_names(self):
        """Column names must be unique within each registry."""
        assert len(_HRV_COLUMNS) == len(set(_HRV_COLUMNS))
        assert len(_ORTHO_COLUMNS) == len(set(_ORTHO_COLUMNS))


# ======================
# _features_from_row
# ======================


class TestFeaturesFromRow:
    """Tests for the DB-row → HRVFeatures mapping helper."""

    def _make_row(self, n: int = 50) -> tuple:
        """Return a row of floats equal to their own index for easy verification."""
        return tuple(float(i) for i in range(n))

    def test_maps_rmssd_at_offset(self):
        """Rmssd must be read from row[offset]."""
        row = self._make_row()
        f = _features_from_row(row, offset=3)
        assert f.rmssd == 3.0

    def test_maps_hf_nu_at_offset_plus_eleven(self):
        """hf_nu is the 12th field — must be at row[offset + 11]."""
        row = self._make_row()
        f = _features_from_row(row, offset=5)
        assert f.hf_nu == 16.0  # 5 + 11

    def test_field_order_matches_hrv_fields_order(self):
        """All 17 fields must be read in the same order as _hrv_fields()."""
        row = tuple(range(20))
        f = _features_from_row(row, offset=0)
        assert f.rmssd == row[0]
        assert f.ln_rmssd == row[1]
        assert f.sdnn == row[2]
        assert f.pnn50 == row[3]
        assert f.mean_hr == row[4]
        assert f.vlf == row[5]
        assert f.lf == row[6]
        assert f.hf == row[7]
        assert f.lf_hf == row[8]
        assert f.hf_pct == row[9]
        assert f.lf_nu == row[10]
        assert f.hf_nu == row[11]
        assert f.hf_hr == row[12]
        assert f.sd1 == row[13]
        assert f.sd2 == row[14]
        assert f.sd_ratio == row[15]
        assert f.dfa_alpha1 == row[16]

    def test_date_attached(self):
        """The date parameter must be forwarded to HRVFeatures.date."""
        row = self._make_row()
        f = _features_from_row(row, offset=0, date="2026-05-15")
        assert f.date == "2026-05-15"

    def test_duration_attached(self):
        """The duration parameter must be forwarded to HRVFeatures.duration."""
        row = self._make_row()
        f = _features_from_row(row, offset=0, duration=305.0)
        assert f.duration == 305.0

    def test_returns_hrv_features_instance(self):
        """Return type must be HRVFeatures."""
        row = self._make_row()
        assert isinstance(_features_from_row(row, offset=0), HRVFeatures)


# ======================
# _build_ortho_row
# ======================


class TestBuildOrthoRow:
    """Tests for the OrthostaticResult → DB tuple flattening helper.

    The critical invariant is that the tuple length and position of
    ``user_id`` / ``date`` / ``interpretation`` are stable and match
    ``_ORTHO_DATA_COLUMNS``.
    """

    def test_row_length_matches_all_columns(self):
        """Row must have exactly 2 + len(_ORTHO_DATA_COLUMNS) values."""
        result = _mock_ortho_result()
        row = _build_ortho_row(result, user_id="uid", date="2026-05-15")
        expected_len = 2 + len(_ORTHO_DATA_COLUMNS)
        assert len(row) == expected_len

    def test_first_element_is_user_id(self):
        """row[0] must be the user_id."""
        result = _mock_ortho_result()
        row = _build_ortho_row(result, user_id="test-uuid", date="2026-05-15")
        assert row[0] == "test-uuid"

    def test_second_element_is_date(self):
        """row[1] must be the date."""
        result = _mock_ortho_result()
        row = _build_ortho_row(result, user_id="uid", date="2026-05-15")
        assert row[1] == "2026-05-15"

    def test_last_element_is_interpretation(self):
        """Row layout: …, interpretation, spectral_method, score, readiness, quality."""
        result = _mock_ortho_result()
        result.interpretation = "elevated_response"
        row = _build_ortho_row(result, user_id="uid", date="2026-05-15")
        assert row[-5] == "elevated_response"  # interpretation
        assert isinstance(row[-4], str)  # spectral_method
        assert isinstance(row[-3], float)  # score
        assert row[-2] is None  # readiness_score — not set on the mock
        assert row[-1] is None  # quality — none on the mocked result

    def test_hr_response_in_row(self):
        """hr_response must appear in the row."""
        result = _mock_ortho_result()
        result.hr_response = 18.5
        row = _build_ortho_row(result, user_id="uid", date="2026-05-15")
        assert 18.5 in row

    def test_all_elements_are_scalar(self):
        """Every element is a str or number (readiness_score / quality may be NULL)."""
        result = _mock_ortho_result()
        row = _build_ortho_row(result, user_id="uid", date="2026-05-15")
        assert row[-2] is None or isinstance(row[-2], float)
        for val in row[:-2]:
            assert isinstance(val, (str, int, float)), f"Unexpected type: {type(val)}"
        assert row[-1] is None or isinstance(row[-1], Json)


# ======================
# OrthostaticRecord
# ======================


class TestOrthostaticRecord:
    """Tests for the DB read-side dataclass."""

    def test_instantiation(self, sample_features):
        """OrthostaticRecord must be creatable with all required fields."""
        rec = OrthostaticRecord(
            date="2026-05-15",
            supine=sample_features,
            standing=sample_features,
            transition_features=sample_features,
            transition_start_sec=305.0,
            transition_end_sec=342.0,
            transition_duration_sec=37.0,
            transition_delta_hr=20.0,
            transition_peak_hr=90.0,
            hr_response=20.0,
            lf_hf_ratio_change=1.5,
            hf_response_pct=-40.0,
            hf_hr_pct_change=65.0,
            lf_hr_pct_change=30.0,
            delta_rmssd=12.0,
            interpretation="normal",
        )
        assert rec.date == "2026-05-15"
        assert rec.interpretation == "normal"

    def test_supine_is_hrv_features(self, sample_features):
        """OrthostaticRecord.supine must be an HRVFeatures instance."""
        rec = OrthostaticRecord(
            date="2026-05-15",
            supine=sample_features,
            standing=sample_features,
            transition_features=sample_features,
            transition_start_sec=0.0,
            transition_end_sec=0.0,
            transition_duration_sec=0.0,
            transition_delta_hr=0.0,
            transition_peak_hr=0.0,
            hr_response=0.0,
            lf_hf_ratio_change=0.0,
            hf_response_pct=0.0,
            hf_hr_pct_change=0.0,
            lf_hr_pct_change=0.0,
            delta_rmssd=0.0,
            interpretation="normal",
        )
        assert isinstance(rec.supine, HRVFeatures)
        assert rec.supine.rmssd == 60.0

    def test_supine_hrv_fields_accessible(self, sample_features):
        """All HRVFeatures fields must be accessible on record.supine."""
        rec = OrthostaticRecord(
            date="2026-05-15",
            supine=sample_features,
            standing=sample_features,
            transition_features=sample_features,
            transition_start_sec=0.0,
            transition_end_sec=0.0,
            transition_duration_sec=0.0,
            transition_delta_hr=0.0,
            transition_peak_hr=0.0,
            hr_response=0.0,
            lf_hf_ratio_change=0.0,
            hf_response_pct=0.0,
            hf_hr_pct_change=0.0,
            lf_hr_pct_change=0.0,
            delta_rmssd=0.0,
            interpretation="normal",
        )
        assert rec.supine.sdnn == 80.0
        assert rec.supine.hf_nu == 0.6
        assert rec.supine.lf_hf == 0.75


# ======================
# HRVRepository — init & guards
# ======================


class TestHRVRepositoryInit:
    """Tests for constructor-level validation."""

    def test_valid_table_names_succeed(self):
        """Valid table names must not raise during init."""
        repo = HRVRepository("h", "db", "u", "p", table_name="hrv_features")
        assert repo.table_name == "hrv_features"

    def test_invalid_table_name_raises(self):
        """An invalid table name must raise ValueError at init time."""
        with pytest.raises(ValueError, match="Invalid SQL identifier"):
            HRVRepository("h", "db", "u", "p", table_name="bad-name")

    def test_invalid_ortho_table_name_raises(self):
        """An invalid ortho_table_name must raise ValueError at init time."""
        with pytest.raises(ValueError, match="Invalid SQL identifier"):
            HRVRepository("h", "db", "u", "p", ortho_table_name="bad name")

    def test_default_table_names(self):
        """Default table names must be the documented values."""
        repo = HRVRepository("h", "db", "u", "p")
        assert repo.table_name == "hrv_features"
        assert repo.ortho_table_name == "hrv_orthostatic"

    def test_conn_is_none_before_enter(self):
        """Before entering the context manager, _conn must be None."""
        repo = HRVRepository("h", "db", "u", "p")
        assert repo._conn is None


class TestHRVRepositoryGuards:
    """Tests for the outside-context-manager guard."""

    def test_conn_or_raise_outside_context(self):
        """Calling _conn_or_raise outside a with block must raise RuntimeError."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(RuntimeError, match="context manager"):
            repo._conn_or_raise()

    def test_save_features_outside_context_raises(self, sample_features):
        """save_features must raise RuntimeError when called outside with."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(RuntimeError):
            repo.save_features(sample_features, user_id="uid")

    def test_load_features_outside_context_raises(self):
        """load_features must raise RuntimeError when called outside with."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(RuntimeError):
            repo.load_features(user_id="uid")

    def test_save_orthostatic_outside_context_raises(self):
        """save_orthostatic must raise RuntimeError when called outside with."""
        repo = HRVRepository("h", "db", "u", "p")
        result = _mock_ortho_result()
        with pytest.raises(RuntimeError):
            repo.save_orthostatic(result, user_id="uid", date="2026-05-15")

    def test_load_orthostatic_outside_context_raises(self):
        """load_orthostatic must raise RuntimeError when called outside with."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(RuntimeError):
            repo.load_orthostatic(user_id="uid")


# ======================
# HRVRepository — from_env
# ======================


class TestHRVRepositoryFromEnv:
    """Tests for the environment-variable factory."""

    def test_from_env_reads_required_variables(self):
        """from_env must read DB_HOST, DB_NAME, DB_USER, DB_PASSWORD."""
        env = {
            "DB_HOST": "myhost",
            "DB_NAME": "mydb",
            "DB_USER": "myuser",
            "DB_PASSWORD": "mypass",
        }
        with patch.dict(os.environ, env, clear=False):
            repo = HRVRepository.from_env()

        assert repo._dsn["host"] == "myhost"
        assert repo._dsn["database"] == "mydb"
        assert repo._dsn["user"] == "myuser"
        assert repo._dsn["password"] == "mypass"  # noqa: S105

    def test_from_env_default_port(self):
        """DB_PORT defaults to 5432 when absent."""
        env = {
            "DB_HOST": "h",
            "DB_NAME": "db",
            "DB_USER": "u",
            "DB_PASSWORD": "p",
        }
        with patch.dict(os.environ, env, clear=False):
            # Remove DB_PORT if set
            env_clean = {k: v for k, v in os.environ.items() if k != "DB_PORT"}
            with patch.dict(os.environ, env_clean, clear=True):
                repo = HRVRepository.from_env()

        assert repo._dsn["port"] == 5432  # noqa: PLR2004

    def test_from_env_custom_port(self):
        """DB_PORT must be parsed as an integer."""
        env = {
            "DB_HOST": "h",
            "DB_NAME": "db",
            "DB_USER": "u",
            "DB_PASSWORD": "p",
            "DB_PORT": "5433",
        }
        with patch.dict(os.environ, env, clear=False):
            repo = HRVRepository.from_env()

        assert repo._dsn["port"] == 5433  # noqa: PLR2004

    def test_from_env_missing_variable_raises(self):
        """A missing required variable must raise KeyError."""
        with patch.dict(os.environ, {}, clear=True), pytest.raises(KeyError):
            HRVRepository.from_env()


# ======================
# HRVRepository — context manager
# ======================


class TestHRVRepositoryContextManager:
    """Tests for commit/rollback behaviour on __exit__."""

    @patch("cardiolab.database.repository.connect")
    def test_commit_on_clean_exit(self, mock_connect):
        """Connection must be committed when no exception is raised."""
        mock_conn = MagicMock()
        mock_connect.return_value = mock_conn

        with HRVRepository("h", "db", "u", "p"):
            pass

        mock_conn.commit.assert_called_once()
        mock_conn.rollback.assert_not_called()
        mock_conn.close.assert_called_once()

    @patch("cardiolab.database.repository.connect")
    def test_rollback_on_exception(self, mock_connect):
        """Connection must be rolled back when an exception propagates."""
        mock_conn = MagicMock()
        mock_connect.return_value = mock_conn

        with pytest.raises(ValueError), HRVRepository("h", "db", "u", "p"):
            raise ValueError("test error")

        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()
        mock_conn.close.assert_called_once()

    @patch("cardiolab.database.repository.connect")
    def test_conn_is_none_after_exit(self, mock_connect):
        """_conn must be reset to None after the context manager exits."""
        mock_connect.return_value = MagicMock()

        repo = HRVRepository("h", "db", "u", "p")
        with repo:
            assert repo._conn is not None

        assert repo._conn is None


# ======================
# HRVRepository — save_features
# ======================


class TestSaveFeatures:
    """Tests for the resting-protocol upsert."""

    def test_executemany_called_once(self, sample_features):
        """Executemany must be called exactly once per save_features call."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)

        repo.save_features(sample_features, user_id="uid")

        cur.executemany.assert_called_once()

    def test_row_tuple_length(self, sample_features):
        """Each row passed to executemany must have the correct column count."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)

        repo.save_features(sample_features, user_id="uid")

        _, rows = cur.executemany.call_args[0]
        expected = 2 + len(_DATA_COLUMNS)  # user_id + date + data cols
        assert len(rows[0]) == expected

    def test_row_first_element_is_user_id(self, sample_features):
        """row[0] must be the user_id string."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)

        repo.save_features(sample_features, user_id="my-uuid")

        _, rows = cur.executemany.call_args[0]
        assert rows[0][0] == "my-uuid"

    def test_accepts_list_of_features(self, sample_features):
        """A list of HRVFeatures must be saved as multiple rows."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)

        repo.save_features([sample_features, sample_features], user_id="uid")

        _, rows = cur.executemany.call_args[0]
        assert len(rows) == 2  # noqa: PLR2004

    def test_single_feature_wrapped_in_list(self, sample_features):
        """A single HRVFeatures must be normalised to a one-element list."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)

        repo.save_features(sample_features, user_id="uid")

        _, rows = cur.executemany.call_args[0]
        assert len(rows) == 1


# ======================
# HRVRepository — load_features
# ======================


class TestLoadFeatures:
    """Tests for resting-protocol row → HRVFeatures reconstruction."""

    def _make_resting_row(self) -> tuple:
        """Build a fake DB row with 23 values (date + 22 metrics).

        Layout mirrors load_features SELECT order:
        [0] date, [1..5] temporal, [6..13] frequency, [14..17] nonlinear,
        [18] apen, [19] sampen, [20] duration, [21] score, [22] method
        """
        return (
            "2026-05-15",  # [0]  date
            60.0,
            4.09,
            80.0,
            25.0,
            70.0,  # [1..5]  rmssd…mean_hr
            500.0,
            1500.0,
            2000.0,  # [6..8]  vlf, lf, hf
            0.75,
            0.4,
            0.4,
            0.6,
            2857.1,  # [9..13] lf_hf, hf_pct, lf_nu, hf_nu, hf_hr
            42.43,
            104.88,
            0.405,
            1.05,  # [14..17] sd1, sd2, sd_ratio, dfa_alpha1
            1.5,  # [18]  apen
            1.3,  # [19]  sampen
            300.0,  # [20]  duration
            72.5,  # [21]  score
            "welch",  # [22]  method
            None,  # [23]  quality (NULL — stored before v0.4.0)
        )

    def test_returns_list_of_hrv_features(self):
        """load_features must return a list of HRVFeatures."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_resting_row()]

        result = repo.load_features(user_id="uid")

        assert len(result) == 1
        assert isinstance(result[0], HRVFeatures)

    def test_maps_rmssd_correctly(self):
        """Rmssd in the result must match the value in the DB row."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_resting_row()]

        result = repo.load_features(user_id="uid")

        assert result[0].rmssd == 60.0

    def test_maps_date_correctly(self):
        """Date in the result must be a string equal to the stored value."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_resting_row()]

        result = repo.load_features(user_id="uid")

        assert result[0].date == "2026-05-15"

    def test_empty_result_returns_empty_list(self):
        """An empty DB response must return an empty list."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = []

        result = repo.load_features(user_id="uid")

        assert result == []

    def test_multiple_rows_returned(self):
        """Two DB rows must produce two HRVFeatures."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [
            self._make_resting_row(),
            self._make_resting_row(),
        ]

        result = repo.load_features(user_id="uid")

        assert len(result) == 2  # noqa: PLR2004


# ======================
# HRVRepository — save_orthostatic
# ======================


class TestSaveOrthostatic:
    """Tests for the orthostatic-protocol upsert."""

    def test_execute_called_once(self):
        """cursor.execute must be called exactly once per save."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        result = _mock_ortho_result()

        repo.save_orthostatic(result, user_id="uid", date="2026-05-15")

        cur.execute.assert_called_once()

    def test_row_length_matches_all_ortho_columns(self):
        """The row passed to execute must have 2 + len(_ORTHO_DATA_COLUMNS) values."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        result = _mock_ortho_result()

        repo.save_orthostatic(result, user_id="uid", date="2026-05-15")

        _, row = cur.execute.call_args[0]
        expected = 2 + len(_ORTHO_DATA_COLUMNS)
        assert len(row) == expected

    def test_row_user_id_and_date(self):
        """row[0] must be user_id and row[1] must be date."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        result = _mock_ortho_result()

        repo.save_orthostatic(result, user_id="my-uuid", date="2026-05-15")

        _, row = cur.execute.call_args[0]
        assert row[0] == "my-uuid"
        assert row[1] == "2026-05-15"


# ======================
# HRVRepository — load_orthostatic
# ======================


class TestLoadOrthostatic:
    """Tests for orthostatic DB row → OrthostaticRecord reconstruction."""

    def _make_ortho_row(self) -> tuple:
        """Build a fake DB row matching the load_orthostatic SELECT order.

        Row layout (74 values):
        [0]      date
        [1..19]  supine HRV (19)
        [20]     supine_duration_sec
        [21..25] transition timing (5)
        [26..44] transition HRV (19)
        [45..63] standing HRV (19)
        [64]     standing_duration_sec
        [65..71] derived metrics (7)
        [72]     spectral_method
        [73]     score
        """
        hrv_block = (
            60.0,
            4.09,
            80.0,
            25.0,
            70.0,
            500.0,
            1500.0,
            2000.0,
            0.75,
            0.4,
            0.4,
            0.6,
            2857.1,  # hf_hr
            42.43,
            104.88,
            0.405,
            1.05,  # dfa_alpha1
            1.5,  # apen
            1.3,  # sampen
        )
        return (
            "2026-05-15",  # [0]     date
            *hrv_block,  # [1..19] supine HRV
            305.0,  # [20]    supine_duration_sec
            305.0,
            342.0,
            37.0,
            20.0,
            90.0,  # [21..25] transition timing
            *hrv_block,  # [26..44] transition HRV
            *hrv_block,  # [45..63] standing HRV
            310.0,  # [64]     standing_duration_sec
            20.0,
            1.5,
            -40.0,
            65.0,
            30.0,
            12.0,
            "normal",  # [65..71] derived
            "welch",  # [72]     spectral_method
            72.5,  # [73]     score
            61.0,  # [74]     readiness_score
            None,  # [75]     quality (NULL — stored before v0.4.0)
        )

    def test_returns_list_of_orthostatic_records(self):
        """load_orthostatic must return a list of OrthostaticRecord."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        result = repo.load_orthostatic(user_id="uid")

        assert len(result) == 1
        assert isinstance(result[0], OrthostaticRecord)

    def test_supine_is_hrv_features(self):
        """record.supine must be an HRVFeatures instance."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        record = repo.load_orthostatic(user_id="uid")[0]

        assert isinstance(record.supine, HRVFeatures)

    def test_supine_rmssd_maps_correctly(self):
        """record.supine.rmssd must equal the stored supine_rmssd value."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        record = repo.load_orthostatic(user_id="uid")[0]

        assert record.supine.rmssd == 60.0

    def test_interpretation_maps_correctly(self):
        """record.interpretation must equal the stored interpretation."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        record = repo.load_orthostatic(user_id="uid")[0]

        assert record.interpretation == "normal"

    def test_transition_timing_maps_correctly(self):
        """Transition timing fields must be read from the correct row positions."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        record = repo.load_orthostatic(user_id="uid")[0]

        assert record.transition_start_sec == 305.0
        assert record.transition_end_sec == 342.0
        assert record.transition_duration_sec == 37.0
        assert record.transition_delta_hr == 20.0
        assert record.transition_peak_hr == 90.0

    def test_hr_response_maps_correctly(self):
        """record.hr_response must equal the stored hr_response value."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = [self._make_ortho_row()]

        record = repo.load_orthostatic(user_id="uid")[0]

        assert record.hr_response == 20.0

    def test_empty_result_returns_empty_list(self):
        """An empty DB response must return an empty list."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = []

        result = repo.load_orthostatic(user_id="uid")

        assert result == []


# ======================
# Integration tests (skipped by default)
# ======================


@pytest.mark.unit
class TestTrainingSessionSport:
    """Sport is validated and stored as a reference code (v0.3.4)."""

    def test_save_stores_code(self):
        """A label is converted to its code before the INSERT."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_training_session("u1", "2026-08-25", 52.0, "Course à pied", 68.0)
        _, row = cur.execute.call_args[0]
        assert row[4] == "running"

    def test_save_without_sport(self):
        """No sport stays None."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_training_session("u1", "2026-08-25", 52.0, None, 68.0)
        _, row = cur.execute.call_args[0]
        assert row[4] is None

    def test_save_unknown_sport_raises_before_insert(self):
        """A typo raises ValueError with a suggestion; nothing is written."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="Did you mean 'running'"):
            repo.save_training_session("u1", "2026-08-25", 52.0, "runing", 68.0)
        cur.execute.assert_not_called()

    def test_find_filter_accepts_labels(self):
        """The sport filter is converted to the stored code."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.fetchall.return_value = []
        repo.find_training_sessions("u1", "2026-08-25", sport_type="Vélo")
        _, params = cur.execute.call_args[0]
        assert params == ("u1", "2026-08-25", "cycling")


def _repo_from_test_env(**kwargs) -> HRVRepository:
    """Build an HRVRepository from DB_*_TEST environment variables.

    This keeps the test database separate from the production NAS database.
    Required env vars: DB_HOST_TEST, DB_NAME_TEST, DB_USER_TEST, DB_PASSWORD_TEST.
    Optional: DB_PORT_TEST (defaults to 5432).

    Usage in .env::

        DB_HOST_TEST=localhost
        DB_PORT_TEST=5432
        DB_NAME_TEST=cardiolab_test
        DB_USER_TEST=cardiolab
        DB_PASSWORD_TEST=secret

    """
    return HRVRepository(
        host=os.environ["DB_HOST_TEST"],
        database=os.environ["DB_NAME_TEST"],
        user=os.environ["DB_USER_TEST"],
        password=os.environ["DB_PASSWORD_TEST"],
        port=int(os.environ.get("DB_PORT_TEST", "5432")),
        **kwargs,
    )


def _test_table_drop(table: str) -> None:
    """Drop *table* unconditionally using a direct psycopg2 connection.

    Used by fixtures that need to force a full schema refresh (e.g. after a
    schema migration). ``DROP TABLE IF EXISTS`` is safe: it is a no-op when
    the table does not yet exist.
    """
    import psycopg2  # local import: only needed for integration tests

    conn = psycopg2.connect(
        host=os.environ["DB_HOST_TEST"],
        dbname=os.environ["DB_NAME_TEST"],
        user=os.environ["DB_USER_TEST"],
        password=os.environ["DB_PASSWORD_TEST"],
        port=int(os.environ.get("DB_PORT_TEST", "5432")),
    )
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP TABLE IF EXISTS {table};")  # noqa: S608
        conn.commit()
    finally:
        conn.close()


def _test_db_cleanup(table: str, user: str) -> None:
    """Delete all rows for *user* from *table* using a direct psycopg2 connection.

    Called in fixture teardowns so the DELETE is always committed, even when
    the test raised an exception (pytest does not propagate test exceptions
    into the fixture teardown, but a ``with HRVRepository`` block would roll
    back if it sees one — using psycopg2 directly avoids that ambiguity).
    """
    import psycopg2  # local import: only needed for integration tests

    conn = psycopg2.connect(
        host=os.environ["DB_HOST_TEST"],
        dbname=os.environ["DB_NAME_TEST"],
        user=os.environ["DB_USER_TEST"],
        password=os.environ["DB_PASSWORD_TEST"],
        port=int(os.environ.get("DB_PORT_TEST", "5432")),
    )
    try:
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {table} WHERE user_id = %s;", (user,))  # noqa: S608
        conn.commit()
    finally:
        conn.close()


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("DB_HOST_TEST"),
    reason=(
        "Requires a running PostgreSQL test instance. "
        "Set DB_HOST_TEST (+ DB_NAME_TEST, DB_USER_TEST, DB_PASSWORD_TEST) "
        "in your .env — skipped automatically in GitLab CI."
    ),
)
class TestHRVRepositoryIntegration:
    """Full round-trip tests against a real PostgreSQL database.

    Activated automatically when ``DB_HOST_TEST`` is present in the environment
    (loaded from ``.env`` by ``tests/conftest.py``).  In GitLab CI the variable
    is absent → tests skip without any CI configuration needed.

    Required ``.env`` keys::

        DB_HOST_TEST=localhost       # host du conteneur Docker
        DB_PORT_TEST=5432
        DB_NAME_TEST=cardiolab_test  # base de test isolée
        DB_USER_TEST=cardiolab
        DB_PASSWORD_TEST=secret

    Each test uses a dedicated fictional user ID (``_USER``) and cleans up its
    rows in teardown so no real data is ever touched.
    """

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_hrv"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Create the test table before and delete test-user rows after each test."""
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(table_name=self._TABLE) as repo:
            repo.create_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    # ── Tests ────────────────────────────────────────────────────────────────

    def test_resting_round_trip(self):
        """save_features → load_features must return the same session."""
        features = HRVFeatures(
            date="2099-01-01",
            rmssd=55.0,
            ln_rmssd=4.0,
            sdnn=75.0,
            pnn50=20.0,
            mean_hr=65.0,
            vlf=400.0,
            lf=1200.0,
            hf=1800.0,
            lf_hf=0.67,
            hf_pct=0.45,
            lf_nu=0.38,
            hf_nu=0.62,
            duration=301.0,
            score=68.0,
        )

        with _repo_from_test_env(table_name=self._TABLE) as repo:
            repo.save_features(features, user_id=self._USER)
            loaded = repo.load_features(user_id=self._USER)

        match = [f for f in loaded if f.date == "2099-01-01"]
        assert len(match) == 1
        assert match[0].rmssd == pytest.approx(55.0)
        assert match[0].score == pytest.approx(68.0)

    def test_resting_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        features = HRVFeatures(date="2099-01-02", rmssd=60.0, mean_hr=70.0)

        with _repo_from_test_env(table_name=self._TABLE) as repo:
            repo.save_features(features, user_id=self._USER)
            repo.save_features(features, user_id=self._USER)
            loaded = repo.load_features(user_id=self._USER)

        matching = [f for f in loaded if f.date == "2099-01-02"]
        assert len(matching) == 1

    def test_resting_score_persisted(self):
        """The score field must survive a round-trip unchanged."""
        features = HRVFeatures(date="2099-01-03", rmssd=70.0, mean_hr=62.0, score=83.5)

        with _repo_from_test_env(table_name=self._TABLE) as repo:
            repo.save_features(features, user_id=self._USER)
            loaded = repo.load_features(user_id=self._USER)

        match = next((f for f in loaded if f.date == "2099-01-03"), None)
        assert match is not None
        assert match.score == pytest.approx(83.5)


# ──────────────────────────────────────────────────────────────────────────────
# Shared skipif decorator for all integration classes
# ──────────────────────────────────────────────────────────────────────────────

_integration_skipif = pytest.mark.skipif(
    not os.getenv("DB_HOST_TEST"),
    reason=(
        "Requires a running PostgreSQL test instance. "
        "Set DB_HOST_TEST (+ DB_NAME_TEST, DB_USER_TEST, DB_PASSWORD_TEST) "
        "in your .env — skipped automatically in GitLab CI."
    ),
)


@pytest.mark.integration
@_integration_skipif
class TestCoherenceIntegration:
    """Full round-trip tests for cardiac coherence sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_coherence"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(coherence_table_name=self._TABLE) as repo:
            repo.create_coherence_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_coherence_round_trip(self):
        """save_coherence → load_coherence must return the same session."""
        result = CoherenceResult(
            date="2099-02-01",
            coherence_score=65.0,
            resonance_freq=0.1,
            peak_power=1200.0,
            total_power_resonance=2000.0,
            rmssd=52.0,
            sdnn=68.0,
            mean_hr=60.0,
            duration=300.0,
            score=78.5,
        )

        with _repo_from_test_env(coherence_table_name=self._TABLE) as repo:
            repo.save_coherence(result, user_id=self._USER, date="2099-02-01")
            loaded = repo.load_coherence(user_id=self._USER)

        match = [r for r in loaded if r.date == "2099-02-01"]
        assert len(match) == 1
        assert match[0].coherence_score == pytest.approx(65.0)
        assert match[0].resonance_freq == pytest.approx(0.1)
        assert match[0].rmssd == pytest.approx(52.0)

    def test_coherence_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        result = CoherenceResult(date="2099-02-02", coherence_score=60.0)

        with _repo_from_test_env(coherence_table_name=self._TABLE) as repo:
            repo.save_coherence(result, user_id=self._USER, date="2099-02-02")
            repo.save_coherence(result, user_id=self._USER, date="2099-02-02")
            loaded = repo.load_coherence(user_id=self._USER)

        assert len([r for r in loaded if r.date == "2099-02-02"]) == 1

    def test_coherence_score_persisted(self):
        """The score field must survive a round-trip unchanged."""
        result = CoherenceResult(date="2099-02-03", coherence_score=72.0, score=82.5)

        with _repo_from_test_env(coherence_table_name=self._TABLE) as repo:
            repo.save_coherence(result, user_id=self._USER, date="2099-02-03")
            loaded = repo.load_coherence(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-02-03"), None)
        assert match is not None
        assert match.score == pytest.approx(82.5)


@pytest.mark.integration
@_integration_skipif
class TestHRRIntegration:
    """Full round-trip tests for Heart Rate Recovery sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_hrr"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(hrr_table_name=self._TABLE) as repo:
            repo.create_hrr_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_hrr_round_trip(self):
        """save_hrr → load_hrr must return the same session."""
        result = HRRResult(
            date="2099-03-01",
            hr_peak=165.0,
            hr_at_60s=140.0,
            hr_at_120s=125.0,
            hrr_60=25.0,
            hrr_120=40.0,
            hrr_60_category="excellent",
            hrr_120_category="excellent",
            duration=130.0,
            score=88.0,
        )

        with _repo_from_test_env(hrr_table_name=self._TABLE) as repo:
            repo.save_hrr(result, user_id=self._USER, date="2099-03-01")
            loaded = repo.load_hrr(user_id=self._USER)

        match = [r for r in loaded if r.date == "2099-03-01"]
        assert len(match) == 1
        assert match[0].hrr_60 == pytest.approx(25.0)
        assert match[0].hrr_60_category == "excellent"

    def test_hrr_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        result = HRRResult(date="2099-03-02", hrr_60=20.0)

        with _repo_from_test_env(hrr_table_name=self._TABLE) as repo:
            repo.save_hrr(result, user_id=self._USER, date="2099-03-02")
            repo.save_hrr(result, user_id=self._USER, date="2099-03-02")
            loaded = repo.load_hrr(user_id=self._USER)

        assert len([r for r in loaded if r.date == "2099-03-02"]) == 1

    def test_hrr_nan_preserved(self):
        """hr_at_120s=NaN (short recording) must load back as NaN."""
        result = HRRResult(
            date="2099-03-03",
            hr_peak=160.0,
            hr_at_60s=138.0,
            hr_at_120s=float("nan"),
            hrr_60=22.0,
            hrr_120=float("nan"),
            hrr_60_category="good",
            duration=70.0,
        )

        with _repo_from_test_env(hrr_table_name=self._TABLE) as repo:
            repo.save_hrr(result, user_id=self._USER, date="2099-03-03")
            loaded = repo.load_hrr(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-03-03"), None)
        assert match is not None
        assert math.isnan(match.hr_at_120s)
        assert math.isnan(match.hrr_120)

    def test_hrr_score_persisted(self):
        """The score field must survive a round-trip unchanged."""
        result = HRRResult(date="2099-03-04", hrr_60=24.0, score=85.0)

        with _repo_from_test_env(hrr_table_name=self._TABLE) as repo:
            repo.save_hrr(result, user_id=self._USER, date="2099-03-04")
            loaded = repo.load_hrr(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-03-04"), None)
        assert match is not None
        assert match.score == pytest.approx(85.0)


@pytest.mark.integration
@_integration_skipif
class TestDriftIntegration:
    """Full round-trip tests for cardiac drift sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_drift"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(drift_table_name=self._TABLE) as repo:
            repo.create_drift_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_drift_round_trip(self):
        """save_drift → load_drift must return the same session."""
        result = DriftResult(
            date="2099-04-01",
            drift_rate=0.8,
            drift_magnitude=4.0,
            r_squared=0.91,
            drift_detected=True,
            initial_hr=140.0,
            final_hr=144.0,
            n_windows=12,
            interpretation="mild",
            duration=1200.0,
            score=72.0,
        )

        with _repo_from_test_env(drift_table_name=self._TABLE) as repo:
            repo.save_drift(result, user_id=self._USER, date="2099-04-01")
            loaded = repo.load_drift(user_id=self._USER)

        match = [r for r in loaded if r.date == "2099-04-01"]
        assert len(match) == 1
        assert match[0].drift_rate == pytest.approx(0.8)
        assert match[0].interpretation == "mild"

    def test_drift_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        result = DriftResult(date="2099-04-02", drift_rate=0.3)

        with _repo_from_test_env(drift_table_name=self._TABLE) as repo:
            repo.save_drift(result, user_id=self._USER, date="2099-04-02")
            repo.save_drift(result, user_id=self._USER, date="2099-04-02")
            loaded = repo.load_drift(user_id=self._USER)

        assert len([r for r in loaded if r.date == "2099-04-02"]) == 1

    def test_drift_bool_and_score_persisted(self):
        """drift_detected (bool) and score must survive a round-trip."""
        result = DriftResult(
            date="2099-04-03",
            drift_rate=2.0,
            drift_detected=True,
            interpretation="moderate",
            score=38.0,
        )

        with _repo_from_test_env(drift_table_name=self._TABLE) as repo:
            repo.save_drift(result, user_id=self._USER, date="2099-04-03")
            loaded = repo.load_drift(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-04-03"), None)
        assert match is not None
        assert match.drift_detected is True
        assert match.score == pytest.approx(38.0)


@pytest.mark.integration
@_integration_skipif
class TestVO2maxIntegration:
    """Full round-trip tests for VO2max estimation sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_vo2max"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(vo2max_table_name=self._TABLE) as repo:
            repo.create_vo2max_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_vo2max_round_trip(self):
        """save_vo2max → load_vo2max must return the same session."""
        result = VO2maxResult(
            date="2099-05-01",
            vo2max_uth=float("nan"),
            vo2max_esco_flatt=45.0,
            vo2max_ln_rmssd=43.5,
            hr_rest=55.0,
            hr_max=float("nan"),
            rmssd_used=62.0,
            ln_rmssd_used=4.13,
            fitness_category="good",
            score=55.0,
        )

        with _repo_from_test_env(vo2max_table_name=self._TABLE) as repo:
            repo.save_vo2max(result, user_id=self._USER, date="2099-05-01")
            loaded = repo.load_vo2max(user_id=self._USER)

        match = [r for r in loaded if r.date == "2099-05-01"]
        assert len(match) == 1
        assert match[0].vo2max_esco_flatt == pytest.approx(45.0)
        assert match[0].fitness_category == "good"

    def test_vo2max_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        result = VO2maxResult(date="2099-05-02", vo2max_esco_flatt=42.0)

        with _repo_from_test_env(vo2max_table_name=self._TABLE) as repo:
            repo.save_vo2max(result, user_id=self._USER, date="2099-05-02")
            repo.save_vo2max(result, user_id=self._USER, date="2099-05-02")
            loaded = repo.load_vo2max(user_id=self._USER)

        assert len([r for r in loaded if r.date == "2099-05-02"]) == 1

    def test_vo2max_nan_preserved(self):
        """vo2max_uth=NaN (no hr_max provided) must load back as NaN."""
        result = VO2maxResult(
            date="2099-05-03",
            vo2max_uth=float("nan"),
            vo2max_esco_flatt=44.0,
            hr_max=float("nan"),
        )

        with _repo_from_test_env(vo2max_table_name=self._TABLE) as repo:
            repo.save_vo2max(result, user_id=self._USER, date="2099-05-03")
            loaded = repo.load_vo2max(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-05-03"), None)
        assert match is not None
        assert math.isnan(match.vo2max_uth)
        assert math.isnan(match.hr_max)

    def test_vo2max_score_persisted(self):
        """The score field must survive a round-trip unchanged."""
        result = VO2maxResult(date="2099-05-04", vo2max_esco_flatt=50.0, score=73.0)

        with _repo_from_test_env(vo2max_table_name=self._TABLE) as repo:
            repo.save_vo2max(result, user_id=self._USER, date="2099-05-04")
            loaded = repo.load_vo2max(user_id=self._USER)

        match = next((r for r in loaded if r.date == "2099-05-04"), None)
        assert match is not None
        assert match.score == pytest.approx(73.0)


@pytest.mark.integration
@_integration_skipif
class TestRawSessionsIntegration:
    """Full round-trip tests for raw RR interval storage against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_raw"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(raw_sessions_table_name=self._TABLE) as repo:
            repo.create_raw_sessions_table()
        yield
        # raw sessions table has user_id column — same cleanup pattern
        _test_db_cleanup(self._TABLE, self._USER)

    def test_raw_session_round_trip(self):
        """save_raw_session → load_raw_session must reconstruct the same intervals."""
        intervals = np.array([850.0, 860.0, 840.0, 855.0, 865.0] * 60)
        rr = RRSeries(intervals=intervals)

        with _repo_from_test_env(raw_sessions_table_name=self._TABLE) as repo:
            repo.save_raw_session(
                rr, user_id=self._USER, date="2099-06-01", protocol="resting"
            )
            loaded = repo.load_raw_session(
                user_id=self._USER, date="2099-06-01", protocol="resting"
            )

        assert loaded is not None
        assert len(loaded.intervals) == len(intervals)
        assert loaded.intervals[0] == pytest.approx(850.0)

    def test_raw_session_not_found(self):
        """load_raw_session for a non-existent key must return None."""
        with _repo_from_test_env(raw_sessions_table_name=self._TABLE) as repo:
            result = repo.load_raw_session(
                user_id=self._USER, date="2099-06-02", protocol="resting"
            )

        assert result is None

    def test_list_raw_sessions(self):
        """list_raw_sessions must include all saved sessions for the user."""
        intervals = np.array([857.0] * 100)
        rr = RRSeries(intervals=intervals)

        with _repo_from_test_env(raw_sessions_table_name=self._TABLE) as repo:
            repo.save_raw_session(
                rr, user_id=self._USER, date="2099-06-03", protocol="resting"
            )
            repo.save_raw_session(
                rr, user_id=self._USER, date="2099-06-04", protocol="orthostatic"
            )
            sessions = repo.list_raw_sessions(user_id=self._USER)

        dates = [s["date"] for s in sessions]
        assert len(sessions) == 2
        assert any(d == "2099-06-03" for d in dates)

    def test_raw_session_upsert_no_duplicate(self):
        """Saving the same (user, date, protocol) twice must produce one row."""
        intervals = np.array([857.0] * 50)
        rr = RRSeries(intervals=intervals)

        with _repo_from_test_env(raw_sessions_table_name=self._TABLE) as repo:
            repo.save_raw_session(
                rr, user_id=self._USER, date="2099-06-05", protocol="resting"
            )
            repo.save_raw_session(
                rr, user_id=self._USER, date="2099-06-05", protocol="resting"
            )
            sessions = repo.list_raw_sessions(user_id=self._USER, protocol="resting")

        assert len([s for s in sessions if s["date"] == "2099-06-05"]) == 1


@pytest.mark.integration
@_integration_skipif
class TestOrthostaticIntegration:
    """Full round-trip tests for orthostatic sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_ortho"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(ortho_table_name=self._TABLE) as repo:
            repo.create_orthostatic_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def _make_ortho_result(
        self, hr_response: float = 18.0, score: float = 75.0
    ) -> MagicMock:
        """Build a minimal OrthostaticResult mock suitable for save_orthostatic."""
        result = _mock_ortho_result()
        result.hr_response = hr_response
        result.score = score
        return result

    def test_ortho_round_trip(self):
        """save_orthostatic → load_orthostatic must return an OrthostaticRecord."""
        result = self._make_ortho_result(hr_response=18.0, score=75.0)

        with _repo_from_test_env(ortho_table_name=self._TABLE) as repo:
            repo.save_orthostatic(result, user_id=self._USER, date="2099-07-01")
            loaded = repo.load_orthostatic(user_id=self._USER)

        match = [r for r in loaded if str(r.date) == "2099-07-01"]
        assert len(match) == 1
        assert match[0].hr_response == pytest.approx(18.0)
        assert match[0].interpretation == "normal"

    def test_ortho_upsert_no_duplicate(self):
        """Saving the same (user, date) twice must produce exactly one row."""
        result = self._make_ortho_result()

        with _repo_from_test_env(ortho_table_name=self._TABLE) as repo:
            repo.save_orthostatic(result, user_id=self._USER, date="2099-07-02")
            repo.save_orthostatic(result, user_id=self._USER, date="2099-07-02")
            loaded = repo.load_orthostatic(user_id=self._USER)

        assert len([r for r in loaded if str(r.date) == "2099-07-02"]) == 1

    def test_ortho_score_persisted(self):
        """The score field must survive a round-trip unchanged."""
        result = self._make_ortho_result(hr_response=20.0, score=91.0)

        with _repo_from_test_env(ortho_table_name=self._TABLE) as repo:
            repo.save_orthostatic(result, user_id=self._USER, date="2099-07-03")
            loaded = repo.load_orthostatic(user_id=self._USER)

        match = next((r for r in loaded if str(r.date) == "2099-07-03"), None)
        assert match is not None
        assert match.score == pytest.approx(91.0)


@pytest.mark.integration
@_integration_skipif
class TestTrainingSessionsIntegration:
    """Full round-trip tests for training sessions against a real DB."""

    _USER = "test-integration-user"
    _TABLE = "_cardiolab_test_training"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        # Drop before create to force a schema refresh when the table schema
        # has changed (CREATE TABLE IF NOT EXISTS is a no-op on existing tables).
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.create_training_sessions_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_save_returns_activity_id(self):
        """save_training_session must return a non-empty UUID string."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            aid = repo.save_training_session(
                self._USER, "2099-08-01", duration_min=60.0
            )
        assert isinstance(aid, str)
        assert len(aid) == 36  # UUID canonical form

    def test_save_and_load(self):
        """save_training_session → load_training_sessions must round-trip all fields."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.save_training_session(
                user_id=self._USER,
                date="2099-08-01",
                duration_min=60.0,
                sport_type="Course à pied",
                trimp=42.5,
                notes="Sortie longue Z2",
            )
            sessions = repo.load_training_sessions(self._USER)

        match = [s for s in sessions if s["date"] == "2099-08-01"]
        assert len(match) == 1
        s = match[0]
        assert "activity_id" in s
        assert s["duration_min"] == pytest.approx(60.0)
        assert s["sport_type"] == "running"  # stored as the reference code (v0.3.4)
        assert s["trimp"] == pytest.approx(42.5)
        assert s["notes"] == "Sortie longue Z2"

    def test_multiple_activities_same_day(self):
        """Two activities on the same day must produce two distinct rows."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            aid1 = repo.save_training_session(
                self._USER,
                "2099-08-02",
                duration_min=30.0,
                sport_type="running",
                trimp=20.0,
            )
            aid2 = repo.save_training_session(
                self._USER,
                "2099-08-02",
                duration_min=45.0,
                sport_type="cycling",
                trimp=31.5,
            )
            sessions = repo.load_training_sessions(self._USER)

        match = [s for s in sessions if s["date"] == "2099-08-02"]
        assert len(match) == 2
        assert aid1 != aid2
        sports = {s["sport_type"] for s in match}
        assert sports == {"running", "cycling"}

    def test_load_sorted_by_date(self):
        """load_training_sessions must return sessions in ascending date order."""
        dates = ["2099-08-05", "2099-08-03", "2099-08-04"]
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            for d in dates:
                repo.save_training_session(self._USER, d, duration_min=30.0)
            sessions = repo.load_training_sessions(self._USER)

        returned_dates = [s["date"] for s in sessions]
        assert returned_dates == sorted(returned_dates)

    def test_trimp_none_accepted(self):
        """save_training_session must accept trimp=None (TRIMP computed later)."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.save_training_session(
                self._USER, "2099-08-06", duration_min=50.0, trimp=None
            )
            sessions = repo.load_training_sessions(self._USER)

        match = [s for s in sessions if s["date"] == "2099-08-06"]
        assert len(match) == 1
        assert match[0]["trimp"] is None

    def test_delete_activity(self):
        """delete_training_session must remove the row and return True."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            aid = repo.save_training_session(
                self._USER, "2099-08-07", duration_min=40.0
            )
            deleted = repo.delete_training_session(self._USER, aid)
            sessions = repo.load_training_sessions(self._USER)

        assert deleted is True
        assert not any(s["date"] == "2099-08-07" for s in sessions)

    def test_delete_only_one_of_two(self):
        """Deleting one activity on a day leaves the other intact."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            aid1 = repo.save_training_session(
                self._USER, "2099-08-08", duration_min=30.0, sport_type="running"
            )
            repo.save_training_session(
                self._USER, "2099-08-08", duration_min=45.0, sport_type="cycling"
            )
            repo.delete_training_session(self._USER, aid1)
            sessions = repo.load_training_sessions(self._USER)

        match = [s for s in sessions if s["date"] == "2099-08-08"]
        assert len(match) == 1
        assert match[0]["sport_type"] == "cycling"

    def test_delete_nonexistent_returns_false(self):
        """Deleting a non-existent activity_id must return False."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            result = repo.delete_training_session(
                self._USER, "00000000-0000-0000-0000-000000000000"
            )
        assert result is False

    def test_other_user_cannot_change_or_delete(self):
        """With another user_id, nothing changes and False is returned."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            aid = repo.save_training_session(
                self._USER, "2099-08-12", duration_min=40.0, trimp=30.0, notes="mine"
            )
            before = repo.load_training_sessions(self._USER)
            other = f"{self._USER}-other"
            assert repo.update_training_session(other, aid, notes="theirs") is False
            assert repo.delete_training_session(other, aid) is False
            assert repo.load_training_sessions(self._USER) == before

            assert repo.update_training_session(self._USER, aid, notes="new") is True
            after = repo.load_training_sessions(self._USER)
            assert [s["notes"] for s in after if s["activity_id"] == aid] == ["new"]
            assert repo.delete_training_session(self._USER, aid) is True

    def test_find_by_date(self):
        """find_training_sessions returns all activities on a given date."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.save_training_session(
                self._USER, "2099-08-09", duration_min=30.0, sport_type="running"
            )
            repo.save_training_session(
                self._USER, "2099-08-09", duration_min=45.0, sport_type="cycling"
            )
            repo.save_training_session(
                self._USER, "2099-08-10", duration_min=60.0, sport_type="running"
            )
            results = repo.find_training_sessions(self._USER, "2099-08-09")

        assert len(results) == 2
        assert all(r["date"] == "2099-08-09" for r in results)

    def test_find_by_date_and_sport(self):
        """find_training_sessions with sport_type filters to matching activities only."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.save_training_session(
                self._USER, "2099-08-11", duration_min=30.0, sport_type="running"
            )
            repo.save_training_session(
                self._USER, "2099-08-11", duration_min=45.0, sport_type="cycling"
            )
            results = repo.find_training_sessions(
                self._USER, "2099-08-11", sport_type="running"
            )

        assert len(results) == 1
        assert results[0]["sport_type"] == "running"

    def test_find_no_match_returns_empty(self):
        """find_training_sessions returns empty list when no activities match."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            results = repo.find_training_sessions(self._USER, "2099-09-01")
        assert results == []


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("DB_HOST_TEST"),
    reason=(
        "Set DB_HOST_TEST (+ DB_NAME_TEST, DB_USER_TEST, DB_PASSWORD_TEST) "
        "to enable integration tests."
    ),
)
class TestUserProfilesIntegration:
    """Full round-trip tests for user profiles against a real DB."""

    _USER = "test-integration-profile-user"
    _TABLE = "_cardiolab_test_user_profiles"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Drop and recreate the test table before each test; delete test data after."""
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.create_user_profiles_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_save_and_load(self):
        """save_user_profile → load_user_profile must round-trip all fields."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(
                user_id=self._USER,
                primary_protocol="resting",
                sex="male",
                birth_year=1990,
                height_cm=178.0,
                hr_max=185,
                hr_rest=52,
                weight_kg=72.5,
            )
            profile = repo.load_user_profile(self._USER)

        assert profile is not None
        assert profile["user_id"] == self._USER
        assert profile["primary_protocol"] == "resting"
        assert profile["sex"] == "male"
        assert profile["birth_year"] == 1990
        assert profile["height_cm"] == pytest.approx(178.0)
        assert profile["hr_max"] == 185
        assert profile["hr_rest"] == 52
        assert profile["weight_kg"] == pytest.approx(72.5)
        assert profile["created_at"] is not None
        assert profile["updated_at"] is not None

    def test_load_nonexistent_returns_none(self):
        """load_user_profile returns None when user_id does not exist."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            result = repo.load_user_profile("nonexistent-user")
        assert result is None

    def test_save_upsert_overwrites_existing(self):
        """A second save_user_profile call on the same user_id updates all fields."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER, primary_protocol="resting", hr_max=180)
            repo.save_user_profile(
                self._USER, primary_protocol="orthostatic", hr_max=190
            )
            profile = repo.load_user_profile(self._USER)

        assert profile["primary_protocol"] == "orthostatic"
        assert profile["hr_max"] == 190

    def test_upsert_preserves_created_at(self):
        """A second save_user_profile must not change created_at."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER)
            first = repo.load_user_profile(self._USER)
            repo.save_user_profile(self._USER, hr_max=195)
            second = repo.load_user_profile(self._USER)

        assert first["created_at"] == second["created_at"]

    def test_update_single_field(self):
        """update_user_profile updates only the specified field."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(
                self._USER, primary_protocol="resting", hr_max=180, weight_kg=70.0
            )
            repo.update_user_profile(self._USER, weight_kg=73.0)
            profile = repo.load_user_profile(self._USER)

        assert profile["weight_kg"] == pytest.approx(73.0)
        assert profile["hr_max"] == 180
        assert profile["primary_protocol"] == "resting"

    def test_update_multiple_fields(self):
        """update_user_profile can update several fields at once."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER, hr_max=180, hr_rest=55)
            repo.update_user_profile(self._USER, hr_max=185, hr_rest=50)
            profile = repo.load_user_profile(self._USER)

        assert profile["hr_max"] == 185
        assert profile["hr_rest"] == 50

    def test_update_returns_false_if_not_found(self):
        """update_user_profile returns False when user_id does not exist."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            result = repo.update_user_profile("ghost-user", weight_kg=65.0)
        assert result is False

    def test_update_raises_on_unknown_field(self):
        """update_user_profile raises ValueError for unrecognised field names."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER)
            with pytest.raises(ValueError, match="Unknown field"):
                repo.update_user_profile(self._USER, nonexistent_field=42)

    def test_update_raises_on_empty_fields(self):
        """update_user_profile raises ValueError when called with no fields."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER)
            with pytest.raises(ValueError, match="At least one field"):
                repo.update_user_profile(self._USER)

    def test_delete_profile(self):
        """delete_user_profile removes the row and returns True."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER)
            deleted = repo.delete_user_profile(self._USER)
            profile = repo.load_user_profile(self._USER)

        assert deleted is True
        assert profile is None

    def test_delete_returns_false_if_not_found(self):
        """delete_user_profile returns False when user_id does not exist."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            result = repo.delete_user_profile("ghost-user")
        assert result is False

    def test_list_returns_all_profiles(self):
        """list_user_profiles returns every stored profile sorted by user_id."""
        users = [f"test-list-user-{i}" for i in range(3)]
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            for u in users:
                repo.save_user_profile(u, birth_year=1985 + int(u[-1]))
            profiles = repo.list_user_profiles()

        ids = [
            p["user_id"] for p in profiles if p["user_id"].startswith("test-list-user-")
        ]
        assert sorted(ids) == sorted(users)

    def test_list_empty_when_no_profiles(self):
        """list_user_profiles returns an empty list on a fresh table."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            profiles = repo.list_user_profiles()
        assert profiles == []

    def test_null_physical_fields_accepted(self):
        """save_user_profile accepts None for all optional physical fields."""
        with _repo_from_test_env(user_profiles_table_name=self._TABLE) as repo:
            repo.save_user_profile(self._USER)
            profile = repo.load_user_profile(self._USER)

        assert profile["sex"] is None
        assert profile["birth_year"] is None
        assert profile["height_cm"] is None
        assert profile["hr_max"] is None
        assert profile["hr_rest"] is None
        assert profile["weight_kg"] is None


@pytest.mark.integration
@_integration_skipif
class TestSignalQualityIntegration:
    """quality JSONB columns (v0.4.0): round trips, NULL rows, migration V005."""

    _USER = "test-integration-user"
    _TABLES = {
        "table_name": "_cardiolab_test_q_hrv",
        "ortho_table_name": "_cardiolab_test_q_ortho",
        "coherence_table_name": "_cardiolab_test_q_coherence",
        "vo2max_table_name": "_cardiolab_test_q_vo2max",
    }
    _SCHEMA = "_cardiolab_test_migrations"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_table()
            repo.create_orthostatic_table()
            repo.create_coherence_table()
            repo.create_vo2max_table()
        yield
        for table in self._TABLES.values():
            _test_db_cleanup(table, self._USER)

    def test_resting_quality_round_trip(self):
        """A resting session keeps its quality index."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols.resting import resting_hrv

        features = resting_hrv(load_sample("resting", 0), auto_clean=True)
        features.date = "2099-10-01"
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_features(features, user_id=self._USER)
            loaded = repo.load_features_for_date(self._USER, "2099-10-01")

        assert loaded.quality == features.quality
        assert loaded.quality.corrected

    def test_null_quality_is_unknown(self):
        """A row without quality (stored before v0.4.0) loads with quality=None."""
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_features(
                HRVFeatures(date="2099-10-02", rmssd=50.0, mean_hr=60.0),
                user_id=self._USER,
            )
            loaded = repo.load_features_for_date(self._USER, "2099-10-02")

        assert loaded.quality is None

    def test_orthostatic_phase_quality_round_trip(self):
        """Each orthostatic phase keeps its own quality index."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols.orthostatic import orthostatic_hrv

        result = orthostatic_hrv(
            load_sample("orthostatic", 0), auto_clean=True, min_phase_duration=60.0
        )
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_orthostatic(result, user_id=self._USER, date="2099-10-03")
            record = repo.load_orthostatic_for_date(self._USER, "2099-10-03")

        assert record.quality == result.quality
        assert record.supine.quality == result.phases.supine.features.quality
        assert record.standing.quality == result.phases.standing.features.quality
        assert record.transition_features.quality == (
            result.phases.transition.features.quality
        )

    def test_coherence_and_vo2max_quality_round_trip(self):
        """Coherence and VO2max results keep their quality index."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols.cardiac_coherence import cardiac_coherence
        from cardiolab.protocols.vo2max import vo2max_from_hrv

        rr = load_sample("resting", 1)
        coherence = cardiac_coherence(rr)
        vo2 = vo2max_from_hrv(rr)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_coherence(coherence, user_id=self._USER, date="2099-10-04")
            repo.save_vo2max(vo2, user_id=self._USER, date="2099-10-04")
            coherence_back = repo.load_coherence(self._USER)[0]
            vo2_back = repo.load_vo2max(self._USER)[0]

        assert coherence_back.quality == coherence.quality
        assert vo2_back.quality == vo2.quality

    def test_migration_v005_idempotent(self):
        """V005 adds the column to pre-0.4.0 tables and can be re-run safely."""
        import psycopg2

        from cardiolab.database.migrator import MIGRATIONS_DIR

        v005 = (MIGRATIONS_DIR / "V005__add_signal_quality.sql").read_text()
        # Same statements on the test tables (default names in the migration)
        for default, attr in (
            ("hrv_features ", "table_name"),
            ("hrv_orthostatic ", "ortho_table_name"),
            ("hrv_coherence ", "coherence_table_name"),
            ("hrv_vo2max ", "vo2max_table_name"),
        ):
            v005 = v005.replace(
                f"ALTER TABLE {default}", f"ALTER TABLE {self._TABLES[attr]} "
            )

        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        try:
            with conn.cursor() as cur:
                for table in self._TABLES.values():  # tables as before v0.4.0
                    cur.execute(f"ALTER TABLE {table} DROP COLUMN quality;")  # noqa: S608
                cur.execute(v005)
                cur.execute(v005)  # second run: no error
                cur.execute(
                    "SELECT table_name FROM information_schema.columns "
                    "WHERE column_name = 'quality' AND data_type = 'jsonb' "
                    "AND table_name = ANY(%s);",
                    (list(self._TABLES.values()),),
                )
                tables = {row[0] for row in cur.fetchall()}
            conn.commit()
        finally:
            conn.close()

        assert tables == set(self._TABLES.values())


@pytest.mark.integration
@_integration_skipif
class TestV006Integration:
    """Migration V006 (v0.5.0): load data, orthostatic readiness, VO2max HRmax source."""

    _USER = "test-integration-user"
    _TABLES = {
        "ortho_table_name": "_cardiolab_test_v006_ortho",
        "training_sessions_table_name": "_cardiolab_test_v006_training",
        "user_profiles_table_name": "_cardiolab_test_v006_profiles",
        "vo2max_table_name": "_cardiolab_test_v006_vo2max",
    }

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_orthostatic_table()
            repo.create_training_sessions_table()
            repo.create_user_profiles_table()
            repo.create_vo2max_table()
        yield
        for table in self._TABLES.values():
            _test_table_drop(table)

    def test_table_exists(self):
        """table_exists: True for a created table, False otherwise."""
        with _repo_from_test_env(**self._TABLES) as repo:
            assert repo.table_exists(self._TABLES["ortho_table_name"])
            assert not repo.table_exists("_cardiolab_test_never_created")

    def test_vo2max_hr_max_source_round_trip(self):
        """hr_max_source survives save / load ('tanaka' from the age)."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols.vo2max import vo2max_from_hrv

        result = vo2max_from_hrv(load_sample("resting", 0), age=40, sex="male")
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_vo2max(result, user_id=self._USER, date="2099-11-01")
            stored = repo.load_vo2max(self._USER)[0]
        assert stored.hr_max_source == "tanaka"
        assert stored.hr_max == pytest.approx(180.0)

    def test_ortho_readiness_round_trip(self):
        """readiness_score survives save / load."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols.orthostatic import orthostatic_hrv

        result = orthostatic_hrv(
            load_sample("orthostatic", 0), auto_clean=True, min_phase_duration=60.0
        )
        result.readiness_score = 63.5
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_orthostatic(result, user_id=self._USER, date="2099-11-01")
            record = repo.load_orthostatic_for_date(self._USER, "2099-11-01")
        assert record.readiness_score == pytest.approx(63.5)

    def test_rpe_round_trip(self):
        """Rpe is stored and loaded; None when not entered."""
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_training_session(
                self._USER, "2099-11-01", 60, "running", 300.0, rpe=5
            )
            repo.save_training_session(self._USER, "2099-11-02", 45, "cycling", 20.0)
            sessions = repo.load_training_sessions(self._USER)
        assert [s["rpe"] for s in sessions] == [5, None]

    def test_invalid_rpe_not_written(self):
        """An RPE outside 0–10 raises before anything is written."""
        with _repo_from_test_env(**self._TABLES) as repo:
            with pytest.raises(ValueError, match="rpe"):
                repo.save_training_session(
                    self._USER, "2099-11-03", 60, "running", rpe=12
                )
            assert repo.load_training_sessions(self._USER) == []

    def test_migration_v006_idempotent(self):
        """V006 adds both columns to pre-0.5.0 tables and can be re-run safely."""
        import psycopg2

        from cardiolab.database.migrator import MIGRATIONS_DIR

        sql_text = (
            MIGRATIONS_DIR / "V006__training_load_and_ortho_readiness.sql"
        ).read_text()
        sql_text = (
            sql_text.replace(
                "ALTER TABLE hrv_training_sessions ",
                f"ALTER TABLE {self._TABLES['training_sessions_table_name']} ",
            )
            .replace(
                "ALTER TABLE hrv_orthostatic ",
                f"ALTER TABLE {self._TABLES['ortho_table_name']} ",
            )
            .replace(
                "ALTER TABLE user_profiles ",
                f"ALTER TABLE {self._TABLES['user_profiles_table_name']} ",
            )
            .replace(
                "ALTER TABLE hrv_vo2max ",
                f"ALTER TABLE {self._TABLES['vo2max_table_name']} ",
            )
        )
        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"ALTER TABLE {self._TABLES['ortho_table_name']} "  # noqa: S608
                    "DROP COLUMN IF EXISTS readiness_score;"
                )
                cur.execute(
                    f"ALTER TABLE {self._TABLES['training_sessions_table_name']} "  # noqa: S608
                    "DROP COLUMN IF EXISTS rpe, DROP COLUMN IF EXISTS hr_mean;"
                )
                cur.execute(
                    f"ALTER TABLE {self._TABLES['user_profiles_table_name']} "  # noqa: S608
                    "DROP COLUMN IF EXISTS load_method;"
                )
                cur.execute(
                    f"ALTER TABLE {self._TABLES['vo2max_table_name']} "  # noqa: S608
                    "DROP COLUMN IF EXISTS hr_max_source;"
                )
                cur.execute(sql_text)
                cur.execute(sql_text)  # second run: no error
                cur.execute(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE column_name IN ('rpe', 'readiness_score', 'hr_mean', 'load_method', "
                    "'hr_max_source') "
                    "AND table_name = ANY(%s);",
                    (list(self._TABLES.values()),),
                )
                found = set(cur.fetchall())
            conn.commit()
        finally:
            conn.close()
        assert found == {
            (self._TABLES["ortho_table_name"], "readiness_score"),
            (self._TABLES["training_sessions_table_name"], "rpe"),
            (self._TABLES["training_sessions_table_name"], "hr_mean"),
            (self._TABLES["user_profiles_table_name"], "load_method"),
            (self._TABLES["vo2max_table_name"], "hr_max_source"),
            # Not from V006: the profiles table is created from the current
            # registry, which has user_profiles.hr_max_source since V009 (v0.10.0)
            (self._TABLES["user_profiles_table_name"], "hr_max_source"),
        }

    def test_load_method_and_hr_mean(self):
        """load_method defaults to 'hrv', is validated; hr_mean and updates round-trip."""
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_user_profile(self._USER)
            assert repo.load_user_profile(self._USER)["load_method"] == "hrv"
            repo.update_user_profile(self._USER, load_method="rpe")
            assert repo.load_user_profile(self._USER)["load_method"] == "rpe"
            with pytest.raises(ValueError, match="load method"):
                repo.update_user_profile(self._USER, load_method="watts")
            aid = repo.save_training_session(
                self._USER, "2099-11-05", 50, "running", hr_mean=142.0, rpe=4
            )
            assert repo.update_training_session(self._USER, aid, trimp=200.0)
            session = repo.load_training_sessions(self._USER)[0]
        assert (session["hr_mean"], session["rpe"], session["trimp"]) == (
            142.0,
            4,
            200.0,
        )


# ======================
# USER DATA ERASURE (GDPR art. 17)
# ======================


def _lsct_result():
    """Return a synthetic LSCT (stages at their targets, RPE 3 / 5 / 7)."""
    from cardiolab.protocols.lsct import lsct
    from tests.protocols.test_lsct import HR_MAX, _session

    t, hr, pw = _session()
    return lsct(t, hr, pw, HR_MAX, start_sec=300.0, rpe=(3, 5, 7), date="2099-12-02")


def _autonomic_result():
    """Return the three autonomic tests of one day (synthetic signals)."""
    from cardiolab.protocols.autonomic_tests import (
        AutonomicTestsResult,
        deep_breathing_test,
        ratio_30_15,
        valsalva_ratio,
    )
    from tests.protocols.test_autonomic_tests import (
        _deep_breathing_rr,
        _standing_rr,
        _valsalva_rr,
    )

    return AutonomicTestsResult(
        date="2099-12-05",
        deep_breathing=deep_breathing_test(_deep_breathing_rr(), age=45),
        valsalva=valsalva_ratio(_valsalva_rr(), 30.0),
        ratio_30_15=ratio_30_15(_standing_rr()),
    )


def _hr_max_result():
    """Return a valid synthetic HRmax field test (running, 188 bpm)."""
    from cardiolab.protocols.hr_max_test import hr_max_test
    from tests.protocols.test_hr_max_test import _test_session

    t, hr = _test_session()
    return hr_max_test(t, hr, sport="running", sensor="chest_strap", date="2099-12-08")


_DEFAULT_USER_TABLES = [
    "hrv_features",
    "hrv_orthostatic",
    "hrv_coherence",
    "hrv_hrr",
    "hrv_drift",
    "hrv_vo2max",
    "hrv_dfa_thresholds",
    "hrv_lsct",
    "hrv_autonomic_tests",
    "hrv_hr_max_tests",
    "hrv_training_sessions",
    "hrv_raw_sessions",
    "user_profiles",
]


def _erasure_cursor(repo: HRVRepository, *, existing=True, rowcount=2, fail_on=None):
    """Mock cursor answering ``to_regclass`` and counting deleted rows.

    ``fail_on``: table name whose DELETE raises ``RuntimeError``.
    """
    cur = _mock_repo_conn(repo)
    cur.fetchone.return_value = (existing,)
    cur.rowcount = rowcount

    def _execute(query, params=None):
        text = query if isinstance(query, str) else repr(query)
        if fail_on and "DELETE" in text and fail_on in text:
            raise RuntimeError("delete failed")

    cur.execute.side_effect = _execute
    return cur


def _executed(cur) -> list[str]:
    """Return the executed statements as text (sql.Composed via repr)."""
    return [
        c.args[0] if isinstance(c.args[0], str) else repr(c.args[0])
        for c in cur.execute.call_args_list
    ]


class TestDeleteUserDataUnit:
    """``delete_user_data`` — tables, transaction, errors (mocked connection)."""

    def test_user_data_tables_defaults(self):
        """All user tables, in deletion order, profile last."""
        repo = HRVRepository("h", "db", "u", "p")
        assert repo.user_data_tables() == _DEFAULT_USER_TABLES
        assert len(USER_DATA_TABLE_ATTRS) == len(_DEFAULT_USER_TABLES)

    def test_user_data_tables_custom_names(self):
        """Custom table names are followed."""
        repo = HRVRepository("h", "db", "u", "p", hrr_table_name="my_hrr")
        assert "my_hrr" in repo.user_data_tables()
        assert "hrv_hrr" not in repo.user_data_tables()

    def test_deletes_every_table(self):
        """One DELETE per user table, with the user_id as parameter."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo)
        counts = repo.delete_user_data("uid-1")
        assert list(counts) == _DEFAULT_USER_TABLES
        assert set(counts.values()) == {2}
        deletes = [c for c in cur.execute.call_args_list if "DELETE" in repr(c.args[0])]
        assert len(deletes) == len(_DEFAULT_USER_TABLES)
        assert all(c.args[1] == ("uid-1",) for c in deletes)

    def test_savepoint_released_on_success(self):
        """The deletions run inside a savepoint, released at the end."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo)
        repo.delete_user_data("uid-1")
        executed = _executed(cur)
        assert executed[0] == "SAVEPOINT cardiolab_delete_user_data;"
        assert executed[-1] == "RELEASE SAVEPOINT cardiolab_delete_user_data;"

    def test_missing_table_counts_zero(self):
        """A table absent from the database is skipped and counts as 0."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, existing=False)
        counts = repo.delete_user_data("uid-1")
        assert set(counts.values()) == {0}
        assert not any("DELETE" in q for q in _executed(cur))

    def test_error_rolls_back_and_raises(self):
        """A failing DELETE undoes the previous ones and is raised."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, fail_on="hrv_raw_sessions")
        with pytest.raises(RuntimeError, match="delete failed"):
            repo.delete_user_data("uid-1")
        executed = _executed(cur)
        assert executed[-1] == "ROLLBACK TO SAVEPOINT cardiolab_delete_user_data;"
        assert "RELEASE SAVEPOINT cardiolab_delete_user_data;" not in executed

    @pytest.mark.parametrize("bad", ["", "   ", None, 42])
    def test_invalid_user_id(self, bad):
        """An empty or non-string user_id is refused before any SQL."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="non-empty string"):
            repo.delete_user_data(bad)
        cur.execute.assert_not_called()

    def test_outside_context_manager(self):
        """Outside a ``with`` block: RuntimeError."""
        with pytest.raises(RuntimeError, match="context manager"):
            HRVRepository("h", "db", "u", "p").delete_user_data("uid-1")

    def test_log_has_counts_only(self, caplog):
        """The log line gives the counts, never the user_id."""
        repo = HRVRepository("h", "db", "u", "p")
        _erasure_cursor(repo)
        with caplog.at_level("INFO", logger="cardiolab.database.repository"):
            repo.delete_user_data("secret-user-42")
        assert "26 rows in 13 tables" in caplog.text
        assert "secret-user-42" not in caplog.text


@_integration_skipif
@pytest.mark.integration
class TestDeleteUserDataIntegration:
    """``delete_user_data`` against PostgreSQL: two users, one erased."""

    _ERASED = "test-erasure-user"
    _KEPT = "test-erasure-other"
    _TABLES = {
        attr: f"_cardiolab_test_erase_{i}"
        for i, attr in enumerate(USER_DATA_TABLE_ATTRS)
    }

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Create every user table, then remove both test users."""
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_table()
            repo.create_orthostatic_table()
            repo.create_coherence_table()
            repo.create_hrr_table()
            repo.create_drift_table()
            repo.create_vo2max_table()
            repo.create_dfa_thresholds_table()
            repo.create_lsct_table()
            repo.create_autonomic_tests_table()
            repo.create_hr_max_tests_table()
            repo.create_raw_sessions_table()
            repo.create_training_sessions_table()
            repo.create_user_profiles_table()
        yield
        for table in self._TABLES.values():
            for user in (self._ERASED, self._KEPT):
                _test_db_cleanup(table, user)

    @staticmethod
    def _fill(repo: HRVRepository, user: str) -> None:
        """Insert one row per user table."""
        from cardiolab.datasets import load_sample
        from cardiolab.protocols import (
            cardiac_coherence,
            cardiac_drift,
            heart_rate_recovery,
            orthostatic_hrv,
            vo2max_from_hrv,
        )

        rest = load_sample("resting", 0)
        repo.save_features(
            HRVFeatures(date="2099-12-01", rmssd=50.0, mean_hr=60.0), user_id=user
        )
        repo.save_orthostatic(
            orthostatic_hrv(load_sample("orthostatic", 0)),
            user_id=user,
            date="2099-12-01",
        )
        repo.save_coherence(cardiac_coherence(rest), user_id=user, date="2099-12-01")
        decay = RRSeries(60_000.0 / np.linspace(170, 110, 400))
        repo.save_hrr(heart_rate_recovery(decay), user_id=user, date="2099-12-01")
        steady = RRSeries(np.full(1500, 400.0))
        repo.save_drift(
            cardiac_drift(steady, warmup_sec=0), user_id=user, date="2099-12-01"
        )
        repo.save_vo2max(
            vo2max_from_hrv(rest, hr_max=185), user_id=user, date="2099-12-01"
        )
        repo.save_dfa_thresholds(
            ThresholdRecord.manual("2099-12-01", 145, 168, sport="cycling"), user
        )
        repo.save_lsct(_lsct_result(), user, date="2099-12-01")
        repo.save_autonomic_tests(_autonomic_result(), user, date="2099-12-01")
        repo.save_hr_max_test(_hr_max_result(), user, date="2099-12-01")
        repo.save_raw_session(rest, user_id=user, date="2099-12-01", protocol="resting")
        repo.save_training_session(user, "2099-12-01", 45, "running", rpe=3)
        repo.save_user_profile(user)

    @staticmethod
    def _count(repo: HRVRepository, user: str, tables) -> dict[str, int]:
        """Rows of ``user`` in each of ``tables``."""
        from psycopg2 import sql

        out = {}
        with repo._conn_or_raise().cursor() as cur:
            for table in tables:
                cur.execute(
                    sql.SQL("SELECT count(*) FROM {t} WHERE user_id = %s").format(
                        t=sql.Identifier(table)
                    ),
                    (user,),
                )
                out[table] = cur.fetchone()[0]
        return out

    def test_erases_one_user_only(self):
        """Every row of the erased user goes, the other user is untouched."""
        tables = list(self._TABLES.values())
        with _repo_from_test_env(**self._TABLES) as repo:
            self._fill(repo, self._ERASED)
            self._fill(repo, self._KEPT)
        with _repo_from_test_env(**self._TABLES) as repo:
            counts = repo.delete_user_data(self._ERASED)
        assert counts == dict.fromkeys(tables, 1)
        with _repo_from_test_env(**self._TABLES) as repo:
            assert set(self._count(repo, self._ERASED, tables).values()) == {0}
            assert set(self._count(repo, self._KEPT, tables).values()) == {1}

    def test_second_call_returns_zeros(self):
        """Idempotent: nothing left to delete the second time."""
        with _repo_from_test_env(**self._TABLES) as repo:
            self._fill(repo, self._ERASED)
        for _ in range(2):
            with _repo_from_test_env(**self._TABLES) as repo:
                counts = repo.delete_user_data(self._ERASED)
        assert set(counts.values()) == {0}

    def test_unknown_user_returns_zeros(self):
        """A user without data: zeros, no error."""
        with _repo_from_test_env(**self._TABLES) as repo:
            counts = repo.delete_user_data("test-erasure-nobody")
        assert set(counts.values()) == {0}

    def test_error_deletes_nothing(self):
        """A failure after several tables were emptied leaves every row in place."""
        import psycopg2

        view = "_cardiolab_test_erase_view"
        # The raw-sessions slot points to a view without user_id: its DELETE
        # fails after the six protocol tables and the training table
        broken = {**self._TABLES, "raw_sessions_table_name": view}
        others = [t for t in broken.values() if t != view]
        with _repo_from_test_env(**self._TABLES) as repo:
            self._fill(repo, self._ERASED)
        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE OR REPLACE VIEW {view} AS SELECT 1 AS x;")  # noqa: S608
            conn.commit()
            with pytest.raises(psycopg2.Error), _repo_from_test_env(**broken) as repo:
                repo.delete_user_data(self._ERASED)
            with _repo_from_test_env(**self._TABLES) as repo:
                left = self._count(repo, self._ERASED, others)
            assert set(left.values()) == {1}
        finally:
            with conn.cursor() as cur:
                cur.execute(f"DROP VIEW IF EXISTS {view};")  # noqa: S608
            conn.commit()
            conn.close()


class TestUpdateOrthostaticReadinessUnit:
    """``update_orthostatic_readiness`` — arguments and statement (no database)."""

    def test_single_statement(self):
        """One UPDATE of one column; days as strings, dates or datetimes."""
        from datetime import date, datetime

        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, rowcount=3)
        scores = {
            "2026-12-17T07:00": np.float64(60.0),
            date(2026, 12, 18): 0,
            datetime(2026, 12, 19, 7, 30): 100.0,
        }
        assert repo.update_orthostatic_readiness("u1", scores) == 3
        cur.execute.assert_called_once()
        query, params = cur.execute.call_args.args
        assert "SET readiness_score = s.score" in repr(query)
        days = [date(2026, 12, d) for d in (17, 18, 19)]
        assert params == (days, [60.0, 0.0, 100.0], "u1")

    def test_nothing_to_update(self):
        """No score: 0, without a statement."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo)
        assert repo.update_orthostatic_readiness("u1", {}) == 0
        cur.execute.assert_not_called()

    @pytest.mark.parametrize("score", [-0.1, 100.1, float("nan"), float("inf")])
    def test_invalid_score(self, score):
        """A score outside 0–100 is refused, valid ones included."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo)
        with pytest.raises(ValueError, match="Readiness score"):
            repo.update_orthostatic_readiness(
                "u1", {"2026-12-17": 50.0, "2026-12-18": score}
            )
        cur.execute.assert_not_called()

    def test_invalid_day(self):
        """A day that is not a date is refused."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(ValueError, match="isoformat"):
            repo.update_orthostatic_readiness("u1", {"yesterday": 50.0})

    def test_outside_with_block(self):
        """RuntimeError without a connection, even with nothing to update."""
        with pytest.raises(RuntimeError):
            HRVRepository("h", "db", "u", "p").update_orthostatic_readiness("u1", {})


class TestDeleteMeasurementUnit:
    """``delete_measurement`` — arguments, statements, transaction (mocked connection)."""

    def test_unknown_protocol(self):
        """ValueError listing the protocols, before any database access."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(ValueError, match="Unknown protocol 'rest'.*resting"):
            repo.delete_measurement("u1", "rest", "2026-12-17")

    def test_empty_user(self):
        """An empty user_id is refused."""
        repo = HRVRepository("h", "db", "u", "p")
        with pytest.raises(ValueError, match="user_id"):
            repo.delete_measurement(" ", "resting", "2026-12-17")

    def test_every_protocol_has_a_table(self):
        """Every protocol maps to a table attribute of the repository."""
        from cardiolab.database import MEASUREMENT_PROTOCOLS

        repo = HRVRepository("h", "db", "u", "p")
        tables = {getattr(repo, s.table_attr) for s in MEASUREMENT_PROTOCOLS.values()}
        assert len(tables) == len(MEASUREMENT_PROTOCOLS) == 10

    def test_result_and_raw_deleted_in_a_savepoint(self):
        """Result row, then raw intervals of the same protocol and day; True."""
        from datetime import date

        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, rowcount=1)
        assert repo.delete_measurement("u1", "lsct", date(2026, 12, 17)) is True
        executed = _executed(cur)
        assert executed[0] == "SAVEPOINT cardiolab_delete_measurement;"
        assert executed[-1] == "RELEASE SAVEPOINT cardiolab_delete_measurement;"
        deletes = [c for c in cur.execute.call_args_list if "DELETE" in repr(c.args[0])]
        assert "hrv_lsct" in repr(deletes[0].args[0])
        assert deletes[0].args[1] == ("u1", "2026-12-17")
        assert "hrv_raw_sessions" in repr(deletes[1].args[0])
        assert deletes[1].args[1] == ("u1", "2026-12-17", "lsct")

    def test_nothing_to_delete(self):
        """No row and no table: False, no error."""
        repo = HRVRepository("h", "db", "u", "p")
        _erasure_cursor(repo, rowcount=0)
        assert repo.delete_measurement("u1", "resting", "2026-12-17T07:00") is False
        from datetime import datetime

        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, rowcount=0)
        repo.delete_measurement("u1", "resting", datetime(2026, 12, 17, 7, 30))
        params = [c.args[1] for c in cur.execute.call_args_list if len(c.args) > 1]
        assert ("u1", "2026-12-17") in params
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, existing=False)
        assert repo.delete_measurement("u1", "resting", "2026-12-17") is False
        assert not any("DELETE" in t for t in _executed(cur))

    def test_error_rolls_back_and_raises(self):
        """A failing DELETE undoes the part already deleted."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _erasure_cursor(repo, fail_on="hrv_raw_sessions")
        with pytest.raises(RuntimeError, match="delete failed"):
            repo.delete_measurement("u1", "resting", "2026-12-17")
        executed = _executed(cur)
        assert executed[-1] == "ROLLBACK TO SAVEPOINT cardiolab_delete_measurement;"


@_integration_skipif
@pytest.mark.integration
class TestDeleteMeasurementIntegration:
    """``delete_measurement`` against PostgreSQL, for every protocol."""

    _USER = "test-delete-measurement"
    _OTHER = "test-delete-measurement-other"
    _DAY = "2099-12-01"
    _TABLES = {
        attr: f"_cardiolab_test_delm_{i}"
        for i, attr in enumerate(USER_DATA_TABLE_ATTRS)
    }

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Every user table created empty, both test users removed after."""
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            for method in (
                "create_table",
                "create_orthostatic_table",
                "create_coherence_table",
                "create_hrr_table",
                "create_drift_table",
                "create_vo2max_table",
                "create_dfa_thresholds_table",
                "create_lsct_table",
                "create_autonomic_tests_table",
                "create_hr_max_tests_table",
                "create_raw_sessions_table",
                "create_training_sessions_table",
                "create_user_profiles_table",
            ):
                getattr(repo, method)()
        yield
        for table in self._TABLES.values():
            _test_table_drop(table)

    @staticmethod
    def _raw(repo: HRVRepository, user: str) -> set[tuple[str, str]]:
        """``(date, protocol)`` of the raw sessions of ``user``."""
        return {(str(s["date"]), s["protocol"]) for s in repo.list_raw_sessions(user)}

    @pytest.mark.parametrize(
        "protocol",
        [
            "resting",
            "orthostatic",
            "coherence",
            "hrr",
            "drift",
            "vo2max",
            "dfa_thresholds",
            "lsct",
            "autonomic_tests",
            "hr_max_test",
        ],
    )
    def test_deletes_one_measurement_only(self, protocol):
        """Result and raw RR of that day go; other days, protocols and users stay."""
        from cardiolab.database import MEASUREMENT_PROTOCOLS
        from cardiolab.datasets import load_sample

        rest = load_sample("resting", 0)
        others = {"2099-12-02": protocol, self._DAY: "other_protocol"}
        with _repo_from_test_env(**self._TABLES) as repo:
            for user in (self._USER, self._OTHER):
                TestDeleteUserDataIntegration._fill(repo, user)
                repo.save_raw_session(rest, user, self._DAY, protocol)
                for day, proto in others.items():
                    repo.save_raw_session(rest, user, day, proto)

        with _repo_from_test_env(**self._TABLES) as repo:
            assert repo.delete_measurement(self._USER, protocol, self._DAY) is True
        with _repo_from_test_env(**self._TABLES) as repo:
            assert repo.delete_measurement(self._USER, protocol, self._DAY) is False

            table = self._TABLES[MEASUREMENT_PROTOCOLS[protocol].table_attr]
            protocol_tables = {
                self._TABLES[s.table_attr] for s in MEASUREMENT_PROTOCOLS.values()
            }
            user_rows = TestDeleteUserDataIntegration._count(
                repo, self._USER, protocol_tables
            )
            other_rows = TestDeleteUserDataIntegration._count(
                repo, self._OTHER, protocol_tables
            )
            assert user_rows == {t: int(t != table) for t in protocol_tables}
            assert set(other_rows.values()) == {1}

            kept = {(d, p) for d, p in others.items()}
            if protocol != "resting":
                kept.add((self._DAY, "resting"))  # raw resting saved by _fill
            assert self._raw(repo, self._USER) == kept
            assert (self._DAY, protocol) in self._raw(repo, self._OTHER)


@_integration_skipif
@pytest.mark.integration
class TestUserTablesGuard:
    """Every table with a ``user_id`` column must be erased by ``delete_user_data``."""

    def test_migrated_user_tables_are_listed(self):
        """Run all migrations in the session's temporary schema; each user_id table is listed.

        The temporary schema (``pg_temp``) needs no CREATE privilege and is
        dropped with the connection. Fails when a migration adds a user table
        that is missing from ``USER_DATA_TABLE_ATTRS`` (add its attribute there).
        """
        import psycopg2

        from cardiolab.database.migrator import run_migrations

        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        try:
            with conn.cursor() as cur:
                # Create the session's temporary schema, then make it the only
                # target of unqualified CREATE TABLE statements
                cur.execute("CREATE TEMP TABLE _cardiolab_guard_init (x int);")
                cur.execute("SET search_path TO pg_temp;")
            conn.commit()
            run_migrations(conn)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT c.table_name FROM information_schema.columns c "
                    "WHERE c.table_schema = "
                    "(SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema()) "
                    "AND c.column_name = 'user_id';"
                )
                with_user_id = {row[0] for row in cur.fetchall()}
        finally:
            conn.rollback()
            conn.close()
        listed = set(HRVRepository("h", "db", "u", "p").user_data_tables())
        assert with_user_id, "no table found: migrations did not run in the schema"
        assert with_user_id <= listed, (
            f"User tables not erased by delete_user_data: {sorted(with_user_id - listed)} "
            "— add them to USER_DATA_TABLE_ATTRS"
        )


@_integration_skipif
@pytest.mark.integration
class TestSchemaConcordance:
    """The migrations are the reference schema; ``create_*_table`` must match them.

    ``create_*_table`` remain for custom table names (and the integration
    tests), which the migrations cannot create. Both are built from separate
    sources — SQL files and the column registries of ``_schema.py`` — so a
    column added to one and forgotten in the other fails here.
    """

    _PREFIX = "_cmp_"

    def test_create_methods_match_migrations(self):
        """Same columns, same types, table by table, in both directions."""
        import psycopg2

        from cardiolab.database.migrator import run_migrations

        default = HRVRepository("h", "db", "u", "p")
        names = {attr: getattr(default, attr) for attr in USER_DATA_TABLE_ATTRS}
        copies = {attr: self._PREFIX + name for attr, name in names.items()}

        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        try:
            with conn.cursor() as cur:
                # Session's temporary schema only: nothing persists (see TestUserTablesGuard)
                cur.execute("CREATE TEMP TABLE _cardiolab_schema_init (x int);")
                cur.execute("SET search_path TO pg_temp;")
            conn.commit()
            run_migrations(conn)

            repo = HRVRepository("h", "db", "u", "p", **copies)
            repo._conn = conn  # reuse the open session (same temporary schema)
            for method in (
                "create_table",
                "create_orthostatic_table",
                "create_coherence_table",
                "create_hrr_table",
                "create_drift_table",
                "create_vo2max_table",
                "create_dfa_thresholds_table",
                "create_lsct_table",
                "create_autonomic_tests_table",
                "create_hr_max_tests_table",
                "create_raw_sessions_table",
                "create_training_sessions_table",
                "create_user_profiles_table",
            ):
                getattr(repo, method)()

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT table_name, column_name, data_type "
                    "FROM information_schema.columns WHERE table_schema = "
                    "(SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema());"
                )
                rows = cur.fetchall()
        finally:
            conn.rollback()
            conn.close()

        def columns(table: str) -> set[tuple[str, str]]:
            return {(col, typ) for tab, col, typ in rows if tab == table}

        differences = {}
        for attr, name in names.items():
            migrated, created = columns(name), columns(copies[attr])
            assert migrated, f"{name}: not created by the migrations"
            if migrated != created:
                differences[name] = {
                    "only in migrations": sorted(migrated - created),
                    "only in create_*_table": sorted(created - migrated),
                }
        assert not differences, (
            "Registries of _schema.py and SQL migrations differ "
            f"(add the missing migration or registry column): {differences}"
        )


@_integration_skipif
@pytest.mark.integration
class TestExerciseTestsIntegration:
    """V007 tables: DFA α1 thresholds (test and manual) and LSCT round trips."""

    _USER = "test-v007-user"
    _TABLES = {
        "dfa_thresholds_table_name": "_cardiolab_test_v007_thresholds",
        "lsct_table_name": "_cardiolab_test_v007_lsct",
    }

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Create both tables, remove the test user afterwards."""
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_dfa_thresholds_table()
            repo.create_lsct_table()
        yield
        for table in self._TABLES.values():
            _test_db_cleanup(table, self._USER)

    def test_dfa_test_round_trip(self):
        """A DFA α1 test survives save / load, quality included."""
        from cardiolab.protocols.dfa_thresholds import dfa_thresholds
        from tests.protocols.test_dfa_thresholds import _power, _ramp_test

        result = dfa_thresholds(
            RRSeries(_ramp_test(minutes=16)), intensity=_power(16), intensity_unit="W"
        )
        record = ThresholdRecord.from_result(result, "2099-12-03", sport="cycling")
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_dfa_thresholds(record, self._USER)
            loaded = repo.load_dfa_thresholds(self._USER)[0]
        assert loaded.source == "dfa"
        assert loaded.vt1_hr == pytest.approx(result.vt1.hr)
        assert loaded.vt1_intensity == pytest.approx(result.vt1.intensity)
        assert loaded.intensity_unit == "W"
        assert loaded.quality == result.quality
        assert [z.zone for z in loaded.zones()] == [1, 2, 3, 4, 5]

    def test_manual_thresholds_round_trip(self):
        """Thresholds entered by hand: no quality, no R², zones with a given HRmax."""
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_dfa_thresholds(
                ThresholdRecord.manual("2099-12-04", 145, 168, sport="running"),
                self._USER,
            )
            loaded = repo.load_dfa_thresholds(self._USER)[0]
        assert (loaded.source, loaded.sport, loaded.vt1_status) == (
            "manual",
            "running",
            "detected",
        )
        assert math.isnan(loaded.vt1_r_squared)
        assert loaded.quality is None
        assert loaded.zones(hr_max=188)[1].hr_high == 145

    def test_lsct_round_trip(self):
        """An LSCT survives save / load; targets rebuilt from HRmax."""
        result = _lsct_result()
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_lsct(result, self._USER)
            loaded = repo.load_lsct(self._USER)[0]
        assert loaded.date == "2099-12-02"
        assert loaded.stage(3).mean_power == pytest.approx(result.stage(3).mean_power)
        assert loaded.stage(3).target_hr == pytest.approx(result.stage(3).target_hr)
        assert loaded.stage(2).rpe == 5
        assert loaded.hrr_60 == pytest.approx(result.hrr_60)

    def test_lsct_upsert_same_date(self):
        """Saving the same date twice keeps one row."""
        result = _lsct_result()
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_lsct(result, self._USER)
            repo.save_lsct(result, self._USER)
            assert len(repo.load_lsct(self._USER)) == 1


class TestExerciseTestsUnit:
    """V007 methods with a mocked connection."""

    def test_save_lsct_requires_date(self):
        """No date on the result nor in the call: ValueError."""
        repo = HRVRepository("h", "db", "u", "p")
        _mock_repo_conn(repo)
        result = _lsct_result()
        result.date = None
        with pytest.raises(ValueError, match="date is required"):
            repo.save_lsct(result, "uid")

    def test_save_lsct_row(self):
        """One row: user, date, then the flat LSCT values."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_lsct(_lsct_result(), "uid")
        row = cur.execute.call_args[0][1]
        assert row[:2] == ("uid", "2099-12-02")
        assert len(row) == 2 + 3 + 15

    def test_threshold_record_validation(self):
        """Unknown source, unordered manual thresholds, zones without HRmax."""
        with pytest.raises(ValueError, match="source"):
            ThresholdRecord(date="2099-12-01", source="lab")
        with pytest.raises(ValueError, match="HRVT1 < HRVT2"):
            ThresholdRecord.manual("2099-12-01", 170, 150)
        with pytest.raises(ValueError, match="HRmax unknown"):
            ThresholdRecord.manual("2099-12-01", 145, 168).zones()


@pytest.mark.integration
class TestAutonomicTestsIntegration:
    """V008 table: autonomic tests round trips."""

    _USER = "test-v008-user"
    _TABLES = {"autonomic_table_name": "_cardiolab_test_v008_autonomic"}

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Create the table, remove the test user afterwards."""
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_autonomic_tests_table()
        yield
        for table in self._TABLES.values():
            _test_db_cleanup(table, self._USER)

    def test_round_trip(self):
        """The three tests survive save / load; age limits rebuilt."""
        result = _autonomic_result()
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_autonomic_tests(result, self._USER)
            loaded = repo.load_autonomic_tests(self._USER)[0]
        assert loaded.date == "2099-12-05"
        db = loaded.deep_breathing
        assert db.hr_difference == pytest.approx(result.deep_breathing.hr_difference)
        assert db.reference == "may_1999"
        assert db.ei_ratio_limit == pytest.approx(result.deep_breathing.ei_ratio_limit)
        assert loaded.valsalva.ratio == pytest.approx(result.valsalva.ratio)
        assert loaded.ratio_30_15.stand_estimated is True

    def test_missing_tests_stay_missing(self):
        """Only the 30:15 that day: the other tests load as None."""
        from cardiolab.protocols.autonomic_tests import AutonomicTestsResult

        only = AutonomicTestsResult(
            "2099-12-06", ratio_30_15=_autonomic_result().ratio_30_15
        )
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_autonomic_tests(only, self._USER)
            loaded = repo.load_autonomic_tests(self._USER)[0]
        assert loaded.deep_breathing is None and loaded.valsalva is None
        assert loaded.ratio_30_15 is not None


class TestAutonomicTestsUnit:
    """V008 methods with a mocked connection, row rebuilding."""

    def test_save_row(self):
        """One row: user, date, then the 18 flat values."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_autonomic_tests(_autonomic_result(), "uid")
        row = cur.execute.call_args[0][1]
        assert row[:2] == ("uid", "2099-12-05")
        assert len(row) == 2 + 18

    def test_save_requires_date(self):
        """No date on the result nor in the call: ValueError."""
        from cardiolab.protocols.autonomic_tests import AutonomicTestsResult

        repo = HRVRepository("h", "db", "u", "p")
        _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="date is required"):
            repo.save_autonomic_tests(AutonomicTestsResult(date=""), "uid")

    def test_from_row(self):
        """A stored row gives back the results; NULL tests are None."""
        from cardiolab.database.repository import _autonomic_from_row

        row = _autonomic_result().to_dict()
        rebuilt = _autonomic_from_row(row)
        assert rebuilt.deep_breathing.interpretation == row["db_interpretation"]
        assert rebuilt.valsalva.ratio == row["valsalva_ratio"]
        empty = {k: None for k in row} | {"date": "2099-12-07"}
        rebuilt = _autonomic_from_row(empty)
        assert (rebuilt.deep_breathing, rebuilt.valsalva, rebuilt.ratio_30_15) == (
            None,
            None,
            None,
        )


@pytest.mark.integration
class TestHRMaxIntegration:
    """V009: HRmax tests round trip, hr_max_source of the profile."""

    _USER = "test-v009-user"
    _TABLES = {
        "hr_max_test_table_name": "_cardiolab_test_v009_hr_max",
        "user_profiles_table_name": "_cardiolab_test_v009_profiles",
    }

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Create both tables, remove the test user afterwards."""
        for table in self._TABLES.values():
            _test_table_drop(table)
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.create_hr_max_tests_table()
            repo.create_user_profiles_table()
        yield
        for table in self._TABLES.values():
            _test_db_cleanup(table, self._USER)

    def test_round_trip(self):
        """A test survives save / load."""
        result = _hr_max_result()
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_hr_max_test(result, self._USER)
            loaded = repo.load_hr_max_tests(self._USER)[0]
        assert (loaded.date, loaded.sport, loaded.status) == (
            "2099-12-08",
            "running",
            "valid",
        )
        assert loaded.hr_max == result.hr_max
        assert loaded.plateau_reached is True

    def test_profile_source(self):
        """The athlete accepts: hr_max and its source updated together."""
        with _repo_from_test_env(**self._TABLES) as repo:
            repo.save_user_profile(self._USER, hr_max=185, hr_max_source="provided")
            repo.update_user_profile(self._USER, hr_max=189, hr_max_source="field_test")
            profile = repo.load_user_profile(self._USER)
        assert (profile["hr_max"], profile["hr_max_source"]) == (189, "field_test")


class TestHRMaxUnit:
    """V009 methods with a mocked connection, profile source validation."""

    def test_save_row(self):
        """One row: user, date, then the 8 flat values."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_hr_max_test(_hr_max_result(), "uid")
        row = cur.execute.call_args[0][1]
        assert row[:2] == ("uid", "2099-12-08")
        assert len(row) == 2 + 8

    def test_save_requires_date(self):
        """No date on the result nor in the call: ValueError."""
        repo = HRVRepository("h", "db", "u", "p")
        _mock_repo_conn(repo)
        result = _hr_max_result()
        result.date = None
        with pytest.raises(ValueError, match="date is required"):
            repo.save_hr_max_test(result, "uid")

    def test_profile_source_validated(self):
        """Unknown hr_max_source refused on save and on update."""
        repo = HRVRepository("h", "db", "u", "p")
        _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="hr_max_source"):
            repo.save_user_profile("uid", hr_max=185, hr_max_source="guess")
        with pytest.raises(ValueError, match="hr_max_source"):
            repo.update_user_profile("uid", hr_max_source="guess")

    def test_profile_source_stored(self):
        """save_user_profile passes hr_max_source as the last value."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_user_profile("uid", hr_max=189, hr_max_source="field_test")
        assert cur.execute.call_args[0][1][-1] == "field_test"

    def test_from_row(self):
        """A stored row gives back the result."""
        from cardiolab.database.repository import _hr_max_test_from_row

        row = _hr_max_result().to_dict()
        rebuilt = _hr_max_test_from_row(row)
        assert rebuilt.hr_max == row["hr_max"]
        assert rebuilt.can_update_profile


class TestSessionPeakUnit:
    """V010: per-session held peak stored, HRmax observed from the database."""

    def test_save_passes_peak(self):
        """hr_peak and hr_peak_optical are written by the INSERT."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_training_session(
            "u1", "2026-09-06", 45.0, "running", hr_peak=188.4, hr_peak_optical=False
        )
        _, row = cur.execute.call_args[0]
        assert row[-4:] == (188.4, False, None, None)

    def test_update_accepts_peak(self):
        """hr_peak can be filled in later (re-import of the file)."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.rowcount = 1
        assert repo.update_training_session("u1", "aid", hr_peak=170.0)

    def test_observed_from_stored_sessions(self):
        """Peaks read per sport; sessions without a peak skipped."""
        repo = HRVRepository("h", "db", "u", "p")
        sessions = [
            {
                "activity_id": "a",
                "date": "2026-11-09",
                "sport_type": "cycling",
                "hr_peak": 170.0,
            },
            {
                "activity_id": "b",
                "date": "2026-11-12",
                "sport_type": "cycling",
                "hr_peak": 168.0,
            },
            {
                "activity_id": "c",
                "date": "2026-09-06",
                "sport_type": "running",
                "hr_peak": 188.0,
                "hr_peak_optical": True,
            },
            {
                "activity_id": "d",
                "date": "2026-11-08",
                "sport_type": "cycling",
                "hr_peak": None,
            },
        ]
        with patch.object(
            HRVRepository, "load_training_sessions", return_value=sessions
        ):
            best = repo.observed_hr_max("u1")
            strap_only = repo.observed_hr_max("u1", include_optical=False)
        assert (best["cycling"].hr_max, best["cycling"].session_id) == (170.0, "a")
        assert best["running"].optical
        assert set(strap_only) == {"cycling"}


@pytest.mark.integration
class TestSessionPeakIntegration:
    """V010 round trip: peak stored with the session, observed HRmax read back."""

    _USER = "test-v010-user"
    _TABLE = "_cardiolab_test_v010_training"

    @pytest.fixture(autouse=True)
    def _setup_teardown(self):
        """Fresh table, test user removed afterwards."""
        _test_table_drop(self._TABLE)
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.create_training_sessions_table()
        yield
        _test_db_cleanup(self._TABLE, self._USER)

    def test_round_trip(self):
        """Two cycling sessions and one running: the highest per sport."""
        with _repo_from_test_env(training_sessions_table_name=self._TABLE) as repo:
            repo.save_training_session(
                self._USER, "2099-11-09", 15.0, "cycling", hr_peak=170.0
            )
            repo.save_training_session(
                self._USER, "2099-11-12", 15.0, "cycling", hr_peak=168.0
            )
            aid = repo.save_training_session(
                self._USER,
                "2099-09-06",
                45.0,
                "running",
                hr_peak=188.0,
                hr_peak_optical=True,
            )
            sessions = repo.load_training_sessions(self._USER)
            best = repo.observed_hr_max(self._USER)
        assert (
            sessions[0]["hr_peak"] == 188.0 and sessions[0]["hr_peak_optical"] is True
        )
        assert best["cycling"].hr_max == 170.0 and best["cycling"].date == "2099-11-09"
        assert best["running"].session_id == aid


class TestSessionOwnerUnit:
    """update / delete of a training session require its owner (#83)."""

    def test_queries_filter_on_the_user(self):
        """Both queries receive user_id then activity_id, after the fields."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.rowcount = 1
        assert repo.update_training_session("u1", "aid", trimp=10.0)
        query, params = cur.execute.call_args[0]
        assert "user_id = %s AND activity_id = %s" in str(query)
        assert params == (10.0, "u1", "aid")
        assert repo.delete_training_session("u1", "aid")
        query, params = cur.execute.call_args[0]
        assert "user_id = %s AND activity_id = %s" in str(query)
        assert params == ("u1", "aid")

    @pytest.mark.parametrize("user_id", ["", "  ", None])
    def test_empty_user_refused(self, user_id):
        """Without a user, no query is sent."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="user_id"):
            repo.update_training_session(user_id, "aid", trimp=10.0)
        with pytest.raises(ValueError, match="user_id"):
            repo.delete_training_session(user_id, "aid")
        cur.execute.assert_not_called()

    def test_former_signature_refused(self):
        """A call written for 0.15.0 fails instead of touching a row."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(TypeError):
            repo.update_training_session("aid", trimp=10.0)
        with pytest.raises(TypeError):
            repo.delete_training_session("aid")
        cur.execute.assert_not_called()


_START = datetime(2026, 12, 30, 17, 5, 12, tzinfo=UTC)


class TestSessionOriginUnit:
    """V011: origin, start time and date of a training session (#88)."""

    def test_save_passes_origin(self):
        """Source and start_time are the last two values of the INSERT."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        repo.save_training_session(
            "u1", "2026-12-30", 45.0, source="file", start_time=_START
        )
        _, row = cur.execute.call_args[0]
        assert row[-2:] == ("file", _START)

    @pytest.mark.parametrize(
        ("fields", "message"),
        [
            ({"source": "watch"}, "source"),
            ({"source": ""}, "source"),
            ({"start_time": datetime(2026, 12, 30, 17, 5)}, "time zone"),
            ({"start_time": "2026-12-30T17:05:00Z"}, "time zone"),
        ],
    )
    def test_invalid_origin_refused(self, fields, message):
        """Unknown source or start time without a zone: no query is sent."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match=message):
            repo.save_training_session("u1", "2026-12-30", 45.0, **fields)
        cur.execute.assert_not_called()

    @pytest.mark.parametrize("value", ["2026-12-29", date(2026, 12, 29)])
    def test_date_accepted(self, value):
        """The date can be changed, as a string or a date."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        cur.rowcount = 1
        assert repo.update_training_session("u1", "aid", date=value)
        assert cur.execute.call_args[0][1] == (value, "u1", "aid")

    @pytest.mark.parametrize("value", [None, "", "30/12/2026", "2026-02-30", _START])
    def test_invalid_date_refused(self, value):
        """An empty or invalid date is refused before any query."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="date"):
            repo.update_training_session("u1", "aid", date=value)
        cur.execute.assert_not_called()

    @pytest.mark.parametrize("field", ["source", "start_time", "created_at"])
    def test_origin_cannot_be_changed(self, field):
        """Origin, start time and creation date are fixed."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="Unknown field"):
            repo.update_training_session("u1", "aid", **{field: None})
        cur.execute.assert_not_called()

    def test_load_one_needs_a_user(self):
        """Without a user, no query is sent."""
        repo = HRVRepository("h", "db", "u", "p")
        cur = _mock_repo_conn(repo)
        with pytest.raises(ValueError, match="user_id"):
            repo.load_training_session(" ", "aid")
        cur.execute.assert_not_called()


@_integration_skipif
@pytest.mark.integration
class TestSessionOriginIntegration:
    """V011 on a real database, in a temporary schema created by the migrations."""

    _USER = "test-v011-user"
    _OTHER = "test-v011-other"

    @pytest.fixture
    def conn(self):
        """Open a connection whose tables all live in its temporary schema."""
        import psycopg2

        conn = psycopg2.connect(
            host=os.environ["DB_HOST_TEST"],
            dbname=os.environ["DB_NAME_TEST"],
            user=os.environ["DB_USER_TEST"],
            password=os.environ["DB_PASSWORD_TEST"],
            port=int(os.environ.get("DB_PORT_TEST", "5432")),
        )
        with conn.cursor() as cur:
            cur.execute("CREATE TEMP TABLE _cardiolab_schema_init (x int);")
            cur.execute("SET search_path TO pg_temp;")
        conn.commit()
        yield conn
        conn.rollback()
        conn.close()

    @pytest.fixture(params=["migrations", "create_table"])
    def repo(self, conn, request):
        """Repository on the migrated table, then on a custom one."""
        from cardiolab.database.migrator import run_migrations

        run_migrations(conn)
        if request.param == "migrations":
            repo = HRVRepository("h", "db", "u", "p")
            repo._conn = conn
        else:
            repo = HRVRepository(
                "h", "db", "u", "p", training_sessions_table_name="custom_sessions"
            )
            repo._conn = conn
            repo.create_training_sessions_table()
        return repo

    def test_round_trip(self, repo):
        """The three read methods return the same new fields, times in UTC."""
        paris = _START.astimezone(timezone(timedelta(hours=1)))
        aid = repo.save_training_session(
            self._USER, "2026-12-30", 45.0, "running", source="file", start_time=paris
        )
        one = repo.load_training_session(self._USER, aid)
        assert one["source"] == "file"
        assert one["start_time"] == _START
        assert one["start_time"].utcoffset() == timedelta(0)
        assert abs(datetime.now(UTC) - one["created_at"]) < timedelta(minutes=5)
        assert repo.load_training_sessions(self._USER) == [one]
        assert repo.find_training_sessions(self._USER, "2026-12-30") == [one]

    def test_load_one_is_private(self, repo):
        """Another user's session, or an unknown one, is None."""
        aid = repo.save_training_session(self._USER, "2026-12-30", 45.0)
        assert repo.load_training_session(self._OTHER, aid) is None
        assert repo.load_training_session(self._USER, "unknown") is None

    def test_same_start_time(self, repo):
        """Refused twice for a user, accepted for another; transaction usable."""
        from cardiolab.database import DuplicateSessionError

        repo.save_training_session(self._USER, "2026-12-30", 45.0, start_time=_START)
        with pytest.raises(DuplicateSessionError):
            repo.save_training_session(
                self._USER, "2026-12-31", 50.0, start_time=_START
            )
        repo.save_training_session(self._OTHER, "2026-12-30", 45.0, start_time=_START)
        assert len(repo.load_training_sessions(self._USER)) == 1
        assert len(repo.load_training_sessions(self._OTHER)) == 1

    def test_without_start_time(self, repo):
        """Several sessions without a start time on the same day are accepted."""
        for _ in range(3):
            repo.save_training_session(self._USER, "2026-12-30", 45.0, source="manual")
        assert len(repo.load_training_sessions(self._USER)) == 3

    def test_change_date(self, repo):
        """Same activity, other fields unchanged, file still recognised."""
        from cardiolab.database import DuplicateSessionError

        aid = repo.save_training_session(
            self._USER,
            "2026-12-30",
            45.0,
            "running",
            trimp=60.0,
            source="file",
            start_time=_START,
        )
        before = repo.load_training_session(self._USER, aid)
        assert not repo.update_training_session(self._OTHER, aid, date="2026-12-29")
        assert repo.load_training_session(self._USER, aid) == before
        assert repo.update_training_session(self._USER, aid, date="2026-12-29")
        assert repo.load_training_session(self._USER, aid) == before | {
            "date": "2026-12-29"
        }
        with pytest.raises(DuplicateSessionError):
            repo.save_training_session(
                self._USER, "2026-12-30", 45.0, source="file", start_time=_START
            )

    def test_upgrade_from_0_16(self, conn):
        """A 0.16.0 database keeps its sessions; running V011 again changes nothing."""
        from cardiolab.database.migrator import MIGRATIONS_DIR, run_migrations

        files = sorted(MIGRATIONS_DIR.glob("V*.sql"))
        v011 = next(f for f in files if f.stem.startswith("V011"))
        old_columns = (
            "activity_id, user_id, date, duration_min, sport_type, trimp, notes, "
            "rpe, hr_mean, hr_peak, hr_peak_optical"
        )
        select = (
            f"SELECT {old_columns} FROM hrv_training_sessions ORDER BY activity_id;"  # noqa: S608
        )
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE schema_migrations "
                "(version TEXT PRIMARY KEY, applied_at TIMESTAMP DEFAULT NOW());"
            )
            for f in files:
                if f.stem < "V011":
                    cur.execute(f.read_text(encoding="utf-8"))
                    cur.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s);",
                        (f.stem,),
                    )
            cur.execute(
                f"INSERT INTO hrv_training_sessions ({old_columns}) VALUES "  # noqa: S608
                "('a', %s, '2026-12-01', 45, 'running', 60.5, 'n', 4, 142, 171, false),"
                "('b', %s, '2026-12-01', 30, NULL, NULL, NULL, NULL, NULL, NULL, NULL);",
                (self._USER, self._USER),
            )
            cur.execute(select)
            before = cur.fetchall()
        conn.commit()

        assert run_migrations(conn) == [v011.stem]
        assert run_migrations(conn) == []
        with conn.cursor() as cur:
            cur.execute(v011.read_text(encoding="utf-8"))
            cur.execute(select)
            assert cur.fetchall() == before
        conn.commit()

        repo = HRVRepository("h", "db", "u", "p")
        repo._conn = conn
        for session in repo.load_training_sessions(self._USER):
            assert session["source"] is None
            assert session["start_time"] is None
            assert session["created_at"] is None

    def test_erasure(self, conn):
        """delete_user_data removes every session of the user only."""
        from cardiolab.database.migrator import run_migrations

        run_migrations(conn)
        repo = HRVRepository("h", "db", "u", "p")
        repo._conn = conn
        repo.save_training_session(
            self._USER, "2026-12-30", 45.0, source="file", start_time=_START
        )
        repo.save_training_session(self._USER, "2026-12-30", 30.0)
        repo.save_training_session(self._OTHER, "2026-12-30", 45.0, start_time=_START)
        assert repo.delete_user_data(self._USER)["hrv_training_sessions"] == 2
        assert repo.load_training_sessions(self._USER) == []
        assert len(repo.load_training_sessions(self._OTHER)) == 1
