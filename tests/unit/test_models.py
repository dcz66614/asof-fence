"""Unit tests for Pydantic models (T002)."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from asoffence.core.models import (
    AgentAccess,
    AvailabilityBasis,
    Bundle,
    Decision,
    FactRecord,
    FeatureManifest,
    FeatureNode,
    LineageRow,
)
from asoffence.core.validate import validate_bundle

UTC = UTC


def _fact(**overrides):
    base = {
        "record_id": "F-1",
        "asset_id": "AAPL",
        "field": "eps",
        "value": 1.2,
        "available_at": datetime(2025, 2, 14, 21, 5, tzinfo=UTC),
        "ingested_at": datetime(2025, 2, 14, 21, 6, 10, tzinfo=UTC),
        "availability_basis": AvailabilityBasis.EXACT,
        "source_id": "synthetic-sec",
        "revision_id": "1",
    }
    base.update(overrides)
    return FactRecord(**base)


def test_valid_fact():
    assert _fact().record_id == "F-1"


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        _fact(available_at=datetime(2025, 2, 14, 21, 5))


def test_naive_decision_time_rejected():
    with pytest.raises(ValidationError):
        Decision(
            decision_id="D-1",
            asset_id="AAPL",
            decision_time=datetime(2025, 2, 13, 20, 0),
        )


def test_exact_without_available_at_rejected():
    with pytest.raises(ValidationError):
        _fact(available_at=None)


def test_unknown_without_available_at_ok():
    fact = _fact(availability_basis=AvailabilityBasis.UNKNOWN, available_at=None)
    assert fact.availability_basis is AvailabilityBasis.UNKNOWN


def test_unknown_with_available_at_rejected():
    with pytest.raises(ValidationError):
        _fact(availability_basis=AvailabilityBasis.UNKNOWN)


def test_proxy_without_available_at_rejected():
    with pytest.raises(ValidationError):
        _fact(availability_basis=AvailabilityBasis.PROXY, available_at=None)


def test_feature_op_must_be_supported():
    with pytest.raises(ValidationError):
        FeatureNode(feature_id="x", kind="feature", op="black_box")


def test_cross_asset_requires_universe():
    with pytest.raises(ValidationError):
        FeatureNode(feature_id="x", kind="feature", op="latest", scope="cross_asset")
    node = FeatureNode(
        feature_id="x",
        kind="feature",
        op="latest",
        scope="cross_asset",
        universe_id="U-1",
    )
    assert node.universe_id == "U-1"


def test_source_node_must_not_have_parents():
    with pytest.raises(ValidationError):
        FeatureNode(feature_id="s", kind="source", parents=["other"])


def test_validate_bundle_duplicate_record():
    bundle = Bundle(facts=[_fact(), _fact()])
    result = validate_bundle(bundle)
    assert not result.is_valid
    assert any("duplicate record_id" in e for e in result.errors)


def test_validate_bundle_dangling_lineage():
    bundle = Bundle(
        facts=[_fact()],
        decisions=[
            Decision(
                decision_id="D-1",
                asset_id="AAPL",
                decision_time=datetime(2025, 2, 13, 20, 0, tzinfo=UTC),
            )
        ],
        manifest=FeatureManifest(
            nodes=[FeatureNode(feature_id="eps_ttm", kind="feature", op="latest")]
        ),
        lineage=[
            LineageRow(
                decision_id="D-1",
                feature_id="eps_ttm",
                source_record_id="F-MISSING",
                consumer_asset_id="AAPL",
                dependency_role="fundamental_input",
            )
        ],
    )
    result = validate_bundle(bundle)
    assert not result.is_valid
    assert any("unknown record" in e for e in result.errors)


def test_validate_bundle_clean_and_warnings():
    bundle = Bundle(
        facts=[_fact()],
        decisions=[
            Decision(
                decision_id="D-1",
                asset_id="AAPL",
                decision_time=datetime(2025, 2, 13, 20, 0, tzinfo=UTC),
            )
        ],
        manifest=FeatureManifest(
            nodes=[FeatureNode(feature_id="eps_ttm", kind="feature", op="latest")]
        ),
        lineage=[
            LineageRow(
                decision_id="D-1",
                feature_id="eps_ttm",
                source_record_id="F-1",
                consumer_asset_id="AAPL",
                dependency_role="fundamental_input",
            )
        ],
        agent_accesses=[
            AgentAccess(
                decision_id="D-1",
                agent_id="fundamental_analyst",
                tool_name="get_fundamentals",
                source_id="demo_vendor",
                requested_at=datetime(2025, 2, 13, 19, 58, tzinfo=UTC),
                returned_at=datetime(2025, 2, 13, 19, 58, 2, tzinfo=UTC),
                record_ids=[],
            )
        ],
    )
    result = validate_bundle(bundle)
    assert result.is_valid
    assert any("LINEAGE_INCOMPLETE" in w for w in result.warnings)


def test_validate_bundle_supersedes_unknown():
    fact = _fact(supersedes_id="F-NOPE")
    result = validate_bundle(Bundle(facts=[fact]))
    assert not result.is_valid
