"""Regression tests for the independent T013 review fixes (FIX-T013).

Each test mirrors one reviewer probe (handoff/my_probe.py, my_probe2.py)
and asserts the fixed behaviour. The oracle parity cross-check at the end
runs the same scenarios through the pure-stdlib oracle and requires the
engine and the oracle to agree on status + violations — the mirror fix in
tests/oracle/oracle.py must stay in lockstep with src/asoffence/core/.
"""

import json
from datetime import datetime

import pytest

from asoffence.core.models import (
    AgentAccess,
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
)
from asoffence.core.replay import audit_bundle as core_audit
from tests.oracle.oracle import audit_bundle as oracle_audit


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fact(rid, asset="AAPL", field="eps", avail="2025-02-10T10:00:00Z",
         ing=None, basis="EXACT", event=None, supersedes=None):
    return FactRecord(
        record_id=rid, asset_id=asset, field=field, value=1.0,
        event_time=ts(event) if event else None,
        available_at=ts(avail) if avail else None,
        ingested_at=ts(ing) if ing else None,
        availability_basis=basis, source_id="synthetic",
        revision_id="1", supersedes_id=supersedes,
    )


def dec(did="D1", asset="AAPL", time="2025-02-13T20:00:00Z", mode="PUBLIC",
        policy="strict_before", universe=None):
    return Decision(decision_id=did, asset_id=asset, decision_time=ts(time),
                    visibility_mode=mode, cutoff_policy=policy, universe_id=universe)


def src(nid):
    return FeatureNode(feature_id=nid, kind="source")


def feat(fid, parents, scope="same_asset", universe=None):
    return FeatureNode(feature_id=fid, kind="feature", op="latest",
                       parents=parents, scope=scope, universe_id=universe)


STD = FeatureManifest(schema="asoffence.features/1", nodes=[
    src("fundamentals.eps"), src("market.close"),
    feat("eps_ttm", ["fundamentals.eps"]),
    feat("pe_ttm", ["market.close", "eps_ttm"]),
])
CLOSE = fact("FC", field="close", ing="2025-02-10T10:01:00Z")


def rows_for(rid):
    return [LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id=rid,
                       consumer_asset_id="AAPL", dependency_role="fundamental_input"),
            LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id=rid,
                       consumer_asset_id="AAPL", dependency_role="fundamental_input"),
            LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id=CLOSE.record_id,
                       consumer_asset_id="AAPL", dependency_role="market_input")]


def access(rids, returned="2025-02-13T10:25:00Z", window_end="2025-02-13T10:25:00Z"):
    return AgentAccess(decision_id="D1", agent_id="AG1", tool_name="get_facts",
                       source_id="s", requested_at=ts("2025-02-13T10:20:00Z"),
                       returned_at=ts(returned),
                       requested_window_end=ts(window_end) if window_end else None,
                       record_ids=rids)


def _classes(result):
    return [f.violation_class for f in result.findings]


# --- F-01 (P1): agent access ignores OBSERVED effective time / UNKNOWN basis ---

def test_f01_observed_ingested_after_return_is_leak():
    # Probe P1r: F1 public at 10:00 but ingested 11:00; the agent returned
    # it at 10:25, before it existed for the agent. Effective time 11:00
    # is after returned_at -> AGENT_WINDOW_MISMATCH.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    f1 = fact("F1", avail="2025-02-13T10:00:00Z", ing="2025-02-13T11:00:00Z")
    b = Bundle(facts=[f0, f1, CLOSE], decisions=[dec(mode="OBSERVED")], manifest=STD,
               lineage=rows_for("F0"), agent_accesses=[access(["F1"])])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AGENT_WINDOW_MISMATCH" in _classes(res)


def test_f01_observed_ingested_before_return_is_clean():
    # Probe P1rc control: same access, F1 ingested 10:20 < returned 10:25.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    f1 = fact("F1", avail="2025-02-13T10:00:00Z", ing="2025-02-13T10:20:00Z")
    b = Bundle(facts=[f0, f1, CLOSE], decisions=[dec(mode="OBSERVED")], manifest=STD,
               lineage=rows_for("F0"), agent_accesses=[access(["F1"])])
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


def test_f01_unknown_basis_return_is_indeterminate():
    # Probe P3r: an UNKNOWN-basis record returned by the agent must be
    # INDETERMINATE, never CLEAN (spec §0.4).
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fu = fact("FU", avail=None, basis="UNKNOWN")
    b = Bundle(facts=[f0, fu, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("F0"), agent_accesses=[access(["FU"])])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "UNKNOWN_AVAILABILITY:FU" in res.reasons


def test_f01_known_record_return_is_clean():
    # Probe P3rc control: the same access returning a known record is CLEAN.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[f0, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("F0"), agent_accesses=[access(["F0"])])
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


def test_f01_observed_missing_ingested_return_is_indeterminate():
    # OBSERVED mode, returned record has no ingested_at at all: the
    # effective time is undeterminable -> INDETERMINATE, never CLEAN.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fm = fact("FM", avail="2025-02-10T10:00:00Z", ing=None)
    b = Bundle(facts=[f0, fm, CLOSE], decisions=[dec(mode="OBSERVED")], manifest=STD,
               lineage=rows_for("F0"), agent_accesses=[access(["FM"])])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "UNKNOWN_AVAILABILITY:FM" in res.reasons


# --- F-02 (P2): cross_asset universe mismatch ---

def test_f02_cross_asset_universe_mismatch_is_indeterminate():
    # Probe P2: feature x_eps is defined over universe U1, the decision is
    # in universe U2, source record is MSFT in an AAPL decision.
    man_x = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("fundamentals.eps"),
        feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    ])
    fx = fact("FX", asset="MSFT", avail="2025-02-10T10:00:00Z",
              ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[fx], decisions=[dec(universe="U2")], manifest=man_x,
               lineage=[LineageRow(decision_id="D1", feature_id="x_eps",
                                   source_record_id="FX", consumer_asset_id="AAPL",
                                   dependency_role="cross_input")])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    # FIX-R1: universe uncertainty is additive — with no U1 member list
    # declared, the membership-unverified disclosure accompanies the
    # mismatch (neither suppresses the other or any temporal finding).
    assert _classes(res) == ["UNIVERSE_MISMATCH", "UNIVERSE_MEMBERSHIP_UNVERIFIED"]
    assert res.reasons == ["UNIVERSE_MISMATCH:FX", "UNIVERSE_MEMBERSHIP_UNVERIFIED:FX"]


@pytest.mark.parametrize("decision_universe", ["U1", None])
def test_f02_cross_asset_declared_member_is_clean(decision_universe):
    # A decision universe is optional when source membership is established.
    man_x = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("fundamentals.eps"),
        feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    ])
    fx = fact("FX", asset="MSFT", avail="2025-02-10T10:00:00Z",
              ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[fx], decisions=[dec(universe=decision_universe)], manifest=man_x,
               lineage=[LineageRow(decision_id="D1", feature_id="x_eps",
                                   source_record_id="FX", consumer_asset_id="AAPL",
                                   dependency_role="cross_input")],
               universe_members={"U1": ["AAPL", "MSFT"]})
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


@pytest.mark.parametrize("decision_universe", ["U1", None])
def test_f02_undeclared_membership_is_indeterminate(decision_universe):
    man_x = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("fundamentals.eps"),
        feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    ])
    fx = fact("FX", asset="MSFT", avail="2025-02-10T10:00:00Z",
              ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[fx], decisions=[dec(universe=decision_universe)], manifest=man_x,
               lineage=[LineageRow(decision_id="D1", feature_id="x_eps",
                                   source_record_id="FX", consumer_asset_id="AAPL",
                                   dependency_role="cross_input")])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert _classes(res) == ["UNIVERSE_MEMBERSHIP_UNVERIFIED"]
    assert res.reasons == ["UNIVERSE_MEMBERSHIP_UNVERIFIED:FX"]


# --- F-03 (P2): witness degenerates when the field has no DAG source node ---

def test_f03_unresolvable_field_is_indeterminate():
    # Probe P5 (non-late variant): FR's field "revenue" has no source node
    # in the DAG and FR is otherwise clean -> the decision cannot be
    # cleared; the distinct finding discloses the missing evidence.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fr = fact("FR", field="revenue", avail="2025-02-10T10:00:00Z",
              ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[f0, fr], decisions=[dec()], manifest=STD,
               lineage=[LineageRow(decision_id="D1", feature_id="eps_ttm",
                                   source_record_id="FR", consumer_asset_id="AAPL",
                                   dependency_role="fundamental_input"),
                        LineageRow(decision_id="D1", feature_id="pe_ttm",
                                   source_record_id="F0", consumer_asset_id="AAPL",
                                   dependency_role="fundamental_input")])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "LINEAGE_FIELD_UNRESOLVED" in _classes(res)
    assert "LINEAGE_FIELD_UNRESOLVED:FR" in res.reasons


def test_f03_late_unresolvable_field_stays_leak_with_disclosure():
    # Probe P5r: FR is late (avail 2025-02-14 > decision) AND its field
    # has no DAG source. The late finding stands (LEAK) and the missing
    # evidence is disclosed alongside it — not silently presented as a
    # DAG path.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fr = fact("FR", field="revenue", avail="2025-02-14T10:00:00Z",
              ing="2025-02-14T10:01:00Z")
    b = Bundle(facts=[f0, fr, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FR"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)
    assert "LINEAGE_FIELD_UNRESOLVED" in _classes(res)


# --- F-05 (P3): requested window start after end is rejected ---

def test_f05_window_start_after_end_rejected():
    with pytest.raises(ValueError, match="requested_window_start"):
        AgentAccess(decision_id="D1", agent_id="AG1", tool_name="get_facts",
                    source_id="s", requested_at=ts("2025-02-13T10:20:00Z"),
                    returned_at=ts("2025-02-13T10:25:00Z"),
                    requested_window_start=ts("2025-02-13T10:30:00Z"),
                    requested_window_end=ts("2025-02-13T10:25:00Z"),
                    record_ids=[])


def test_f05_window_start_equal_to_end_accepted():
    acc = AgentAccess(decision_id="D1", agent_id="AG1", tool_name="get_facts",
                      source_id="s", requested_at=ts("2025-02-13T10:20:00Z"),
                      returned_at=ts("2025-02-13T10:25:00Z"),
                      requested_window_start=ts("2025-02-13T10:25:00Z"),
                      requested_window_end=ts("2025-02-13T10:25:00Z"),
                      record_ids=[])
    assert acc.requested_window_start == acc.requested_window_end


# --- Parity cross-check: engine and oracle agree on the new scenarios ---

def _violations(bundle, oracle_result):
    core_v = sorted(
        (
            {
                "violation_class": f.violation_class,
                "record_id": f.record_id,
                "feature_id": f.feature_id,
                "witness_path": f.witness_path,
            }
            for d in core_audit(bundle).decisions
            for f in d.findings
        ),
        key=lambda v: (v["violation_class"], str(v["record_id"]), str(v["feature_id"])),
    )
    oracle_v = sorted(
        (
            {
                "violation_class": v["violation_class"],
                "record_id": v["record_id"],
                "feature_id": v["feature_id"],
                "witness_path": v["witness_path"],
            }
            for d in oracle_result["decisions"]
            for v in d["violations"]
        ),
        key=lambda v: (v["violation_class"], str(v["record_id"]), str(v["feature_id"])),
    )
    return core_v, oracle_v


def _assert_parity(bundle):
    bundle_dict = json.loads(bundle.model_dump_json())
    core = core_audit(bundle)
    oracle = oracle_audit(bundle_dict)
    assert core.decisions[0].status == oracle["decisions"][0]["status"]
    core_v, oracle_v = _violations(bundle, oracle)
    assert core_v == oracle_v


def test_parity_f01_observed_ingested_after():
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    f1 = fact("F1", avail="2025-02-13T10:00:00Z", ing="2025-02-13T11:00:00Z")
    _assert_parity(Bundle(facts=[f0, f1, CLOSE], decisions=[dec(mode="OBSERVED")],
                          manifest=STD, lineage=rows_for("F0"),
                          agent_accesses=[access(["F1"])]))


def test_parity_f01_unknown_basis_return():
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fu = fact("FU", avail=None, basis="UNKNOWN")
    _assert_parity(Bundle(facts=[f0, fu, CLOSE], decisions=[dec()], manifest=STD,
                          lineage=rows_for("F0"), agent_accesses=[access(["FU"])]))


def test_parity_f02_universe_mismatch():
    man_x = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("fundamentals.eps"),
        feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    ])
    fx = fact("FX", asset="MSFT", avail="2025-02-10T10:00:00Z",
              ing="2025-02-10T10:01:00Z")
    _assert_parity(Bundle(facts=[fx], decisions=[dec(universe="U2")], manifest=man_x,
                          lineage=[LineageRow(decision_id="D1", feature_id="x_eps",
                                              source_record_id="FX",
                                              consumer_asset_id="AAPL",
                                              dependency_role="cross_input")]))


def test_parity_f03_unresolvable_field():
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    fr = fact("FR", field="revenue", avail="2025-02-14T10:00:00Z",
              ing="2025-02-14T10:01:00Z")
    _assert_parity(Bundle(facts=[f0, fr, CLOSE], decisions=[dec()], manifest=STD,
                          lineage=rows_for("FR")))
