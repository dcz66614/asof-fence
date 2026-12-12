"""Pydantic input models for AsOfFence (SPEC 1.0.0, PROJECT_BOOK section 10).

Fail-closed semantics:
- Every timestamp must be timezone-aware; naive datetimes are rejected.
- EXACT/PROXY facts require ``available_at``; UNKNOWN facts must not claim one.
- OBSERVED decisions require ``ingested_at`` on every fact they touch (checked
  at audit time in ``visibility``; the schema only records the requirement).
"""

from __future__ import annotations

import math
import numbers
import re
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticUndefined


class _AuditBaseModel(BaseModel):
    """Base for audit input models.

    An explicitly supplied ``PydanticUndefined`` sentinel must never
    be consumed as "field omitted" (which would substitute the
    default and erase evidence): reject it at construction and on
    assignment (FIX-R2 review round 24, P1-01).
    """

    @model_validator(mode="before")
    @classmethod
    def _reject_undefined(cls, data: object) -> object:
        if isinstance(data, dict):
            for key, value in data.items():
                if value is PydanticUndefined:
                    raise ValueError(
                        f"{cls.__name__}.{key} carries an undefined sentinel value"
                    )
        return data

    def __setattr__(self, name: str, value: object) -> None:
        if value is PydanticUndefined:
            raise ValueError(
                f"{type(self).__name__}.{name} cannot be set to an "
                "undefined sentinel value"
            )
        super().__setattr__(name, value)

RECORDS_SCHEMA = "asoffence.records/1"
DECISIONS_SCHEMA = "asoffence.decisions/1"
FEATURES_SCHEMA: Literal["asoffence.features/1"] = "asoffence.features/1"
LINEAGE_SCHEMA = "asoffence.lineage/1"
AGENT_ACCESS_SCHEMA = "asoffence.agent-access/1"
REPORT_SCHEMA = "asoffence.report/1"

SUPPORTED_OPS = frozenset(
    {
        "latest",
        "lag",
        "rolling_mean",
        "rolling_sum",
        "ratio",
        "cross_sectional_rank",
        "group_mean",
    }
)


class AvailabilityBasis(StrEnum):
    EXACT = "EXACT"
    PROXY = "PROXY"
    UNKNOWN = "UNKNOWN"


class EventTimeKind(StrEnum):
    OBSERVATION = "OBSERVATION"
    PREANNOUNCED_SCHEDULE = "PREANNOUNCED_SCHEDULE"
    UNKNOWN = "UNKNOWN"


class VisibilityMode(StrEnum):
    PUBLIC = "PUBLIC"
    OBSERVED = "OBSERVED"


class CutoffPolicy(StrEnum):
    STRICT_BEFORE = "strict_before"
    INCLUSIVE = "inclusive"


class Scope(StrEnum):
    SAME_ASSET = "same_asset"
    CROSS_ASSET = "cross_asset"


def _require_tz(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return value
    if value.tzinfo is None:
        raise ValueError(f"{field_name} must be timezone-aware (UTC); naive rejected")
    # Normalize to UTC (FIX-R2 review round 4, P1-01): Python compares
    # datetimes sharing one tzinfo object by wall clock, ignoring fold —
    # during a DST fallback, max(available_at, ingested_at) could pick
    # the earlier instant. After normalization every comparison is a
    # true UTC-instant comparison. Rebuild as a plain datetime so no
    # subclass precision or behavior leaks downstream (round 5, P1-01).
    utc = value.astimezone(UTC)
    return datetime(
        utc.year, utc.month, utc.day, utc.hour, utc.minute, utc.second,
        utc.microsecond, tzinfo=UTC,
    )


_FRACTION_RE = re.compile(r"[.,](\d+)")
# The accepted timestamp grammar (FIX-R2 review round 5, P1-02): one
# explicit ISO-8601 profile, enforced identically by the core validator
# and the oracle parser so raw-input parity cannot drift. Extended
# calendar date, T/t/space separator, optional seconds and fraction, and
# a mandatory offset designator (Z/z or ±HH:MM[:SS], ASCII only).
_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}"
    r"(:\d{2}([.,]\d+)?)?"
    r"([Zz]|[+-]\d{2}:\d{2})$"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _reject_submicrosecond(value: object) -> object:
    """Reject timestamps whose precision AsOfFence cannot represent.

    Comparisons run at microsecond precision. A timestamp like
    ``2025-02-13T20:00:00.000000001Z`` is strictly after a 20:00:00
    inclusive cutoff, but truncating it to microseconds would make it
    eligible — a false CLEAN (FIX-R2 review round 3, P1-04). Fractional
    digits beyond the sixth that are all zero are lossless and accepted;
    any nonzero digit there is rejected instead of truncated. Epoch
    numbers are rejected too: float64 cannot carry the precision the
    cutoff comparison needs. Timestamps are ISO-8601 strings (or
    ``datetime`` objects from typed readers).
    """
    if value is None:
        return value
    if isinstance(value, datetime):
        # Datetime subclasses can carry sub-microsecond precision
        # (pandas.Timestamp nanoseconds): reject it instead of letting
        # serialization or a µs-precision store truncate it and flip a
        # verdict (FIX-R2 review round 5, P1-01).
        if getattr(value, "nanosecond", 0):
            raise ValueError(
                "timestamp has sub-microsecond precision; AsOfFence "
                "compares at microsecond precision and rejects "
                "precision it cannot represent instead of truncating it"
            )
        return value
    if isinstance(value, str):
        # Enforce ISO-8601 datetime syntax before coercion (FIX-R2 review
        # round 4, P1-02): pydantic otherwise interprets numeric strings
        # as epoch timestamps — "1739476800000.000001" (epoch ms + 1ns)
        # would lose the nanosecond and land exactly on a cutoff.
        if not _ISO_DATETIME_RE.match(value):
            raise ValueError(
                "timestamp must be an ISO-8601 datetime string "
                "(epoch numbers, numeric strings, and date-only values "
                "are not accepted)"
            )
        match = _FRACTION_RE.search(value)
        if match is not None:
            fraction = match.group(1)
            if len(fraction) > 6 and any(c != "0" for c in fraction[6:]):
                raise ValueError(
                    "timestamp has sub-microsecond precision; AsOfFence "
                    "compares at microsecond precision and rejects "
                    "precision it cannot represent instead of truncating it"
                )
        return value
    raise ValueError(
        "timestamp must be an ISO-8601 string with at most microsecond "
        "precision (epoch numbers are not accepted)"
    )


PreciseDatetime = Annotated[datetime, BeforeValidator(_reject_submicrosecond)]


def _reject_non_iso_date(value: object) -> object:
    """Period dates use the same never-reinterpret rule as timestamps:
    ISO calendar-date strings or ``date`` objects only — epoch numbers
    and datetimes (whose time part would be silently dropped) are
    rejected (FIX-R2 review round 5)."""
    if value is None or type(value) is date:
        return value
    if isinstance(value, str) and _ISO_DATE_RE.match(value):
        return value
    raise ValueError(
        "period dates must be ISO-8601 calendar dates (YYYY-MM-DD); "
        "epoch numbers and datetimes are not accepted"
    )


IsoDate = Annotated[date, BeforeValidator(_reject_non_iso_date)]


def _coerce_value_losslessly(value: object) -> object:
    """Convert numeric scalars without losing information.

    Plain pydantic union coercion turned ``np.int64(2**53 + 1)`` into
    ``9007199254740992.0`` and ``Decimal`` into a rounded float (FIX-R2
    review round 6, P2-03). Integral types convert to ``int`` exactly,
    real types to ``float`` (float32 widens exactly), numpy booleans to
    ``bool``. Anything else (Decimal, complex, ...) is rejected: the
    exporter must convert explicitly instead of the auditor rounding
    silently.
    """
    if type(value) in (str, bool, int, float):
        return value
    if isinstance(value, bool):
        return bool(value)
    if type(value).__module__ == "numpy" and type(value).__name__ in ("bool_", "bool"):
        return bool(value)
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        # Accept only exactly representable reals: float(Fraction) and
        # float(np.longdouble) round silently (FIX-R2 review round 7,
        # P2-02). Cross-type equality is exact, so this check rejects
        # precisely the lossy conversions.
        try:
            converted = float(value)
        except OverflowError:
            raise ValueError(
                "fact value is not representable as a finite float; "
                "convert it explicitly before auditing"
            ) from None
        if converted != value:
            raise ValueError(
                "fact value would lose precision as a float; convert "
                "exact numeric types explicitly before auditing"
            )
        return converted
    raise ValueError(
        "fact value must be str/int/float/bool; convert Decimal and "
        "other numeric types explicitly before auditing"
    )


def fact_invariant_errors(
    *,
    availability_basis: AvailabilityBasis,
    available_at: datetime | None,
    event_time_kind: EventTimeKind,
    event_time: datetime | None,
    period_start: date | None,
    period_end: date | None,
) -> list[str]:
    """The FactRecord cross-field invariants, shared by construction
    (model validator) and the audit boundary (validate_bundle).

    One definition serves both so the two checks cannot diverge
    (FIX-R2 review round 8, P1-01: a hand-copied audit-boundary check
    missed the PREANNOUNCED_SCHEDULE invariant).
    """
    errors: list[str] = []
    if availability_basis in (
        AvailabilityBasis.EXACT,
        AvailabilityBasis.PROXY,
    ) and available_at is None:
        errors.append(
            f"available_at is required when availability_basis={availability_basis}"
        )
    if availability_basis is AvailabilityBasis.UNKNOWN and available_at is not None:
        errors.append(
            "UNKNOWN availability must not carry an available_at timestamp"
        )
    if event_time_kind is EventTimeKind.PREANNOUNCED_SCHEDULE and event_time is None:
        errors.append("event_time is required for PREANNOUNCED_SCHEDULE")
    if (
        period_start is not None
        and period_end is not None
        and period_start > period_end
    ):
        errors.append("period_start must be <= period_end")
    return errors


class FactRecord(_AuditBaseModel):
    """One source fact. Schema: asoffence.records/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    record_id: str = Field(min_length=1)
    asset_id: str = Field(min_length=1)
    field: str = Field(min_length=1)
    # Required scalar (FIX-R2 review round 4, P2-01): the schema requires
    # a value on every fact; a missing or nonfinite value is rejected
    # instead of silently auditing a fact with no payload.
    value: Annotated[str | float | int | bool, BeforeValidator(_coerce_value_losslessly)]
    event_time: PreciseDatetime | None = None
    event_time_kind: EventTimeKind = EventTimeKind.OBSERVATION
    period_start: IsoDate | None = None
    period_end: IsoDate | None = None
    available_at: PreciseDatetime | None = None
    ingested_at: PreciseDatetime | None = None
    availability_basis: AvailabilityBasis
    source_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    supersedes_id: str | None = None
    unit: str | None = None
    currency: str | None = None

    @field_validator("event_time", "available_at", "ingested_at")
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v, "timestamp")

    @field_validator("value")
    @classmethod
    def _value_finite(cls, v: str | float | int | bool) -> str | float | int | bool:
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError("fact value must be finite (NaN/infinity rejected)")
        return v

    @model_validator(mode="after")
    def _availability_consistent(self) -> FactRecord:
        errors = fact_invariant_errors(
            availability_basis=self.availability_basis,
            available_at=self.available_at,
            event_time_kind=self.event_time_kind,
            event_time=self.event_time,
            period_start=self.period_start,
            period_end=self.period_end,
        )
        if errors:
            raise ValueError(errors[0])
        return self


class Decision(_AuditBaseModel):
    """One decision point. Schema: asoffence.decisions/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    asset_id: str = Field(min_length=1)
    decision_time: PreciseDatetime
    visibility_mode: VisibilityMode = VisibilityMode.PUBLIC
    cutoff_policy: CutoffPolicy = CutoffPolicy.STRICT_BEFORE
    universe_id: str | None = None

    @field_validator("decision_time")
    @classmethod
    def _tz_aware(cls, v: datetime) -> datetime:
        result = _require_tz(v, "decision_time")
        assert result is not None
        return result


def feature_node_invariant_errors(
    *,
    kind: str,
    op: str | None,
    parents: list[str],
    scope: Scope,
    universe_id: str | None,
    window: int | None,
) -> list[str]:
    """The FeatureNode cross-field invariants, shared by construction
    (model validator), graph construction, and bundle validation."""
    errors: list[str] = []
    if kind == "feature" and (op is None or op not in SUPPORTED_OPS):
        errors.append(
            f"feature nodes require op in {sorted(SUPPORTED_OPS)}; got {op!r}"
        )
    if kind == "source" and parents:
        errors.append("source nodes must not declare parents")
    if scope is Scope.CROSS_ASSET and not universe_id:
        errors.append("cross_asset scope requires universe_id")
    if window is not None and window < 1:
        errors.append("window must be >= 1 when given")
    return errors


class FeatureNode(_AuditBaseModel):
    """One node of the declarative feature DAG. Schema: asoffence.features/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    feature_id: str = Field(min_length=1)
    kind: Literal["feature", "source"] = "feature"
    op: str | None = None
    parents: list[str] = Field(default_factory=list)
    scope: Scope = Scope.SAME_ASSET
    window: StrictInt | None = None
    universe_id: str | None = None

    @model_validator(mode="after")
    def _op_and_scope_consistent(self) -> FeatureNode:
        errors = feature_node_invariant_errors(
            kind=self.kind,
            op=self.op,
            parents=self.parents,
            scope=self.scope,
            universe_id=self.universe_id,
            window=self.window,
        )
        if errors:
            raise ValueError(errors[0])
        return self


class FeatureManifest(_AuditBaseModel):
    """Declarative feature DAG. Schema: asoffence.features/1."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, validate_assignment=True)

    schema_: Literal["asoffence.features/1"] = Field(
        default=FEATURES_SCHEMA, alias="schema"
    )
    nodes: list[FeatureNode] = Field(default_factory=list)


class LineageRow(_AuditBaseModel):
    """One actual-lineage edge. Schema: asoffence.lineage/1.

    ``source_node_id`` (FIX-R2, additive optional column) binds the row to
    one concrete DAG source node. It is required whenever two reachable
    source nodes provide the record's field (e.g. ``vendor_a.eps`` and
    ``vendor_b.eps``): without it the row cannot prove which dependency
    branch it covers and the audit reports LINEAGE_SOURCE_UNRESOLVED
    instead of guessing. When exactly one reachable source node provides
    the field, the binding is inferred and the column may be omitted.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    feature_id: str = Field(min_length=1)
    source_record_id: str = Field(min_length=1)
    consumer_asset_id: str = Field(min_length=1)
    dependency_role: str = Field(min_length=1)
    source_node_id: str | None = Field(default=None, min_length=1)


class AgentAccess(_AuditBaseModel):
    """One agent tool call. Schema: asoffence.agent-access/1."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    decision_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    requested_at: PreciseDatetime
    returned_at: PreciseDatetime
    requested_window_start: PreciseDatetime | None = None
    requested_window_end: PreciseDatetime | None = None
    record_ids: list[str] = Field(default_factory=list)

    @field_validator(
        "requested_at", "returned_at", "requested_window_start", "requested_window_end"
    )
    @classmethod
    def _tz_aware(cls, v: datetime | None) -> datetime | None:
        return _require_tz(v, "timestamp")

    @model_validator(mode="after")
    def _window_consistent(self) -> AgentAccess:
        # FIX-T013 F-05: a requested window whose start is after its end is
        # nonsense input; reject it at the boundary instead of auditing
        # against a window that can never be satisfied.
        if (
            self.requested_window_start is not None
            and self.requested_window_end is not None
            and self.requested_window_start > self.requested_window_end
        ):
            raise ValueError(
                "requested_window_start must be <= requested_window_end"
            )
        # FIX-R2 review round 4, P1-05: a response cannot precede its
        # request. Contradictory chronology is rejected at the boundary
        # instead of certifying a decision CLEAN.
        if self.requested_at > self.returned_at:
            raise ValueError(
                "requested_at must be <= returned_at "
                "(impossible agent chronology)"
            )
        return self


class Bundle(_AuditBaseModel):
    """A complete audit input bundle."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    facts: list[FactRecord] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    manifest: FeatureManifest = Field(default_factory=FeatureManifest)
    lineage: list[LineageRow] = Field(default_factory=list)
    agent_accesses: list[AgentAccess] = Field(default_factory=list)
    universe_members: dict[str, list[str]] = Field(default_factory=dict)



def _is_id(value: object) -> bool:
    return type(value) is str and len(value) >= 1


def _is_utc_instant(value: object) -> bool:
    # Model validators store plain UTC datetimes; anything else (a
    # ZoneInfo fold, a datetime subclass) must be rebuilt so instant
    # comparisons never see wall-clock semantics.
    return type(value) is datetime and value.tzinfo is UTC


def fact_field_types_ok(fact: FactRecord) -> bool:
    """Runtime field-type contract for a FactRecord instance.

    Tolerates deleted attributes: a malformed instance reports
    False instead of raising.
    """
    try:
        return (
            isinstance(fact.availability_basis, AvailabilityBasis)
            and isinstance(fact.event_time_kind, EventTimeKind)
            and type(fact.value) in (str, int, float, bool)
            and (type(fact.value) is not float or math.isfinite(fact.value))
            and (type(fact.record_id) is str and fact.record_id != "")
            and (type(fact.asset_id) is str and fact.asset_id != "")
            and (type(fact.field) is str and fact.field != "")
            and (type(fact.source_id) is str and fact.source_id != "")
            and (type(fact.revision_id) is str and fact.revision_id != "")
            and (fact.event_time is None or _is_utc_instant(fact.event_time))
            and (fact.available_at is None or _is_utc_instant(fact.available_at))
            and (fact.ingested_at is None or _is_utc_instant(fact.ingested_at))
            and (fact.period_start is None or type(fact.period_start) is date)
            and (fact.period_end is None or type(fact.period_end) is date)
            and (
                fact.supersedes_id is None
                or (type(fact.supersedes_id) is str and fact.supersedes_id != "")
            )
            and (fact.unit is None or type(fact.unit) is str)
            and (fact.currency is None or type(fact.currency) is str)
        )
    except AttributeError:
        return False


def decision_field_types_ok(decision: Decision) -> bool:
    try:
        return (
            isinstance(decision.visibility_mode, VisibilityMode)
            and isinstance(decision.cutoff_policy, CutoffPolicy)
            and _is_utc_instant(decision.decision_time)
            and (type(decision.decision_id) is str and decision.decision_id != "")
            and (type(decision.asset_id) is str and decision.asset_id != "")
            and (decision.universe_id is None or type(decision.universe_id) is str)
        )
    except AttributeError:
        return False


def lineage_field_types_ok(row: LineageRow) -> bool:
    try:
        return (
            (type(row.decision_id) is str and row.decision_id != "")
            and (type(row.feature_id) is str and row.feature_id != "")
            and (type(row.source_record_id) is str and row.source_record_id != "")
            and (type(row.consumer_asset_id) is str and row.consumer_asset_id != "")
            and (type(row.dependency_role) is str and row.dependency_role != "")
            and (
                row.source_node_id is None
                or (type(row.source_node_id) is str and row.source_node_id != "")
            )
        )
    except AttributeError:
        return False


def feature_node_field_types_ok(node: FeatureNode) -> bool:
    try:
        return (
            (type(node.feature_id) is str and node.feature_id != "")
            and node.kind in ("feature", "source")
            and (node.op is None or type(node.op) is str)
            and type(node.parents) is list
            and all(type(parent) is str for parent in node.parents)
            and isinstance(node.scope, Scope)
            and (node.window is None or type(node.window) is int)
            and (node.universe_id is None or type(node.universe_id) is str)
        )
    except AttributeError:
        return False


def agent_access_field_types_ok(access: AgentAccess) -> bool:
    try:
        return (
            (type(access.decision_id) is str and access.decision_id != "")
            and (type(access.agent_id) is str and access.agent_id != "")
            and (type(access.tool_name) is str and access.tool_name != "")
            and (type(access.source_id) is str and access.source_id != "")
            and _is_utc_instant(access.requested_at)
            and _is_utc_instant(access.returned_at)
            and (
                access.requested_window_start is None
                or _is_utc_instant(access.requested_window_start)
            )
            and (
                access.requested_window_end is None
                or _is_utc_instant(access.requested_window_end)
            )
            and type(access.record_ids) is list
            and all(type(r) is str for r in access.record_ids)
        )
    except AttributeError:
        return False

__all__ = [
    "RECORDS_SCHEMA",
    "DECISIONS_SCHEMA",
    "FEATURES_SCHEMA",
    "LINEAGE_SCHEMA",
    "AGENT_ACCESS_SCHEMA",
    "REPORT_SCHEMA",
    "SUPPORTED_OPS",
    "AvailabilityBasis",
    "EventTimeKind",
    "VisibilityMode",
    "CutoffPolicy",
    "Scope",
    "FactRecord",
    "Decision",
    "FeatureNode",
    "FeatureManifest",
    "LineageRow",
    "AgentAccess",
    "Bundle",
]
