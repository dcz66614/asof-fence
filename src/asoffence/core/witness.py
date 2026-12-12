"""Shortest leak witness (T006).

The minimal witness is the fewest-edge BFS path from the target feature
through the manifest DAG to the bound source node of the violating record,
plus the record id itself. Ties break deterministically (lexicographic
neighbour order — see ``graph.FeatureGraph.shortest_path_to_node``).

Note on the plan §5.2 signature: ``find_minimal_witness(graph, finding)``
cannot recompute the path from a ``Finding`` alone because a finding does not
carry the record's source binding. This module therefore takes the explicit
``(feature_id, record_id, source_node_id)`` triple; ``classify`` resolves the
binding and passes it through. FIX-R2 (P1-R2-01) changed the third argument
from the record's field to its bound source node: a field-level BFS could
route a vendor_b record's witness through vendor_a's node, fabricating a
dependency path that never existed.
"""

from __future__ import annotations

from asoffence.core.graph import FeatureGraph


def _plain_id(value: str, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return str.__str__(value)


def find_minimal_witness(
    graph: FeatureGraph, feature_id: str, record_id: str, source_node_id: str
) -> list[str]:
    """Fewest-edge witness path from ``feature_id`` to ``record_id`` via
    the bound source node ``source_node_id``.

    Identifier arguments are normalized to plain strings first: a
    str subclass with custom equality/hashing must not reach graph
    lookups or the witness cache (FIX-R2 review round 18, P1-01).
    """
    feature_id = _plain_id(feature_id, "feature_id")
    record_id = _plain_id(record_id, "record_id")
    source_node_id = _plain_id(source_node_id, "source_node_id")
    return graph.shortest_path_to_node(feature_id, source_node_id) + [record_id]


__all__ = ["find_minimal_witness"]
