"""Deterministic fixed cases for AsOfFence (T003).

60 cases: 5 leak classes x 10 + 10 clean. Each case is a plain JSON-able dict
in Bundle shape (facts / decisions / manifest / lineage / agent_accesses) plus
the expected verdict, so the pure-stdlib oracle AND the DuckDB-backed core can
both be checked against the same labels without sharing code.

Boundary extras (NOT counted in the 60): UNKNOWN availability, missing lineage
(REPLAY_ONLY), OBSERVED late ingestion, inclusive-boundary equality, PROXY.
Those live in ``tests/oracle/test_oracle.py`` as separate explicit cases.

Classification semantics (frozen; oracle.py and core/classify.py implement the
same rules independently):
  per lineage row (decision D, feature f, record r):
    r or f missing               -> MISSING_LINEAGE (INDETERMINATE)
    consumer differs from D.asset_id, or same_asset source differs
                                 -> CROSS_ENTITY (LEAK)
    cross_asset universe IDs differ (both present)
                                 -> UNIVERSE_MISMATCH (INDETERMINATE)
    cross_asset without a declared member list for f.universe_id
                                 -> UNIVERSE_MEMBERSHIP_UNVERIFIED (INDETERMINATE)
    cross_asset source absent from declared list
                                 -> CROSS_ENTITY (LEAK)
    r.basis == UNKNOWN           -> UNKNOWN_AVAILABILITY (INDETERMINATE)
    OBSERVED and no ingested_at  -> UNKNOWN_AVAILABILITY (INDETERMINATE)
    future OBSERVATION           -> FUTURE_EVENT (LEAK)
    future UNKNOWN event kind    -> EVENT_TIME_KIND_UNKNOWN (INDETERMINATE)
    PREANNOUNCED_SCHEDULE        -> continue to availability checks
    r supersedes an older record that WAS visible at D, and r is not
                                 -> LATE_REVISION (LEAK)
    effective(r) outside cutoff  -> AVAILABILITY_AFTER_CUTOFF (LEAK)
  Asset-isolation findings (consumer, same-asset source, universe
  membership) are deterministic and are reported even when availability
  is UNKNOWN; only the temporal checks require a determinable effective
  time (FIX-R2 P2-R2-01). A LEAK-class asset finding is terminal for the
  row's temporal checks.
  OBSERVATION is the default event kind. The cutoff uses strict_before or inclusive.
  Source binding (FIX-R2 P1-R2-01): each row binds to one concrete source
  node — its source_node_id when that names a reachable source providing
  r.field, else the unique reachable source providing r.field. An explicit
  but invalid source_node_id is judged before the empty-candidate case.
  One record bound to two different source nodes within a decision is
  contradictory: all its rows are LINEAGE_SOURCE_UNRESOLVED. Additive
  INDETERMINATE findings per lineage row:
    no explicit binding and r.field has no DAG source node reachable from f
                                 -> LINEAGE_FIELD_UNRESOLVED (INDETERMINATE)
    sources provide r.field but the row identifies none uniquely
                                 -> LINEAGE_SOURCE_UNRESOLVED (INDETERMINATE)
  Lineage endpoints must be feature nodes: f naming a source node
                                 -> MISSING_LINEAGE (INDETERMINATE)
  For decisions with lineage, a feature with no rows or a reachable source
  NODE with no bound row in the feature's rows yields MISSING_LINEAGE.
  The witness BFS targets the bound source node for every finding on the
  row, including UNKNOWN_AVAILABILITY.
  per agent access of D:
    returned_at > D, window_end > D, or a returned record whose EFFECTIVE
    time is after returned_at (or after D)
                                 -> AGENT_WINDOW_MISMATCH (LEAK)
    a returned record with UNKNOWN basis, or no determinable effective time
                                 -> UNKNOWN_AVAILABILITY reason (INDETERMINATE)
    no record_ids, window inside -> LINEAGE_INCOMPLETE (INDETERMINATE)
  status: any LEAK finding -> LEAK; else any INDETERMINATE reason -> INDETERMINATE;
  else no lineage rows at all -> REPLAY_ONLY; else CLEAN.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

UTC = UTC
BASE_DECISION = datetime(2025, 2, 13, 20, 0, 0, tzinfo=UTC)
ASSETS = ["AAPL", "MSFT", "GOOGL", "AMZN", "META"]

LEAK_CLASSES = [
    "AVAILABILITY_AFTER_CUTOFF",
    "FUTURE_EVENT",
    "CROSS_ENTITY",
    "LATE_REVISION",
    "AGENT_WINDOW_MISMATCH",
]


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _fact(
    record_id: str,
    asset: str,
    field: str,
    value: float,
    available_at: datetime | None,
    event_time: datetime | None = None,
    basis: str = "EXACT",
    revision_id: str = "1",
    supersedes_id: str | None = None,
    ingested_at: datetime | None = None,
) -> dict:
    fact: dict = {
        "record_id": record_id,
        "asset_id": asset,
        "field": field,
        "value": value,
        "availability_basis": basis,
        "source_id": "synthetic-sec",
        "revision_id": revision_id,
    }
    if event_time is not None:
        fact["event_time"] = _iso(event_time)
    if available_at is not None:
        fact["available_at"] = _iso(available_at)
    if ingested_at is not None:
        fact["ingested_at"] = _iso(ingested_at)
    if supersedes_id is not None:
        fact["supersedes_id"] = supersedes_id
    return fact


def _manifest() -> dict:
    return {
        "schema": "asoffence.features/1",
        "nodes": [
            {"feature_id": "fundamentals.eps", "kind": "source", "scope": "same_asset"},
            {"feature_id": "market.close", "kind": "source", "scope": "same_asset"},
            {
                "feature_id": "eps_ttm",
                "kind": "feature",
                "op": "latest",
                "parents": ["fundamentals.eps"],
                "scope": "same_asset",
            },
            {
                "feature_id": "pe_ttm",
                "kind": "feature",
                "op": "ratio",
                "parents": ["market.close", "eps_ttm"],
                "scope": "same_asset",
            },
        ],
    }


def _decision(decision_id: str, asset: str, when: datetime, mode: str = "PUBLIC") -> dict:
    return {
        "decision_id": decision_id,
        "asset_id": asset,
        "decision_time": _iso(when),
        "visibility_mode": mode,
        "cutoff_policy": "strict_before",
    }


def _lineage(decision_id: str, feature_id: str, record_id: str, consumer: str) -> dict:
    return {
        "decision_id": decision_id,
        "feature_id": feature_id,
        "source_record_id": record_id,
        "consumer_asset_id": consumer,
        "dependency_role": "fundamental_input" if feature_id == "eps_ttm" else "transitive_input",
    }


def build_case(case_id: str, kind: str, index: int) -> dict:
    """Build one case dict: {case_id, kind, bundle, expected_status, expected_classes}."""
    asset = ASSETS[index % len(ASSETS)]
    other = ASSETS[(index + 1) % len(ASSETS)]
    decision_time = BASE_DECISION + timedelta(days=index)  # vary the date per index
    did = f"D-{asset}-{case_id}"
    eps_id = f"F-{asset}-EPS-{case_id}"
    close_id = f"F-{asset}-CLOSE-{case_id}"
    close = _fact(
        close_id,
        asset,
        "close",
        150.0 + index,
        decision_time - timedelta(hours=10),
        event_time=decision_time - timedelta(hours=9),
        ingested_at=decision_time - timedelta(hours=9, minutes=59),
    )
    facts: list[dict] = [close]
    lineage: list[dict] = []
    accesses: list[dict] = []
    expected_classes: list[str] = []

    if kind == "AVAILABILITY_AFTER_CUTOFF":
        eps = _fact(
            eps_id,
            asset,
            "eps",
            1.20,
            decision_time + timedelta(hours=1 + index),
            event_time=decision_time - timedelta(days=45),
            ingested_at=decision_time + timedelta(hours=1 + index, minutes=1),
        )
        facts.append(eps)
        expected_classes = ["AVAILABILITY_AFTER_CUTOFF"]
    elif kind == "FUTURE_EVENT":
        # Available BEFORE the decision, but the event itself is in the future.
        eps = _fact(
            eps_id,
            asset,
            "eps",
            1.20,
            decision_time - timedelta(hours=10),
            event_time=decision_time + timedelta(hours=2 + index),
            ingested_at=decision_time - timedelta(hours=9),
        )
        facts.append(eps)
        expected_classes = ["FUTURE_EVENT"]
    elif kind == "CROSS_ENTITY":
        # Record belongs to another asset; lineage consumer claims the decision asset.
        eps = _fact(
            eps_id,
            other,
            "eps",
            9.99,
            decision_time - timedelta(hours=10),
            event_time=decision_time - timedelta(days=45),
            ingested_at=decision_time - timedelta(hours=9),
        )
        facts.append(eps)
        expected_classes = ["CROSS_ENTITY"]
    elif kind == "LATE_REVISION":
        v1_id = f"F-{asset}-EPS-{case_id}-v1"
        v1 = _fact(
            v1_id,
            asset,
            "eps",
            1.05,
            decision_time - timedelta(days=30),
            event_time=decision_time - timedelta(days=120),
            ingested_at=decision_time - timedelta(days=30) + timedelta(minutes=1),
        )
        v2 = _fact(
            eps_id,
            asset,
            "eps",
            1.20,
            decision_time + timedelta(hours=3 + index),
            event_time=decision_time - timedelta(days=45),
            revision_id="2",
            supersedes_id=v1_id,
            ingested_at=decision_time + timedelta(hours=3 + index, minutes=1),
        )
        facts.extend([v1, v2])
        expected_classes = ["LATE_REVISION"]
    elif kind == "AGENT_WINDOW_MISMATCH":
        eps = _fact(
            eps_id,
            asset,
            "eps",
            1.20,
            decision_time - timedelta(hours=10),
            event_time=decision_time - timedelta(days=45),
            ingested_at=decision_time - timedelta(hours=9),
        )
        facts.append(eps)
        accesses.append(
            {
                "decision_id": did,
                "agent_id": "fundamental_analyst",
                "tool_name": "get_fundamentals",
                "source_id": "demo_vendor",
                "requested_at": _iso(decision_time - timedelta(minutes=2)),
                "returned_at": _iso(decision_time - timedelta(minutes=1, seconds=58)),
                "requested_window_start": _iso(decision_time - timedelta(days=400)),
                "requested_window_end": _iso(decision_time + timedelta(days=1)),
                "record_ids": [eps_id],
            }
        )
        expected_classes = ["AGENT_WINDOW_MISMATCH"]
    elif kind == "CLEAN":
        eps = _fact(
            eps_id,
            asset,
            "eps",
            1.20,
            decision_time - timedelta(hours=10),
            event_time=decision_time - timedelta(days=45),
            ingested_at=decision_time - timedelta(hours=9),
        )
        facts.append(eps)
        expected_classes = []
    else:  # pragma: no cover - guarded by build_all_cases
        raise ValueError(f"unknown case kind {kind!r}")

    lineage.append(_lineage(did, "eps_ttm", eps_id, asset))
    lineage.append(_lineage(did, "pe_ttm", eps_id, asset))
    lineage.append(_lineage(did, "pe_ttm", close_id, asset))

    bundle = {
        "facts": facts,
        "decisions": [_decision(did, asset, decision_time)],
        "manifest": _manifest(),
        "lineage": lineage,
        "agent_accesses": accesses,
    }
    return {
        "case_id": case_id,
        "kind": kind,
        "bundle": bundle,
        "expected_status": "LEAK" if expected_classes else "CLEAN",
        "expected_classes": sorted(expected_classes),
        # AGENT_WINDOW_MISMATCH cases are window-only crossings (the
        # returned record is eligible), so no record is blamed.
        "expected_record_id": (
            eps_id if expected_classes and kind != "AGENT_WINDOW_MISMATCH" else None
        ),
    }


def build_all_cases() -> list[dict]:
    """60 fixed cases: 5 leak classes x 10 + 10 clean."""
    cases: list[dict] = []
    for kind in LEAK_CLASSES:
        for i in range(10):
            cases.append(build_case(f"{kind[:4]}-{i:02d}", kind, i))
    for i in range(10):
        cases.append(build_case(f"CLEAN-{i:02d}", "CLEAN", i))
    assert len(cases) == 60
    return cases
