"""Regression tests for the GPT final-review R2 fixes (FIX-R2).

Each test mirrors one R2 finding (GPT_FINAL_REVIEW_R2.md):

- P1-R2-01: two DAG source nodes providing the same field (vendor_a.eps,
  vendor_b.eps) were merged into one field-name set, so a missing
  dependency branch still produced CLEAN and the BFS witness could
  misattribute a record to the wrong source node. FIX-R2 binds every
  lineage row to a concrete source node (explicit ``source_node_id``, or
  the unique reachable source providing the record's field); rows that
  cannot be bound are LINEAGE_SOURCE_UNRESOLVED (INDETERMINATE), branch
  coverage is per source node, and the witness BFS targets the bound node.
- P2-R2-01: an UNKNOWN-availability row returned before the asset-isolation
  checks, hiding an established CROSS_ENTITY. Asset-isolation findings are
  deterministic (they need no timing) and are now reported alongside
  UNKNOWN_AVAILABILITY; only the temporal checks stay gated on a
  determinable effective time.

The oracle parity cross-check at the end runs the same scenarios through
the pure-stdlib oracle and requires agreement on status + violations — the
mirror fix in tests/oracle/oracle.py must stay in lockstep with
src/asoffence/core/.
"""

import csv
import json
from datetime import datetime
from pathlib import Path

from asoffence.core.models import (
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
)
from asoffence.core.replay import audit_bundle as core_audit
from asoffence.io.lineage_reader import read_lineage
from tests.oracle.oracle import audit_bundle as oracle_audit

REPO_ROOT = Path(__file__).resolve().parents[2]


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fact(rid, asset="AAPL", field="eps", avail="2025-02-10T10:00:00Z",
         ing=None, basis="EXACT", event=None):
    return FactRecord(
        record_id=rid, asset_id=asset, field=field, value=1.0,
        event_time=ts(event) if event else None,
        available_at=ts(avail) if avail else None,
        ingested_at=ts(ing) if ing else None,
        availability_basis=basis, source_id="synthetic", revision_id="1",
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


def row(fid, rid, consumer="AAPL", node=None, role="fundamental_input"):
    kwargs = {
        "decision_id": "D1", "feature_id": fid, "source_record_id": rid,
        "consumer_asset_id": consumer, "dependency_role": role,
    }
    if node is not None:
        kwargs["source_node_id"] = node
    return LineageRow(**kwargs)


# Two vendors provide the same field "eps": GPT's P1-R2-01 counterexample DAG.
DUAL = FeatureManifest(schema="asoffence.features/1", nodes=[
    src("vendor_a.eps"), src("vendor_b.eps"), src("market.close"),
    feat("combined_eps", ["vendor_a.eps", "vendor_b.eps"]),
    feat("pe_combined", ["market.close", "combined_eps"]),
])

STD = FeatureManifest(schema="asoffence.features/1", nodes=[
    src("fundamentals.eps"), src("market.close"),
    feat("eps_ttm", ["fundamentals.eps"]),
    feat("pe_ttm", ["market.close", "eps_ttm"]),
])

XSTD = FeatureManifest(schema="asoffence.features/1", nodes=[
    src("fundamentals.eps"), src("market.close"),
    feat("eps_ttm", ["fundamentals.eps"]),
    feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    feat("pe_ttm", ["market.close", "eps_ttm"]),
])

EA = fact("EA", avail="2025-02-10T10:00:00Z")
EB = fact("EB", avail="2025-02-11T10:00:00Z")
EB_LATE = fact("EBL", avail="2025-02-14T10:00:00Z")
FC = fact("FC", field="close", avail="2025-02-13T10:00:00Z",
          event="2025-02-13T11:00:00Z")


def _classes(result):
    return [f.violation_class for f in result.findings]


def _missing_branches(result):
    return sorted(
        r for r in result.reasons if r.startswith("MISSING_LINEAGE:")
    )


# --- P1-R2-01: same field from two source nodes must not merge ---------------

def test_p1_r2_01_gpt_counterexample_ambiguous_lineage_never_clean():
    # GPT's exact counterexample: combined_eps depends on vendor_a.eps and
    # vendor_b.eps; lineage supplies only EA (field "eps") with no
    # source_node_id. The row cannot prove which branch it covers, so the
    # verdict must be INDETERMINATE — never CLEAN.
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA"),
        row("pe_combined", "EA"),
        row("pe_combined", "FC", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "LINEAGE_SOURCE_UNRESOLVED" in _classes(res)
    assert "LINEAGE_SOURCE_UNRESOLVED:EA" in res.reasons
    # Neither eps branch is proven covered for either feature.
    assert _missing_branches(res) == [
        "MISSING_LINEAGE:combined_eps:vendor_a.eps",
        "MISSING_LINEAGE:combined_eps:vendor_b.eps",
        "MISSING_LINEAGE:pe_combined:vendor_a.eps",
        "MISSING_LINEAGE:pe_combined:vendor_b.eps",
    ]


def test_p1_r2_01_only_vendor_a_bound_leaves_vendor_b_branch_missing():
    # Regression (a): explicit binding to vendor_a.eps covers that branch
    # only; vendor_b.eps has no lineage evidence -> INDETERMINATE.
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "LINEAGE_SOURCE_UNRESOLVED" not in _classes(res)
    assert _missing_branches(res) == [
        "MISSING_LINEAGE:combined_eps:vendor_b.eps",
        "MISSING_LINEAGE:pe_combined:vendor_b.eps",
    ]


def test_p1_r2_01_both_branches_bound_and_timely_is_clean():
    # Regression (b): both source nodes bound, both records timely -> CLEAN.
    b = Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


def test_p1_r2_01_vendor_b_late_witness_passes_through_vendor_b():
    # Regression (c): vendor B's late record is judged on its own timing and
    # its witness path goes through vendor_b.eps, never vendor_a.eps.
    b = Bundle(facts=[EA, EB_LATE, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EBL", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EBL", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    late = [f for f in res.findings if f.violation_class == "AVAILABILITY_AFTER_CUTOFF"]
    assert {f.record_id for f in late} == {"EBL"}
    witnesses = {f.feature_id: f.witness_path for f in late}
    assert witnesses["combined_eps"] == ["combined_eps", "vendor_b.eps", "EBL"]
    assert witnesses["pe_combined"] == [
        "pe_combined", "combined_eps", "vendor_b.eps", "EBL",
    ]
    assert all("vendor_a.eps" not in f.witness_path for f in late)


def test_p1_r2_01_unknown_source_node_is_unresolved():
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_c.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    unresolved = [f for f in res.findings
                  if f.violation_class == "LINEAGE_SOURCE_UNRESOLVED"]
    assert [f.feature_id for f in unresolved] == ["combined_eps"]


def test_p1_r2_01_feature_node_as_source_is_unresolved():
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="combined_eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "LINEAGE_SOURCE_UNRESOLVED" in _classes(res)


def test_p1_r2_01_unreachable_source_node_is_unresolved():
    # market.close exists and is a source node, but it is not reachable
    # from combined_eps (and does not provide field "eps").
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="market.close"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    unresolved = [f for f in res.findings
                  if f.violation_class == "LINEAGE_SOURCE_UNRESOLVED"]
    assert [f.feature_id for f in unresolved] == ["combined_eps"]


def test_p1_r2_01_field_mismatch_binding_is_unresolved():
    # FC has field "close"; binding it to vendor_b.eps contradicts the record.
    b = Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="vendor_b.eps", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    unresolved = [f for f in res.findings
                  if f.violation_class == "LINEAGE_SOURCE_UNRESOLVED"]
    assert [(f.feature_id, f.record_id) for f in unresolved] == [("pe_combined", "FC")]


def test_p1_r2_01_implicit_unique_binding_unchanged():
    # Backward compatibility: a DAG whose reachable fields are unique binds
    # implicitly, so pre-FIX-R2 bundles without source_node_id still audit.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[f0, FC], decisions=[dec()], manifest=STD, lineage=[
        row("eps_ttm", "F0"),
        row("pe_ttm", "F0"),
        row("pe_ttm", "FC", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


def test_p1_r2_01_source_node_feature_row_binds_to_itself():
    # Superseded by review P1-02 below: a source node is not a consuming
    # feature endpoint. The core rejects the bundle at validation; the
    # oracle (no validation layer) reports MISSING_LINEAGE. See
    # test_review_p1_02_source_node_endpoint_rejected.
    import pytest

    b = Bundle(facts=[EA], decisions=[dec()], manifest=DUAL, lineage=[
        row("vendor_a.eps", "EA"),
    ])
    with pytest.raises(ValueError, match="source node"):
        core_audit(b)


# --- P2-R2-01: UNKNOWN availability must not hide CROSS_ENTITY ---------------

def test_p2_r2_01_unknown_availability_keeps_cross_entity():
    # GPT's constructed case: decision AAPL, cross_asset feature, universe
    # U1 = {AAPL}, fact MSFT, consumer MSFT, availability UNKNOWN. The
    # consumer violation is deterministic and must be reported.
    fx = fact("FX", asset="MSFT", avail=None, basis="UNKNOWN")
    b = Bundle(
        facts=[fx, FC], decisions=[dec(universe="U1")], manifest=XSTD,
        universe_members={"U1": ["AAPL"]},
        lineage=[
            row("eps_ttm", "FX", consumer="MSFT"),
            row("x_eps", "FX", consumer="MSFT", role="cross_input"),
            row("pe_ttm", "FX", consumer="MSFT"),
            row("pe_ttm", "FC", role="market_input"),
        ],
    )
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "CROSS_ENTITY" in _classes(res)
    assert "UNKNOWN_AVAILABILITY" in _classes(res)


def test_p2_r2_01_unknown_same_asset_wrong_asset_source():
    fx = fact("FX", asset="MSFT", avail=None, basis="UNKNOWN")
    b = Bundle(facts=[fx, FC], decisions=[dec()], manifest=STD, lineage=[
        row("eps_ttm", "FX"),
        row("pe_ttm", "FX"),
        row("pe_ttm", "FC", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "CROSS_ENTITY" in _classes(res)
    assert "UNKNOWN_AVAILABILITY" in _classes(res)


def test_p2_r2_01_unknown_clean_asset_side_stays_indeterminate():
    # No asset violation: UNKNOWN availability alone -> INDETERMINATE,
    # exactly as before FIX-R2.
    fu = fact("FU", avail=None, basis="UNKNOWN")
    b = Bundle(facts=[fu, FC], decisions=[dec()], manifest=STD, lineage=[
        row("eps_ttm", "FU"),
        row("pe_ttm", "FU"),
        row("pe_ttm", "FC", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert set(_classes(res)) == {"UNKNOWN_AVAILABILITY"}


def test_p2_r2_01_observed_missing_ingested_keeps_cross_entity():
    # eff is None in OBSERVED mode without ingested_at: the deterministic
    # consumer check must still run.
    f0 = fact("F0", avail="2025-02-10T10:00:00Z", ing=None)
    fc = fact("FC", field="close", avail="2025-02-13T10:00:00Z",
              ing="2025-02-13T10:01:00Z", event="2025-02-13T11:00:00Z")
    b = Bundle(facts=[f0, fc], decisions=[dec(mode="OBSERVED")], manifest=STD,
               lineage=[
                   row("eps_ttm", "F0", consumer="MSFT"),
                   row("pe_ttm", "F0", consumer="MSFT"),
                   row("pe_ttm", "FC", role="market_input"),
               ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "CROSS_ENTITY" in _classes(res)
    assert "UNKNOWN_AVAILABILITY" in _classes(res)


# --- IO: source_node_id column is optional and backward compatible ----------

def test_lineage_csv_with_and_without_source_node_id(tmp_path: Path):
    with_col = tmp_path / "lineage_node.csv"
    with with_col.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["decision_id", "feature_id", "source_record_id",
                    "consumer_asset_id", "dependency_role", "source_node_id"])
        w.writerow(["D1", "combined_eps", "EA", "AAPL", "fundamental_input",
                    "vendor_a.eps"])
        w.writerow(["D1", "combined_eps", "EB", "AAPL", "fundamental_input", ""])
    rows = read_lineage(with_col)
    assert rows[0].source_node_id == "vendor_a.eps"
    assert rows[1].source_node_id is None

    without_col = tmp_path / "lineage_plain.csv"
    with without_col.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["decision_id", "feature_id", "source_record_id",
                    "consumer_asset_id", "dependency_role"])
        w.writerow(["D1", "eps_ttm", "F0", "AAPL", "fundamental_input"])
    rows = read_lineage(without_col)
    assert rows[0].source_node_id is None


def test_lineage_jsonl_with_source_node_id(tmp_path: Path):
    path = tmp_path / "lineage.jsonl"
    path.write_text(json.dumps({
        "decision_id": "D1", "feature_id": "combined_eps",
        "source_record_id": "EA", "consumer_asset_id": "AAPL",
        "dependency_role": "fundamental_input",
        "source_node_id": "vendor_a.eps",
    }) + "\n")
    rows = read_lineage(path)
    assert rows[0].source_node_id == "vendor_a.eps"


# --- Oracle parity on the FIX-R2 scenarios -----------------------------------

def _assert_oracle_agrees(bundle: Bundle):
    bundle_dict = json.loads(bundle.model_dump_json())
    core = core_audit(bundle).decisions[0]
    oracle = oracle_audit(bundle_dict)["decisions"][0]
    assert core.status == oracle["status"]
    core_v = sorted(
        (f.violation_class, str(f.record_id), str(f.feature_id),
         tuple(f.witness_path))
        for f in core.findings
    )
    oracle_v = sorted(
        (v["violation_class"], str(v["record_id"]), str(v["feature_id"]),
         tuple(v["witness_path"]))
        for v in oracle["violations"]
    )
    assert core_v == oracle_v


def test_fix_r2_oracle_parity():
    scenarios = [
        # ambiguous binding (GPT counterexample)
        Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA"),
            row("pe_combined", "EA"),
            row("pe_combined", "FC", role="market_input"),
        ]),
        # only vendor A bound
        Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA", node="vendor_a.eps"),
            row("pe_combined", "EA", node="vendor_a.eps"),
            row("pe_combined", "FC", node="market.close", role="market_input"),
        ]),
        # both bound, timely
        Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA", node="vendor_a.eps"),
            row("combined_eps", "EB", node="vendor_b.eps"),
            row("pe_combined", "EA", node="vendor_a.eps"),
            row("pe_combined", "EB", node="vendor_b.eps"),
            row("pe_combined", "FC", node="market.close", role="market_input"),
        ]),
        # vendor B late
        Bundle(facts=[EA, EB_LATE, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA", node="vendor_a.eps"),
            row("combined_eps", "EBL", node="vendor_b.eps"),
            row("pe_combined", "EA", node="vendor_a.eps"),
            row("pe_combined", "EBL", node="vendor_b.eps"),
            row("pe_combined", "FC", node="market.close", role="market_input"),
        ]),
        # invalid binding (unknown node)
        Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA", node="vendor_c.eps"),
            row("pe_combined", "EA", node="vendor_a.eps"),
            row("pe_combined", "FC", node="market.close", role="market_input"),
        ]),
        # UNKNOWN availability hiding CROSS_ENTITY (GPT P2-R2-01 case)
        Bundle(
            facts=[fact("FX", asset="MSFT", avail=None, basis="UNKNOWN"), FC],
            decisions=[dec(universe="U1")], manifest=XSTD,
            universe_members={"U1": ["AAPL"]},
            lineage=[
                row("eps_ttm", "FX", consumer="MSFT"),
                row("x_eps", "FX", consumer="MSFT", role="cross_input"),
                row("pe_ttm", "FX", consumer="MSFT"),
                row("pe_ttm", "FC", role="market_input"),
            ],
        ),
        # UNKNOWN availability, clean asset side
        Bundle(facts=[fact("FU", avail=None, basis="UNKNOWN"), FC],
               decisions=[dec()], manifest=STD, lineage=[
                   row("eps_ttm", "FU"),
                   row("pe_ttm", "FU"),
                   row("pe_ttm", "FC", role="market_input"),
               ]),
    ]
    for bundle in scenarios:
        _assert_oracle_agrees(bundle)


# --- Independent Astra review round 1 findings (FIX-R2 review) --------------

def test_review_p1_01_same_record_two_nodes_is_contradictory():
    # One physical record bound to vendor_a.eps AND vendor_b.eps within one
    # decision: at least one assertion is false, so every row for the
    # record is unresolved and neither branch is covered.
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EA", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EA", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    unresolved = [f for f in res.findings
                  if f.violation_class == "LINEAGE_SOURCE_UNRESOLVED"]
    assert len(unresolved) == 4
    assert all("multiple source nodes" in f.detail for f in unresolved)
    assert _missing_branches(res) == [
        "MISSING_LINEAGE:combined_eps:vendor_a.eps",
        "MISSING_LINEAGE:combined_eps:vendor_b.eps",
        "MISSING_LINEAGE:pe_combined:vendor_a.eps",
        "MISSING_LINEAGE:pe_combined:vendor_b.eps",
    ]


def test_review_p1_01_cross_feature_conflict_also_demoted():
    # combined_eps binds EA to vendor_a; pe_combined binds EA to vendor_b.
    # Same decision, same record, two nodes -> contradictory.
    b = Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_b.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    unresolved = [f for f in res.findings
                  if f.violation_class == "LINEAGE_SOURCE_UNRESOLVED"]
    assert {f.record_id for f in unresolved} == {"EA"}
    # EB's binding is consistent, so vendor_b stays covered everywhere;
    # vendor_a is covered nowhere (EA demoted).
    assert _missing_branches(res) == [
        "MISSING_LINEAGE:combined_eps:vendor_a.eps",
        "MISSING_LINEAGE:pe_combined:vendor_a.eps",
    ]


def test_review_p1_01_same_record_same_node_across_features_ok():
    # Guard: transitive rows binding one record to the SAME node in
    # several features are consistent and stay CLEAN.
    b = Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"


def test_review_p1_01_conflict_is_per_decision():
    # Guard: the same record bound to different nodes in DIFFERENT
    # decisions is independent lineage, not a contradiction.
    d2 = dec(did="D2")
    rows = [
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ]
    rows_d2 = [
        LineageRow(decision_id="D2", feature_id=r.feature_id,
                   source_record_id=r.source_record_id,
                   consumer_asset_id="AAPL", dependency_role=r.dependency_role,
                   source_node_id=("vendor_b.eps" if r.source_record_id == "EA"
                                   else "vendor_a.eps" if r.source_record_id == "EB"
                                   else "market.close"))
        for r in rows
    ]
    b = Bundle(facts=[EA, EB, FC], decisions=[dec(), d2], manifest=DUAL,
               lineage=rows + rows_d2)
    results = core_audit(b).decisions
    assert [r.status for r in results] == ["CLEAN", "CLEAN"]


def test_review_p1_02_source_node_endpoint_rejected():
    # Zero-feature manifest + a lineage row on a source node: nothing was
    # consumed by any feature, so CLEAN would be vacuous. The core
    # rejects the bundle; the oracle reports MISSING_LINEAGE.
    import pytest

    manifest = FeatureManifest(schema="asoffence.features/1",
                               nodes=[src("vendor_a.eps")])
    b = Bundle(facts=[EA], decisions=[dec()], manifest=manifest, lineage=[
        row("vendor_a.eps", "EA"),
    ])
    with pytest.raises(ValueError, match="source node"):
        core_audit(b)
    oracle = oracle_audit(json.loads(b.model_dump_json()))["decisions"][0]
    assert oracle["status"] == "INDETERMINATE"
    assert any(v["violation_class"] == "MISSING_LINEAGE"
               for v in oracle["violations"])


def test_review_p1_02_source_row_in_complete_bundle_rejected():
    # A source-as-consumer row added to an otherwise complete bundle must
    # not pass silently.
    import pytest

    b = Bundle(facts=[EA, EB, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "EB", node="vendor_b.eps"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "EB", node="vendor_b.eps"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
        row("vendor_a.eps", "EA"),
    ])
    with pytest.raises(ValueError, match="source node"):
        core_audit(b)
    oracle = oracle_audit(json.loads(b.model_dump_json()))["decisions"][0]
    assert oracle["status"] == "INDETERMINATE"


def test_review_p1_03_unknown_availability_witness_keeps_bound_node():
    # A bound row's UNKNOWN_AVAILABILITY finding must carry the full DAG
    # witness through the bound source node, like every other finding.
    ub = fact("UB", avail=None, basis="UNKNOWN")
    b = Bundle(facts=[EA, ub, FC], decisions=[dec()], manifest=DUAL, lineage=[
        row("combined_eps", "EA", node="vendor_a.eps"),
        row("combined_eps", "UB", node="vendor_b.eps", consumer="MSFT"),
        row("pe_combined", "EA", node="vendor_a.eps"),
        row("pe_combined", "UB", node="vendor_b.eps", consumer="MSFT"),
        row("pe_combined", "FC", node="market.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"  # consumer mismatch is deterministic
    unknown = [f for f in res.findings
               if f.violation_class == "UNKNOWN_AVAILABILITY"]
    witnesses = {f.feature_id: f.witness_path for f in unknown}
    assert witnesses["combined_eps"] == ["combined_eps", "vendor_b.eps", "UB"]
    assert witnesses["pe_combined"] == [
        "pe_combined", "combined_eps", "vendor_b.eps", "UB",
    ]


def test_review_p1_03_observed_missing_ingested_witness_keeps_bound_node():
    ub = fact("UB", avail="2025-02-11T10:00:00Z", ing=None)
    fc = fact("FC", field="close", avail="2025-02-13T10:00:00Z",
              ing="2025-02-13T10:01:00Z", event="2025-02-13T11:00:00Z")
    ea = fact("EA", avail="2025-02-10T10:00:00Z", ing="2025-02-10T10:01:00Z")
    b = Bundle(facts=[ea, ub, fc], decisions=[dec(mode="OBSERVED")],
               manifest=DUAL, lineage=[
                   row("combined_eps", "EA", node="vendor_a.eps"),
                   row("combined_eps", "UB", node="vendor_b.eps"),
                   row("pe_combined", "EA", node="vendor_a.eps"),
                   row("pe_combined", "UB", node="vendor_b.eps"),
                   row("pe_combined", "FC", node="market.close",
                       role="market_input"),
               ])
    res = core_audit(b).decisions[0]
    unknown = [f for f in res.findings
               if f.violation_class == "UNKNOWN_AVAILABILITY"]
    witnesses = {f.feature_id: f.witness_path for f in unknown}
    assert witnesses["combined_eps"] == ["combined_eps", "vendor_b.eps", "UB"]


def test_review_p2_01_explicit_unreachable_binding_diagnostic():
    # Explicit binding to a real source that is unreachable from the
    # feature: SOURCE_UNRESOLVED (the binding is wrong), even though the
    # field also has no reachable source on this feature.
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("vendor_a.eps"), src("m.close"),
        feat("eps_only", ["vendor_a.eps"]),
        feat("with_close", ["m.close"]),
    ])
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=manifest, lineage=[
        row("eps_only", "EA", node="vendor_a.eps"),
        row("eps_only", "FC", node="m.close", role="market_input"),
        row("with_close", "FC", node="m.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    fc_findings = [f for f in res.findings
                   if f.record_id == "FC" and f.feature_id == "eps_only"]
    assert [f.violation_class for f in fc_findings] == ["LINEAGE_SOURCE_UNRESOLVED"]
    assert "not reachable" in fc_findings[0].detail


def test_review_oracle_parity():
    scenarios = [
        # P1-01: same record, two nodes, one decision
        Bundle(facts=[EA, FC], decisions=[dec()], manifest=DUAL, lineage=[
            row("combined_eps", "EA", node="vendor_a.eps"),
            row("combined_eps", "EA", node="vendor_b.eps"),
            row("pe_combined", "EA", node="vendor_a.eps"),
            row("pe_combined", "FC", node="market.close", role="market_input"),
        ]),
        # P1-03: bound UNKNOWN row witness
        Bundle(facts=[EA, fact("UB", avail=None, basis="UNKNOWN"), FC],
               decisions=[dec()], manifest=DUAL, lineage=[
                   row("combined_eps", "EA", node="vendor_a.eps"),
                   row("combined_eps", "UB", node="vendor_b.eps", consumer="MSFT"),
                   row("pe_combined", "EA", node="vendor_a.eps"),
                   row("pe_combined", "UB", node="vendor_b.eps", consumer="MSFT"),
                   row("pe_combined", "FC", node="market.close",
                       role="market_input"),
               ]),
        # P2-01: explicit unreachable binding
        Bundle(facts=[EA, FC], decisions=[dec()],
               manifest=FeatureManifest(schema="asoffence.features/1", nodes=[
                   src("vendor_a.eps"), src("m.close"),
                   feat("eps_only", ["vendor_a.eps"]),
                   feat("with_close", ["m.close"]),
               ]), lineage=[
                   row("eps_only", "EA", node="vendor_a.eps"),
                   row("eps_only", "FC", node="m.close", role="market_input"),
                   row("with_close", "FC", node="m.close", role="market_input"),
               ]),
    ]
    for bundle in scenarios:
        _assert_oracle_agrees(bundle)


# --- Independent Astra review round 2 findings ------------------------------

def _padded_id_files(tmp_path, facts_format="jsonl"):
    """Facts EA (eligible) and ' EA' (late) — ids that collide under
    whitespace trimming. Lineage references ' EA'."""
    from asoffence.io.loaders import load_bundle

    ea = fact("EA", avail="2025-02-10T10:00:00Z")
    padded = fact(" EA", avail="2025-02-15T10:00:00Z")
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    feat_path = tmp_path / "features.json"
    feat_path.write_text(manifest.model_dump_json(by_alias=True), encoding="utf-8")
    dec_path = tmp_path / "decisions.jsonl"
    dec_path.write_text(dec().model_dump_json() + "\n", encoding="utf-8")
    lin_path = tmp_path / "lineage.csv"
    lin_path.write_text(
        "decision_id,feature_id,source_record_id,consumer_asset_id,"
        "dependency_role,source_node_id\n"
        'D1,f," EA",AAPL,input,a.eps\n',
        encoding="utf-8",
    )
    if facts_format == "jsonl":
        facts_path = tmp_path / "facts.jsonl"
        facts_path.write_text(
            ea.model_dump_json() + "\n" + padded.model_dump_json() + "\n",
            encoding="utf-8",
        )
    else:
        facts_path = tmp_path / "facts.csv"
        facts_path.write_text(
            "record_id,asset_id,field,value,available_at,ingested_at,"
            "availability_basis,source_id,revision_id,event_time,event_time_kind\n"
            "EA,AAPL,eps,1.0,2025-02-10T10:00:00Z,,EXACT,synthetic,r1,"
            "2025-02-09T10:00:00Z,OBSERVATION\n"
            '" EA",AAPL,eps,1.0,2025-02-15T10:00:00Z,,EXACT,synthetic,r1,'
            "2025-02-09T10:00:00Z,OBSERVATION\n",
            encoding="utf-8",
        )
    return load_bundle(facts_path, dec_path, feat_path, lin_path)


def test_review2_p1_01_csv_lineage_preserves_padded_record_id(tmp_path):
    # CSV normalization must not substitute record 'EA' for ' EA': the
    # referenced record is late, so the verdict is LEAK, never CLEAN.
    bundle = _padded_id_files(tmp_path, facts_format="jsonl")
    assert [f.record_id for f in bundle.facts] == ["EA", " EA"]
    assert bundle.lineage[0].source_record_id == " EA"
    res = core_audit(bundle).decisions[0]
    assert res.status == "LEAK"
    late = [f for f in res.findings
            if f.violation_class == "AVAILABILITY_AFTER_CUTOFF"]
    assert len(late) == 1
    assert late[0].witness_path == ["f", "a.eps", " EA"]


def test_review2_p1_01_csv_facts_preserve_padded_record_id(tmp_path):
    bundle = _padded_id_files(tmp_path, facts_format="csv")
    assert [f.record_id for f in bundle.facts] == ["EA", " EA"]
    res = core_audit(bundle).decisions[0]
    assert res.status == "LEAK"


def test_review2_p1_01_whitespace_only_optional_cell_is_empty(tmp_path):
    # Guard: a whitespace-only optional cell still counts as omitted.
    from asoffence.io.loaders import load_bundle

    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    feat_path = tmp_path / "features.json"
    feat_path.write_text(manifest.model_dump_json(by_alias=True), encoding="utf-8")
    dec_path = tmp_path / "decisions.jsonl"
    dec_path.write_text(dec().model_dump_json() + "\n", encoding="utf-8")
    facts_path = tmp_path / "facts.jsonl"
    facts_path.write_text(fact("EA").model_dump_json() + "\n", encoding="utf-8")
    lin_path = tmp_path / "lineage.csv"
    lin_path.write_text(
        "decision_id,feature_id,source_record_id,consumer_asset_id,"
        "dependency_role,source_node_id\n"
        "D1,f,EA,AAPL,input, \n",
        encoding="utf-8",
    )
    bundle = load_bundle(facts_path, dec_path, feat_path, lin_path)
    assert bundle.lineage[0].source_node_id is None
    assert core_audit(bundle).decisions[0].status == "CLEAN"


def test_review2_p1_01_padded_enum_fails_closed(tmp_path):
    # A padded enum value is malformed input, not something to silently
    # reinterpret: loading must fail rather than strip-and-accept.
    import pytest

    from asoffence.io.csv_reader import read_facts_csv

    facts_path = tmp_path / "facts.csv"
    facts_path.write_text(
        "record_id,asset_id,field,value,available_at,ingested_at,"
        "availability_basis,source_id,revision_id,event_time,event_time_kind\n"
        "EA,AAPL,eps,1.0,2025-02-10T10:00:00Z,, EXACT,synthetic,r1,"
        "2025-02-09T10:00:00Z,OBSERVATION\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        read_facts_csv(facts_path)


def test_review2_p2_01_demotion_covers_unresolved_rows():
    # Every row for a conflicted record becomes LINEAGE_SOURCE_UNRESOLVED,
    # including a row that on its own would be LINEAGE_FIELD_UNRESOLVED.
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), src("b.eps"), feat("f", ["a.eps", "b.eps"]),
        src("m.close"), feat("g", ["m.close"]),
    ])
    b = Bundle(facts=[EA, FC], decisions=[dec()], manifest=manifest, lineage=[
        row("f", "EA", node="a.eps"),
        row("f", "EA", node="b.eps"),
        row("g", "EA"),
        row("g", "FC", node="m.close", role="market_input"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    ea_classes = [f.violation_class for f in res.findings if f.record_id == "EA"]
    assert ea_classes == ["LINEAGE_SOURCE_UNRESOLVED"] * 3
    _assert_oracle_agrees(b)


# --- Independent Astra review round 3 findings ------------------------------

def _round3_files(tmp_path, lineage_text, lineage_name="lineage.csv"):
    from asoffence.io.loaders import load_bundle

    ea = fact("EA", avail="2025-02-10T10:00:00Z")
    padded = fact(" EA", avail="2025-02-15T10:00:00Z")
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    feat_path = tmp_path / "features.json"
    feat_path.write_text(manifest.model_dump_json(by_alias=True), encoding="utf-8")
    dec_path = tmp_path / "decisions.jsonl"
    dec_path.write_text(dec().model_dump_json() + "\n", encoding="utf-8")
    facts_path = tmp_path / "facts.jsonl"
    facts_path.write_text(
        ea.model_dump_json() + "\n" + padded.model_dump_json() + "\n",
        encoding="utf-8",
    )
    lin_path = tmp_path / lineage_name
    lin_path.write_text(lineage_text, encoding="utf-8")
    return load_bundle(facts_path, dec_path, feat_path, lin_path)


def test_review3_p1_01_duplicate_csv_header_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="duplicate"):
        _round3_files(
            tmp_path,
            "decision_id,feature_id,source_record_id,source_record_id,"
            "consumer_asset_id,dependency_role,source_node_id\n"
            'D1,f," EA",EA,AAPL,input,a.eps\n',
        )


def test_review3_p1_01_normalized_duplicate_csv_header_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="duplicate"):
        _round3_files(
            tmp_path,
            "decision_id,feature_id,source_record_id, source_record_id ,"
            "consumer_asset_id,dependency_role,source_node_id\n"
            'D1,f," EA",EA,AAPL,input,a.eps\n',
        )


def test_review3_p1_02_duplicate_jsonl_key_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="duplicate"):
        _round3_files(
            tmp_path,
            '{"decision_id": "D1", "feature_id": "f",'
            ' "source_record_id": " EA", "source_record_id": "EA",'
            ' "consumer_asset_id": "AAPL", "dependency_role": "input",'
            ' "source_node_id": "a.eps"}\n',
            lineage_name="lineage.jsonl",
        )


def test_review3_p1_02_duplicate_manifest_key_rejected(tmp_path):
    import pytest

    from asoffence.io.json_reader import read_features_json

    feat_path = tmp_path / "features.json"
    feat_path.write_text(
        '{"schema": "asoffence.features/1", "schema": "asoffence.features/1",'
        ' "nodes": []}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        read_features_json(feat_path)


def test_review3_p1_03_unterminated_csv_quote_rejected(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="malformed|quote|CSV"):
        _round3_files(
            tmp_path,
            "decision_id,feature_id,source_record_id,consumer_asset_id,"
            "dependency_role\n"
            'D1,f,EA,AAPL,"input\n'
            "D1,f, EA,AAPL,input\n",
        )


def test_review3_p1_03_terminated_multiline_quote_still_loads(tmp_path):
    # Guard: strict parsing must keep correctly terminated multiline
    # quoted fields working.
    bundle = _round3_files(
        tmp_path,
        "decision_id,feature_id,source_record_id,consumer_asset_id,"
        "dependency_role\n"
        'D1,f,EA,AAPL,"in\nput"\n',
    )
    assert bundle.lineage[0].dependency_role == "in\nput"
    assert core_audit(bundle).decisions[0].status == "CLEAN"


def test_review3_p1_04_submicrosecond_timestamp_rejected():
    import pytest

    # Raw string input (the CSV/JSONL path): the model must reject
    # sub-microsecond precision rather than truncate it.
    with pytest.raises(ValueError, match="microsecond|precision"):
        FactRecord(
            record_id="NS", asset_id="AAPL", field="eps", value=1.0,
            available_at="2025-02-13T20:00:00.000000001Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    with pytest.raises(ValueError, match="microsecond|precision"):
        FactRecord(
            record_id="NS", asset_id="AAPL", field="eps", value=1.0,
            available_at="2025-02-13T20:00:00Z",
            event_time="2025-02-13T19:00:00.123456789Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )


def test_review3_p1_04_trailing_zero_fraction_accepted():
    # Guard: fractional digits beyond microseconds that are all zero are
    # lossless and stay accepted.
    f = fact("TZ", avail="2025-02-13T20:00:00.123456000Z")
    assert f.available_at.microsecond == 123456


def test_review3_p1_04_one_microsecond_after_inclusive_cutoff_leaks():
    # Guard: +1 microsecond past an inclusive cutoff is a LEAK (the
    # boundary the nanosecond case must not slip under).
    late = fact("LATE", avail="2025-02-13T20:00:00.000001Z",
                event="2025-02-13T19:00:00Z")
    d = dec(policy="inclusive")  # decision_time 2025-02-13T20:00:00Z
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    b = Bundle(facts=[late], decisions=[d], manifest=manifest, lineage=[
        row("f", "LATE", node="a.eps"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)


def test_review3_p1_04_parquet_nanosecond_timestamps_rejected(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pytest

    from asoffence.io.parquet_reader import read_facts_parquet

    table = pa.table({
        "record_id": ["EA"],
        "asset_id": ["AAPL"],
        "field": ["eps"],
        "value": [1.0],
        "available_at": pa.array(
            [1739443200000000001], type=pa.timestamp("ns", tz="UTC")
        ),
        "availability_basis": ["EXACT"],
        "source_id": ["synthetic"],
        "revision_id": ["r1"],
        "event_time": pa.array(
            [1739356800000000000], type=pa.timestamp("ns", tz="UTC")
        ),
        "event_time_kind": ["OBSERVATION"],
    })
    pq_path = tmp_path / "facts.parquet"
    pq.write_table(table, pq_path)
    with pytest.raises(ValueError, match="nanosecond|microsecond|precision"):
        read_facts_parquet(pq_path)


# --- Independent Astra review round 4 findings ------------------------------

def test_review4_p1_01_dst_fallback_uses_utc_instants():
    # Repeated-hour (DST fallback) timestamps sharing one ZoneInfo must
    # compare by UTC instant, not wall clock: ingested 01:10 fold=1 is
    # 06:10Z, after the 06:00Z cutoff, so OBSERVED effective time leaks.
    from zoneinfo import ZoneInfo

    z = ZoneInfo("America/New_York")
    f = FactRecord(
        record_id="EA", asset_id="AAPL", field="eps", value=1.0,
        available_at=datetime(2025, 11, 2, 1, 50, tzinfo=z, fold=0),
        ingested_at=datetime(2025, 11, 2, 1, 10, tzinfo=z, fold=1),
        event_time=datetime(2025, 11, 1, 12, 0, tzinfo=z),
        availability_basis="EXACT", source_id="synthetic", revision_id="1",
    )
    # Timestamps are normalized to UTC at the model boundary.
    assert f.available_at.hour == 5 and f.available_at.utcoffset().total_seconds() == 0
    assert f.ingested_at.hour == 6
    d = Decision(
        decision_id="D1", asset_id="AAPL",
        decision_time=ts("2025-11-02T06:00:00Z"),
        visibility_mode="OBSERVED", cutoff_policy="strict_before",
    )
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("s.eps"), feat("F", ["s.eps"]),
    ])
    b = Bundle(facts=[f], decisions=[d], manifest=manifest, lineage=[
        row("F", "EA", node="s.eps"),
    ])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)
    _assert_oracle_agrees(b)


def test_review4_p1_02_string_epoch_milliseconds_rejected():
    import pytest

    with pytest.raises(ValueError, match="ISO-8601|epoch"):
        FactRecord(
            record_id="EP", asset_id="AAPL", field="eps", value=1.0,
            available_at="1739476800000.000001",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    with pytest.raises(ValueError, match="ISO-8601|epoch"):
        FactRecord(
            record_id="EP", asset_id="AAPL", field="eps", value=1.0,
            available_at="1739476800",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )


def test_review4_p1_03_short_csv_row_rejected(tmp_path):
    import pytest

    from asoffence.io.lineage_reader import read_lineage

    lin_path = tmp_path / "lineage.csv"
    lin_path.write_text(
        "decision_id,feature_id,consumer_asset_id,dependency_role,"
        "source_record_id,source_node_id\n"
        "D1,F,AAPL,EA,s.eps\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="fields|row"):
        read_lineage(lin_path)


def _agent_bundle(window_start, window_end):
    from asoffence.core.models import AgentAccess

    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    access = AgentAccess(
        decision_id="D1", agent_id="agent-1", tool_name="search",
        source_id="synthetic",
        requested_at=ts("2025-02-13T19:00:00Z"),
        returned_at=ts("2025-02-13T19:00:00Z"),
        requested_window_start=ts(window_start) if window_start else None,
        requested_window_end=ts(window_end) if window_end else None,
        record_ids=["EA"],
    )
    return Bundle(facts=[EA], decisions=[dec()], manifest=manifest, lineage=[
        row("f", "EA", node="a.eps"),
    ], agent_accesses=[access])


def test_review4_p1_04_future_only_window_start_is_mismatch():
    b = _agent_bundle("2025-02-13T21:00:00Z", None)
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AGENT_WINDOW_MISMATCH" in _classes(res)
    _assert_oracle_agrees(b)


def test_review4_p1_04_unbounded_window_is_mismatch():
    # A window with a start but no end is unbounded: its scope crosses
    # the decision time by construction.
    b = _agent_bundle("2025-02-13T19:00:00Z", None)
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AGENT_WINDOW_MISMATCH" in _classes(res)
    _assert_oracle_agrees(b)


def test_review4_p1_04_confined_windows_stay_clean():
    # Guards: bounded window inside the cutoff, and end-only window
    # ending before the cutoff, stay CLEAN.
    b = _agent_bundle("2025-02-13T19:00:00Z", "2025-02-13T19:30:00Z")
    assert core_audit(b).decisions[0].status == "CLEAN"
    _assert_oracle_agrees(b)
    b2 = _agent_bundle(None, "2025-02-13T19:30:00Z")
    assert core_audit(b2).decisions[0].status == "CLEAN"
    _assert_oracle_agrees(b2)


def test_review4_p1_05_impossible_agent_chronology_rejected():
    import pytest

    from asoffence.core.models import AgentAccess

    with pytest.raises(ValueError, match="requested_at|returned_at|chronology"):
        AgentAccess(
            decision_id="D1", agent_id="agent-1", tool_name="search",
            source_id="synthetic",
            requested_at=ts("2025-02-13T21:00:00Z"),
            returned_at=ts("2025-02-13T19:00:00Z"),
            record_ids=["EA"],
        )


def test_review4_p2_01_fact_value_required_and_finite():
    import pytest

    with pytest.raises(ValueError):
        FactRecord(
            record_id="NV", asset_id="AAPL", field="eps",
            available_at="2025-02-10T10:00:00Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    with pytest.raises(ValueError, match="finite|value"):
        FactRecord(
            record_id="INF", asset_id="AAPL", field="eps", value=float("inf"),
            available_at="2025-02-10T10:00:00Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    with pytest.raises(ValueError, match="finite|value"):
        FactRecord(
            record_id="NAN", asset_id="AAPL", field="eps", value=float("nan"),
            available_at="2025-02-10T10:00:00Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    # Guards: zero and text values stay valid.
    ok = FactRecord(
        record_id="OK", asset_id="AAPL", field="eps", value=0,
        available_at="2025-02-10T10:00:00Z",
        availability_basis="EXACT", source_id="synthetic", revision_id="1",
    )
    assert ok.value == 0


# --- Independent Astra review round 5 findings ------------------------------

def test_review5_p1_01_pandas_nanosecond_timestamp_rejected():
    import pandas as pd
    import pytest

    with pytest.raises(ValueError, match="microsecond|precision"):
        FactRecord(
            record_id="NS", asset_id="AAPL", field="eps", value=1.0,
            available_at=pd.Timestamp("2025-02-13T20:00:00.000000001Z"),
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )


def test_review5_p1_01_pandas_microsecond_timestamp_normalized():
    # A pandas Timestamp at microsecond precision is accepted but stored
    # as a plain datetime, so serialization cannot change the verdict.
    import pandas as pd

    f = FactRecord(
        record_id="US", asset_id="AAPL", field="eps", value=1.0,
        available_at=pd.Timestamp("2025-02-13T20:00:00.000001Z"),
        event_time=pd.Timestamp("2025-02-13T19:00:00Z"),
        availability_basis="EXACT", source_id="synthetic", revision_id="1",
    )
    assert type(f.available_at) is datetime
    manifest = FeatureManifest(schema="asoffence.features/1", nodes=[
        src("a.eps"), feat("f", ["a.eps"]),
    ])
    b = Bundle(facts=[f], decisions=[dec(policy="inclusive")],
               manifest=manifest, lineage=[row("f", "US", node="a.eps")])
    assert core_audit(b).decisions[0].status == "LEAK"
    restored = Bundle.model_validate_json(b.model_dump_json())
    assert core_audit(restored).decisions[0].status == "LEAK"
    _assert_oracle_agrees(restored)


def _raw_bundle_dict(available_at: str) -> dict:
    return {
        "facts": [{
            "record_id": "EA", "asset_id": "AAPL", "field": "eps",
            "value": 1.0, "available_at": available_at,
            "event_time": "2025-02-13T19:00:00Z",
            "availability_basis": "EXACT", "source_id": "synthetic",
            "revision_id": "1",
        }],
        "decisions": [{
            "decision_id": "D1", "asset_id": "AAPL",
            "decision_time": "2025-02-13T20:00:00Z",
            "visibility_mode": "PUBLIC", "cutoff_policy": "inclusive",
        }],
        "manifest": {"schema": "asoffence.features/1", "nodes": [
            {"feature_id": "a.eps", "kind": "source"},
            {"feature_id": "f", "kind": "feature", "op": "latest",
             "parents": ["a.eps"]},
        ]},
        "lineage": [{
            "decision_id": "D1", "feature_id": "f",
            "source_record_id": "EA", "consumer_asset_id": "AAPL",
            "dependency_role": "input", "source_node_id": "a.eps",
        }],
        "agent_accesses": [],
    }


def test_review5_p1_02_lowercase_z_parity_on_raw_input():
    raw = _raw_bundle_dict("2025-02-13T20:00:00.000001z")
    core = core_audit(Bundle(**raw)).decisions[0]
    assert core.status == "LEAK"
    oracle = oracle_audit(raw)["decisions"][0]
    assert oracle["status"] == "LEAK"


def test_review5_p1_02_unicode_minus_rejected_by_both():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T15:00:00.000001\u221205:00")
    with pytest.raises(ValueError):
        Bundle(**raw)
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review5_p1_02_basic_format_rejected_by_both():
    import pytest

    raw = _raw_bundle_dict("20250213T200000.000001Z")
    with pytest.raises(ValueError):
        Bundle(**raw)
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review5_oracle_validates_requested_at():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "agent-1", "tool_name": "search",
        "source_id": "synthetic",
        "requested_at": "1739476800000.000001",
        "returned_at": "2025-02-13T19:00:00Z",
        "record_ids": ["EA"],
    }]
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw["agent_accesses"][0]["requested_at"] = "2025-02-13T21:00:00Z"
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review5_period_dates_use_iso_grammar():
    import pytest

    with pytest.raises(ValueError):
        FactRecord(
            record_id="P", asset_id="AAPL", field="eps", value=1.0,
            available_at="2025-02-10T10:00:00Z",
            period_start=1739145600,
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )
    with pytest.raises(ValueError, match="period"):
        FactRecord(
            record_id="P", asset_id="AAPL", field="eps", value=1.0,
            available_at="2025-02-10T10:00:00Z",
            period_start="2025-02-10", period_end="2025-02-01",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )


# --- Independent Astra review round 6 findings ------------------------------

def test_review6_p1_01_offset_seconds_rejected_by_both():
    import pytest

    for ts_value in ("2025-02-13T20:00:00-00:00:01",
                     "2025-02-13T20:00:00+01:00:00"):
        raw = _raw_bundle_dict(ts_value)
        with pytest.raises(ValueError):
            Bundle(**raw)
        with pytest.raises(ValueError):
            oracle_audit(raw)


def test_review6_p1_02_assignment_is_validated():
    # Mutating a model field must re-validate: assigning the string
    # "OBSERVED" coerces to the enum (OBSERVED semantics apply), and an
    # invalid assignment raises instead of silently changing semantics.
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["ingested_at"] = "2025-02-13T20:00:00.000001Z"
    b = Bundle(**raw)
    b.decisions[0].visibility_mode = "OBSERVED"
    assert core_audit(b).decisions[0].status == "LEAK"
    with pytest.raises(ValueError):
        b.decisions[0].visibility_mode = "SIDEWAYS"
    with pytest.raises(ValueError):
        b.facts[0].available_at = "1739476800000.000001"


def test_review6_p2_01_oracle_rejects_invalid_periods_and_windows():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["period_start"] = "1739476800"
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0].update(period_start="2025-02-13", period_end="2025-01-01")
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "agent-1", "tool_name": "search",
        "source_id": "synthetic",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z",
        "requested_window_start": "2025-02-13T20:00:00Z",
        "requested_window_end": "2025-02-13T19:00:00Z",
        "record_ids": ["EA"],
    }]
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review6_p2_02_supersession_cycle_rejected():
    import pytest

    from asoffence.core.validate import validate_bundle

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["supersedes_id"] = "B"
    other = dict(raw["facts"][0], record_id="B", supersedes_id="EA")
    raw["facts"].append(other)
    b = Bundle(**raw)
    result = validate_bundle(b)
    assert any("cycle" in e for e in result.errors)
    with pytest.raises(ValueError):
        core_audit(b)
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review6_p2_03_numeric_values_preserved_exactly():
    from decimal import Decimal

    import numpy as np
    import pytest

    f = FactRecord(
        record_id="N", asset_id="AAPL", field="eps",
        value=np.int64(2**53 + 1),
        available_at="2025-02-10T10:00:00Z",
        availability_basis="EXACT", source_id="synthetic", revision_id="1",
    )
    assert f.value == 2**53 + 1 and type(f.value) is int
    f2 = FactRecord(
        record_id="N", asset_id="AAPL", field="eps", value=np.bool_(True),
        available_at="2025-02-10T10:00:00Z",
        availability_basis="EXACT", source_id="synthetic", revision_id="1",
    )
    assert f2.value is True
    with pytest.raises(ValueError, match="value|Decimal|convert"):
        FactRecord(
            record_id="N", asset_id="AAPL", field="eps",
            value=Decimal("1.1234567890123456789"),
            available_at="2025-02-10T10:00:00Z",
            availability_basis="EXACT", source_id="synthetic",
            revision_id="1",
        )


def test_review6_p3_01_bool_window_rejected():
    import pytest

    with pytest.raises(ValueError):
        FeatureNode(feature_id="f", kind="feature", op="rolling_mean",
                    parents=["a.eps"], window=True)
    ok = FeatureNode(feature_id="f", kind="feature", op="rolling_mean",
                     parents=["a.eps"], window=3)
    assert ok.window == 3


# --- Independent Astra review round 7 findings ------------------------------

def test_review7_p1_01_in_place_mutation_revalidated_at_audit():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"].append({"feature_id": "b.price", "kind": "source"})
    b = Bundle(**raw)
    b.manifest.nodes[0].parents.append("b.price")  # in-place, unvalidated
    with pytest.raises(ValueError):
        core_audit(b)


def test_review7_p1_02_failed_assignment_state_revalidated():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "synthetic",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z",
        "record_ids": ["EA"],
    }]
    b = Bundle(**raw)
    with pytest.raises(ValueError):
        b.agent_accesses[0].requested_at = "2025-02-13T21:00:00Z"
    # Pydantic retains the rejected value; the audit boundary must
    # revalidate instead of auditing the impossible chronology CLEAN.
    with pytest.raises(ValueError):
        core_audit(b)


def test_review7_p1_03_long_supersession_chain_audits():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    n = 1100
    raw["facts"] = [
        dict(raw["facts"][0], record_id=str(i),
             supersedes_id=str(i + 1) if i < n - 1 else None,
             available_at="2025-02-13T21:00:00Z" if i < 2
             else "2025-02-13T19:00:00Z")
        for i in range(n)
    ]
    raw["lineage"][0]["source_record_id"] = "0"
    result = core_audit(Bundle(**raw))
    assert result.decisions[0].status == "LEAK"
    assert oracle_audit(raw)["decisions"][0]["status"] == "LEAK"


def test_review7_p1_04_oracle_rejects_duplicate_ids():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T21:00:00Z")
    raw["facts"].append(_raw_bundle_dict("2025-02-13T19:00:00Z")["facts"][0])
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"].append(dict(raw["manifest"]["nodes"][0]))
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["decisions"].append(dict(raw["decisions"][0]))
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review7_p1_05_oracle_rejects_bad_manifest():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1]["parents"].append("missing")
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1]["parents"].append("f")
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][0]["parents"] = ["a.eps"]
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"].append(
        {"feature_id": "g", "kind": "feature", "op": "identity",
         "parents": ["f"]}
    )
    raw["manifest"]["nodes"][1]["parents"].append("g")
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review7_p1_06_oracle_rejects_incomplete_agent_evidence():
    import pytest

    def with_access(**overrides):
        raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
        acc = {
            "decision_id": "D1", "agent_id": "a", "tool_name": "t",
            "source_id": "synthetic",
            "requested_at": "2025-02-13T19:00:00Z",
            "returned_at": "2025-02-13T19:00:00Z",
            "record_ids": ["EA"],
        }
        acc.update(overrides)
        raw["agent_accesses"] = [acc]
        return raw

    for raw in (with_access(requested_at=None),
                with_access(returned_at=None),
                with_access(record_ids=["absent"])):
        with pytest.raises(ValueError):
            oracle_audit(raw)


def test_review7_p2_01_oracle_rejects_impossible_dates():
    import pytest

    for key, value in (("period_start", "2025-02-29"),
                       ("period_end", "2025-13-01")):
        raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
        raw["facts"][0][key] = value
        with pytest.raises(ValueError):
            oracle_audit(raw)


def test_review7_p2_02_exact_real_values_not_rounded():
    from fractions import Fraction

    import pytest

    f = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z")).facts[0]
    with pytest.raises(ValueError):
        f.value = Fraction(2**53 + 1)
    f.value = Fraction(1, 2)
    assert f.value == 0.5


def test_review7_p2_03_oracle_offset_ranges_and_eager_timestamps():
    import pytest

    for ts_value in ("2025-02-13T19:00:00+00:60",
                     "2025-02-13T19:00:00+01:99"):
        raw = _raw_bundle_dict(ts_value)
        with pytest.raises(ValueError):
            oracle_audit(raw)
    # PUBLIC mode: ingestion timestamps are validated even when the
    # mode never consumes them.
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["ingested_at"] = "2025-02-13T20:00:00+00:00:01"
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review7_p2_04_oracle_rejects_invalid_enums():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["ingested_at"] = "2025-02-13T21:00:00Z"
    raw["decisions"][0]["visibility_mode"] = "OBSERVED "
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["decisions"][0]["cutoff_policy"] = "strictly_before"
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["availability_basis"] = "ESTIMATED"
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review7_p1_02b_retained_fact_state_rejected_at_audit():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    with pytest.raises(ValueError):
        b.facts[0].available_at = None  # retained by Pydantic
    with pytest.raises(ValueError):
        core_audit(b)


# --- Independent Astra review round 8 findings ------------------------------

def test_review8_p1_01_retained_schedule_state_rejected():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0].event_time_kind = "PREANNOUNCED_SCHEDULE"
    with pytest.raises(ValueError):
        b.facts[0].event_time = None  # retained by Pydantic
    with pytest.raises(ValueError):
        core_audit(b)


def test_review8_p1_02_universe_mapping_revalidated():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.universe_members["U"] = "XAAPL"  # string, not list of members
    with pytest.raises(ValueError):
        core_audit(b)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["universe_members"] = {"U": "XAAPL"}
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["universe_members"] = {"U": ["AAPL", 7]}
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review8_p1_03_subclass_instances_normalized():
    from asoffence.core.models import Decision

    class RelaxedDecision(Decision):
        visibility_mode: str  # type: ignore[assignment]

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["ingested_at"] = "2025-02-13T21:00:00Z"
    raw["decisions"][0]["visibility_mode"] = "OBSERVED"
    b = Bundle(**raw)
    b.decisions = [RelaxedDecision(**raw["decisions"][0])]
    assert core_audit(b).decisions[0].status == "LEAK"


def test_review8_p1_04_oracle_required_fields():
    import pytest

    def mutated(path):
        raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
        target = raw
        for key in path[:-1]:
            target = target[key]
        del target[path[-1]]
        return raw

    for path in (
        ("lineage", 0, "dependency_role"),
        ("facts", 0, "source_id"),
        ("facts", 0, "revision_id"),
        ("facts", 0, "value"),
        ("facts", 0, "availability_basis"),
    ):
        with pytest.raises(ValueError):
            oracle_audit(mutated(path))
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "tool_name": "t", "source_id": "s",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z", "record_ids": ["EA"],
    }]
    with pytest.raises(ValueError):
        oracle_audit(raw)
    # record_ids as a bare string is not a collection of record ids.
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["record_id"] = "E"
    raw["lineage"][0]["source_record_id"] = "E"
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "s",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z", "record_ids": "E",
    }]
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review8_p1_05_oracle_scope_validated():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["asset_id"] = "MSFT"
    raw["manifest"]["nodes"][1]["scope"] = "typo"
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1]["scope"] = "cross_asset"
    raw["manifest"]["nodes"][1].pop("universe_id", None)
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review8_p2_01_oracle_schema_completeness():
    import pytest

    cases = []
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["value"] = None
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["event_time_kind"] = None
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    del raw["manifest"]["nodes"][1]["op"]
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["schema"] = "asoffence.features/2"
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1]["window"] = "3"
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["availability_basis"] = "UNKNOWN"
    cases.append(raw)  # UNKNOWN carrying available_at
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["universe_members"] = None
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = {}
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["surprise"] = 1
    cases.append(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["decisions"][0]["visibility_mode"] = None
    cases.append(raw)
    for raw in cases:
        with pytest.raises(ValueError):
            oracle_audit(raw)


# --- Independent Astra review round 9 findings ------------------------------

def test_review9_p1_01_exclude_field_subclass_keeps_evidence():
    from pydantic import Field

    from asoffence.core.models import LineageRow

    class ExportRow(LineageRow):
        source_node_id: str | None = Field(None, exclude=True)

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = "wrong"
    b = Bundle(**raw)
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    b.lineage[0] = ExportRow(**raw["lineage"][0])
    assert b.lineage[0].source_node_id == "wrong"
    assert core_audit(b).decisions[0].status == "INDETERMINATE"


def test_review9_p1_01b_exclude_field_fact_subclass_keeps_evidence():
    from pydantic import Field

    from asoffence.core.models import FactRecord, PreciseDatetime

    class ExportFact(FactRecord):
        event_time: PreciseDatetime | None = Field(None, exclude=True)

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["event_time"] = "2025-02-14T00:00:00Z"
    b = Bundle(**raw)
    assert core_audit(b).decisions[0].status == "LEAK"
    b.facts[0] = ExportFact(**raw["facts"][0])
    assert core_audit(b).decisions[0].status == "LEAK"


def test_review9_p1_02_model_copy_update_revalidated():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["ingested_at"] = "2025-02-13T21:00:00Z"
    b = Bundle(**raw)
    b.decisions[0] = b.decisions[0].model_copy(
        update={"visibility_mode": "OBSERVED"}
    )
    assert core_audit(b).decisions[0].status == "LEAK"
    # Wrong-typed fact fields via model_copy are rebuilt, not trusted.
    b2 = Bundle(**raw)
    b2.facts[0] = b2.facts[0].model_copy(
        update={"availability_basis": "UNKNOWN"}
    )
    import pytest

    with pytest.raises(ValueError):
        core_audit(b2)


def test_review9_p2_01_oracle_schema_alias_rules():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["schema"] = None
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"] = {
        "schema": "asoffence.features/1",
        "schema_": "asoffence.features/2",
        "nodes": raw["manifest"]["nodes"],
    }
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review9_p2_02_oracle_field_types():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][0]["op"] = 7
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1]["universe_id"] = 7
    with pytest.raises(ValueError):
        oracle_audit(raw)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["universe_members"] = {2: ["AAPL"]}
    with pytest.raises(ValueError):
        oracle_audit(raw)


def test_review9_p2_03_window_only_violation_names_no_record():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    other = dict(raw["facts"][0], record_id="X")
    raw["facts"].append(other)
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "synthetic",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z",
        "requested_window_end": "2025-02-13T21:00:00Z",
        "record_ids": ["X", "EA"],
    }]
    result = core_audit(Bundle(**raw))
    agent_findings = [
        f for f in result.decisions[0].findings
        if f.violation_class == "AGENT_WINDOW_MISMATCH"
    ]
    assert agent_findings and agent_findings[0].record_id is None
    oracle_result = oracle_audit(raw)
    oracle_agent = [
        v for v in oracle_result["decisions"][0]["violations"]
        if v["violation_class"] == "AGENT_WINDOW_MISMATCH"
    ]
    assert oracle_agent and oracle_agent[0]["record_id"] is None


# --- Independent Astra review round 10 findings -----------------------------

def test_review10_p1_01_dst_fold_model_copy_normalized():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    z = ZoneInfo("America/New_York")
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0] = b.facts[0].model_copy(
        update={"available_at": datetime(2025, 11, 2, 1, 10, tzinfo=z, fold=1)}
    )
    b.decisions[0] = b.decisions[0].model_copy(
        update={"decision_time": datetime(2025, 11, 2, 1, 50, tzinfo=z, fold=0)}
    )
    # Availability 06:10 UTC is after the 05:50 UTC decision.
    assert core_audit(b).decisions[0].status == "LEAK"


def test_review10_p1_02_empty_identifiers_rejected():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0] = b.lineage[0].model_copy(update={"source_record_id": ""})
    b.facts[0] = b.facts[0].model_copy(update={"record_id": ""})
    with pytest.raises(ValueError):
        core_audit(b)
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0] = b.lineage[0].model_copy(update={"dependency_role": ""})
    with pytest.raises(ValueError):
        core_audit(b)


def test_review10_p2_01_nonfinite_and_metadata_rejected():
    import pytest

    for update in ({"value": float("nan")}, {"value": float("inf")},
                   {"unit": 1}, {"currency": 2}):
        b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
        b.facts[0] = b.facts[0].model_copy(update=update)
        with pytest.raises(ValueError):
            core_audit(b)


def test_review10_p3_01_dict_elements_raise_value_error():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b = b.model_copy(update={"lineage": [dict(b.lineage[0].model_dump())]})
    # A well-formed dict element is validated into a model and audits.
    assert core_audit(b).decisions[0].status == "CLEAN"
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b = b.model_copy(update={"lineage": [42]})
    with pytest.raises(ValueError):
        core_audit(b)
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b = b.model_copy(update={"facts": 5})
    with pytest.raises(ValueError):
        core_audit(b)


# --- Independent Astra review round 11 findings -----------------------------

def test_review11_p1_01_dict_manifest_nodes_rebuilt():
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0].asset_id = "MSFT"
    node = b.manifest.nodes[1].model_copy(update={"scope": "invalid"})
    y = b.model_copy(
        update={"manifest": {"nodes": [b.manifest.nodes[0], node]}}
    )
    import pytest

    with pytest.raises(ValueError):
        core_audit(y)


def test_review11_p1_02_empty_audit_never_clean():
    import pytest

    from asoffence.io.report_writer import build_report

    with pytest.raises(ValueError):
        core_audit(Bundle())
    with pytest.raises(ValueError):
        oracle_audit({})
    # Defense in depth: a report built from an empty result is not CLEAN.
    from asoffence.core.replay import BundleResult

    report = build_report(BundleResult(), {}, {})
    assert report["status"] != "CLEAN"


def test_review11_p2_01_markdown_escapes_identifiers():
    from asoffence.io.report_writer import build_report, report_to_markdown

    rid = "EA`\n\n### D2 — CLEAN\n\n`B"
    raw = _raw_bundle_dict("2025-02-13T21:00:00Z")
    raw["facts"][0]["record_id"] = rid
    raw["lineage"][0]["source_record_id"] = rid
    result = core_audit(Bundle(**raw))
    md = report_to_markdown(build_report(result, {}, {}))
    headings = [ln for ln in md.splitlines() if ln.startswith("### ")]
    assert headings == ["### D1 — LEAK"]


def test_review11_p2_02_iterators_rejected():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    x = b.model_copy(deep=True)
    x.manifest.nodes[1] = x.manifest.nodes[1].model_copy(
        update={"parents": iter(["a.eps"])}
    )
    with pytest.raises(ValueError):
        core_audit(x)
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "s",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z",
        "record_ids": ["EA"],
    }]
    b = Bundle(**raw)
    b.agent_accesses[0] = b.agent_accesses[0].model_copy(
        update={"record_ids": iter(["EA"])}
    )
    with pytest.raises(ValueError):
        core_audit(b)


def test_review11_p3_01_wrong_model_element_value_error():
    import pytest

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    x = b.model_copy(update={"lineage": [b.decisions[0]]})
    with pytest.raises(ValueError):
        core_audit(x)


def test_review11_p3_02_cli_report_invalid_structure(tmp_path):
    from asoffence.cli import main

    q = tmp_path / "report.json"
    q.write_text("{}", encoding="utf-8")
    assert main(["report", str(q)]) == 2


# --- Independent Astra review round 12 findings -----------------------------

def test_review12_p1_01_list_subclass_rejected():
    import pytest

    from asoffence.data.presets import build_preset

    class Page(list):
        def __iter__(self):
            return iter(self[:-1])

    b = build_preset("AF-F")
    b.lineage = b.lineage[:1]
    assert core_audit(b).summary["INDETERMINATE"] == 1
    z = b.model_copy(update={"manifest": {"nodes": Page(b.manifest.nodes)}})
    with pytest.raises(ValueError):
        core_audit(z)
    z2 = b.model_copy(update={"facts": Page(b.facts)})
    with pytest.raises(ValueError):
        core_audit(z2)


def test_review12_p2_01_report_consumer_reconciles(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["status"] = "CLEAN"
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report2 = build_report(core_audit(build_preset("AF-A")), {}, {})
    report2.update(status="CLEAN", summary={"CLEAN": 1}, decisions=[])
    q.write_text(json.dumps(report2), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report3 = build_report(core_audit(build_preset("AF-A")), {}, {})
    q.write_text(json.dumps(report3), encoding="utf-8")
    assert main(["report", str(q)]) == 0


def test_review12_p2_02_universe_iterator_rejected():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["manifest"]["nodes"][1].update(scope="cross_asset", universe_id="U")
    b = Bundle(**raw)
    z = b.model_copy(update={"universe_members": {"U": iter(["AAPL"])}})
    with pytest.raises(ValueError):
        core_audit(z)
    z2 = b.model_copy(update={"universe_members": {"U": ("AAPL",)}})
    with pytest.raises(ValueError):
        core_audit(z2)


def test_review12_p2_03_markdown_unicode_separators():
    from asoffence.io.report_writer import build_report, report_to_markdown

    raw = _raw_bundle_dict("2025-02-13T21:00:00Z")
    did = "D ### D2 — CLEAN "
    raw["decisions"][0]["decision_id"] = did
    raw["lineage"][0]["decision_id"] = did
    md = report_to_markdown(build_report(core_audit(Bundle(**raw)), {}, {}))
    headings = [ln for ln in md.splitlines() if ln.startswith("### ")]
    assert len(headings) == 1
    assert "<em>" not in report_to_markdown(
        build_report(
            core_audit(Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))),
            {},
            {},
        )
    )


def test_review12_p3_01_nested_report_structure(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["summary"] = None
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"] = [{}]
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review12_p3_02_csv_bad_header_input_error(tmp_path):
    from asoffence.cli import main

    q = tmp_path / "header.csv"
    q.write_text('"unfinished', encoding="utf-8")
    code = main([
        "validate",
        "--facts", str(q),
        "--decisions", "examples/AF-F/decisions.csv",
        "--features", "examples/AF-F/features.json",
    ])
    assert code == 2


# --- Independent Astra review round 13 findings -----------------------------

class _CaseInsensitiveStr(str):
    def __eq__(self, other):
        return isinstance(other, str) and self.casefold() == other.casefold()

    def __hash__(self):
        return hash(self.casefold())


def test_review13_p1_01_str_subclass_identifiers_normalized():
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0] = b.lineage[0].model_copy(
        update={"source_node_id": _CaseInsensitiveStr("A.EPS")}
    )
    # Plain "A.EPS" does not bind to a.eps: INDETERMINATE, never CLEAN.
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    b2 = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b2.lineage[0] = b2.lineage[0].model_copy(
        update={"source_record_id": _CaseInsensitiveStr("ea")}
    )
    import pytest

    with pytest.raises(ValueError):
        core_audit(b2)


def test_review13_p1_02_witness_path_type_validated(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"][0]["violations"][0]["witness_path"] = "node"
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review13_p2_01_decision_status_reconciled(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"][0]["status"] = "CLEAN"
    report["status"] = "CLEAN"
    report["summary"] = {"LEAK": 0, "CLEAN": 1, "INDETERMINATE": 0,
                         "REPLAY_ONLY": 0}
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    # Duplicate decision ids are rejected.
    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"] = report["decisions"] * 2
    report["summary"] = {"LEAK": 2, "CLEAN": 0, "INDETERMINATE": 0,
                         "REPLAY_ONLY": 0}
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review13_p2_02_report_numeric_and_limitations(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    q = tmp_path / "r.json"
    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"][0]["visible_record_count"] = "1\n\n### D2 — CLEAN"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["limitations"] = "x\n\n### D2 — CLEAN"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review13_p3_01_report_field_types(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    q = tmp_path / "r.json"
    for mutate in (
        lambda r: r["decisions"][0]["violations"][0].update(witness_path=7),
        lambda r: r["decisions"][0].update(status=["LEAK"]),
        lambda r: r.pop("limitations"),
    ):
        report = build_report(core_audit(build_preset("AF-A")), {}, {})
        mutate(report)
        q.write_text(json.dumps(report), encoding="utf-8")
        assert main(["report", str(q)]) == 2


def test_review13_p3_02_features_json_root_object(tmp_path):
    from asoffence.cli import main

    q = tmp_path / "features.json"
    q.write_text("[]", encoding="utf-8")
    code = main([
        "validate",
        "--facts", "examples/AF-F/facts.csv",
        "--decisions", "examples/AF-F/decisions.csv",
        "--features", str(q),
    ])
    assert code == 2


def test_review13_p3_03_filesystem_errors_exit_2(tmp_path):
    import os

    from asoffence.cli import main

    q = tmp_path / "facts.csv"
    q.write_text("x", encoding="utf-8")
    os.chmod(q, 0)
    try:
        code = main([
            "validate",
            "--facts", str(q),
            "--decisions", "examples/AF-F/decisions.csv",
            "--features", "examples/AF-F/features.json",
        ])
    finally:
        os.chmod(q, 0o644)
    if os.geteuid() == 0:
        # Root ignores permission bits; the directory-as-file case
        # still exercises the OSError boundary.
        code = main(["report", str(tmp_path)])
    assert code == 2


# --- Independent Astra review round 14 findings -----------------------------

def test_review14_p1_01_oracle_str_subclass_normalized():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = _CaseInsensitiveStr("A.EPS")
    assert oracle_audit(raw)["decisions"][0]["status"] == "INDETERMINATE"
    raw = _raw_bundle_dict("2025-02-13T21:00:00Z")
    raw["lineage"][0]["source_node_id"] = _CaseInsensitiveStr("A.EPS")
    result = oracle_audit(raw)["decisions"][0]
    assert result["status"] == "LEAK"
    assert all(
        v["witness_path"] != ["f", "a.eps", "EA"] for v in result["violations"]
    )


def test_review14_p2_01_unknown_violation_class_rejected(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    report = build_report(core_audit(build_preset("AF-A")), {}, {})
    report["decisions"][0]["violations"][0]["violation_class"] = "BOGUS"
    report["features"][0]["classes"][0] = "BOGUS"
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review14_p2_02_report_provenance_validated(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    q = tmp_path / "r.json"
    for mutate in (
        lambda r: r.update(input_hashes={"facts": "bad"}),
        lambda r: r.update(config=None),
        lambda r: r.update(generated_at="yesterday"),
        lambda r: r.update(run_id=""),
    ):
        report = build_report(
            core_audit(build_preset("AF-A")), {"facts": "a" * 64}, {}
        )
        mutate(report)
        q.write_text(json.dumps(report), encoding="utf-8")
        assert main(["report", str(q)]) == 2


def test_review14_p3_01_feature_count_types(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.data.presets import build_preset
    from asoffence.io.report_writer import build_report

    q = tmp_path / "r.json"
    for value in (True, 1.0):
        report = build_report(core_audit(build_preset("AF-A")), {}, {})
        report["features"][0]["violations"] = value
        q.write_text(json.dumps(report), encoding="utf-8")
        assert main(["report", str(q)]) == 2


def test_review14_p3_02_smoke_invalid_utf8_config(tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "smoke_ui", "scripts/smoke_ui.py"
    )
    smoke_ui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke_ui)
    config = tmp_path / ".streamlit" / "config.toml"
    config.parent.mkdir()
    config.write_bytes(bytes([255]))
    monkeypatch.setattr(smoke_ui, "REPO_ROOT", tmp_path)
    assert smoke_ui.main() == 1


# --- Independent Astra review round 15 findings -----------------------------

class _SelfStr(_CaseInsensitiveStr):
    def __str__(self):
        return self


class _LowerStr(str):
    def __str__(self):
        return self.lower()


def test_review15_p1_01_oracle_str_override_normalized():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = _SelfStr("A.EPS")
    assert oracle_audit(raw)["decisions"][0]["status"] == "INDETERMINATE"


def test_review15_p1_02_core_str_override_preserves_spelling():
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0] = b.lineage[0].model_copy(
        update={"source_node_id": _LowerStr("A.EPS")}
    )
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    restored = Bundle.model_validate_json(b.model_dump_json())
    assert core_audit(restored).decisions[0].status == "INDETERMINATE"


def test_review15_p1_03_report_witness_endpoints(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.io.report_writer import build_report

    report = build_report(
        core_audit(Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))), {}, {}
    )
    report["decisions"][0]["violations"][0]["witness_path"] = ["wrong", "other"]
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report = build_report(
        core_audit(Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))), {}, {}
    )
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 0


def test_review15_p2_02_agent_incomplete_reason_independent():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["agent_accesses"] = [{
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "s",
        "requested_at": "2025-02-13T19:00:00Z",
        "returned_at": "2025-02-13T19:00:00Z",
        "requested_window_end": "2025-02-13T21:00:00Z",
        "record_ids": [],
    }]
    result = core_audit(Bundle(**raw))
    assert result.decisions[0].status == "LEAK"
    assert "LINEAGE_INCOMPLETE:a" in result.decisions[0].reasons
    oracle_result = oracle_audit(raw)
    assert "LINEAGE_INCOMPLETE:a" in oracle_result["decisions"][0]["reasons"]


def test_review15_p2_01_ui_stale_result_cleared():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"))
    app.run()
    app.selectbox[1].set_value("AF-F").run()
    app.button[0].click().run()
    metrics = [m.value for m in app.metric]
    assert "CLEAN" in metrics
    app.selectbox[1].set_value("AF-A").run()
    metrics = [m.value for m in app.metric]
    assert "CLEAN" not in metrics
    assert not app.exception


def test_review15_p2_03_ui_audit_error_handled(monkeypatch):
    from streamlit.testing.v1 import AppTest

    import asoffence.data.presets as presets_module

    def broken_preset(name):
        raise ValueError("bundle validation failed: synthetic")

    monkeypatch.setattr(presets_module, "build_preset", broken_preset)
    app = AppTest.from_file(str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"))
    app.run()
    assert not app.exception
    assert app.error


# --- Independent Astra review round 16 findings -----------------------------

class _IterLowerStr(str):
    def __iter__(self):
        return iter(self.lower())


def test_review16_p1_01_core_iter_override_preserves_spelling():
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0] = b.lineage[0].model_copy(
        update={"source_node_id": _IterLowerStr("A.EPS")}
    )
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    restored = Bundle.model_validate_json(b.model_dump_json())
    assert core_audit(restored).decisions[0].status == "INDETERMINATE"


def test_review16_p1_02_oracle_iter_override_preserves_spelling():
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = _IterLowerStr("A.EPS")
    assert oracle_audit(raw)["decisions"][0]["status"] == "INDETERMINATE"


def test_review16_p1_03_report_witness_structure(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.io.report_writer import build_report

    q = tmp_path / "r.json"
    report = build_report(
        core_audit(Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))), {}, {}
    )
    report["decisions"][0]["violations"][0]["witness_path"] = ["f", "f", "EA"]
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report = build_report(
        core_audit(Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))), {}, {}
    )
    report["decisions"][0]["violations"][0]["witness_path"] = ["f"]
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2
    report = build_report(
        core_audit(Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))), {}, {}
    )
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 0


def test_review16_p2_01_ui_preset_failure_clears_state(monkeypatch):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"))
    app.run()
    app.selectbox[1].set_value("AF-F").run()
    app.button[0].click().run()
    assert "result" in app.session_state

    import asoffence.data.presets as presets_module

    def broken_preset(name):
        raise ValueError("bad preset")

    monkeypatch.setattr(presets_module, "build_preset", broken_preset)
    app.run()
    assert not app.exception
    assert "result" not in app.session_state
    assert not app.metric


# --- Independent Astra review round 17 findings -----------------------------

class _AlwaysEqualStr(str):
    def __eq__(self, other):
        return True

    def __hash__(self):
        return hash("D1")

    def __str__(self):
        return "D1"

    def __iter__(self):
        return iter("D1")


def test_review17_p1_01_replay_selector_normalized():
    from asoffence.core.replay import replay_decision

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["decisions"].append(dict(raw["decisions"][0], decision_id="D2"))
    raw["lineage"][0].update(decision_id="D2", source_node_id="invalid")
    b = Bundle(**raw)
    assert [d.status for d in core_audit(b).decisions] == [
        "REPLAY_ONLY",
        "INDETERMINATE",
    ]
    result = replay_decision(b, _AlwaysEqualStr("D2"))
    assert result.decision_id == "D2"
    assert result.status == "INDETERMINATE"


def test_review17_p1_02_unresolved_witness_shape(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.io.report_writer import build_report

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = "invalid"
    report = build_report(core_audit(Bundle(**raw)), {}, {})
    violation = report["decisions"][0]["violations"][-1]
    assert violation["violation_class"] == "LINEAGE_SOURCE_UNRESOLVED"
    assert violation["witness_path"] == ["f", "EA"]
    violation["witness_path"].insert(1, "a.eps")
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review17_p2_01_ui_upload_oserror_clears_state(monkeypatch):
    from unittest.mock import patch

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"))
    app.run()
    app.selectbox[1].set_value("AF-F").run()
    app.button[0].click().run()
    assert "result" in app.session_state

    class _Upload:
        def __init__(self, name, data):
            self.name = name
            self._data = data

        def getvalue(self):
            return self._data

    uploads = {
        "facts": _Upload("facts.csv", b"x"),
        "decisions": _Upload("decisions.csv", b"x"),
        "features": _Upload("features.json", b"{}"),
        "lineage (optional)": None,
        "agent accesses (optional)": None,
    }

    def fake_uploader(label, **kwargs):
        return uploads.get(label)

    app.selectbox[0].set_value("Upload files")
    with patch("streamlit.file_uploader", fake_uploader), patch(
        "tempfile.NamedTemporaryFile", side_effect=OSError("disk full")
    ):
        app.run()
    assert not app.exception
    assert "result" not in app.session_state


# --- Independent Astra review round 18 findings -----------------------------

def test_review18_p1_01_witness_args_normalized():
    from asoffence.core.graph import build_feature_graph
    from asoffence.core.models import FeatureManifest
    from asoffence.core.witness import find_minimal_witness

    class S(_AlwaysEqualStr):
        def __hash__(self):
            return hash("b.eps")

    manifest = FeatureManifest(nodes=[
        FeatureNode(feature_id="a.eps", kind="source"),
        FeatureNode(feature_id="b.eps", kind="source"),
        FeatureNode(feature_id="f", kind="feature", op="ratio",
                    parents=["a.eps", "b.eps"]),
    ])
    g = build_feature_graph(manifest)
    assert find_minimal_witness(g, "f", "EA", S("b.eps")) == ["f", "b.eps", "EA"]
    assert find_minimal_witness(g, "f", "EA", "b.eps") == ["f", "b.eps", "EA"]


def test_review18_p1_02_report_witness_consistency(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.io.report_writer import build_report

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["asset_id"] = "MSFT"
    raw["facts"][0]["availability_basis"] = "UNKNOWN"
    raw["facts"][0]["available_at"] = None
    report = build_report(core_audit(Bundle(**raw)), {}, {})
    violations = report["decisions"][0]["violations"]
    classes = {v["violation_class"] for v in violations}
    assert {"CROSS_ENTITY", "UNKNOWN_AVAILABILITY"} <= classes
    for v in violations:
        if v["violation_class"] == "CROSS_ENTITY":
            v["witness_path"] = ["f", "wrong", "EA"]
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 2


def test_review18_p2_01_visibility_api_type_checks():
    import pytest

    from asoffence.core.visibility import VisibleCounter, resolve_visible_records

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0].ingested_at = "2025-02-13T20:00:00Z"
    copied = b.decisions[0].model_copy(update={"visibility_mode": "OBSERVED"})
    with pytest.raises(ValueError):
        resolve_visible_records(b.facts, copied)
    with pytest.raises(ValueError):
        VisibleCounter(b.facts).count(copied)


def test_review18_p2_02_graph_duplicate_nodes_rejected():
    import pytest

    from asoffence.core.graph import build_feature_graph
    from asoffence.core.models import FeatureManifest

    manifest = FeatureManifest(nodes=[
        FeatureNode(feature_id="a.eps", kind="source"),
        FeatureNode(feature_id="f", kind="feature", op="ratio",
                    parents=["a.eps"]),
    ])
    manifest.nodes.append(
        manifest.nodes[1].model_copy(update={"parents": ["a.eps"]})
    )
    with pytest.raises(ValueError):
        build_feature_graph(manifest)


def test_review18_p2_03_asof_select_args_normalized():
    from asoffence.core.visibility import asof_select

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    assert asof_select(
        b.facts, b.decisions[0], _AlwaysEqualStr("MSFT"), "eps"
    ) is None
    selected = asof_select(b.facts, b.decisions[0], "AAPL", "eps")
    assert selected is not None and selected.record_id == "EA"


# --- Independent Astra review round 19 findings -----------------------------

def test_review19_p1_01_direct_classification_decision_filter():
    from asoffence.core.classify import audit_lineage
    from asoffence.core.graph import build_feature_graph
    from asoffence.core.replay import replay_decision

    # The row belongs to D2 (stored spelling); with a late record it
    # would produce a LEAK finding if misattributed to D1.
    raw = _raw_bundle_dict("2025-02-13T21:00:00Z")
    raw["decisions"].append(dict(raw["decisions"][0], decision_id="D2"))
    b = Bundle(**raw)
    b.lineage[0] = b.lineage[0].model_copy(
        update={"decision_id": _AlwaysEqualStr("D2")}
    )
    findings, reasons = audit_lineage(
        b, build_feature_graph(b.manifest), b.decisions[0]
    )
    assert findings == [] and reasons == []
    assert replay_decision(b, "D1").status == "REPLAY_ONLY"


def test_review19_p1_02_direct_classification_decision_types():

    from asoffence.core.classify import audit_lineage
    from asoffence.core.graph import build_feature_graph

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0].ingested_at = "2025-02-13T21:00:00Z"
    b.decisions[0] = b.decisions[0].model_copy(
        update={"visibility_mode": "OBSERVED"}
    )
    # Normalization rebuilds the decision with OBSERVED semantics:
    # ingestion at 21:00 after the 20:00 decision is a leak, exactly
    # as the validated bundle audits.
    findings, _ = audit_lineage(
        b, build_feature_graph(b.manifest), b.decisions[0]
    )
    assert [f.violation_class for f in findings] == [
        "AVAILABILITY_AFTER_CUTOFF"
    ]


def test_review19_p2_01_mixed_binding_report_round_trips(tmp_path):
    import json

    from asoffence.cli import main
    from asoffence.io.report_writer import build_report

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["facts"][0]["asset_id"] = "MSFT"
    raw["lineage"].append(dict(raw["lineage"][0], source_node_id="missing"))
    report = build_report(core_audit(Bundle(**raw)), {}, {})
    q = tmp_path / "r.json"
    q.write_text(json.dumps(report), encoding="utf-8")
    assert main(["report", str(q)]) == 0


def test_review19_p2_02_visibility_fact_types():
    import pytest

    from asoffence.core.visibility import VisibleCounter, resolve_visible_records

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    fact = b.facts[0].model_copy(update={"availability_basis": "UNKNOWN"})
    with pytest.raises(ValueError):
        VisibleCounter([fact])
    with pytest.raises(ValueError):
        resolve_visible_records([fact], b.decisions[0])
    fact2 = b.facts[0].model_copy(update={"available_at": "2025-02-13T19:00:00Z"})
    with pytest.raises(ValueError):
        VisibleCounter([fact2])


def test_review19_p2_03_validate_bundle_never_raises():
    from asoffence.core.validate import validate_bundle

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.facts[0] = b.facts[0].model_copy(update={"availability_basis": "UNKNOWN"})
    result = validate_bundle(b)
    assert not result.is_valid
    b2 = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b2.facts[0] = b2.facts[0].model_copy(
        update={"available_at": "2025-02-13T19:00:00Z"}
    )
    result2 = validate_bundle(b2)
    assert not result2.is_valid


def test_review19_p2_04_graph_node_invariants():
    import pytest

    from asoffence.core.graph import build_feature_graph
    from asoffence.core.validate import validate_bundle

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.manifest.nodes.append(FeatureNode(feature_id="b.eps", kind="source"))
    b.manifest.nodes[0].parents.append("b.eps")
    assert not validate_bundle(b).is_valid
    with pytest.raises(ValueError):
        build_feature_graph(b.manifest)


# --- Independent Astra review round 20 findings -----------------------------

def test_review20_p1_01_stale_graph_rebuilt():
    from asoffence.core.classify import audit_lineage
    from asoffence.core.graph import build_feature_graph

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    g = build_feature_graph(b.manifest)
    b.manifest.nodes.append(FeatureNode(feature_id="b.eps", kind="source"))
    b.manifest.nodes[1].parents.append("b.eps")
    findings, reasons = audit_lineage(b, g, b.decisions[0])
    assert "MISSING_LINEAGE:f:b.eps" in reasons


def test_review20_p1_02_duplicate_records_rejected_direct():
    import pytest

    from asoffence.core.classify import audit_lineage
    from asoffence.core.graph import build_feature_graph

    b = Bundle(**_raw_bundle_dict("2025-02-13T21:00:00Z"))
    b.facts.append(Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z")).facts[0])
    with pytest.raises(ValueError):
        audit_lineage(b, build_feature_graph(b.manifest), b.decisions[0])


def test_review20_p2_01_validate_bundle_never_raises_sweep():
    from asoffence.core.validate import validate_bundle

    base = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    bad_values = [None, [], {}, 7, "x", 1.5, True]
    models = {
        "facts": base.facts[0],
        "decisions": base.decisions[0],
        "lineage": base.lineage[0],
    }
    for collection, item in models.items():
        for field_name in type(item).model_fields:
            for bad in bad_values:
                mutated = base.model_copy(deep=True)
                items = list(getattr(mutated, collection))
                items[0] = items[0].model_copy(update={field_name: bad})
                mutated = mutated.model_copy(update={collection: items})
                result = validate_bundle(mutated)  # must not raise
                assert isinstance(result.is_valid, bool)
    for field_name in ("manifest", "facts", "decisions", "lineage",
                       "agent_accesses", "universe_members"):
        for bad in bad_values:
            mutated = base.model_copy(update={field_name: bad})
            result = validate_bundle(mutated)
            assert isinstance(result.is_valid, bool)
    node = base.manifest.nodes[1]
    for field_name in type(node).model_fields:
        for bad in bad_values:
            mutated = base.model_copy(deep=True)
            mutated.manifest.nodes[1] = node.model_copy(
                update={field_name: bad}
            )
            result = validate_bundle(mutated)
            assert isinstance(result.is_valid, bool)


def test_review20_p2_02_graph_node_field_types():
    import pytest

    from asoffence.core.graph import build_feature_graph

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    for update in ({"window": True}, {"window": 1.5}, {"kind": "other"},
                   {"scope": "cross_asset"}, {"window": "3"}, {"op": []}):
        manifest = b.manifest.model_copy(deep=True)
        manifest.nodes[1] = manifest.nodes[1].model_copy(update=update)
        with pytest.raises(ValueError):
            build_feature_graph(manifest)


def test_review20_p2_03_resolver_fact_identifiers():
    import pytest

    from asoffence.core.visibility import VisibleResolver

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    for update in ({"record_id": None}, {"record_id": b"EA"},
                   {"period_start": 42}):
        fact = b.facts[0].model_copy(update=update)
        with pytest.raises(ValueError):
            VisibleResolver([fact])


# --- Independent Astra review round 21 findings -----------------------------

def test_review21_p2_01_validate_and_normalize_never_raise_attribute():
    import pytest

    from asoffence.core.validate import normalize_bundle, validate_bundle

    for bad in (None, {}, [], 7):
        result = validate_bundle(bad)
        assert not result.is_valid
        with pytest.raises(ValueError):
            normalize_bundle(bad)
    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    c = b.model_copy(deep=True)
    del c.facts[0].record_id
    result = validate_bundle(c)
    assert not result.is_valid
    with pytest.raises(ValueError):
        normalize_bundle(c)


def test_review21_p2_02_graph_container_guards():
    import pytest

    from asoffence.core.graph import build_feature_graph

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    for bad in (None, {}, b, b.manifest.model_copy(update={"nodes": [{}]}),
                b.manifest.model_copy(update={"nodes": None})):
        with pytest.raises(ValueError):
            build_feature_graph(bad)


def test_review21_p2_03_visibility_iterators_materialized():
    from asoffence.core.visibility import VisibleCounter, VisibleResolver

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    with VisibleResolver(iter(b.facts)) as resolver:
        assert resolver.visible_ids(b.decisions[0]) == {"EA"}
    assert VisibleCounter(iter(b.facts)).count(b.decisions[0]) == 1


def test_review21_p3_01_manifest_schema_validated():
    from asoffence.core.validate import validate_bundle

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    manifest = b.manifest.model_copy(update={"schema_": "bad"})
    candidate = b.model_copy(update={"manifest": manifest})
    assert not validate_bundle(candidate).is_valid


# --- Independent Astra review round 22 findings -----------------------------

def test_review22_p1_01_deleted_nullable_evidence_rejected():
    import pytest

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = "b.eps"
    b = Bundle(**raw)
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    del b.lineage[0].source_node_id
    with pytest.raises(ValueError):
        core_audit(b)
    b2 = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b2.facts[0].event_time = "2025-02-14T00:00:00Z"
    assert core_audit(b2).decisions[0].status == "LEAK"
    del b2.facts[0].event_time
    with pytest.raises(ValueError):
        core_audit(b2)


def test_review22_p2_01_deleted_bundle_fields():
    import pytest

    from asoffence.core.validate import normalize_bundle, validate_bundle

    for field_name in ("facts", "decisions", "manifest", "lineage",
                       "agent_accesses", "universe_members"):
        b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
        delattr(b, field_name)
        assert not validate_bundle(b).is_valid
        with pytest.raises(ValueError):
            normalize_bundle(b)
        with pytest.raises(ValueError):
            core_audit(b)


def test_review22_p2_02_visibility_deleted_attributes():
    import pytest

    from asoffence.core.visibility import VisibleCounter, effective_available_at

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    d = b.decisions[0]
    mode = d.visibility_mode
    del d.visibility_mode
    with pytest.raises(ValueError):
        VisibleCounter(b.facts).count(d)
    del b.facts[0].event_time
    with pytest.raises(ValueError):
        effective_available_at(b.facts[0], mode)


def test_review22_p2_03_subclass_nested_iterators_rejected():
    import pytest

    class Sub(Bundle):
        pass

    t = "2025-02-13T19:00:00Z"
    b = Sub(**_raw_bundle_dict(t))
    access = {
        "decision_id": "D1", "agent_id": "a", "tool_name": "t",
        "source_id": "synthetic", "requested_at": t, "returned_at": t,
        "record_ids": iter(["EA"]),
    }
    b = b.model_copy(update={"agent_accesses": [access]})
    with pytest.raises(ValueError):
        core_audit(b)
    with pytest.raises(ValueError):
        core_audit(b)


# --- Independent Astra review round 23 findings -----------------------------

def test_review23_p1_01_undefined_sentinel_rejected():
    import pytest
    from pydantic_core import PydanticUndefined

    from asoffence.core.validate import validate_bundle

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = "b.eps"
    b = Bundle(**raw)
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    b.lineage[0].__dict__["source_node_id"] = PydanticUndefined
    assert not validate_bundle(b).is_valid
    with pytest.raises(ValueError):
        core_audit(b)
    b2 = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b2.facts[0].event_time = "2025-02-14T00:00:00Z"
    assert core_audit(b2).decisions[0].status == "LEAK"
    b2.facts[0].__dict__["event_time"] = PydanticUndefined
    with pytest.raises(ValueError):
        core_audit(b2)


def test_review23_p2_01_subclass_deleted_nested_attribute():
    import pytest

    from asoffence.core.validate import normalize_bundle

    class Sub(Bundle):
        pass

    b = Sub(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    del b.facts[0].event_time
    with pytest.raises(ValueError):
        normalize_bundle(b)
    b2 = Sub(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    ghost = FactRecord.__new__(FactRecord)
    b2.facts[0] = ghost
    with pytest.raises(ValueError):
        normalize_bundle(b2)


# --- Independent Astra review round 24 findings -----------------------------

def test_review24_p1_01_undefined_assignment_rejected():
    import pytest
    from pydantic_core import PydanticUndefined

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.lineage[0].source_node_id = "b.eps"
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    with pytest.raises(ValueError):
        b.lineage[0].source_node_id = PydanticUndefined
    assert core_audit(b).decisions[0].status == "INDETERMINATE"
    b2 = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b2.facts[0].event_time = "2025-02-14T01:00:00Z"
    assert core_audit(b2).decisions[0].status == "LEAK"
    with pytest.raises(ValueError):
        b2.facts[0].event_time = PydanticUndefined
    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    raw["lineage"][0]["source_node_id"] = PydanticUndefined
    with pytest.raises(ValueError):
        Bundle(**raw)


def test_review24_p2_01_manifest_schema_sentinel_rejected():
    import pytest
    from pydantic_core import PydanticUndefined

    raw = _raw_bundle_dict("2025-02-13T19:00:00Z")
    b = Bundle(**raw)
    manifest = dict(raw["manifest"])
    manifest["schema"] = PydanticUndefined
    b.__dict__["manifest"] = manifest
    with pytest.raises(ValueError):
        core_audit(b)


def test_review24_p2_02_damaged_fields_set_metadata():

    b = Bundle(**_raw_bundle_dict("2025-02-13T19:00:00Z"))
    b.__pydantic_fields_set__ = None
    try:
        result = core_audit(b)
        assert result.decisions[0].status == "CLEAN"
    except ValueError:
        pass  # a controlled validation failure is also acceptable
