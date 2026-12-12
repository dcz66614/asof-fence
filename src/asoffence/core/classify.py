"""Violation classification + BFS witness (T006).

Implements the frozen precedence from ``tests/oracle/cases.py`` independently
of the oracle (different code, same contract; parity is tested in T011):

  per lineage row: missing references > asset isolation (deterministic; a
  LEAK-class asset finding is terminal) > unknown availability > future
  event-time checks > late revision > late availability. Schedules are
  checked by availability.
  per decision with lineage: check each feature and its reachable source
  NODES for coverage (FIX-R2: per node, never per field name).
  per agent access: AGENT_WINDOW_MISMATCH, else LINEAGE_INCOMPLETE reason.

FIX-T013 additions (independent review, 2026-12-10):
  per lineage row, an additive INDETERMINATE finding that does not replace the
  row's own classification (a late record stays LEAK while the missing
  evidence is disclosed):
    - LINEAGE_FIELD_UNRESOLVED: the row's field has no DAG source node
      reachable from the feature, so no real witness path exists.
  per agent access: returned records are checked against the EFFECTIVE
  availability time (max(available_at, ingested_at) in OBSERVED mode) at
  the moment the agent returned them; an UNKNOWN-basis (or otherwise
  undeterminable) returned record is an INDETERMINATE reason, never CLEAN.

FIX-R2 additions (GPT final review R2, 2026-12-12):
  - P1-R2-01: every lineage row is bound to one concrete source node
    (explicit ``source_node_id``, or the unique reachable source providing
    the record's field). A row that cannot be bound — ambiguous field with
    no ``source_node_id``, or an invalid explicit binding — is
    LINEAGE_SOURCE_UNRESOLVED (INDETERMINATE, additive) and covers no
    branch. Branch coverage counts bound source nodes; the witness BFS
    targets the bound node, so a record can never be attributed to a
    same-field sibling node.
  - P2-R2-01: asset-isolation findings need no timing, so they are
    reported even when availability is UNKNOWN (or undeterminable in
    OBSERVED mode); only the temporal checks stay gated on a determinable
    effective time. An established CROSS_ENTITY is never hidden by
    UNKNOWN_AVAILABILITY.

Status aggregation per decision: any LEAK-class finding -> LEAK; else any
INDETERMINATE reason -> INDETERMINATE; else no lineage rows -> REPLAY_ONLY;
else CLEAN. INDETERMINATE_CLASSES lists findings that contribute uncertainty
to the decision verdict.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from asoffence.core.graph import FeatureGraph, build_feature_graph
from asoffence.core.models import (
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    CutoffPolicy,
    Decision,
    EventTimeKind,
    FactRecord,
    LineageRow,
)
from asoffence.core.validate import normalize_bundle, validate_bundle
from asoffence.core.visibility import effective_available_at, is_eligible
from asoffence.core.witness import find_minimal_witness

LEAK_CLASSES = frozenset(
    {
        "AVAILABILITY_AFTER_CUTOFF",
        "FUTURE_EVENT",
        "CROSS_ENTITY",
        "LATE_REVISION",
        "AGENT_WINDOW_MISMATCH",
    }
)
INDETERMINATE_CLASSES = frozenset(
    {
        "UNKNOWN_AVAILABILITY",
        "MISSING_LINEAGE",
        "UNIVERSE_MISMATCH",
        "UNIVERSE_MEMBERSHIP_UNVERIFIED",
        "LINEAGE_FIELD_UNRESOLVED",
        "LINEAGE_SOURCE_UNRESOLVED",
        "EVENT_TIME_KIND_UNKNOWN",
    }
)


@dataclass
class Finding:
    violation_class: str
    record_id: str | None
    feature_id: str | None
    witness_path: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class DecisionResult:
    decision_id: str
    status: str  # LEAK | CLEAN | INDETERMINATE | REPLAY_ONLY
    findings: list[Finding] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    visible_record_count: int = 0


def _resolve_source_binding(
    graph: FeatureGraph, feature_id: str, fact: FactRecord, source_node_id: str | None
) -> tuple[str | None, str | None, str]:
    """Bind a lineage row to one concrete DAG source node (FIX-R2 P1-R2-01).

    Returns ``(bound_node_id, problem_class, detail)``. Exactly one of
    ``bound_node_id`` / ``problem_class`` is set:

    - bound: the explicit ``source_node_id`` names a reachable source node
      providing the record's field, or the field has exactly one reachable
      source node and the binding is inferred.
    - LINEAGE_FIELD_UNRESOLVED: no reachable source node provides the field.
    - LINEAGE_SOURCE_UNRESOLVED: source nodes provide the field but the row
      does not identify a unique one (ambiguous without ``source_node_id``,
      or the explicit binding is invalid). The row covers no branch.
    """
    candidates = graph.source_nodes_for_field(feature_id, fact.field)
    # An explicit binding is judged first (FIX-R2 review P2-01): a supplied
    # source_node_id that is invalid is LINEAGE_SOURCE_UNRESOLVED even when
    # the field also has no reachable source on this feature — the binding
    # assertion is the more specific defect.
    if source_node_id is not None:
        if source_node_id in candidates:
            return source_node_id, None, ""
        node = graph.nodes.get(source_node_id)
        if node is None:
            detail = (
                f"source_node_id {source_node_id!r} does not exist "
                "in the feature manifest"
            )
        elif node.get("kind") != "source":
            detail = f"source_node_id {source_node_id!r} is not a source node"
        elif graph.source_fields()[source_node_id] != fact.field:
            detail = (
                f"source_node_id {source_node_id!r} provides field "
                f"{graph.source_fields()[source_node_id]!r}, not the "
                f"record's field {fact.field!r}"
            )
        else:
            detail = (
                f"source_node_id {source_node_id!r} is not reachable "
                f"from feature {feature_id!r}"
            )
        return None, "LINEAGE_SOURCE_UNRESOLVED", detail
    if not candidates:
        return (
            None,
            "LINEAGE_FIELD_UNRESOLVED",
            "lineage field has no DAG source node reachable from the feature",
        )
    if len(candidates) == 1:
        return candidates[0], None, ""
    return (
        None,
        "LINEAGE_SOURCE_UNRESOLVED",
        (
            f"lineage row does not identify a unique source node for field "
            f"{fact.field!r} (reachable sources: {', '.join(candidates)}); "
            "supply source_node_id"
        ),
    )


def _resolve_row_bindings(
    graph: FeatureGraph, rows: list[LineageRow], facts: dict[str, FactRecord]
) -> list[tuple[str | None, str | None, str]]:
    """Resolve every row's binding for one decision, demoting contradictions.

    A record enters a decision's pipeline through exactly one source node.
    If two rows of the same decision bind one record to different nodes,
    at least one assertion is false and the auditor cannot tell which —
    every row for that record becomes LINEAGE_SOURCE_UNRESOLVED and covers
    no branch (FIX-R2 review P1-01). Rows whose record or feature is
    missing get a placeholder binding; ``_classify_row`` reports those as
    MISSING_LINEAGE before consulting the binding.
    """
    resolved: list[tuple[str | None, str | None, str]] = []
    nodes_by_record: dict[str, set[str]] = {}
    for row in rows:
        fact = facts.get(row.source_record_id)
        if fact is None or row.feature_id not in graph.nodes:
            resolved.append((None, None, ""))
            continue
        binding = _resolve_source_binding(
            graph, row.feature_id, fact, row.source_node_id
        )
        resolved.append(binding)
        if binding[0] is not None:
            nodes_by_record.setdefault(row.source_record_id, set()).add(binding[0])
    conflicted = {rid for rid, ns in nodes_by_record.items() if len(ns) > 1}
    if not conflicted:
        return resolved
    demoted: list[tuple[str | None, str | None, str]] = []
    for row, binding in zip(rows, resolved, strict=True):
        # Demote every resolved row for a conflicted record — including
        # rows that were already unresolved on their own (FIX-R2 review
        # round 2, P2-01): the contradiction is the governing defect.
        # Placeholder bindings (missing record/feature) stay untouched so
        # MISSING_LINEAGE keeps precedence.
        if row.source_record_id in conflicted and binding != (None, None, ""):
            ns = ", ".join(sorted(nodes_by_record[row.source_record_id]))
            demoted.append(
                (
                    None,
                    "LINEAGE_SOURCE_UNRESOLVED",
                    f"record is bound to multiple source nodes ({ns}) "
                    "within this decision; contradictory lineage",
                )
            )
        else:
            demoted.append(binding)
    return demoted


def _asset_isolation_findings(
    bundle: Bundle,
    node: dict,
    decision: Decision,
    row: LineageRow,
    fact: FactRecord,
    witness: list[str],
) -> tuple[list[Finding], bool]:
    """Deterministic asset-isolation checks; needs no timing evidence.

    Returns ``(findings, terminal)``. ``terminal`` is True when a LEAK-class
    asset finding fired (consumer mismatch, same_asset source mismatch, or
    a source outside the declared universe member list): the precedence
    chain stops there because the row provably consumed another asset's
    data. Universe-uncertainty findings (UNIVERSE_MISMATCH,
    UNIVERSE_MEMBERSHIP_UNVERIFIED) are additive — they disclose missing
    membership evidence without suppressing confirmed temporal leaks
    (FIX-R1 review P1-01).

    FIX-R2 P2-R2-01: these checks run even when availability is UNKNOWN,
    so an established CROSS_ENTITY is never hidden by missing timing
    evidence.
    """
    findings: list[Finding] = []
    if row.consumer_asset_id != decision.asset_id:
        findings.append(
            Finding(
                violation_class="CROSS_ENTITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="lineage consumer asset differs from the decision asset",
            )
        )
        return findings, True
    scope = node.get("scope", "same_asset")
    if scope == "same_asset" and fact.asset_id != decision.asset_id:
        findings.append(
            Finding(
                violation_class="CROSS_ENTITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="same_asset feature consumed a record from another asset",
            )
        )
        return findings, True
    if scope == "cross_asset":
        feature_universe = node.get("universe_id")
        decision_universe = decision.universe_id
        if (
            feature_universe is not None
            and decision_universe is not None
            and feature_universe != decision_universe
        ):
            findings.append(
                Finding(
                    violation_class="UNIVERSE_MISMATCH",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="cross_asset feature universe differs from the decision universe",
                )
            )
        members = (
            bundle.universe_members.get(feature_universe) if feature_universe is not None else None
        )
        if members is None:
            findings.append(
                Finding(
                    violation_class="UNIVERSE_MEMBERSHIP_UNVERIFIED",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail=(
                        "no member list declared for the feature universe, membership unverified"
                    ),
                )
            )
        elif fact.asset_id not in members:
            findings.append(
                Finding(
                    violation_class="CROSS_ENTITY",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="source asset is not a declared member of the feature universe",
                )
            )
            return findings, True
    return findings, False


def _classify_row(
    bundle: Bundle,
    graph: FeatureGraph,
    decision: Decision,
    row: LineageRow,
    facts: dict[str, FactRecord],
    witness_cache: dict[tuple[str, str], list[str]],
    binding: tuple[str | None, str | None, str],
) -> list[Finding]:
    """Classify one lineage row. Returns the row's findings (possibly empty).

    At most one finding comes from the frozen precedence chain's temporal
    tail (future event > late revision > late availability); the additive
    INDETERMINATE findings (binding problems, universe uncertainty,
    UNKNOWN availability, EVENT_TIME_KIND_UNKNOWN) are appended alongside
    so missing evidence is disclosed instead of silently absorbed — a late
    record stays LEAK while the gap is named.
    """
    fact = facts.get(row.source_record_id)
    if fact is None:
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a record that does not exist",
            )
        ]
    node = graph.nodes.get(row.feature_id)
    if node is None:
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a feature that does not exist",
            )
        ]
    if node.get("kind") != "feature":
        # FIX-R2 review P1-02: lineage endpoints are consuming features. A
        # source node cannot consume lineage; without this check a
        # zero-feature manifest plus a source row audits vacuously CLEAN.
        # (validate_bundle rejects such bundles; this covers direct
        # audit_lineage calls.)
        return [
            Finding(
                violation_class="MISSING_LINEAGE",
                record_id=row.source_record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, row.source_record_id],
                detail="lineage references a source node, not a feature",
            )
        ]
    findings: list[Finding] = []
    # FIX-R2 P1-R2-01: bind the row to a concrete source node (resolved
    # per decision by _resolve_row_bindings, contradictions demoted). The
    # witness BFS targets the bound node; an unbound row gets no
    # fabricated DAG path, only [feature, record] plus the binding finding.
    bound_node, problem_class, problem_detail = binding
    if bound_node is not None:
        cache_key = (row.feature_id, bound_node)
        node_path = witness_cache.get(cache_key)
        if node_path is None:
            # Single source of truth for the witness path is
            # find_minimal_witness (FIX-T013 F-04); the cache stores only
            # its record-independent node prefix.
            node_path = find_minimal_witness(
                graph, row.feature_id, fact.record_id, bound_node
            )[:-1]
            witness_cache[cache_key] = node_path
        witness = node_path + [fact.record_id]
    else:
        witness = [row.feature_id, fact.record_id]
        assert problem_class is not None
        findings.append(
            Finding(
                violation_class=problem_class,
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=[row.feature_id, fact.record_id],
                detail=problem_detail,
            )
        )
    # Asset isolation is deterministic: it runs before (and independently
    # of) the availability checks, so UNKNOWN availability cannot hide an
    # established CROSS_ENTITY (FIX-R2 P2-R2-01).
    asset_findings, asset_terminal = _asset_isolation_findings(
        bundle, node, decision, row, fact, witness
    )
    findings.extend(asset_findings)
    # FIX-R2 review P1-03: UNKNOWN_AVAILABILITY carries the same witness
    # as every other finding on the row — the full DAG path through the
    # bound source node when bound, [feature, record] only when unbound.
    if fact.availability_basis is AvailabilityBasis.UNKNOWN:
        findings.append(
            Finding(
                violation_class="UNKNOWN_AVAILABILITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="availability basis is UNKNOWN",
            )
        )
        return findings
    eff = effective_available_at(fact, decision.visibility_mode)
    if eff is None:
        findings.append(
            Finding(
                violation_class="UNKNOWN_AVAILABILITY",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="OBSERVED mode requires ingested_at",
            )
        )
        return findings
    if asset_terminal:
        return findings
    if (
        fact.event_time_kind is not EventTimeKind.PREANNOUNCED_SCHEDULE
        and fact.event_time is not None
        and fact.event_time > decision.decision_time
    ):
        if fact.event_time_kind is EventTimeKind.UNKNOWN:
            # Additive (FIX-R1 re-review P1-01): kind uncertainty discloses
            # missing evidence but must not suppress an independently
            # established LATE_REVISION / AVAILABILITY_AFTER_CUTOFF below.
            findings.append(
                Finding(
                    violation_class="EVENT_TIME_KIND_UNKNOWN",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="event_time is after the decision time and its kind is undeclared",
                )
            )
        else:
            findings.append(
                Finding(
                    violation_class="FUTURE_EVENT",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="event_time is after the decision time",
                )
            )
            return findings
    if fact.supersedes_id is not None and fact.supersedes_id in facts:
        old = facts[fact.supersedes_id]
        old_eligible = is_eligible(
            old, decision.decision_time, decision.visibility_mode, decision.cutoff_policy
        )
        late = is_eligible(
            fact,
            decision.decision_time,
            decision.visibility_mode,
            decision.cutoff_policy,
        )
        if old_eligible is True and late is False:
            findings.append(
                Finding(
                    violation_class="LATE_REVISION",
                    record_id=fact.record_id,
                    feature_id=row.feature_id,
                    witness_path=witness,
                    detail="revision visible only after the decision time",
                )
            )
            return findings
    # eff is already computed (and non-None) above; compare directly
    # instead of recomputing it inside is_eligible.
    if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
        eligible = eff <= decision.decision_time
    else:
        eligible = eff < decision.decision_time
    if not eligible:
        findings.append(
            Finding(
                violation_class="AVAILABILITY_AFTER_CUTOFF",
                record_id=fact.record_id,
                feature_id=row.feature_id,
                witness_path=witness,
                detail="effective availability is not before the decision time",
            )
        )
        return findings
    return findings


def audit_lineage(
    bundle: Bundle,
    graph: FeatureGraph,
    decision: Decision,
    rows: list[LineageRow] | None = None,
    accesses: list[AgentAccess] | None = None,
    facts: dict[str, FactRecord] | None = None,
    *,
    _trusted: bool = False,
) -> tuple[list[Finding], list[str]]:
    """Audit one decision's lineage + agent accesses.

    Returns (findings, reasons). ``reasons`` records causes of indeterminacy,
    including those without a finding (e.g. LINEAGE_INCOMPLETE agent calls).

    ``rows`` / ``accesses`` / ``facts`` may be pre-built for this decision;
    when omitted they are built here. Callers auditing many decisions
    (``audit_bundle``) MUST pre-group: rebuilding the facts index or filtering
    the full lineage list per decision is O(D x N).

    Direct callers get the same audit-boundary normalization as
    ``audit_bundle``: the bundle is normalized and the decision is
    re-resolved by its canonical id, so wrong-typed copied models and
    custom string equality cannot misattribute evidence (FIX-R2
    review round 19). ``_trusted`` is the internal fast path for
    ``audit_bundle``, whose inputs are already normalized.
    """
    if not _trusted:
        bundle = normalize_bundle(bundle)
        validate_bundle(bundle).raise_if_invalid()
        # The supplied graph may predate manifest changes; rebuild it
        # from the normalized manifest (FIX-R2 review round 20).
        graph = build_feature_graph(bundle.manifest)
        selector = str.__str__(decision.decision_id)
        canonical = next(
            (d for d in bundle.decisions if d.decision_id == selector), None
        )
        if canonical is None:
            raise ValueError(f"unknown decision {decision.decision_id!r}")
        decision = canonical
        rows = None
        accesses = None
        facts = None
    if facts is None:
        facts = {f.record_id: f for f in bundle.facts}
    findings: list[Finding] = []
    reasons: list[str] = []
    witness_cache: dict[tuple[str, str], list[str]] = {}
    if rows is None:
        rows = [r for r in bundle.lineage if r.decision_id == decision.decision_id]
    if accesses is None:
        accesses = [
            a for a in bundle.agent_accesses if a.decision_id == decision.decision_id
        ]
    bindings = _resolve_row_bindings(graph, rows, facts)
    if rows:
        covered = {r.feature_id for r in rows}
        for fid, node in graph.nodes.items():
            if node.get("kind") == "feature" and fid not in covered:
                findings.append(
                    Finding(
                        violation_class="MISSING_LINEAGE",
                        record_id=None,
                        feature_id=fid,
                        witness_path=[fid],
                        detail="feature has no lineage row for this decision",
                    )
                )
                reasons.append(f"MISSING_LINEAGE:{fid}")
        # FIX-R2 P1-R2-01: coverage is per reachable source NODE. A row
        # covers only the branch it binds to; an unbound row (ambiguous or
        # invalid source_node_id, or a contradictory multi-node binding)
        # covers nothing, so same-field sibling nodes can no longer mask
        # a missing branch.
        covered_nodes: dict[str, set[str]] = {}
        for row, binding in zip(rows, bindings, strict=True):
            if binding[0] is not None:
                covered_nodes.setdefault(row.feature_id, set()).add(binding[0])
        reachable_nodes = graph.reachable_source_nodes()
        for fid, node in graph.nodes.items():
            if node.get("kind") == "feature" and fid in covered:
                have = covered_nodes.get(fid, set())
                for node_id in sorted(reachable_nodes[fid] - have):
                    findings.append(
                        Finding(
                            violation_class="MISSING_LINEAGE",
                            record_id=None,
                            feature_id=fid,
                            witness_path=[fid],
                            detail=(
                                f"feature dependency branch '{node_id}' has no lineage "
                                "source record for this decision"
                            ),
                        )
                    )
                    reasons.append(f"MISSING_LINEAGE:{fid}:{node_id}")
    for row, binding in zip(rows, bindings, strict=True):
        for finding in _classify_row(
            bundle, graph, decision, row, facts, witness_cache, binding
        ):
            findings.append(finding)
            if finding.violation_class in INDETERMINATE_CLASSES:
                reasons.append(f"{finding.violation_class}:{finding.record_id}")

    for access in accesses:
        mismatch, indeterminate, offender = _agent_mismatch(access, decision, facts)
        reasons.extend(indeterminate)
        if mismatch:
            findings.append(
                Finding(
                    violation_class="AGENT_WINDOW_MISMATCH",
                    # Only name a record when one provably offends; a
                    # window-only crossing must not arbitrarily blame
                    # the first returned record (FIX-R2 review round 9).
                    record_id=offender,
                    feature_id=None,
                    witness_path=[],
                    detail="agent access crosses the decision time",
                )
            )
        if not access.record_ids:
            reasons.append(f"LINEAGE_INCOMPLETE:{access.agent_id}")
    return findings, reasons


def _agent_mismatch(
    access: AgentAccess, decision: Decision, facts: dict[str, FactRecord]
) -> tuple[bool, list[str], str | None]:
    """Check one agent access.

    Returns ``(mismatch, indeterminate_reasons, offender_record_id)``.
    ``offender_record_id`` is the first returned record that provably
    crosses the decision time (None when only the window/return time
    itself crosses). ``mismatch`` is True when
    the access provably crosses the decision time (LEAK). ``indeterminate``
    holds INDETERMINATE reasons for returned records whose availability
    cannot be determined — an UNKNOWN-basis (or otherwise undeterminable)
    record is never CLEAN, per spec §0.4.

    FIX-T013 F-01: the old check looked only at ``available_at``. In
    OBSERVED mode the effective time is ``max(available_at, ingested_at)``,
    and the relevant moment is when the agent returned the record: the
    agent cannot have had a record whose effective time is after
    ``returned_at``. (The ``effective > decision_time`` clause is subsumed
    by the ``returned_at`` clause whenever ``returned_at`` is on time; it
    is kept so the decision-time reading of the rule is explicit.)

    FIX-R1 (independent review P1-02): returned records are actual
    consumption, so they get the same event-time semantics as lineage rows
    (§9.2) — a returned future OBSERVATION is a mismatch, a future
    UNKNOWN-kind event is INDETERMINATE, a PREANNOUNCED_SCHEDULE is judged
    by its announcement availability. The decision-time comparison honours
    the cutoff policy: under ``strict_before``, an effective time equal to
    the decision time is not eligible.
    """
    mismatch = False
    indeterminate: list[str] = []
    offender: str | None = None
    if access.returned_at > decision.decision_time:
        mismatch = True
    if (
        access.requested_window_end is not None
        and access.requested_window_end > decision.decision_time
    ):
        mismatch = True
    # FIX-R2 review round 4, P1-04: every supplied window endpoint is
    # judged. A window starting after the decision lies entirely in the
    # future; a window with a start but no end is unbounded, so its
    # scope crosses the decision time by construction. (An end-only
    # window ending at or before the decision is confined.)
    if access.requested_window_start is not None and (
        access.requested_window_start > decision.decision_time
        or access.requested_window_end is None
    ):
        mismatch = True
    for rid in access.record_ids:
        fact = facts.get(rid)
        if fact is None:
            continue
        if fact.availability_basis is AvailabilityBasis.UNKNOWN:
            indeterminate.append(f"UNKNOWN_AVAILABILITY:{rid}")
            continue
        eff = effective_available_at(fact, decision.visibility_mode)
        if eff is None:
            indeterminate.append(f"UNKNOWN_AVAILABILITY:{rid}")
            continue
        if decision.cutoff_policy is CutoffPolicy.INCLUSIVE:
            eligible = eff <= decision.decision_time
        else:
            eligible = eff < decision.decision_time
        if eff > access.returned_at or not eligible:
            mismatch = True
            if offender is None:
                offender = rid
        if (
            fact.event_time is not None
            and fact.event_time > decision.decision_time
            and fact.event_time_kind is not EventTimeKind.PREANNOUNCED_SCHEDULE
        ):
            if fact.event_time_kind is EventTimeKind.UNKNOWN:
                indeterminate.append(f"EVENT_TIME_KIND_UNKNOWN:{rid}")
            else:
                mismatch = True
                if offender is None:
                    offender = rid
    return mismatch, indeterminate, offender


def aggregate_status(findings: list[Finding], reasons: list[str], has_lineage: bool) -> str:
    if any(f.violation_class in LEAK_CLASSES for f in findings):
        return "LEAK"
    if reasons:
        return "INDETERMINATE"
    if not has_lineage:
        return "REPLAY_ONLY"
    return "CLEAN"


__all__ = [
    "LEAK_CLASSES",
    "INDETERMINATE_CLASSES",
    "Finding",
    "DecisionResult",
    "find_minimal_witness",
    "audit_lineage",
    "aggregate_status",
]
