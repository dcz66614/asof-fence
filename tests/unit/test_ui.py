"""Unit tests for UI figures (T009) — structure only; the live smoke test is
scripts/smoke_ui.py (headless server + HTTP check)."""

from asoffence.core.graph import build_feature_graph
from asoffence.data.presets import build_preset
from asoffence.ui.dependency_graph import build_dependency_figure
from asoffence.ui.timeline import build_timeline_figure


def test_timeline_figure_has_cutoff_and_points():
    bundle = build_preset("AF-A")
    fig = build_timeline_figure(bundle, bundle.decisions[0])
    assert fig.layout.title.text.startswith("Point-in-time timeline")
    assert len(fig.data) >= 2  # at least the record markers + cutoff line
    html = fig.to_html(include_plotlyjs=False)
    assert "F-AAPL-Q4-2024" in html


def test_timeline_unknown_lane():
    from asoffence.core.models import AvailabilityBasis

    bundle = build_preset("AF-F")
    from asoffence.core.models import FactRecord

    bundle.facts[1] = FactRecord(**{
        **bundle.facts[1].model_dump(),
        "availability_basis": AvailabilityBasis.UNKNOWN,
        "available_at": None,
    })
    fig = build_timeline_figure(bundle, bundle.decisions[0])
    html = fig.to_html(include_plotlyjs=False)
    assert "UNKNOWN" in html


def test_dependency_figure_edges_match_manifest():
    bundle = build_preset("AF-A")
    graph = build_feature_graph(bundle.manifest)
    fig = build_dependency_figure(graph, ["pe_ttm", "eps_ttm", "fundamentals.eps"])
    # 3 declared edges + 4 nodes = 7 traces
    assert len(fig.data) == 7
    html = fig.to_html(include_plotlyjs=False)
    assert "pe_ttm" in html and "fundamentals.eps" in html


def test_dependency_figure_all_presets():
    for preset_id in ["AF-A", "AF-B", "AF-C", "AF-D", "AF-E", "AF-F"]:
        bundle = build_preset(preset_id)
        graph = build_feature_graph(bundle.manifest)
        fig = build_dependency_figure(graph)
        assert len(fig.data) == 7
