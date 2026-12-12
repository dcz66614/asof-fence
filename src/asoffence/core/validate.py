"""Cross-reference validation for an audit bundle (fail-closed).

Pydantic models (``models.py``) enforce per-record shape; this module enforces
bundle-level referential integrity:

- duplicate ``record_id`` / ``decision_id`` / ``feature_id`` are rejected;
- every lineage row must reference an existing decision, feature and record;
- every manifest parent must reference an existing node;
- every ``supersedes_id`` must reference an existing record;
- agent accesses must reference existing decisions;
- ``cross_asset`` nodes must name a universe (also enforced per-node).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import get_origin

from pydantic import BaseModel, TypeAdapter
from pydantic_core import PydanticUndefined

from asoffence.core.models import (
    FEATURES_SCHEMA,
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
    agent_access_field_types_ok,
    decision_field_types_ok,
    fact_field_types_ok,
    fact_invariant_errors,
    feature_node_field_types_ok,
    feature_node_invariant_errors,
    lineage_field_types_ok,
)

_UNIVERSE_MEMBERS_ADAPTER = TypeAdapter(dict[str, list[str]])


def _base_input(item: BaseModel, model: type[BaseModel]) -> dict:
    """Field values read from live attributes, never from serialization.

    A subclass may declare ``Field(..., exclude=True)``; reconstructing
    from ``model_dump()`` would then silently drop that evidence and
    substitute defaults (FIX-R2 review round 9, P1-01).
    """
    missing = [name for name in model.model_fields if name not in item.__dict__]
    if missing:
        raise ValueError(
            f"{model.__name__} instance is missing declared attribute(s): "
            f"{missing}"
        )
    undefined = [
        name
        for name in model.model_fields
        if item.__dict__[name] is PydanticUndefined
    ]
    if undefined:
        raise ValueError(
            f"{model.__name__} instance carries undefined value(s) for: "
            f"{undefined}"
        )
    return {name: item.__dict__[name] for name in model.model_fields}


def _rebuild[ModelT: BaseModel](item: object, model: type[ModelT]) -> ModelT:
    if type(item) is dict:
        data = dict(item)
        if any(v is PydanticUndefined for v in data.values()):
            raise ValueError(
                f"{model.__name__} data carries an undefined sentinel value"
            )
    elif isinstance(item, model):
        data = _base_input(item, model)
    elif isinstance(item, BaseModel):
        raise ValueError(
            f"bundle collection element must be a {model.__name__}; "
            f"got {type(item).__name__}"
        )
    else:
        raise ValueError(
            f"bundle collection element must be a {model.__name__} or object; "
            f"got {type(item).__name__}"
        )
    # List-typed fields must hold concrete built-in lists: iterators
    # are consumed by the first audit, and list subclasses may
    # override iteration to drop stored elements. String values are
    # normalized to plain str so subclass equality/hashing cannot
    # reach identifier lookups.
    for name, field_info in model.model_fields.items():
        if name not in data:
            continue
        if get_origin(field_info.annotation) is list:
            if type(data[name]) is not list:
                raise ValueError(f"{model.__name__}.{name} must be a list")
            data[name] = [
                str.__str__(element) if isinstance(element, str) else element
                for element in data[name]
            ]
        elif isinstance(data[name], str) and type(data[name]) is not str:
            # str.__str__ reads the stored spelling without invoking
            # overridden __str__/__iter__ that could rewrite it.
            data[name] = str.__str__(data[name])
    return model.model_validate(data)


def _normalize[ModelT: BaseModel](
    items: object, model: type[ModelT], types_ok: Callable[[ModelT], bool]
) -> list:
    if type(items) is not list:
        raise ValueError(
            f"bundle collection must be a list; got {type(items).__name__}"
        )
    """Rebuild any item that is not a well-typed exact ``model`` instance.

    A subclass may relax a field type (e.g. ``visibility_mode: str``)
    and preserve values the base model would coerce or reject, and
    ``model_copy(update=...)`` can place wrong-typed values on an
    exact-type instance; both silently change audit semantics
    (FIX-R2 review rounds 8-9). Exact instances whose runtime field
    types check out pass through untouched (the fast path for large
    bundles); anything else is rebuilt through the base model from
    its live attributes.
    """
    return [
        item
        if type(item) is model and types_ok(item)
        else _rebuild(item, model)
        for item in items
    ]


def _reject_nonconcrete_containers(value: object, _depth: int = 0) -> None:
    """Reject iterators/tuples/other non-concrete containers in raw data.

    Pydantic would happily consume a one-shot iterator during
    reconstruction, making repeated audits disagree (FIX-R2 review
    round 22, P2-03). Concrete JSON-like values and model instances
    pass; everything else raises.
    """
    if _depth > 32:
        raise ValueError("bundle data nested too deeply")
    if value is None or type(value) in (str, int, float, bool):
        return
    if isinstance(value, Enum):
        return
    if isinstance(value, (datetime, date)):
        return
    if isinstance(value, BaseModel):
        for field_name in type(value).model_fields:
            if field_name not in value.__dict__:
                raise ValueError(
                    f"{type(value).__name__} instance is missing declared "
                    f"attribute {field_name!r}"
                )
            if value.__dict__[field_name] is PydanticUndefined:
                raise ValueError(
                    f"{type(value).__name__} instance carries an undefined "
                    f"value for {field_name!r}"
                )
        for field_value in value.__dict__.values():
            _reject_nonconcrete_containers(field_value, _depth + 1)
        return
    if type(value) is dict:
        for item in value.values():
            _reject_nonconcrete_containers(item, _depth + 1)
        return
    if type(value) is list:
        for item in value:
            _reject_nonconcrete_containers(item, _depth + 1)
        return
    raise ValueError(
        f"bundle data contains a non-concrete container: {type(value).__name__}"
    )


def normalize_bundle(bundle: Bundle) -> Bundle:
    """Re-run model validation on the mutable parts of the bundle.

    In-place collection mutation (``node.parents.append(...)``) and
    Pydantic's retention of a value rejected by a model validator can
    leave a live model in a state its validators would refuse
    (FIX-R2 review round 7, P1-01/P1-02). The audit boundary therefore
    revalidates the manifest, the agent accesses and the universe
    mapping from serialized copies (all carry cross-field/collection
    invariants and stay small), and normalizes any subclass instances
    in the fact/decision/lineage collections to their base models.
    Exact base-model instances pass through — revalidating 100k
    records would dominate audit time — and their cross-field
    invariants and references are re-checked in ``validate_bundle``
    through the shared invariant definitions; field-level assignment
    failures retain the previous valid value, so no other invalid
    state is reachable through the public API.
    """
    if not isinstance(bundle, Bundle):
        raise ValueError(
            f"bundle must be a Bundle; got {type(bundle).__name__}"
        )
    missing_fields = [
        name for name in Bundle.model_fields if name not in bundle.__dict__
    ]
    if missing_fields:
        raise ValueError(
            f"bundle is missing declared field(s): {missing_fields}"
        )
    if type(bundle) is not Bundle:
        bundle_data = _base_input(bundle, Bundle)
        _reject_nonconcrete_containers(bundle_data)
        for name in ("facts", "decisions", "lineage", "agent_accesses"):
            if type(bundle_data[name]) is not list:
                raise ValueError(f"bundle.{name} must be a list")
        bundle = Bundle.model_validate(bundle_data)
    manifest_obj = getattr(bundle, "manifest", None)
    if type(manifest_obj) is dict:
        manifest_data = dict(manifest_obj)
        nodes = manifest_data.get("nodes", [])
        if type(nodes) is not list:
            raise ValueError("manifest.nodes must be a list")
        manifest_data["nodes"] = [_rebuild(node, FeatureNode) for node in nodes]
        manifest = FeatureManifest.model_validate(manifest_data)
    elif isinstance(manifest_obj, BaseModel):
        manifest_input = _base_input(manifest_obj, FeatureManifest)
        nodes = manifest_input["nodes"]
        if type(nodes) is not list:
            raise ValueError("manifest.nodes must be a list")
        manifest_input["nodes"] = [_rebuild(node, FeatureNode) for node in nodes]
        manifest = FeatureManifest.model_validate(manifest_input)
    else:
        raise ValueError("bundle.manifest must be a feature manifest")
    if type(getattr(bundle, "agent_accesses", None)) is not list:
        raise ValueError("bundle.agent_accesses must be a list")
    accesses = [_rebuild(access, AgentAccess) for access in bundle.agent_accesses]
    if type(bundle.universe_members) is not dict or any(
        type(uid) is not str
        or type(members) is not list
        or not all(type(member) is str for member in members)
        for uid, members in bundle.universe_members.items()
    ):
        raise ValueError(
            "bundle.universe_members must map universe ids to lists of strings"
        )
    universe_members = _UNIVERSE_MEMBERS_ADAPTER.validate_python(
        bundle.universe_members
    )
    # Construct independently of the original instance metadata: a
    # damaged __pydantic_fields_set__ must not break normalization.
    return Bundle.model_validate(
        {
            "manifest": manifest,
            "agent_accesses": accesses,
            "universe_members": universe_members,
            "facts": _normalize(bundle.facts, FactRecord, fact_field_types_ok),
            "decisions": _normalize(
                bundle.decisions, Decision, decision_field_types_ok
            ),
            "lineage": _normalize(bundle.lineage, LineageRow, lineage_field_types_ok),
        }
    )



@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def raise_if_invalid(self) -> None:
        if not self.is_valid:
            raise ValueError("bundle validation failed: " + "; ".join(self.errors))


def validate_bundle(bundle: Bundle) -> ValidationResult:
    """Validate referential integrity of a bundle. Never raises for bad data."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(bundle, Bundle):
        return ValidationResult(
            is_valid=False,
            errors=[f"bundle must be a Bundle; got {type(bundle).__name__}"],
            warnings=warnings,
        )
    missing_fields = [
        name for name in Bundle.model_fields if name not in bundle.__dict__
    ]
    if missing_fields:
        return ValidationResult(
            is_valid=False,
            errors=[f"bundle is missing declared field(s): {missing_fields}"],
            warnings=warnings,
        )

    # Field-type guards first (FIX-R2 review round 19, P2-03): copied
    # model instances can carry wrong-typed fields; report them as
    # validation errors instead of raising AttributeError/TypeError.
    for name in ("facts", "decisions", "lineage", "agent_accesses"):
        if type(getattr(bundle, name)) is not list:
            errors.append(f"bundle.{name} must be a list")
    if errors:
        return ValidationResult(is_valid=False, errors=errors, warnings=warnings)
    if not isinstance(bundle.manifest, FeatureManifest) or type(
        getattr(bundle.manifest, "nodes", None)
    ) is not list:
        errors.append("bundle.manifest must be a feature manifest")
        return ValidationResult(is_valid=False, errors=errors, warnings=warnings)
    if getattr(bundle.manifest, "schema_", None) != FEATURES_SCHEMA:
        errors.append(
            f"manifest schema must be {FEATURES_SCHEMA!r}; "
            f"got {getattr(bundle.manifest, 'schema_', None)!r}"
        )
    if type(bundle.universe_members) is not dict or any(
        type(uid) is not str
        or type(members) is not list
        or not all(type(m) is str for m in members)
        for uid, members in bundle.universe_members.items()
    ):
        errors.append(
            "bundle.universe_members must map universe ids to lists of strings"
        )

    # Only type-sane items participate in reference checks below;
    # malformed items are reported and excluded so no hashing,
    # iteration or comparison ever touches a wrong-typed value.
    sane_facts: list[FactRecord] = []
    for index, fact in enumerate(bundle.facts):
        if not isinstance(fact, FactRecord) or not fact_field_types_ok(fact):
            errors.append(f"fact at index {index} has invalid field types")
        else:
            sane_facts.append(fact)
    sane_decisions: list[Decision] = []
    for index, decision in enumerate(bundle.decisions):
        if not isinstance(decision, Decision) or not decision_field_types_ok(decision):
            errors.append(f"decision at index {index} has invalid field types")
        else:
            sane_decisions.append(decision)
    sane_rows: list[LineageRow] = []
    for index, row in enumerate(bundle.lineage):
        if not isinstance(row, LineageRow) or not lineage_field_types_ok(row):
            errors.append(f"lineage row at index {index} has invalid field types")
        else:
            sane_rows.append(row)
    sane_accesses: list[AgentAccess] = []
    for index, access in enumerate(bundle.agent_accesses):
        if not isinstance(access, AgentAccess) or not agent_access_field_types_ok(
            access
        ):
            errors.append(f"agent access at index {index} has invalid field types")
        else:
            sane_accesses.append(access)
            if access.requested_at > access.returned_at:
                errors.append(
                    "agent access requested_at must be <= returned_at "
                    "(impossible agent chronology)"
                )
            if (
                access.requested_window_start is not None
                and access.requested_window_end is not None
                and access.requested_window_start > access.requested_window_end
            ):
                errors.append(
                    "agent access requested_window_start must be "
                    "<= requested_window_end"
                )
    sane_nodes: list[FeatureNode] = []
    for index, node in enumerate(bundle.manifest.nodes):
        if not isinstance(node, FeatureNode) or not feature_node_field_types_ok(node):
            errors.append(f"feature node at index {index} has invalid field types")
            continue
        sane_nodes.append(node)
        for message in feature_node_invariant_errors(
            kind=node.kind,
            op=node.op,
            parents=node.parents,
            scope=node.scope,
            universe_id=node.universe_id,
            window=node.window,
        ):
            errors.append(f"feature {node.feature_id!r}: {message}")

    record_ids = [f.record_id for f in sane_facts]
    dup_records = sorted(r for r, c in Counter(record_ids).items() if c > 1)
    if dup_records:
        errors.append(f"duplicate record_id(s): {dup_records}")

    decision_ids = [d.decision_id for d in sane_decisions]
    dup_decisions = sorted(d for d, c in Counter(decision_ids).items() if c > 1)
    if dup_decisions:
        errors.append(f"duplicate decision_id(s): {dup_decisions}")

    node_ids = [n.feature_id for n in sane_nodes]
    dup_nodes = sorted(n for n, c in Counter(node_ids).items() if c > 1)
    if dup_nodes:
        errors.append(f"duplicate feature_id(s): {dup_nodes}")

    record_set = set(record_ids)
    decision_set = set(decision_ids)
    node_set = set(node_ids)

    for node in sane_nodes:
        for parent in node.parents:
            if parent not in node_set:
                errors.append(
                    f"feature {node.feature_id!r} references unknown parent {parent!r}"
                )

    for fact in sane_facts:
        # Fact cross-field invariants via the shared definition
        # (FIX-R2 review rounds 7-8): a model-validator failure during
        # assignment retains the rejected value, so the audit boundary
        # re-checks them with the same function construction uses.
        for message in fact_invariant_errors(
            availability_basis=fact.availability_basis,
            available_at=fact.available_at,
            event_time_kind=fact.event_time_kind,
            event_time=fact.event_time,
            period_start=fact.period_start,
            period_end=fact.period_end,
        ):
            errors.append(f"record {fact.record_id!r}: {message}")
        if fact.supersedes_id is not None and fact.supersedes_id not in record_set:
            errors.append(
                f"record {fact.record_id!r} supersedes unknown record {fact.supersedes_id!r}"
            )
        if fact.supersedes_id == fact.record_id:
            errors.append(f"record {fact.record_id!r} supersedes itself")

    # Supersession cycles (FIX-R2 review round 6, P2-02): revision
    # chains must be acyclic — a cycle is inconsistent revision
    # metadata even when no single record supersedes itself.
    supersedes_of = {
        f.record_id: f.supersedes_id for f in sane_facts if f.supersedes_id
    }
    # Iterative chain walk (FIX-R2 review round 7, P1-03): a recursive
    # detector crashed with RecursionError on valid chains longer than
    # the interpreter stack. Each chain is followed with an explicit
    # path set; nodes on completed chains are memoised.
    completed: set[str] = set()
    for start in supersedes_of:
        if start in completed:
            continue
        path: set[str] = set()
        cur: str | None = start
        while cur is not None and cur in supersedes_of and cur not in completed:
            if cur in path:
                errors.append(
                    f"supersession cycle detected involving record {start!r}"
                )
                path = set()
                break
            path.add(cur)
            cur = supersedes_of[cur]
        completed |= path

    feature_set = {n.feature_id for n in sane_nodes if n.kind == "feature"}

    for row in sane_rows:
        if row.decision_id not in decision_set:
            errors.append(
                f"lineage row references unknown decision {row.decision_id!r}"
            )
        if row.feature_id not in node_set:
            errors.append(f"lineage row references unknown feature {row.feature_id!r}")
        elif row.feature_id not in feature_set:
            # FIX-R2 review P1-02: lineage endpoints are consuming
            # features; a source node cannot consume lineage. Without
            # this, a zero-feature manifest plus a source row would
            # audit vacuously.
            errors.append(
                f"lineage row references source node {row.feature_id!r}, not a feature"
            )
        if row.source_record_id not in record_set:
            errors.append(
                f"lineage row references unknown record {row.source_record_id!r}"
            )

    for access in sane_accesses:
        if access.decision_id not in decision_set:
            errors.append(
                f"agent access references unknown decision {access.decision_id!r}"
            )
        if not access.record_ids:
            warnings.append(
                f"agent access {access.agent_id}/{access.tool_name} for "
                f"{access.decision_id} has no record_ids (LINEAGE_INCOMPLETE)"
            )
        for rid in access.record_ids:
            if rid not in record_set:
                errors.append(f"agent access references unknown record {rid!r}")

    # PROXY timestamps are usable but must be flagged in every report.
    proxy_count = sum(
        1 for f in sane_facts if f.availability_basis is AvailabilityBasis.PROXY
    )
    if proxy_count:
        warnings.append(f"{proxy_count} fact(s) use PROXY availability timestamps")
    unknown_count = sum(
        1 for f in sane_facts if f.availability_basis is AvailabilityBasis.UNKNOWN
    )
    if unknown_count:
        warnings.append(f"{unknown_count} fact(s) have UNKNOWN availability")

    if not bundle.decisions:
        # An audit of zero decisions must never affirm CLEAN
        # (FIX-R2 review round 11, P1-02).
        errors.append("bundle contains no decisions to audit")

    if not bundle.lineage and bundle.decisions:
        warnings.append(
            "no actual lineage supplied: audit can only produce REPLAY_ONLY, never CLEAN"
        )

    return ValidationResult(is_valid=not errors, errors=errors, warnings=warnings)


__all__ = ["ValidationResult", "validate_bundle"]
