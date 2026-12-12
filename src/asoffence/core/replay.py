"""Point-in-time replay orchestration (T005).

``replay_decision`` is the single entry point the CLI and UI share:
validate the bundle -> build the DAG -> resolve the DuckDB visible set ->
classify lineage + agent accesses -> aggregate the decision status.

``audit_bundle`` runs the same over every decision and returns a
``BundleResult`` the report writer consumes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from asoffence.core.classify import DecisionResult, aggregate_status, audit_lineage
from asoffence.core.graph import build_feature_graph
from asoffence.core.models import (
    Bundle,
)
from asoffence.core.validate import normalize_bundle, validate_bundle
from asoffence.core.visibility import VisibleCounter, resolve_visible_records


@dataclass
class BundleResult:
    decisions: list[DecisionResult] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    validation_warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.summary:
            self.summary = {
                "LEAK": sum(1 for d in self.decisions if d.status == "LEAK"),
                "CLEAN": sum(1 for d in self.decisions if d.status == "CLEAN"),
                "INDETERMINATE": sum(
                    1 for d in self.decisions if d.status == "INDETERMINATE"
                ),
                "REPLAY_ONLY": sum(
                    1 for d in self.decisions if d.status == "REPLAY_ONLY"
                ),
            }


def replay_decision(bundle: Bundle, decision_id: str) -> DecisionResult:
    """Replay one decision. Raises ValueError on an invalid bundle or DAG."""
    bundle = normalize_bundle(bundle)
    validation = validate_bundle(bundle)
    validation.raise_if_invalid()
    graph = build_feature_graph(bundle.manifest)
    # Normalize the caller-supplied selector: a str subclass with
    # custom equality must not select a different decision than the
    # one it names (FIX-R2 review round 17, P1-01).
    if not isinstance(decision_id, str):
        raise ValueError(f"unknown decision {decision_id!r}")
    selector = str.__str__(decision_id)
    decision = next(
        (d for d in bundle.decisions if d.decision_id == selector), None
    )
    if decision is None:
        raise ValueError(f"unknown decision {decision_id!r}")
    visible = resolve_visible_records(bundle.facts, decision)
    findings, reasons = audit_lineage(bundle, graph, decision)
    rows = [r for r in bundle.lineage if r.decision_id == decision.decision_id]
    status = aggregate_status(findings, reasons, bool(rows))
    return DecisionResult(
        decision_id=decision.decision_id,
        status=status,
        findings=findings,
        reasons=reasons,
        visible_record_count=len(visible),
    )


def audit_bundle(bundle: Bundle) -> BundleResult:
    """Replay every decision in the bundle."""
    bundle = normalize_bundle(bundle)
    validation = validate_bundle(bundle)
    validation.raise_if_invalid()
    graph = build_feature_graph(bundle.manifest)
    results: list[DecisionResult] = []
    # Pre-group lineage + accesses once: per-decision filtering would be O(D x E).
    lineage_by_decision: dict[str, list] = {}
    for row in bundle.lineage:
        lineage_by_decision.setdefault(row.decision_id, []).append(row)
    access_by_decision: dict[str, list] = {}
    for access in bundle.agent_accesses:
        access_by_decision.setdefault(access.decision_id, []).append(access)
    facts_by_id = {f.record_id: f for f in bundle.facts}
    counter = VisibleCounter(bundle.facts)
    for decision in bundle.decisions:
        visible_count = counter.count(decision)
        rows = lineage_by_decision.get(decision.decision_id, [])
        findings, reasons = audit_lineage(
            bundle,
            graph,
            decision,
            rows=rows,
            accesses=access_by_decision.get(decision.decision_id, []),
            facts=facts_by_id,
            _trusted=True,
        )
        status = aggregate_status(findings, reasons, bool(rows))
        results.append(
            DecisionResult(
                decision_id=decision.decision_id,
                status=status,
                findings=findings,
                reasons=reasons,
                visible_record_count=visible_count,
            )
        )
    return BundleResult(decisions=results, validation_warnings=validation.warnings)


def replay_all(bundle: Bundle) -> list[DecisionResult]:
    """Backwards-compatible alias for ``audit_bundle(...).decisions``."""
    return audit_bundle(bundle).decisions


__all__ = ["BundleResult", "replay_decision", "audit_bundle", "replay_all"]
