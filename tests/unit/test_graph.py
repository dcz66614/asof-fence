"""Unit tests for the feature DAG engine (T004)."""

import pytest

from asoffence.core.graph import build_feature_graph
from asoffence.core.models import FeatureManifest, FeatureNode


def _manifest(*nodes: FeatureNode) -> FeatureManifest:
    return FeatureManifest(nodes=list(nodes))


def _src(fid: str) -> FeatureNode:
    return FeatureNode(feature_id=fid, kind="source")


def _feat(fid: str, parents: list[str]) -> FeatureNode:
    return FeatureNode(feature_id=fid, kind="feature", op="latest", parents=parents)


def test_topo_order_and_children():
    graph = build_feature_graph(
        _manifest(
            _src("fundamentals.eps"),
            _src("market.close"),
            _feat("eps_ttm", ["fundamentals.eps"]),
            _feat("pe_ttm", ["market.close", "eps_ttm"]),
        )
    )
    assert graph.topo_order.index("fundamentals.eps") < graph.topo_order.index("eps_ttm")
    assert graph.topo_order.index("eps_ttm") < graph.topo_order.index("pe_ttm")
    assert graph.children["eps_ttm"] == ["pe_ttm"]


def test_cycle_rejected():
    with pytest.raises(ValueError, match="cycle"):
        build_feature_graph(
            _manifest(_feat("a", ["b"]), _feat("b", ["a"]))
        )


def test_self_loop_rejected():
    with pytest.raises(ValueError, match="cycle"):
        build_feature_graph(_manifest(_feat("a", ["a"])))


def test_dangling_parent_rejected():
    with pytest.raises(ValueError, match="unknown parent"):
        build_feature_graph(_manifest(_feat("a", ["missing"])))


def test_shortest_path():
    graph = build_feature_graph(
        _manifest(
            _src("fundamentals.eps"),
            _src("market.close"),
            _feat("eps_ttm", ["fundamentals.eps"]),
            _feat("pe_ttm", ["market.close", "eps_ttm"]),
        )
    )
    assert graph.shortest_path_to_field("pe_ttm", "eps") == [
        "pe_ttm",
        "eps_ttm",
        "fundamentals.eps",
    ]
    assert graph.shortest_path_to_field("pe_ttm", "close") == [
        "pe_ttm",
        "market.close",
    ]


def test_shortest_path_tie_break_is_deterministic():
    # Two equal-length routes to an eps source; lexicographic order wins.
    graph = build_feature_graph(
        _manifest(
            _src("a.eps"),
            _src("b.eps"),
            _feat("mid_a", ["a.eps"]),
            _feat("mid_b", ["b.eps"]),
            _feat("top", ["mid_b", "mid_a"]),
        )
    )
    assert graph.shortest_path_to_field("top", "eps") == ["top", "mid_a", "a.eps"]


def test_shortest_path_unreachable_returns_start():
    graph = build_feature_graph(_manifest(_src("market.close"), _feat("x", ["market.close"])))
    assert graph.shortest_path_to_field("x", "eps") == ["x"]


def test_unknown_start_rejected():
    graph = build_feature_graph(_manifest(_src("market.close")))
    with pytest.raises(ValueError, match="unknown feature"):
        graph.shortest_path_to_field("nope", "close")
