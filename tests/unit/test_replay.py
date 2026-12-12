"""Unit tests for visibility + replay (T005) and classify + witness (T006)."""

import json
from datetime import UTC, datetime, timedelta

from asoffence.core.classify import aggregate_status
from asoffence.core.graph import build_feature_graph
from asoffence.core.models import Bundle, Decision
from asoffence.core.replay import audit_bundle, replay_decision
from asoffence.core.visibility import (
    asof_select,
    effective_available_at,
    is_eligible,
    resolve_visible_records,
)
from asoffence.core.witness import find_minimal_witness
from asoffence.data.presets import build_preset

D = datetime(2025, 2, 13, 20, 0, tzinfo=UTC)


def _bundle_from_case(case_id: str, kind: str, index: int) -> Bundle:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.oracle.cases import build_case

    return Bundle(**build_case(case_id, kind, index)["bundle"])


def test_effective_public_vs_observed():
    bundle = _bundle_from_case("CLEAN-00", "CLEAN", 0)
    fact = bundle.facts[1]
    assert effective_available_at(fact, bundle.decisions[0].visibility_mode) is not None
    from asoffence.core.models import VisibilityMode

    assert effective_available_at(fact, VisibilityMode.OBSERVED) == fact.ingested_at


def test_is_eligible_strict_boundary():
    bundle = _bundle_from_case("AVAIL-00", "AVAILABILITY_AFTER_CUTOFF", 0)
    fact = bundle.facts[1]
    dec = bundle.decisions[0]
    assert is_eligible(fact, D, dec.visibility_mode, dec.cutoff_policy) is False
    fact.available_at = D
    fact.ingested_at = D
    assert is_eligible(fact, D, dec.visibility_mode, dec.cutoff_policy) is False
    from asoffence.core.models import CutoffPolicy

    assert (
        is_eligible(fact, D, dec.visibility_mode, CutoffPolicy.INCLUSIVE) is True
    )


def test_duckdb_visible_set_matches_python():
    # The DuckDB visible set must equal the Python eligibility rule on every case.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.oracle.cases import build_all_cases

    for case in build_all_cases():
        bundle = Bundle(**case["bundle"])
        for dec in bundle.decisions:
            visible = resolve_visible_records(bundle.facts, dec)
            expected = {
                f.record_id
                for f in bundle.facts
                if is_eligible(f, dec.decision_time, dec.visibility_mode, dec.cutoff_policy)
                is True
            }
            assert visible == expected, case["case_id"]


def test_visible_counter_matches_duckdb():
    # VisibleCounter (bisect) must agree with the DuckDB resolver on counts,
    # in both modes and both cutoff policies.
    import sys
    from pathlib import Path

    from asoffence.core.models import CutoffPolicy, VisibilityMode
    from asoffence.core.visibility import VisibleCounter

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.oracle.cases import build_all_cases

    for case in build_all_cases():
        bundle = Bundle(**case["bundle"])
        counter = VisibleCounter(bundle.facts)
        for dec in bundle.decisions:
            for mode in (VisibilityMode.PUBLIC, VisibilityMode.OBSERVED):
                for policy in (CutoffPolicy.STRICT_BEFORE, CutoffPolicy.INCLUSIVE):
                    dec.visibility_mode = mode
                    dec.cutoff_policy = policy
                    assert counter.count(dec) == len(
                        resolve_visible_records(bundle.facts, dec)
                    ), (case["case_id"], mode, policy)


def test_asof_select_latest_visible_version():
    bundle = build_preset("AF-D")
    dec = bundle.decisions[0]
    # v1 (Q3) is visible at D; v2 (Q4, supersedes Q3) is not.
    winner = asof_select(bundle.facts, dec, "AAPL", "eps")
    assert winner is not None
    assert winner.record_id == "F-AAPL-Q3-2024"


def test_asof_select_observed_uses_effective_time():
    # R-01 (T013 review): in OBSERVED mode the winner is the record with the
    # greatest EFFECTIVE time, not the greatest available_at. RA has the
    # earlier available_at (10:00) but the later ingested_at (10:05), so its
    # effective time (10:05) beats RB (available 10:02, ingested 10:02).
    from asoffence.core.models import (
        AvailabilityBasis,
        FactRecord,
        VisibilityMode,
    )

    t0 = datetime(2025, 2, 13, 9, 30, tzinfo=UTC)
    facts = [
        FactRecord(
            record_id="RA",
            asset_id="AAPL",
            field="eps",
            value=1.0,
            available_at=t0 - timedelta(minutes=30),
            ingested_at=t0 - timedelta(minutes=25),
            availability_basis=AvailabilityBasis.EXACT,
            source_id="S1",
            revision_id="R1",
        ),
        FactRecord(
            record_id="RB",
            asset_id="AAPL",
            field="eps",
            value=2.0,
            available_at=t0 - timedelta(minutes=28),
            ingested_at=t0 - timedelta(minutes=28),
            availability_basis=AvailabilityBasis.EXACT,
            source_id="S1",
            revision_id="R1",
        ),
    ]
    dec = Decision(
        decision_id="D1",
        asset_id="AAPL",
        decision_time=t0,
        visibility_mode=VisibilityMode.OBSERVED,
    )
    winner = asof_select(facts, dec, "AAPL", "eps")
    assert winner is not None
    assert winner.record_id == "RA"


def test_replay_presets_match_expected():
    from asoffence.data.presets import preset_expected_classes, preset_expected_status

    for preset_id in ["AF-A", "AF-B", "AF-C", "AF-D", "AF-E", "AF-F"]:
        bundle = build_preset(preset_id)
        result = replay_decision(bundle, bundle.decisions[0].decision_id)
        assert result.status == preset_expected_status(preset_id), preset_id
        got = sorted({f.violation_class for f in result.findings})
        assert got == preset_expected_classes(preset_id), preset_id


def test_replay_60_cases_match_oracle_labels():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.oracle.cases import build_all_cases

    leaks = cleans = 0
    for case in build_all_cases():
        bundle = Bundle(**case["bundle"])
        result = audit_bundle(bundle)
        assert len(result.decisions) == 1
        dec = result.decisions[0]
        assert dec.status == case["expected_status"], case["case_id"]
        got = sorted({f.violation_class for f in dec.findings})
        assert got == case["expected_classes"], case["case_id"]
        if dec.status == "LEAK":
            leaks += 1
        else:
            cleans += 1
    assert (leaks, cleans) == (50, 10)


def test_witness_is_minimal_and_deterministic():
    bundle = build_preset("AF-A")
    graph = build_feature_graph(bundle.manifest)
    path = find_minimal_witness(graph, "pe_ttm", "F-AAPL-Q4-2024", "fundamentals.eps")
    assert path == ["pe_ttm", "eps_ttm", "fundamentals.eps", "F-AAPL-Q4-2024"]
    assert find_minimal_witness(graph, "pe_ttm", "F-AAPL-Q4-2024", "fundamentals.eps") == path


def test_audit_lineage_unknown_never_clean():
    from asoffence.core.models import AvailabilityBasis, FactRecord

    bundle = _bundle_from_case("CLEAN-00", "CLEAN", 0)
    # Assignment is validated and UNKNOWN must not carry an
    # available_at, so rebuild the fact in its UNKNOWN form.
    bundle.facts[1] = FactRecord(**{
        **bundle.facts[1].model_dump(),
        "availability_basis": AvailabilityBasis.UNKNOWN,
        "available_at": None,
    })
    result = replay_decision(bundle, bundle.decisions[0].decision_id)
    assert result.status == "INDETERMINATE"


def test_aggregate_status_precedence():
    from asoffence.core.classify import Finding

    leak = Finding(violation_class="FUTURE_EVENT", record_id="R", feature_id="f")
    ind = Finding(violation_class="UNKNOWN_AVAILABILITY", record_id="R", feature_id="f")
    assert aggregate_status([leak, ind], ["UNKNOWN_AVAILABILITY:R"], True) == "LEAK"
    assert aggregate_status([ind], ["UNKNOWN_AVAILABILITY:R"], True) == "INDETERMINATE"
    assert aggregate_status([], [], False) == "REPLAY_ONLY"
    assert aggregate_status([], [], True) == "CLEAN"


def test_replay_rejects_invalid_bundle():
    bundle = build_preset("AF-F")
    bundle.lineage[0].source_record_id = "F-NOPE"
    import pytest

    with pytest.raises(ValueError, match="unknown record"):
        replay_decision(bundle, bundle.decisions[0].decision_id)


def test_json_roundtrip_of_case_bundle():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.oracle.cases import build_case

    case = build_case("CLEAN-00", "CLEAN", 0)
    bundle = Bundle(**json.loads(json.dumps(case["bundle"])))
    assert audit_bundle(bundle).decisions[0].status == "CLEAN"
