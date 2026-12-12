"""Property tests (T011): 1,000 fixed-seed cases via Hypothesis.

Seed is pinned (``@seed(20261210)``) so every run generates the same cases.
Invariants (PROJECT_BOOK §13 / plan §8.2):
  P1 row-order shuffle: verdict + witness paths are order-independent (200).
  P2 cross-asset isolation: an unreferenced future record for another asset
     cannot change the verdict (200).
  P3 unknown never clean: marking any lineage record UNKNOWN forbids CLEAN (200).
  P4 oracle parity: core and oracle agree on status + classes on random
     small bundles (400).
Total: 1,000 generated cases.
"""

from __future__ import annotations

import copy
import json
import random
from datetime import UTC, datetime, timedelta

from hypothesis import given, seed, settings
from hypothesis import strategies as st

from asoffence.core.models import Bundle
from asoffence.core.replay import audit_bundle as core_audit
from asoffence.core.visibility import resolve_visible_records
from tests.oracle.oracle import audit_bundle as oracle_audit

D_STR = "2025-02-13T20:00:00Z"


def _random_bundle_dict(rng: random.Random) -> dict:
    """Build a small random bundle dict with a fixed manifest."""
    n_facts = rng.randint(1, 4)
    facts: list[dict] = []
    for i in range(n_facts):
        asset = rng.choice(["AAPL", "MSFT"])
        field = rng.choice(["eps", "close"])
        avail_h = rng.randint(-48, 48)
        basis = "UNKNOWN" if rng.random() < 0.15 else "EXACT"
        fact: dict = {
            "record_id": f"F-{asset}-{field}-{i}",
            "asset_id": asset,
            "field": field,
            "value": round(rng.uniform(0.5, 200.0), 2),
            "availability_basis": basis,
            "source_id": "synthetic",
            "revision_id": "1",
        }
        if basis != "UNKNOWN":
            base = datetime(2025, 2, 13, 20, 0, tzinfo=UTC)
            avail = base + timedelta(hours=avail_h)
            fact["available_at"] = avail.strftime("%Y-%m-%dT%H:%M:%SZ")
            fact["ingested_at"] = (avail + timedelta(minutes=rng.randint(0, 120))).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            if rng.random() < 0.5:
                event = base + timedelta(hours=rng.randint(-72, 72))
                fact["event_time"] = event.strftime("%Y-%m-%dT%H:%M:%SZ")
        facts.append(fact)
    mode = rng.choice(["PUBLIC", "OBSERVED"])
    decision = {
        "decision_id": "D-AAPL-2025-02-13",
        "asset_id": "AAPL",
        "decision_time": D_STR,
        "visibility_mode": mode,
        "cutoff_policy": "strict_before",
    }
    lineage: list[dict] = []
    for fact in facts:
        if rng.random() < 0.7:
            lineage.append(
                {
                    "decision_id": decision["decision_id"],
                    "feature_id": rng.choice(["eps_ttm", "pe_ttm"]),
                    "source_record_id": fact["record_id"],
                    "consumer_asset_id": rng.choice(["AAPL", "MSFT"]),
                    "dependency_role": "input",
                }
            )
    return {
        "facts": facts,
        "decisions": [decision],
        "manifest": {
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
        },
        "lineage": lineage,
        "agent_accesses": [],
    }


def _core_status(bundle_dict: dict) -> tuple[str, list[tuple]]:
    result = core_audit(Bundle(**json.loads(json.dumps(bundle_dict))))
    dec = result.decisions[0]
    sig = sorted(
        (f.violation_class, f.record_id, f.feature_id, tuple(f.witness_path))
        for f in dec.findings
    )
    return dec.status, sig


def _oracle_status(bundle_dict: dict) -> tuple[str, list[tuple]]:
    result = oracle_audit(bundle_dict)
    dec = result["decisions"][0]
    sig = sorted(
        (v["violation_class"], v["record_id"], v["feature_id"], tuple(v["witness_path"]))
        for v in dec["violations"]
    )
    return dec["status"], sig


@seed(20261210)
@settings(max_examples=200, deadline=None)
@given(seed_int=st.integers(min_value=0, max_value=10_000_000))
def test_p1_row_order_shuffle(seed_int: int):
    rng = random.Random(seed_int)
    bundle = _random_bundle_dict(rng)
    before = _core_status(bundle)
    shuffled = copy.deepcopy(bundle)
    rng.shuffle(shuffled["facts"])
    rng.shuffle(shuffled["lineage"])
    assert _core_status(shuffled) == before


@seed(20261210)
@settings(max_examples=200, deadline=None)
@given(seed_int=st.integers(min_value=0, max_value=10_000_000))
def test_p2_unreferenced_future_record_no_effect(seed_int: int):
    rng = random.Random(seed_int)
    bundle = _random_bundle_dict(rng)
    before = _core_status(bundle)
    extended = copy.deepcopy(bundle)
    extended["facts"].append(
        {
            "record_id": "F-MSFT-eps-FUTURE",
            "asset_id": "MSFT",
            "field": "eps",
            "value": 99.0,
            "event_time": "2025-03-01T00:00:00Z",
            "available_at": "2025-03-01T00:00:00Z",
            "ingested_at": "2025-03-01T00:01:00Z",
            "availability_basis": "EXACT",
            "source_id": "synthetic",
            "revision_id": "1",
        }
    )
    assert _core_status(extended) == before
    # ... and the visible set at the decision is unchanged too.
    core_bundle = Bundle(**json.loads(json.dumps(bundle)))
    core_extended = Bundle(**json.loads(json.dumps(extended)))
    dec = core_bundle.decisions[0]
    assert resolve_visible_records(core_extended.facts, dec) == resolve_visible_records(
        core_bundle.facts, dec
    )


@seed(20261210)
@settings(max_examples=200, deadline=None)
@given(seed_int=st.integers(min_value=0, max_value=10_000_000))
def test_p3_unknown_never_clean(seed_int: int):
    rng = random.Random(seed_int)
    bundle = _random_bundle_dict(rng)
    if not bundle["lineage"]:
        return
    mutated = copy.deepcopy(bundle)
    target = rng.choice(mutated["lineage"])["source_record_id"]
    for fact in mutated["facts"]:
        if fact["record_id"] == target:
            fact["availability_basis"] = "UNKNOWN"
            fact.pop("available_at", None)
            fact.pop("ingested_at", None)
    status, _ = _core_status(mutated)
    assert status != "CLEAN"


@seed(20261210)
@settings(max_examples=400, deadline=None)
@given(seed_int=st.integers(min_value=0, max_value=10_000_000))
def test_p4_oracle_parity_random(seed_int: int):
    rng = random.Random(seed_int)
    bundle = _random_bundle_dict(rng)
    core_status, core_sig = _core_status(bundle)
    oracle_status, oracle_sig = _oracle_status(bundle)
    assert core_status == oracle_status
    assert core_sig == oracle_sig
