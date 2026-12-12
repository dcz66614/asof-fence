"""Regression tests for the GPT final-review R1 fixes (FIX-R1).

Each test mirrors one R1 finding (GPT_FINAL_REVIEW_R1.md) and asserts the
fixed behaviour. The oracle parity cross-check at the end runs the same
scenarios through the pure-stdlib oracle and requires the engine and the
oracle to agree on status + violations — the mirror fix in
tests/oracle/oracle.py must stay in lockstep with src/asoffence/core/.
"""

import json
import tomllib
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
from tests.oracle.oracle import audit_bundle as oracle_audit

REPO_ROOT = Path(__file__).resolve().parents[2]


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fact(rid, asset="AAPL", field="eps", avail="2025-02-10T10:00:00Z",
         ing=None, basis="EXACT", event=None, kind=None, supersedes=None):
    kwargs = {
        "record_id": rid, "asset_id": asset, "field": field, "value": 1.0,
        "event_time": ts(event) if event else None,
        "available_at": ts(avail) if avail else None,
        "ingested_at": ts(ing) if ing else None,
        "availability_basis": basis, "source_id": "synthetic",
        "revision_id": "1", "supersedes_id": supersedes,
    }
    if kind is not None:
        kwargs["event_time_kind"] = kind
    return FactRecord(**kwargs)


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

XSTD = FeatureManifest(schema="asoffence.features/1", nodes=[
    src("fundamentals.eps"), src("market.close"),
    feat("eps_ttm", ["fundamentals.eps"]),
    feat("x_eps", ["fundamentals.eps"], scope="cross_asset", universe="U1"),
    feat("pe_ttm", ["market.close", "eps_ttm"]),
])

CLOSE = fact("FC", field="close", avail="2025-02-13T10:00:00Z",
             event="2025-02-13T11:00:00Z")


def rows_for(rid, consumer="AAPL"):
    return [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id=rid,
                   consumer_asset_id=consumer, dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id=rid,
                   consumer_asset_id=consumer, dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FC",
                   consumer_asset_id=consumer, dependency_role="market_input"),
    ]


def _classes(result):
    return [f.violation_class for f in result.findings]


# --- P1-R1-02: pre-announced future events wrongly judged LEAK (spec §9.2) ---

def test_p1_02_preannounced_schedule_is_not_future_event():
    # GPT's constructed counterexample: earnings schedule announced
    # 2025-02-10, decision 2025-02-13, pre-announced future earnings
    # date 2025-02-20. Publicly available at decision time: must NOT be
    # FUTURE_EVENT merely because event_time is in the future (§9.2).
    sched = fact("FS", avail="2025-02-10T10:00:00Z",
                 event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE")
    b = Bundle(facts=[sched, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FS"))
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


def test_p1_02_future_observation_still_leaks():
    # A future historical observation (price bar) is still FUTURE_EVENT.
    fut = fact("FF", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="OBSERVATION")
    b = Bundle(facts=[fut, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FF"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "FUTURE_EVENT" in _classes(res)


def test_p1_02_default_kind_is_observation():
    # No declared kind: event_time keeps its §4.1 meaning (observation),
    # so a future event_time still leaks (AF-B behaviour preserved).
    fut = fact("FF", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z")
    b = Bundle(facts=[fut, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FF"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "FUTURE_EVENT" in _classes(res)


def test_p1_02_unknown_kind_future_event_is_indeterminate():
    # Kind explicitly UNKNOWN: cannot tell observation from schedule, so
    # a future event_time is INDETERMINATE, never CLEAN and never LEAK.
    unk = fact("FU", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="UNKNOWN")
    b = Bundle(facts=[unk, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FU"))
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "EVENT_TIME_KIND_UNKNOWN" in _classes(res)


def test_p1_02_schedule_announced_after_decision_still_leaks():
    # A schedule is only usable if the announcement itself was available
    # before the decision: available_at after cutoff -> LEAK.
    late = fact("FL", avail="2025-02-14T10:00:00Z",
                event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE")
    b = Bundle(facts=[late, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FL"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)


# --- P1-R1-03: cross_asset wrong consumer_asset_id judged CLEAN ---

AAPL_EPS = fact("FE", avail="2025-02-10T10:00:00Z")


def _xrows(rid, consumer):
    # The MSFT fact feeds only the cross_asset feature; the same_asset
    # features consume the AAPL eps fact (feeding MSFT to them would be a
    # same_asset CROSS_ENTITY leak, which is not what these tests probe).
    return [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="x_eps", source_record_id=rid,
                   consumer_asset_id=consumer, dependency_role="cross_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FC",
                   consumer_asset_id="AAPL", dependency_role="market_input"),
    ]


def test_p1_03_cross_asset_wrong_consumer_is_leak():
    # GPT's constructed case: decision AAPL, cross_asset feature over U1,
    # source MSFT (legitimate cross-asset source) but consumer_asset_id
    # MSFT — an MSFT consumer's lineage attached to an AAPL decision.
    msft = fact("FM", asset="MSFT", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
               manifest=XSTD, lineage=_xrows("FM", consumer="MSFT"),
               universe_members={"U1": ["AAPL", "MSFT"]})
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "CROSS_ENTITY" in _classes(res)


def test_p1_03_cross_asset_right_consumer_member_is_clean():
    msft = fact("FM", asset="MSFT", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
               manifest=XSTD, lineage=_xrows("FM", consumer="AAPL"),
               universe_members={"U1": ["AAPL", "MSFT"]})
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


# --- P2-R1-01: universe membership contract ---

def test_p2_01_cross_asset_nonmember_is_cross_entity():
    msft = fact("FM", asset="MSFT", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
               manifest=XSTD, lineage=_xrows("FM", consumer="AAPL"),
               universe_members={"U1": ["AAPL", "GOOGL"]})
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "CROSS_ENTITY" in _classes(res)


def test_p2_01_cross_asset_without_member_list_is_indeterminate():
    # No member list supplied: membership cannot be verified, so the
    # decision is INDETERMINATE with an explicit unverified warning,
    # never silently CLEAN.
    msft = fact("FM", asset="MSFT", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
               manifest=XSTD, lineage=_xrows("FM", consumer="AAPL"))
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "UNIVERSE_MEMBERSHIP_UNVERIFIED" in _classes(res)


# --- P2-R1-02: lineage branch coverage ---

def test_p2_02_missing_dependency_branch_is_missing_lineage():
    # pe_ttm depends on market.close AND eps_ttm(fundamentals.eps); a
    # lineage set covering only the eps branch leaves the close branch
    # unverified -> MISSING_LINEAGE (INDETERMINATE), never CLEAN.
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    rows = [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
    ]
    b = Bundle(facts=[eps, CLOSE], decisions=[dec()], manifest=STD, lineage=rows)
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    missing = [f for f in res.findings if f.violation_class == "MISSING_LINEAGE"]
    assert any(f.feature_id == "pe_ttm" and "close" in f.detail for f in missing)


def test_p2_02_full_branch_coverage_is_clean():
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    b = Bundle(facts=[eps, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FE"))
    res = core_audit(b).decisions[0]
    assert res.status == "CLEAN"
    assert res.findings == []


# --- P1-R1-01: Streamlit telemetry opt-out + network gate ---

def test_p1_01_streamlit_config_disables_usage_stats():
    config_path = REPO_ROOT / ".streamlit" / "config.toml"
    assert config_path.is_file(), "missing .streamlit/config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert config["browser"]["gatherUsageStats"] is False


def test_p1_01_app_run_makes_no_external_connections(monkeypatch):
    """Run the real app headlessly (AppTest) with a socket guard: any
    connection attempt to a non-loopback address fails the test."""
    import socket

    from streamlit.testing.v1 import AppTest

    attempts: list[tuple] = []
    real_connect = socket.socket.connect

    def guarded_connect(self, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else str(address)
        attempts.append((host, address))
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"external connection attempted: {address}")
        return real_connect(self, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    app = AppTest.from_file(str(REPO_ROOT / "src" / "asoffence" / "ui" / "app.py"))
    app.query_params["autorun"] = "1"
    app.run(timeout=60)
    assert not app.exception, app.exception
    external = [a for a in attempts if a[0] not in ("127.0.0.1", "::1", "localhost")]
    assert external == []


# --- P2-R1-03: uploaded temp copies are cleaned up ---

class _FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data

    def getvalue(self) -> bytes:
        return self._data


def test_p2_03_uploaded_temp_files_are_deleted_after_load(tmp_path):
    from asoffence.ui.app import load_uploaded_bundle

    examples = REPO_ROOT / "examples" / "AF-F"
    uploads = {
        "facts": _FakeUpload("facts.csv", (examples / "facts.csv").read_bytes()),
        "decisions": _FakeUpload("decisions.csv", (examples / "decisions.csv").read_bytes()),
        "features": _FakeUpload("features.json", (examples / "features.json").read_bytes()),
        "lineage": _FakeUpload("lineage.csv", (examples / "lineage.csv").read_bytes()),
    }
    before = set(Path("/tmp").glob("tmp*"))
    bundle = load_uploaded_bundle(uploads)
    assert bundle.decisions, "bundle should load"
    after = set(Path("/tmp").glob("tmp*"))
    leaked = {p for p in after - before if p.is_file()}
    assert leaked == set(), f"temp upload copies not cleaned: {leaked}"


# --- Independent-review (Astra) findings on FIX-R1 ---

def test_review_p1_01_universe_uncertainty_does_not_suppress_temporal_leak():
    # Cross-asset schedule announced AFTER the decision, no member list:
    # the confirmed AVAILABILITY_AFTER_CUTOFF leak must survive alongside
    # the UNIVERSE_MEMBERSHIP_UNVERIFIED disclosure (§9.2 independence).
    late = fact("FM", asset="MSFT", avail="2025-02-14T10:00:00Z",
                event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE")
    b = Bundle(facts=[late, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
               manifest=XSTD, lineage=_xrows("FM", consumer="AAPL"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)
    assert "UNIVERSE_MEMBERSHIP_UNVERIFIED" in _classes(res)


def test_review_p1_01_universe_mismatch_does_not_suppress_temporal_leak():
    late = fact("FM", asset="MSFT", avail="2025-02-14T10:00:00Z",
                event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE")
    b = Bundle(facts=[late, AAPL_EPS, CLOSE], decisions=[dec(universe="U2")],
               manifest=XSTD, lineage=_xrows("FM", consumer="AAPL"),
               universe_members={"U1": ["AAPL", "MSFT"]})
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)
    assert "UNIVERSE_MISMATCH" in _classes(res)


def _access(rids, returned="2025-02-13T10:25:00Z"):
    from asoffence.core.models import AgentAccess

    return AgentAccess(decision_id="D1", agent_id="AG1", tool_name="get_facts",
                       source_id="s", requested_at=ts("2025-02-13T10:20:00Z"),
                       returned_at=ts(returned), record_ids=rids)


def test_review_p1_02_agent_returned_future_observation_is_leak():
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    fut = fact("FF", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="OBSERVATION")
    b = Bundle(facts=[eps, CLOSE, fut], decisions=[dec()], manifest=STD,
               lineage=rows_for("FE"), agent_accesses=[_access(["FF"])])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AGENT_WINDOW_MISMATCH" in _classes(res)


def test_review_p1_02_agent_returned_unknown_kind_future_is_indeterminate():
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    unk = fact("FU", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="UNKNOWN")
    b = Bundle(facts=[eps, CLOSE, unk], decisions=[dec()], manifest=STD,
               lineage=rows_for("FE"), agent_accesses=[_access(["FU"])])
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "EVENT_TIME_KIND_UNKNOWN:FU" in res.reasons


def test_review_p1_02_agent_return_at_decision_time_strict_before_is_leak():
    # Effective time == decision_time under strict_before is not eligible.
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    edge = fact("FX", avail="2025-02-13T20:00:00Z")
    b = Bundle(facts=[eps, CLOSE, edge], decisions=[dec()], manifest=STD,
               lineage=rows_for("FE"),
               agent_accesses=[_access(["FX"], returned="2025-02-13T20:00:00Z")])
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AGENT_WINDOW_MISMATCH" in _classes(res)


def test_review_p3_01_unknown_basis_still_discloses_unresolved_field():
    rev = fact("FR", field="revenue", avail=None, basis="UNKNOWN")
    rows = [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id="FR",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FR",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FC",
                   consumer_asset_id="AAPL", dependency_role="market_input"),
    ]
    b = Bundle(facts=[rev, CLOSE], decisions=[dec()], manifest=STD, lineage=rows)
    res = core_audit(b).decisions[0]
    assert res.status == "INDETERMINATE"
    assert "UNKNOWN_AVAILABILITY" in _classes(res)
    assert "LINEAGE_FIELD_UNRESOLVED" in _classes(res)


def test_review_p2_01_oracle_raw_dict_kind_omitted_branch_coverage():
    # Oracle on the RAW input dict (kind omitted -> core default "feature")
    # must agree with the core: missing close branch -> INDETERMINATE.
    raw = {
        "facts": [
            {"record_id": "FE", "asset_id": "AAPL", "field": "eps", "value": 1.0,
             "available_at": "2025-02-10T10:00:00Z", "availability_basis": "EXACT",
             "source_id": "s", "revision_id": "1"},
        ],
        "decisions": [
            {"decision_id": "D1", "asset_id": "AAPL",
             "decision_time": "2025-02-13T20:00:00Z"},
        ],
        "manifest": {"schema": "asoffence.features/1", "nodes": [
            {"feature_id": "a.eps", "kind": "source"},
            {"feature_id": "close", "kind": "source"},
            {"feature_id": "eps", "op": "latest", "parents": ["a.eps", "close"]},
        ]},
        "lineage": [
            {"decision_id": "D1", "feature_id": "eps", "source_record_id": "FE",
             "consumer_asset_id": "AAPL", "dependency_role": "fundamental_input"},
        ],
        "agent_accesses": [],
    }
    oracle = oracle_audit(raw)["decisions"][0]
    core = core_audit(Bundle(**raw)).decisions[0]
    assert core.status == "INDETERMINATE"
    assert oracle["status"] == core.status
    assert sorted({v["violation_class"] for v in oracle["violations"]}) == \
        sorted({f.violation_class for f in core.findings})


def test_review_p2_02_oracle_observed_unknown_predecessor_parity():
    old = fact("FO", avail=None, basis="UNKNOWN", ing="2025-02-10T10:00:00Z")
    new = fact("FN", avail="2025-02-10T10:00:00Z", ing="2025-02-14T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE",
               supersedes="FO")
    close_obs = fact("FC", field="close", avail="2025-02-13T10:00:00Z",
                     ing="2025-02-13T10:01:00Z", event="2025-02-13T11:00:00Z")
    b = Bundle(facts=[old, new, close_obs], decisions=[dec(mode="OBSERVED")],
               manifest=STD, lineage=rows_for("FN"))
    _parity(b)
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)


def test_review2_p1_01_unknown_kind_does_not_suppress_availability_leak():
    # UNKNOWN kind + available after decision: the confirmed availability
    # leak must survive alongside the kind-uncertainty disclosure.
    late = fact("FL", avail="2025-02-15T10:00:00Z",
                event="2025-02-15T21:00:00Z", kind="UNKNOWN")
    b = Bundle(facts=[late, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("FL"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "AVAILABILITY_AFTER_CUTOFF" in _classes(res)
    assert "EVENT_TIME_KIND_UNKNOWN" in _classes(res)
    _parity(b)


def test_review2_p1_01_unknown_kind_does_not_suppress_late_revision():
    v1 = fact("F1", avail="2025-01-10T10:00:00Z")
    v2 = fact("F2", avail="2025-02-15T10:00:00Z", event="2025-02-15T21:00:00Z",
              kind="UNKNOWN", supersedes="F1")
    b = Bundle(facts=[v1, v2, CLOSE], decisions=[dec()], manifest=STD,
               lineage=rows_for("F2"))
    res = core_audit(b).decisions[0]
    assert res.status == "LEAK"
    assert "LATE_REVISION" in _classes(res)
    assert "EVENT_TIME_KIND_UNKNOWN" in _classes(res)
    _parity(b)


def test_review2_p2_01_graph_caches_are_immutable():
    from asoffence.core.graph import build_feature_graph

    graph = build_feature_graph(STD)
    with __import__("pytest").raises(TypeError):
        graph.reachable_source_fields()["pe_ttm"] = frozenset()  # type: ignore[index]
    with __import__("pytest").raises(AttributeError):
        graph.reachable_source_fields()["pe_ttm"].discard("close")  # type: ignore[attr-defined]
    with __import__("pytest").raises(TypeError):
        graph.source_fields()["market.close"] = "eps"  # type: ignore[index]
    # Audit result unchanged after attempted mutation.
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    rows = [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
    ]
    b = Bundle(facts=[eps, CLOSE], decisions=[dec()], manifest=STD, lineage=rows)
    assert core_audit(b).decisions[0].status == "INDETERMINATE"


def test_review2_p3_01_agent_mismatch_names_offending_record():
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    fut = fact("FX", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="OBSERVATION")
    b = Bundle(facts=[eps, CLOSE, fut], decisions=[dec()], manifest=STD,
               lineage=rows_for("FE"), agent_accesses=[_access(["FE", "FX"])])
    res = core_audit(b).decisions[0]
    mismatch = [f for f in res.findings if f.violation_class == "AGENT_WINDOW_MISMATCH"]
    assert mismatch and mismatch[0].record_id == "FX"
    _parity(b)


# --- Oracle parity: engine and oracle must agree on every scenario above ---

def _parity(bundle: Bundle):
    core = core_audit(bundle).decisions[0]
    oracle = oracle_audit(json.loads(bundle.model_dump_json()))["decisions"][0]
    assert core.status == oracle["status"], (core.status, oracle)
    core_classes = sorted({f.violation_class for f in core.findings})
    oracle_classes = sorted({v["violation_class"] for v in oracle["violations"]})
    assert core_classes == oracle_classes, (core_classes, oracle_classes)


def test_oracle_parity_fix_r1_scenarios():
    sched = fact("FS", avail="2025-02-10T10:00:00Z",
                 event="2025-02-20T21:00:00Z", kind="PREANNOUNCED_SCHEDULE")
    _parity(Bundle(facts=[sched, CLOSE], decisions=[dec()], manifest=STD,
                   lineage=rows_for("FS")))
    unk = fact("FU", avail="2025-02-10T10:00:00Z",
               event="2025-02-20T21:00:00Z", kind="UNKNOWN")
    _parity(Bundle(facts=[unk, CLOSE], decisions=[dec()], manifest=STD,
                   lineage=rows_for("FU")))
    msft = fact("FM", asset="MSFT", avail="2025-02-10T10:00:00Z")
    _parity(Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
                   manifest=XSTD, lineage=_xrows("FM", consumer="MSFT"),
                   universe_members={"U1": ["AAPL", "MSFT"]}))
    _parity(Bundle(facts=[msft, AAPL_EPS, CLOSE], decisions=[dec(universe="U1")],
                   manifest=XSTD, lineage=_xrows("FM", consumer="AAPL")))
    eps = fact("FE", avail="2025-02-10T10:00:00Z")
    rows = [
        LineageRow(decision_id="D1", feature_id="eps_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
        LineageRow(decision_id="D1", feature_id="pe_ttm", source_record_id="FE",
                   consumer_asset_id="AAPL", dependency_role="fundamental_input"),
    ]
    _parity(Bundle(facts=[eps, CLOSE], decisions=[dec()], manifest=STD, lineage=rows))
