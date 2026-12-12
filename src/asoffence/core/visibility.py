"""Point-in-time visibility and replay (T005).

Effective availability (PROJECT_BOOK section 9.1):
- PUBLIC:   ``T_eff = available_at``
- OBSERVED: ``T_eff = max(available_at, ingested_at)``; a missing ``ingested_at``
  in OBSERVED mode means the record cannot be judged -> INDETERMINATE, never
  silently eligible.

Default cutoff policy ``strict_before``: eligible iff ``T_eff < decision_time``.
``inclusive`` allows ``T_eff == decision_time`` only when the caller has
explicit ordering evidence (the config records the choice; the engine does
not invent it).

The visible set is computed with DuckDB (the frozen stack) over an in-memory
table loaded via Arrow; the per-record eligibility used by the classifier is
the same rule in plain Python, and ``tests/unit/test_replay.py`` asserts the
two agree on every fixed case. Bulk audits count visible records with
``VisibleCounter`` (sorted effective times + bisect) instead of one DuckDB
query per decision.
"""

from __future__ import annotations

import bisect
from datetime import UTC, datetime

import duckdb

from asoffence.core.models import (
    AvailabilityBasis,
    CutoffPolicy,
    Decision,
    EventTimeKind,
    FactRecord,
    VisibilityMode,
    fact_field_types_ok,
    fact_invariant_errors,
)


def _check_fact(fact: FactRecord) -> None:
    """Reject wrong-typed fact fields at visibility entry points.

    Enum identity checks drive eligibility; a copied fact carrying a
    plain string basis would silently count as visible (FIX-R2
    review rounds 19-20).
    """
    if not isinstance(fact, FactRecord) or not fact_field_types_ok(fact):
        raise ValueError("fact has invalid field types")
    errors = fact_invariant_errors(
        availability_basis=fact.availability_basis,
        available_at=fact.available_at,
        event_time_kind=fact.event_time_kind,
        event_time=fact.event_time,
        period_start=fact.period_start,
        period_end=fact.period_end,
    )
    if errors:
        raise ValueError(errors[0])


def _check_decision(decision: Decision) -> None:
    """Reject wrong-typed decision fields at public entry points.

    Enum identity checks drive the visibility semantics; a copied
    decision carrying a plain string mode would silently select
    PUBLIC semantics (FIX-R2 review round 18, P2-01).
    """
    if not isinstance(getattr(decision, "visibility_mode", None), VisibilityMode):
        raise ValueError("decision.visibility_mode must be a VisibilityMode")
    if not isinstance(getattr(decision, "cutoff_policy", None), CutoffPolicy):
        raise ValueError("decision.cutoff_policy must be a CutoffPolicy")
    decision_time = getattr(decision, "decision_time", None)
    if type(decision_time) is not datetime or decision_time.tzinfo is not UTC:
        raise ValueError("decision.decision_time must be a plain UTC datetime")


def effective_available_at(fact: FactRecord, mode: VisibilityMode) -> datetime | None:
    """Effective availability, or None when it cannot be determined.

    Returns None when the basis is UNKNOWN, when ``available_at`` is absent in
    PUBLIC mode, or when ``ingested_at`` is absent in OBSERVED mode.
    """
    # Cheap semantic guard on the hot path; full field validation
    # happens once at the visibility entry points (counter/resolver).
    if not isinstance(
        getattr(fact, "availability_basis", None), AvailabilityBasis
    ) or not isinstance(getattr(fact, "event_time_kind", None), EventTimeKind):
        raise ValueError("fact has invalid field types")
    for name in ("event_time", "available_at", "ingested_at"):
        if not hasattr(fact, name):
            raise ValueError(f"fact is missing declared attribute {name!r}")
        value = getattr(fact, name)
        if value is not None and (type(value) is not datetime or value.tzinfo is not UTC):
            raise ValueError(f"fact.{name} must be a plain UTC datetime or None")
    if fact.availability_basis is AvailabilityBasis.UNKNOWN:
        return None
    if fact.available_at is None:
        return None
    if mode is VisibilityMode.OBSERVED:
        if fact.ingested_at is None:
            return None
        return max(fact.available_at, fact.ingested_at)
    return fact.available_at


def is_eligible(
    fact: FactRecord,
    decision_time: datetime,
    mode: VisibilityMode,
    policy: CutoffPolicy,
) -> bool | None:
    """True if visible at the decision, False if not, None if indeterminable."""
    eff = effective_available_at(fact, mode)
    if eff is None:
        return None
    if policy is CutoffPolicy.INCLUSIVE:
        return eff <= decision_time
    return eff < decision_time


def resolve_visible_records(
    facts: list[FactRecord],
    decision: Decision,
) -> set[str]:
    """Visible record ids at ``decision`` computed with DuckDB.

    A record is visible iff its effective time is before (strict) or at-or-before
    (inclusive) the decision time. UNKNOWN-basis rows and rows missing a needed
    timestamp are excluded here; the classifier reports them as
    UNKNOWN_AVAILABILITY instead of treating them as visible.
    """
    _check_decision(decision)
    with VisibleResolver(facts) as resolver:
        return resolver.visible_ids(decision)


class VisibleCounter:
    """Visible-record COUNTS via sorted effective times + bisect.

    Same eligibility rule as the DuckDB resolver (see module docstring);
    ``tests/unit/test_replay.py`` asserts ``count()`` equals
    ``len(resolve_visible_records(...))`` on every fixed case.
    """

    def __init__(self, facts: list[FactRecord]) -> None:
        facts = list(facts)
        for fact in facts:
            _check_fact(fact)
        self._public: list[datetime] = sorted(
            f.available_at
            for f in facts
            if f.availability_basis is not AvailabilityBasis.UNKNOWN
            and f.available_at is not None
        )
        self._observed: list[datetime] = sorted(
            max(f.available_at, f.ingested_at)  # type: ignore[arg-type]
            for f in facts
            if f.availability_basis is not AvailabilityBasis.UNKNOWN
            and f.available_at is not None
            and f.ingested_at is not None
        )

    def count(self, decision: Decision) -> int:
        _check_decision(decision)
        times = (
            self._observed
            if decision.visibility_mode is VisibilityMode.OBSERVED
            else self._public
        )
        if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
            return bisect.bisect_right(times, decision.decision_time)
        return bisect.bisect_left(times, decision.decision_time)


class VisibleResolver:
    """Reusable DuckDB visible-set resolver: loads the facts table once and
    answers many decisions against the same connection. Use it (via
    ``resolve_visible_records``) for single decisions and for the visible id
    SET; bulk audits use ``VisibleCounter`` for counts (see module docstring).
    """

    def __init__(self, facts: list[FactRecord]) -> None:
        facts = list(facts)
        for fact in facts:
            _check_fact(fact)
        self._con = duckdb.connect()
        try:
            import pyarrow as pa

            # Explicit timestamp types: an all-null column would otherwise
            # infer as null/INTEGER and break DuckDB comparisons.
            ts_type = pa.timestamp("us", tz="UTC")
            table = pa.table(
                {
                    "record_id": pa.array(
                        [f.record_id for f in facts], type=pa.string()
                    ),
                    "available_at": pa.array(
                        [f.available_at for f in facts], type=ts_type
                    ),
                    "ingested_at": pa.array(
                        [f.ingested_at for f in facts], type=ts_type
                    ),
                    "basis": pa.array(
                        [f.availability_basis.value for f in facts], type=pa.string()
                    ),
                }
            )
            self._con.register("facts_arrow", table)
            self._con.execute("CREATE TABLE facts AS SELECT * FROM facts_arrow")
        except ImportError:
            # Fallback (correct, slow): row-wise insert.
            self._con.execute(
                "CREATE TABLE facts("
                "record_id VARCHAR, available_at TIMESTAMP, ingested_at TIMESTAMP, "
                "basis VARCHAR)"
            )
            rows = [
                (
                    f.record_id,
                    f.available_at,
                    f.ingested_at,
                    f.availability_basis.value,
                )
                for f in facts
            ]
            self._con.executemany("INSERT INTO facts VALUES (?, ?, ?, ?)", rows)

    def __enter__(self) -> VisibleResolver:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._con.close()

    def _query(self, decision: Decision, select: str) -> list[tuple]:
        _check_decision(decision)
        mode = decision.visibility_mode
        policy = decision.cutoff_policy
        op = "<=" if policy is CutoffPolicy.INCLUSIVE else "<"
        if mode is VisibilityMode.OBSERVED:
            query = (
                f"SELECT {select} FROM facts WHERE basis <> 'UNKNOWN' "
                "AND available_at IS NOT NULL AND ingested_at IS NOT NULL "
                f"AND greatest(available_at, ingested_at) {op} ?"
            )
        else:
            query = (
                f"SELECT {select} FROM facts WHERE basis <> 'UNKNOWN' "
                f"AND available_at IS NOT NULL AND available_at {op} ?"
            )
        return self._con.execute(query, [decision.decision_time]).fetchall()

    def visible_ids(self, decision: Decision) -> set[str]:
        return {r[0] for r in self._query(decision, "record_id")}

    def visible_count(self, decision: Decision) -> int:
        return int(self._query(decision, "count(*)")[0][0])


def asof_select(
    facts: list[FactRecord],
    decision: Decision,
    asset_id: str,
    field: str,
) -> FactRecord | None:
    """Latest visible version of one (asset, field) at the decision time.

    Uses DuckDB ASOF-style ordering: among visible records, the one with the
    greatest EFFECTIVE time (``max(available_at, ingested_at)`` in OBSERVED
    mode, ``available_at`` in PUBLIC mode) wins; ties break by ``record_id``
    for determinism. Revisions are NOT collapsed by ``supersedes_id`` here —
    the caller sees the winning version and the classifier separately flags a
    lineage row that points at a later revision (LATE_REVISION).
    """
    if not isinstance(asset_id, str) or not isinstance(field, str):
        raise ValueError("asset_id and field must be strings")
    asset_id = str.__str__(asset_id)
    field = str.__str__(field)
    facts = list(facts)
    visible = resolve_visible_records(facts, decision)
    candidates = [
        f
        for f in facts
        if f.record_id in visible and f.asset_id == asset_id and f.field == field
    ]
    if not candidates:
        return None
    epoch = datetime.min.replace(tzinfo=UTC)
    candidates.sort(
        key=lambda f: (
            effective_available_at(f, decision.visibility_mode) or epoch,
            f.record_id,
        )
    )
    return candidates[-1]


__all__ = [
    "effective_available_at",
    "is_eligible",
    "resolve_visible_records",
    "VisibleResolver",
    "VisibleCounter",
    "asof_select",
]
