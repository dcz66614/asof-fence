"""Six synthetic demo presets AF-A..AF-F (T003).

Each preset is a complete :class:`Bundle` plus its expected verdict, built
directly from the Pydantic models (no test-code imports at runtime). The six
presets are the demo surface (CLI ``asoffence demo`` and the Streamlit UI);
the 60 fixed cases in ``tests/oracle/cases.py`` are the acceptance surface and
share the same archetypes and classification semantics.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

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

UTC = UTC
DECISION_TIME = datetime(2025, 2, 13, 20, 0, 0, tzinfo=UTC)

PRESET_SPECS: dict[str, tuple[str, str, str]] = {
    # preset: (violation class or CLEAN, title, expected_status)
    "AF-A": (
        "AVAILABILITY_AFTER_CUTOFF",
        "Earnings released after the decision",
        "LEAK",
    ),
    "AF-B": ("FUTURE_EVENT", "Future price bar referenced by a feature", "LEAK"),
    "AF-C": ("CROSS_ENTITY", "Another ticker's fundamentals leak in", "LEAK"),
    "AF-D": ("LATE_REVISION", "A later restatement overwrites history", "LEAK"),
    "AF-E": ("AGENT_WINDOW_MISMATCH", "Agent window runs past the decision", "LEAK"),
    "AF-F": ("CLEAN", "Everything visible before the cutoff", "CLEAN"),
}

PRESET_DESCRIPTIONS: dict[str, str] = {
    "AF-A": "Q4 EPS period ends 2024-12-31 but is only published 2025-02-14; "
    "the 2025-02-13 decision already uses it (AVAILABILITY_AFTER_CUTOFF).",
    "AF-B": "A close price whose event_time is after the decision is referenced, "
    "although its available_at predates the decision (FUTURE_EVENT).",
    "AF-C": "A same_asset feature consumes MSFT fundamentals inside an AAPL "
    "decision (CROSS_ENTITY).",
    "AF-D": "EPS revision v2 is published after the decision and supersedes v1, "
    "which was visible at decision time (LATE_REVISION).",
    "AF-E": "The fundamental analyst agent requests a window ending 2025-02-14, "
    "one day past the 2025-02-13 decision (AGENT_WINDOW_MISMATCH).",
    "AF-F": "All dependencies were available before the cutoff; same asset, "
    "no agent overrun (CLEAN).",
}


def _manifest() -> FeatureManifest:
    return FeatureManifest(
        nodes=[
            FeatureNode(feature_id="fundamentals.eps", kind="source"),
            FeatureNode(feature_id="market.close", kind="source"),
            FeatureNode(
                feature_id="eps_ttm",
                kind="feature",
                op="latest",
                parents=["fundamentals.eps"],
            ),
            FeatureNode(
                feature_id="pe_ttm",
                kind="feature",
                op="ratio",
                parents=["market.close", "eps_ttm"],
            ),
        ]
    )


def _close_record() -> FactRecord:
    return FactRecord(
        record_id="F-AAPL-CLOSE-AF",
        asset_id="AAPL",
        field="close",
        value=150.0,
        event_time=DECISION_TIME - timedelta(hours=9),
        available_at=DECISION_TIME - timedelta(hours=10),
        ingested_at=DECISION_TIME - timedelta(hours=9, minutes=59),
        availability_basis=AvailabilityBasis.EXACT,
        source_id="synthetic-sec",
        revision_id="1",
    )


def _eps_record(available_at: datetime, **overrides: Any) -> FactRecord:
    kwargs: dict = {
        "record_id": "F-AAPL-Q4-2024",
        "asset_id": "AAPL",
        "field": "eps",
        "value": 1.20,
        "event_time": datetime(2024, 12, 31, 0, 0, tzinfo=UTC),
        "available_at": available_at,
        "ingested_at": available_at + timedelta(minutes=1),
        "availability_basis": AvailabilityBasis.EXACT,
        "source_id": "synthetic-sec",
        "revision_id": "1",
    }
    kwargs.update(overrides)
    return FactRecord(**kwargs)


def _lineage(eps_id: str = "F-AAPL-Q4-2024") -> list[LineageRow]:
    did = "D-AAPL-2025-02-13"
    return [
        LineageRow(
            decision_id=did,
            feature_id="eps_ttm",
            source_record_id=eps_id,
            consumer_asset_id="AAPL",
            dependency_role="fundamental_input",
        ),
        LineageRow(
            decision_id=did,
            feature_id="pe_ttm",
            source_record_id=eps_id,
            consumer_asset_id="AAPL",
            dependency_role="transitive_input",
        ),
        LineageRow(
            decision_id=did,
            feature_id="pe_ttm",
            source_record_id="F-AAPL-CLOSE-AF",
            consumer_asset_id="AAPL",
            dependency_role="market_input",
        ),
    ]


def build_preset(preset_id: str) -> Bundle:
    """Build one preset bundle. Raises KeyError for unknown ids."""
    if preset_id not in PRESET_SPECS:
        raise KeyError(
            f"unknown preset {preset_id!r}; expected one of {sorted(PRESET_SPECS)}"
        )
    did = "D-AAPL-2025-02-13"
    decision = Decision(
        decision_id=did, asset_id="AAPL", decision_time=DECISION_TIME
    )
    facts: list[FactRecord] = [_close_record()]
    accesses: list[AgentAccess] = []
    eps_id = "F-AAPL-Q4-2024"

    if preset_id == "AF-A":
        facts.append(_eps_record(datetime(2025, 2, 14, 21, 5, tzinfo=UTC)))
    elif preset_id == "AF-B":
        # The close bar itself is in the future; pe_ttm consumes it directly.
        facts[0] = FactRecord(
            record_id="F-AAPL-CLOSE-AF",
            asset_id="AAPL",
            field="close",
            value=152.0,
            event_time=DECISION_TIME + timedelta(hours=2),
            available_at=DECISION_TIME - timedelta(hours=10),
            ingested_at=DECISION_TIME - timedelta(hours=9, minutes=59),
            availability_basis=AvailabilityBasis.EXACT,
            source_id="synthetic-sec",
            revision_id="1",
        )
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))
    elif preset_id == "AF-C":
        facts.append(
            _eps_record(
                DECISION_TIME - timedelta(hours=10),
                asset_id="MSFT",
                record_id="F-MSFT-Q4-2024",
                value=9.99,
            )
        )
        eps_id = "F-MSFT-Q4-2024"
    elif preset_id == "AF-D":
        facts.append(
            _eps_record(
                datetime(2024, 10, 31, 20, 10, tzinfo=UTC),
                record_id="F-AAPL-Q3-2024",
                value=1.05,
            )
        )
        facts.append(
            _eps_record(
                datetime(2025, 2, 14, 21, 5, tzinfo=UTC),
                revision_id="2",
                supersedes_id="F-AAPL-Q3-2024",
            )
        )
    elif preset_id == "AF-E":
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))
        accesses.append(
            AgentAccess(
                decision_id=did,
                agent_id="fundamental_analyst",
                tool_name="get_fundamentals",
                source_id="demo_vendor",
                requested_at=DECISION_TIME - timedelta(minutes=2),
                returned_at=DECISION_TIME - timedelta(minutes=1, seconds=58),
                requested_window_start=datetime(2024, 1, 1, tzinfo=UTC),
                requested_window_end=datetime(2025, 2, 14, tzinfo=UTC),
                record_ids=["F-AAPL-Q4-2024"],
            )
        )
    elif preset_id == "AF-F":
        facts.append(_eps_record(DECISION_TIME - timedelta(hours=10)))

    return Bundle(
        facts=facts,
        decisions=[decision],
        manifest=_manifest(),
        lineage=_lineage(eps_id),
        agent_accesses=accesses,
    )


def preset_expected_status(preset_id: str) -> str:
    return PRESET_SPECS[preset_id][2]


def preset_expected_classes(preset_id: str) -> list[str]:
    kind = PRESET_SPECS[preset_id][0]
    return [] if kind == "CLEAN" else [kind]


__all__ = [
    "PRESET_SPECS",
    "PRESET_DESCRIPTIONS",
    "build_preset",
    "preset_expected_status",
    "preset_expected_classes",
]
