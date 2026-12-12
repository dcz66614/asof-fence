"""Oracle self-checks (T003): the 60 fixed cases + boundary extras."""

import copy

from tests.oracle.cases import build_all_cases, build_case
from tests.oracle.oracle import audit_bundle


def test_oracle_60_fixed_cases():
    cases = build_all_cases()
    assert len(cases) == 60
    leaks = cleans = 0
    for case in cases:
        result = audit_bundle(case["bundle"])
        assert len(result["decisions"]) == 1
        dec = result["decisions"][0]
        assert dec["status"] == case["expected_status"], case["case_id"]
        got_classes = sorted({v["violation_class"] for v in dec["violations"]})
        assert got_classes == case["expected_classes"], case["case_id"]
        if case["expected_status"] == "LEAK":
            leaks += 1
            assert any(
                v["record_id"] == case["expected_record_id"] for v in dec["violations"]
            ), case["case_id"]
            # every leak carries a non-empty witness path ending at the record
            for v in dec["violations"]:
                if v["violation_class"] != "AGENT_WINDOW_MISMATCH":
                    assert v["witness_path"], case["case_id"]
                    assert v["witness_path"][-1] == v["record_id"], case["case_id"]
        else:
            cleans += 1
            assert dec["violations"] == [], case["case_id"]
    assert leaks == 50
    assert cleans == 10


def test_oracle_witness_path_is_shortest():
    # AF-A archetype: pe_ttm -> eps_ttm -> fundamentals.eps -> record (3 edges).
    case = build_case("AF-A-00", "AVAILABILITY_AFTER_CUTOFF", 0)
    dec = audit_bundle(case["bundle"])["decisions"][0]
    pe_violation = next(
        v for v in dec["violations"] if v["feature_id"] == "pe_ttm"
    )
    assert pe_violation["witness_path"] == [
        "pe_ttm",
        "eps_ttm",
        "fundamentals.eps",
        case["expected_record_id"],
    ]


def test_oracle_unknown_never_clean():
    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["facts"][1]["availability_basis"] = "UNKNOWN"
    del bundle["facts"][1]["available_at"]
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "INDETERMINATE"
    assert {v["violation_class"] for v in dec["violations"]} == {"UNKNOWN_AVAILABILITY"}


def test_oracle_no_lineage_is_replay_only():
    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["lineage"] = []
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "REPLAY_ONLY"


def test_oracle_observed_late_ingestion():
    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["decisions"][0]["visibility_mode"] = "OBSERVED"
    # EPS ingested after the decision although publicly available before it.
    bundle["facts"][1]["ingested_at"] = "2025-02-14T09:00:00Z"
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "LEAK"
    assert {v["violation_class"] for v in dec["violations"]} == {
        "AVAILABILITY_AFTER_CUTOFF"
    }


def test_oracle_observed_missing_ingested_at():
    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["decisions"][0]["visibility_mode"] = "OBSERVED"
    del bundle["facts"][1]["ingested_at"]
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "INDETERMINATE"


def test_oracle_inclusive_boundary_equal_time():
    case = build_case("AVAIL-00", "AVAILABILITY_AFTER_CUTOFF", 0)
    bundle = copy.deepcopy(case["bundle"])
    # Move the late EPS to exactly the decision time: strict -> LEAK, inclusive -> CLEAN.
    bundle["facts"][1]["available_at"] = bundle["decisions"][0]["decision_time"]
    bundle["facts"][1]["ingested_at"] = bundle["decisions"][0]["decision_time"]
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "LEAK"
    bundle["decisions"][0]["cutoff_policy"] = "inclusive"
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "CLEAN"


def test_oracle_missing_lineage_record():
    # Core validate_bundle rejects lineage rows referencing unknown
    # records, so the oracle raises too (validation parity, FIX-R2
    # review round 7) instead of auditing the dangling row.
    import pytest

    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["lineage"][0]["source_record_id"] = "F-DOES-NOT-EXIST"
    with pytest.raises(ValueError, match="unknown record"):
        audit_bundle(bundle)


def test_oracle_agent_no_record_ids_window_inside():
    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = copy.deepcopy(case["bundle"])
    bundle["agent_accesses"] = [
        {
            "decision_id": bundle["decisions"][0]["decision_id"],
            "agent_id": "fundamental_analyst",
            "tool_name": "get_fundamentals",
            "source_id": "demo_vendor",
            "requested_at": "2025-02-13T19:58:00Z",
            "returned_at": "2025-02-13T19:58:02Z",
            "requested_window_start": "2024-01-01T00:00:00Z",
            "requested_window_end": "2025-02-13T19:00:00Z",
            "record_ids": [],
        }
    ]
    dec = audit_bundle(bundle)["decisions"][0]
    assert dec["status"] == "INDETERMINATE"
    assert dec["reasons"], "expected a LINEAGE_INCOMPLETE reason"


def test_oracle_summary_counts():
    cases = build_all_cases()
    total = {"LEAK": 0, "CLEAN": 0, "INDETERMINATE": 0, "REPLAY_ONLY": 0}
    for case in cases:
        result = audit_bundle(case["bundle"])
        for key in total:
            total[key] += result["summary"][key]
    assert total == {"LEAK": 50, "CLEAN": 10, "INDETERMINATE": 0, "REPLAY_ONLY": 0}
