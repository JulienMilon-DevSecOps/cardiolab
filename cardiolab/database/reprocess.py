"""Reprocess stored sessions from their raw RR intervals.

v0.4.0 changes computed values (artefact correction, spectral analysis,
signal quality). Without reprocessing, the history would mix two pipelines and
distort baselines, scores and trends. The raw RR intervals of every session are
kept in ``hrv_raw_sessions``: this module recomputes the results of past
sessions from them, with the current pipeline.

Typical usage::

    from cardiolab.database import HRVRepository, reprocess_sessions

    with HRVRepository.from_env() as repo:
        report = reprocess_sessions(repo, user_id)            # dry run
        print(report.summary())

    with HRVRepository.from_env() as repo:
        reprocess_sessions(repo, user_id, dry_run=False)      # write

All writes happen inside the caller's ``with HRVRepository`` block — one
transaction: committed together when the block exits, rolled back on any
database error.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from cardiolab._values import iso_day
from cardiolab.analytics.baseline import Baseline
from cardiolab.analytics.scoring import (
    SCORED_PROTOCOLS,
    orthostatic_readiness_score,
    session_score,
)
from cardiolab.analytics.training_load import session_load
from cardiolab.protocols.cardiac_coherence import cardiac_coherence
from cardiolab.protocols.cardiac_drift import cardiac_drift
from cardiolab.protocols.hrr import heart_rate_recovery
from cardiolab.protocols.orthostatic import orthostatic_hrv
from cardiolab.protocols.resting import resting_hrv
from cardiolab.protocols.vo2max import age_at, vo2max_from_hrv
from cardiolab.signals.rr import RRSeries

PROTOCOLS: tuple[str, ...] = SCORED_PROTOCOLS
"""Protocols that can be reprocessed."""

KEY_METRICS: dict[str, tuple[str, ...]] = {
    "resting": ("rmssd", "mean_hr", "hf", "lf_hf", "dfa_alpha1", "sampen", "score"),
    "orthostatic": (
        "supine_rmssd",
        "standing_rmssd",
        "hr_response",
        "hf_hr_pct_change",
        "score",
        "readiness_score",
    ),
    "coherence": ("coherence_score", "rmssd", "score"),
    "hrr": ("hrr_60", "hrr_120", "score"),
    "drift": ("drift_rate", "score"),
    "vo2max": ("vo2max_uth", "vo2max_ln_rmssd", "fitness_category", "score"),
}
"""Metrics compared before / after, per protocol (plus ``quality_grade``)."""

_HRV_CORRECTED = ("coherence", "vo2max")
"""Protocols without ``auto_clean`` whose RR series is corrected beforehand."""


# ======================
# ANALYSIS PIPELINE
# ======================


def analyse_session(
    protocol: str,
    rr: RRSeries,
    *,
    method: str = "lomb",
    auto_clean: bool = True,
    hr_max: float | None = None,
    age: int | None = None,
    sex: str | None = None,
) -> Any:
    """Analyse one raw recording with the current pipeline (score not set).

    The single definition of "how a session is computed", shared by
    reprocessing and imports:

    * ``resting`` / ``orthostatic`` — ``auto_clean`` and spectral ``method``
      passed to the protocol;
    * ``coherence`` / ``vo2max`` — RR series corrected first when
      ``auto_clean`` (:meth:`RRSeries.correct_artifacts`), so that their
      quality index is graded as corrected;
    * ``hrr`` / ``drift`` — heart-rate based, analysed as recorded.

    Args:
        protocol: One of :data:`PROTOCOLS`.
        rr: Raw RR intervals of the session.
        method: Spectral method (resting, orthostatic). Defaults to ``"lomb"``.
        auto_clean: Correct artefacts before analysis. Defaults to ``True``.
        hr_max: Maximal heart rate, for the Uth VO2max model.
        age: Age at the session (VO2max — Tanaka HRmax and norms).
        sex: ``"male"`` / ``"female"`` (VO2max norms).

    Returns:
        The protocol result.

    Raises:
        ValueError: If ``protocol`` is unknown, or raised by the protocol
            (e.g. no orthostatic transition found).

    """
    if protocol == "resting":
        return resting_hrv(rr, auto_clean=auto_clean, method=method)
    if protocol == "orthostatic":
        return orthostatic_hrv(rr, auto_clean=auto_clean, method=method)
    if protocol in _HRV_CORRECTED and auto_clean:
        rr, _ = rr.correct_artifacts()
    if protocol == "coherence":
        return cardiac_coherence(rr)
    if protocol == "vo2max":
        return vo2max_from_hrv(rr, hr_max=hr_max, age=age, sex=sex)
    if protocol == "hrr":
        return heart_rate_recovery(rr)
    if protocol == "drift":
        return cardiac_drift(rr)
    raise ValueError(
        f"Unknown protocol {protocol!r}. Choose from {', '.join(PROTOCOLS)}."
    )


# ======================
# REPORT
# ======================


@dataclass
class SessionChange:
    """Before / after values of one reprocessed session.

    Attributes:
        protocol: Protocol name.
        date: Session date (ISO).
        status: ``"changed"``, ``"unchanged"``, ``"new"`` (raw RR but no
            stored result) or ``"failed"`` (analysis error — stored row kept).
        before: Key metrics stored before reprocessing (empty for ``new``).
        after: Key metrics recomputed (empty for ``failed``).
        error: Error message for ``failed`` sessions.
        warnings: Physiological warnings raised during the analysis.
        changed_fields: Every stored field whose value changed — the status
            is ``changed`` as soon as one does, even outside ``before`` /
            ``after`` (key metrics only).

    """

    protocol: str
    date: str
    status: str
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    changed_fields: list[str] = field(default_factory=list)

    def deltas(self) -> dict[str, tuple[Any, Any]]:
        """Return the metrics whose value changed: ``{metric: (before, after)}``."""
        return {
            key: (self.before.get(key), self.after.get(key))
            for key in self.after
            if not _same(self.before.get(key), self.after.get(key))
        }


@dataclass
class ReprocessReport:
    """Outcome of :func:`reprocess_sessions`.

    Attributes:
        user_id: User whose sessions were reprocessed.
        dry_run: ``True`` if nothing was written.
        method: Spectral method used.
        sessions: One :class:`SessionChange` per raw session.
        skipped: Stored sessions without raw RR intervals (Apple Health
            imports, SDNN only…), left untouched: ``(protocol, date)``.

    """

    user_id: str
    dry_run: bool
    method: str
    sessions: list[SessionChange] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def count(self, status: str) -> int:
        """Return the number of sessions with ``status``."""
        return sum(1 for s in self.sessions if s.status == status)

    @property
    def written(self) -> int:
        """Number of sessions written (0 in dry run)."""
        if self.dry_run:
            return 0
        return sum(
            1
            for s in self.sessions
            if s.status in ("changed", "new")
            or (s.status == "pending" and s.changed_fields)
        )

    def summary(self) -> str:
        """Human-readable summary, one line per protocol."""
        mode = (
            "dry run — nothing written" if self.dry_run else f"{self.written} written"
        )
        lines = [f"Reprocessing ({mode}, spectral method: {self.method})"]
        for protocol in PROTOCOLS:
            items = [s for s in self.sessions if s.protocol == protocol]
            skipped = sum(1 for p, _ in self.skipped if p == protocol)
            if not items and not skipped:
                continue
            counts = {
                st: sum(1 for s in items if s.status == st)
                for st in ("changed", "unchanged", "new", "failed")
            }
            lines.append(
                f"  {protocol:<12} {len(items):>3} sessions — "
                f"{counts['changed']} changed, {counts['unchanged']} unchanged, "
                f"{counts['new']} new, {counts['failed']} failed, "
                f"{skipped} without raw RR"
            )
        loads = [s for s in self.sessions if s.protocol == "training"]
        if loads:
            counts = {
                st: sum(1 for s in loads if s.status == st)
                for st in ("changed", "unchanged", "pending")
            }
            lines.append(
                f"  {'training':<12} {len(loads):>3} loads ({loads[0].after['load_method']}) — "
                f"{counts['changed']} changed, {counts['unchanged']} unchanged, "
                f"{counts['pending']} pending (data missing — load cleared)"
            )
        lines.extend(f"  {note}" for note in self.notes)
        for s in self.sessions:
            if s.status == "failed":
                lines.append(f"  ✗ {s.protocol} {s.date}: {s.error}")
        return "\n".join(lines)

    def to_rows(self) -> list[dict]:
        """Flat rows (one per session and metric) for CSV or DataFrame export."""
        rows = []
        for s in self.sessions:
            keys = list(dict.fromkeys([*s.before, *s.after])) or [""]
            for key in keys:
                before, after = s.before.get(key), s.after.get(key)
                rows.append(
                    {
                        "protocol": s.protocol,
                        "date": s.date,
                        "status": s.status,
                        "metric": key,
                        "before": before,
                        "after": after,
                        "change_pct": _change_pct(before, after),
                        "changed_fields": ";".join(s.changed_fields),
                        "error": s.error or "",
                    }
                )
        return rows


def _same(a, b) -> bool:
    """Equality with NaN == NaN and a relative tolerance for floats."""
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return a == b


def _change_pct(before, after) -> float | None:
    """Relative change in % (``None`` when not numeric or before is 0)."""
    numeric = all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in (before, after)
    )
    if not numeric or not before or math.isnan(before) or math.isnan(after):
        return None
    return round(100.0 * (after - before) / abs(before), 2)


def _key_values(protocol: str, result) -> dict:
    """Key metrics of a result or stored record, plus its quality grade."""
    flat = (
        result.to_flat_dict() if hasattr(result, "to_flat_dict") else result.to_dict()
    )
    values = {key: _native(flat.get(key)) for key in KEY_METRICS[protocol]}
    quality = getattr(result, "quality", None)
    values["quality_grade"] = quality.grade if quality is not None else None
    return values


def _stored_fields(protocol: str, result) -> dict:
    """Every stored value of a result or record, flattened — used to detect changes.

    Orthostatic sessions add the quality of each phase (stored in the JSONB
    column, not in the flat dict).
    """
    flat = (
        result.to_flat_dict() if hasattr(result, "to_flat_dict") else result.to_dict()
    )
    # Dates identify the session, they are not stored values (phase dates too)
    fields = {k: _native(v) for k, v in flat.items() if not k.endswith("date")}
    if protocol == "orthostatic":
        for prefix, features in _phase_features(result):
            quality = getattr(features, "quality", None)
            fields[f"{prefix}_quality"] = quality.to_dict() if quality else None
    return fields


def _phase_features(result) -> list[tuple[str, Any]]:
    """Phase features of an ``OrthostaticResult`` or ``OrthostaticRecord``."""
    if hasattr(result, "phases"):
        p = result.phases
        return [
            ("supine", p.supine.features),
            ("transition", p.transition.features),
            ("standing", p.standing.features),
        ]
    if hasattr(result, "supine"):
        return [
            ("supine", result.supine),
            ("transition", result.transition_features),
            ("standing", result.standing),
        ]
    return []


def _changed_fields(before: dict, after: dict) -> list[str]:
    """Fields stored on both sides whose value differs."""
    return sorted(
        k for k in before.keys() & after.keys() if not _same(before[k], after[k])
    )


def _native(value):
    """NumPy scalars → Python scalars, for clean comparisons and exports."""
    return value.item() if hasattr(value, "item") else value


# ======================
# REPROCESSING
# ======================


def _storage(repo, user_id: str) -> dict[str, tuple[Callable, Callable]]:
    """``{protocol: (load_all, save)}`` bound to ``repo`` and ``user_id``."""

    def save_resting(result, date: str) -> None:
        result.date = date
        repo.save_features(result, user_id=user_id)

    def saver(method_name: str) -> Callable:
        def save(result, date: str) -> None:
            getattr(repo, method_name)(result, user_id=user_id, date=date)

        return save

    return {
        "resting": (lambda: repo.load_features(user_id), save_resting),
        "orthostatic": (
            lambda: repo.load_orthostatic(user_id),
            saver("save_orthostatic"),
        ),
        "coherence": (lambda: repo.load_coherence(user_id), saver("save_coherence")),
        "hrr": (lambda: repo.load_hrr(user_id), saver("save_hrr")),
        "drift": (lambda: repo.load_drift(user_id), saver("save_drift")),
        "vo2max": (lambda: repo.load_vo2max(user_id), saver("save_vo2max")),
    }


def _hr_max(stored, raw_meta: dict, default: float | None) -> float | None:
    """Return the provided hr_max for VO2max: stored → raw metadata → ``default``.

    A stored HRmax predicted from the age (``hr_max_source = "tanaka"``) is
    not a provided value: it is predicted again from the profile.
    """
    value = getattr(stored, "hr_max", None)
    if (
        getattr(stored, "hr_max_source", None) != "tanaka"
        and value is not None
        and math.isfinite(value)
        and value > 0
    ):
        return float(value)
    value = raw_meta.get("hr_max")
    return float(value) if value else default


def reprocess_sessions(
    repo,
    user_id: str,
    protocol: str | None = None,
    since: str | None = None,
    dry_run: bool = True,
    *,
    method: str = "lomb",
    auto_clean: bool = True,
    hr_max: float | None = None,
) -> ReprocessReport:
    """Recompute stored sessions from their raw RR intervals.

    For each session of ``hrv_raw_sessions`` (in chronological order), the
    raw RR series is analysed with :func:`analyse_session`, the score is
    recomputed with :func:`~cardiolab.analytics.scoring.session_score` — the
    resting readiness score against a baseline made of the **previous**
    sessions, already reprocessed — and the result replaces the stored one.

    Running it twice gives the same values (the second run reports every
    session as ``unchanged``).

    Args:
        repo: An open :class:`~cardiolab.database.repository.HRVRepository`
            (inside a ``with`` block — it holds the transaction).
        user_id: User whose sessions are reprocessed.
        protocol: A single protocol, or ``None`` for all of them.
        since: Only reprocess sessions on or after this ISO date; earlier
            stored sessions still feed the resting baseline.
        dry_run: If ``True`` (default), compute and report without writing.
        method: Spectral method for resting and orthostatic sessions.
            Defaults to ``"lomb"`` (the v0.4.0 default).
        auto_clean: Correct artefacts before analysis. Defaults to ``True``.
        hr_max: Maximal heart rate for VO2max sessions whose stored
            estimation has none. Otherwise the profile's ``hr_max``, then
            Tanaka (``208 − 0.7 × age``) from its ``birth_year``; VO2max
            categories use the profile's age and sex.

    Returns:
        A :class:`ReprocessReport` with before / after values per session.

    Raises:
        ValueError: If ``protocol`` is unknown.

    """
    protocols = PROTOCOLS if protocol is None else (protocol,)
    unknown = set(protocols) - set(PROTOCOLS)
    if unknown:
        raise ValueError(
            f"Unknown protocol {sorted(unknown)[0]!r}. Choose from {', '.join(PROTOCOLS)}."
        )

    report = ReprocessReport(user_id=user_id, dry_run=dry_run, method=method)
    storage = _storage(repo, user_id)
    profile = _load_profile(repo, user_id)
    # Final score de forme per protocol and date — feeds the training loads
    readiness: dict[str, dict[str, float]] = {"resting": {}, "orthostatic": {}}

    for proto in protocols:
        raw = {s["date"]: s for s in repo.list_raw_sessions(user_id, proto)}
        if not raw:
            continue  # nothing to reprocess — the table is not even queried
        load_all, save = storage[proto]
        stored = {str(r.date): r for r in load_all()}

        report.skipped.extend(
            (proto, d)
            for d in sorted(set(stored) - set(raw))
            if since is None or d >= since
        )

        # Score de forme baseline: previous sessions (resting) or previous
        # supine phases (orthostatic), with their final values
        history: list = []
        for date in sorted(set(stored) | set(raw)):
            todo = date in raw and (since is None or date >= since)
            if not todo:
                if date in stored:
                    _note_readiness(readiness, proto, date, stored[date])
                    if kept := _baseline_entry(proto, stored[date]):
                        history.append(kept)
                continue

            change = _reprocess_one(
                proto,
                date,
                repo.load_raw_session(user_id, date, proto),
                stored.get(date),
                raw[date].get("metadata") or {},
                history,
                method=method,
                auto_clean=auto_clean,
                hr_max=hr_max if hr_max is not None else profile.get("hr_max"),
                profile=profile,
            )
            report.sessions.append(change.session)
            source = change.result if change.result is not None else stored.get(date)
            if source is not None:
                _note_readiness(readiness, proto, date, source)
                if kept := _baseline_entry(proto, source):
                    history.append(kept)
            if not dry_run and change.session.status in ("changed", "new"):
                save(change.result, date)

    if protocol is None:
        _reprocess_training_loads(
            repo, user_id, profile, readiness, report, since=since, dry_run=dry_run
        )

    return report


def _has_table(repo, attr: str) -> bool:
    """Return ``True`` when the table named by ``repo.<attr>`` exists (fakes: assumed)."""
    if not hasattr(repo, "table_exists") or not hasattr(repo, attr):
        return True
    return repo.table_exists(getattr(repo, attr))


def _load_profile(repo, user_id: str) -> dict:
    """Return the user profile, or ``{}`` without profile table or profile."""
    if not hasattr(repo, "load_user_profile") or not _has_table(
        repo, "user_profiles_table_name"
    ):
        return {}
    return repo.load_user_profile(user_id) or {}


def _note_readiness(readiness: dict, protocol: str, date: str, item) -> None:
    """Record the score de forme of a session (resting ``score``, orthostatic ``readiness_score``)."""
    if protocol == "resting":
        value = getattr(item, "score", None)
    elif protocol == "orthostatic":
        value = getattr(item, "readiness_score", None)
    else:
        return
    if isinstance(value, (int, float)) and math.isfinite(value):
        readiness[protocol][date] = float(value)


def _reprocess_training_loads(
    repo,
    user_id: str,
    profile: dict,
    readiness: dict[str, dict[str, float]],
    report: ReprocessReport,
    *,
    since: str | None,
    dry_run: bool,
) -> None:
    """Recompute the load of every training session with the profile's method.

    The method (``load_method``) and the main protocol come from the user
    profile; ``"hrv"`` loads use the score de forme of the day just
    reprocessed. A session missing the data of its method becomes **pending**:
    its stored load is cleared (``trimp = NULL``), never kept from another
    method — the scales differ up to ×10. Without a profile, loads are left
    untouched.

    Changed in 0.5.0: such a session kept its stored load (status ``kept``),
    so changing method mixed two scales in ATL / CTL.
    Changed in 0.17.0: without any raw recording of the main protocol, the
    stored scores are used; the loads were cleared.
    """
    if not hasattr(repo, "load_training_sessions") or not _has_table(
        repo, "training_sessions_table_name"
    ):
        return
    if not profile:
        report.notes.append("No user profile: training loads left untouched.")
        return
    method = profile.get("load_method") or "hrv"
    scores = readiness.get(profile.get("primary_protocol") or "resting", {})
    if not scores:
        # No raw RR for this protocol: its stored results were not even read
        scores = _stored_scores(repo, user_id, profile)
    sessions = [
        s
        for s in repo.load_training_sessions(user_id)
        if since is None or iso_day(s["date"]) >= since
    ]
    changes = _load_changes(sessions, profile, scores)
    for s, new, status in changes:
        old = s.get("trimp")
        report.sessions.append(
            SessionChange(
                "training",
                iso_day(s["date"]),
                status,
                before={"trimp": old, "load_method": method},
                after={"trimp": new, "load_method": method},
                changed_fields=["trimp"] if _to_write(old, status) else [],
            )
        )
    if not dry_run:
        _write_loads(repo, user_id, changes)


def _stored_scores(repo, user_id: str, profile: dict) -> dict[str, float]:
    """Read the stored readiness of the main protocol (``{}`` if the method ignores it)."""
    if (profile.get("load_method") or "hrv") != "hrv":
        return {}
    protocol = profile.get("primary_protocol") or "resting"
    table = "ortho_table_name" if protocol == "orthostatic" else "table_name"
    if not _has_table(repo, table):
        return {}
    return repo.load_readiness_scores(user_id, protocol)


def _load_changes(
    sessions: list[dict], profile: dict, scores: dict[str, float]
) -> list[tuple[dict, float | None, str]]:
    """``(session, new load, status)`` of each session — the single computation.

    Shared by :func:`reprocess_sessions` and :func:`recompute_training_loads`.
    """
    changes = []
    for s in sessions:
        new = session_load(
            profile.get("load_method") or "hrv",
            s.get("duration_min"),
            readiness=scores.get(iso_day(s["date"])),
            hr_mean=s.get("hr_mean"),
            hr_max=profile.get("hr_max"),
            hr_rest=profile.get("hr_rest"),
            sex=profile.get("sex"),
            rpe=s.get("rpe"),
        )
        old = s.get("trimp")
        if new is None:
            status = "pending"
        elif old is not None and _same(float(old), new):
            status = "unchanged"
        else:
            status = "changed"
        changes.append((s, new, status))
    return changes


def _to_write(old: float | None, status: str) -> bool:
    """Whether a stored load is replaced, or cleared because it is now pending."""
    return status == "changed" or (status == "pending" and old is not None)


def _write_loads(repo, user_id: str, changes: list) -> None:
    """Write the changed loads and clear the pending ones, in one statement."""
    loads = {
        s["activity_id"]: new
        for s, new, status in changes
        if _to_write(s.get("trimp"), status)
    }
    if loads:
        repo.update_training_loads(user_id, loads)


@dataclass(frozen=True)
class TrainingLoadReport:
    """Outcome of :func:`recompute_training_loads`: number of sessions per case.

    Attributes:
        method: Load method applied; ``None`` without a profile (nothing is
            recomputed, every count is 0).
        changed: Sessions with a new load.
        unchanged: Sessions whose stored load was already right.
        pending: Sessions without the data of the method: no load.
        cleared: Among ``pending``, those losing a stored load.
        dry_run: ``True`` if nothing was written.

    Added in 0.17.0.

    """

    method: str | None
    changed: int = 0
    unchanged: int = 0
    pending: int = 0
    cleared: int = 0
    dry_run: bool = False

    def to_dict(self) -> dict:
        """Return every field, JSON-serialisable."""
        return asdict(self)


def recompute_training_loads(
    repo, user_id: str, *, dry_run: bool = False
) -> TrainingLoadReport:
    """Recompute every training load of a user from the stored profile.

    To call after a change of load method, main protocol, heart rates or sex:
    the methods have different scales, so the whole history must use the same
    one. The stored readiness scores are read, never recomputed — use
    :func:`reprocess_sessions` to analyse the recordings again.

    A session without the data of the method becomes **pending**: its load is
    cleared, never kept from another method. Nothing is committed: the writes
    belong to the caller's transaction, so that the profile and the loads
    change together.

    Added in 0.17.0.

    Args:
        repo: An open ``HRVRepository`` (inside its ``with`` block).
        user_id: Owner of the sessions.
        dry_run: ``True`` to count the changes without writing.

    Returns:
        The number of loads changed, unchanged and pending.

    Raises:
        ValueError: If the profile is inconsistent (``hr_max`` ≤ ``hr_rest``
            with the ``"banister"`` method…). Nothing is written.

    Example::

        with HRVRepository.from_env() as repo:
            repo.update_user_profile(user_id, load_method="rpe")
            report = recompute_training_loads(repo, user_id)
        print(report.changed, report.cleared)

    """
    profile = _load_profile(repo, user_id)
    if not profile:
        return TrainingLoadReport(method=None, dry_run=dry_run)
    sessions = (
        repo.load_training_sessions(user_id)
        if _has_table(repo, "training_sessions_table_name")
        else []
    )
    scores = _stored_scores(repo, user_id, profile) if sessions else {}
    changes = _load_changes(sessions, profile, scores)
    if not dry_run:
        _write_loads(repo, user_id, changes)
    statuses = [status for _, _, status in changes]
    return TrainingLoadReport(
        method=profile.get("load_method") or "hrv",
        changed=statuses.count("changed"),
        unchanged=statuses.count("unchanged"),
        pending=statuses.count("pending"),
        cleared=sum(
            status == "pending" and s.get("trimp") is not None
            for s, _, status in changes
        ),
        dry_run=dry_run,
    )


def _baseline_entry(protocol: str, item):
    """Features that feed the score de forme baseline (``None`` if none).

    Resting: the session itself. Orthostatic: its supine phase — from an
    ``OrthostaticResult`` (``phases.supine.features``) or a stored
    ``OrthostaticRecord`` (``supine``).
    """
    if protocol == "resting":
        return item
    if protocol == "orthostatic":
        if hasattr(item, "phases"):
            return item.phases.supine.features
        return getattr(item, "supine", None)
    return None


@dataclass
class _Outcome:
    session: SessionChange
    result: Any = None


def _reprocess_one(
    protocol: str,
    date: str,
    rr: RRSeries,
    stored,
    raw_meta: dict,
    history: list,
    *,
    method: str,
    auto_clean: bool,
    hr_max: float | None,
    profile: dict | None = None,
) -> _Outcome:
    """Analyse and score one session; compare with the stored result."""
    before = _key_values(protocol, stored) if stored is not None else {}
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = analyse_session(
                protocol,
                rr,
                method=method,
                auto_clean=auto_clean,
                **(
                    {
                        "hr_max": _hr_max(stored, raw_meta, hr_max),
                        "age": age_at((profile or {}).get("birth_year"), date),
                        "sex": (profile or {}).get("sex"),
                    }
                    if protocol == "vo2max"
                    else {}
                ),
            )
    except Exception as exc:  # noqa: BLE001 — reported, stored row kept
        return _Outcome(
            SessionChange(protocol, date, "failed", before=before, error=str(exc))
        )

    if hasattr(result, "date"):
        result.date = date
    baseline = Baseline.from_features(history) if protocol == "resting" else None
    result.score = session_score(protocol, result, baseline)
    if protocol == "orthostatic":
        # Score de forme of the supine phase vs the previous supine phases
        supine = result.phases.supine.features
        supine.date = date
        result.readiness_score = orthostatic_readiness_score(
            supine, Baseline.from_features(history)
        )

    after = _key_values(protocol, result)
    # Status from EVERY stored field (e.g. SampEn of each orthostatic phase),
    # not only the key metrics shown in the report
    changed = (
        _changed_fields(
            _stored_fields(protocol, stored), _stored_fields(protocol, result)
        )
        if stored is not None
        else []
    )
    if stored is None:
        status = "new"
    elif changed:
        status = "changed"
    else:
        status = "unchanged"
    return _Outcome(
        SessionChange(
            protocol,
            date,
            status,
            before=before,
            after=after,
            warnings=sorted({str(w.message) for w in caught}),
            changed_fields=changed,
        ),
        result,
    )
