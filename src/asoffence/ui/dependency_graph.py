"""Dependency-graph figure (T009): feature DAG with the violation path highlighted.

Layout is deterministic: topological layers left-to-right (sources first),
nodes within a layer sorted by id. Violation edges (from a witness path) are
drawn thick red; everything else is thin grey. No edge is drawn that is not
declared in the manifest.
"""

from __future__ import annotations

import plotly.graph_objects as go

from asoffence.core.graph import FeatureGraph


def build_dependency_figure(
    graph: FeatureGraph, highlight_path: list[str] | None = None
) -> go.Figure:
    highlight = set(highlight_path or [])
    path = highlight_path or []
    highlight_edges = {(path[i], path[i + 1]) for i in range(len(path) - 1)}
    # Layer = longest path from a source (topo order guarantees parents first).
    layer: dict[str, int] = {}
    for node in graph.topo_order:
        parents = graph.parents.get(node, [])
        layer[node] = 0 if not parents else 1 + max(layer[p] for p in parents)
    by_layer: dict[int, list[str]] = {}
    for node, lvl in layer.items():
        by_layer.setdefault(lvl, []).append(node)
    pos: dict[str, tuple[float, float]] = {}
    for lvl, nodes in by_layer.items():
        for i, node in enumerate(sorted(nodes)):
            pos[node] = (float(lvl), -float(i))

    fig = go.Figure()
    for child, parents in graph.parents.items():
        for parent in parents:
            x0, y0 = pos[parent]
            x1, y1 = pos[child]
            is_hot = (parent, child) in highlight_edges
            fig.add_trace(
                go.Scatter(
                    x=[x0, x1],
                    y=[y0, y1],
                    mode="lines",
                    line={
                        "width": 4 if is_hot else 1,
                        "color": "#d62728" if is_hot else "#bbbbbb",
                    },
                    hoverinfo="none",
                    showlegend=False,
                )
            )
    for node, (x, y) in pos.items():
        kind = graph.nodes[node].get("kind", "feature")
        is_hot = node in highlight
        fig.add_trace(
            go.Scatter(
                x=[x],
                y=[y],
                mode="markers+text",
                marker={
                    "size": 22,
                    "color": (
                        "#d62728"
                        if is_hot
                        else ("#1f77b4" if kind == "source" else "#2ca02c")
                    ),
                    "line": {"width": 2, "color": "#ffffff"},
                },
                text=[node],
                textposition="top center",
                hovertext=f"{node} ({kind})",
                showlegend=False,
            )
        )
    fig.update_layout(
        title="Feature dependency graph (declared edges only)",
        xaxis={"showticklabels": False, "title": "dependency depth"},
        yaxis={"showticklabels": False},
        height=420,
        margin={"l": 20, "r": 20, "t": 60, "b": 40},
    )
    return fig


__all__ = ["build_dependency_figure"]
