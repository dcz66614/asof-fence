"""Feature DAG engine (T004).

Builds the declarative feature graph from a manifest, rejects cycles and
dangling parents (fail closed), and answers topological order + BFS shortest
paths with a deterministic tie-break (neighbours in lexicographic order).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from asoffence.core.models import (
    FeatureManifest,
    FeatureNode,
    feature_node_field_types_ok,
    feature_node_invariant_errors,
)


@dataclass
class FeatureGraph:
    nodes: dict[str, dict] = field(default_factory=dict)
    parents: dict[str, list[str]] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    topo_order: list[str] = field(default_factory=list)

    def source_fields(self) -> Mapping[str, str]:
        """source node id -> field it provides (last dotted segment).

        Cached on the graph: the witness BFS asks for this per lineage row.
        The cached mapping is immutable so callers cannot change audit
        results by mutating it (FIX-R1 re-review P2-01).
        """
        cached = self.__dict__.get("_source_fields")
        if cached is not None:
            return cached
        fields = MappingProxyType(
            {
                nid: nid.rsplit(".", 1)[-1]
                for nid, node in self.nodes.items()
                if node.get("kind") == "source"
            }
        )
        self.__dict__["_source_fields"] = fields
        return fields

    def reachable_source_fields(self) -> Mapping[str, frozenset[str]]:
        """Map each node to the source fields it provides or depends on.

        Computed once and cached on the graph: audit_lineage asks for this
        per decision, and recomputing the topo union per decision is wasted
        work on large bundles. Immutable (proxy + frozensets) for the same
        reason as ``source_fields``.
        """
        cached = self.__dict__.get("_reachable_source_fields")
        if cached is not None:
            return cached
        sources = self.source_fields()
        fields: dict[str, frozenset[str]] = {}
        for node in self.topo_order:
            fields[node] = (
                frozenset({sources[node]})
                if node in sources
                else frozenset().union(*(fields[parent] for parent in self.parents[node]))
            )
        frozen = MappingProxyType(fields)
        self.__dict__["_reachable_source_fields"] = frozen
        return frozen

    def reachable_source_nodes(self) -> Mapping[str, frozenset[str]]:
        """Map each node to the source node ids it is or depends on.

        FIX-R2 (P1-R2-01): branch coverage and lineage binding are per
        source NODE, not per field name — two source nodes providing the
        same field (``vendor_a.eps`` / ``vendor_b.eps``) are distinct
        dependency branches and must never be merged. Cached and immutable
        like ``reachable_source_fields``.
        """
        cached = self.__dict__.get("_reachable_source_nodes")
        if cached is not None:
            return cached
        sources = self.source_fields()
        nodes: dict[str, frozenset[str]] = {}
        for node in self.topo_order:
            nodes[node] = (
                frozenset({node})
                if node in sources
                else frozenset().union(*(nodes[parent] for parent in self.parents[node]))
            )
        frozen = MappingProxyType(nodes)
        self.__dict__["_reachable_source_nodes"] = frozen
        return frozen

    def source_nodes_for_field(self, feature_id: str, field: str) -> tuple[str, ...]:
        """Reachable source nodes of ``feature_id`` providing ``field``, sorted.

        The candidate set for binding a lineage row: exactly one candidate
        means the binding is unambiguous; zero means the field has no DAG
        source; more than one means the row must name its source node.
        """
        feature_id = str.__str__(feature_id)
        field = str.__str__(field)
        cache: dict[tuple[str, str], tuple[str, ...]] = self.__dict__.setdefault(
            "_field_bindings", {}
        )
        key = (feature_id, field)
        if key not in cache:
            fields = self.source_fields()
            cache[key] = tuple(
                sorted(
                    nid
                    for nid in self.reachable_source_nodes().get(
                        feature_id, frozenset()
                    )
                    if fields[nid] == field
                )
            )
        return cache[key]

    def shortest_path_to_node(self, start: str, target_node: str) -> list[str]:
        """BFS fewest-edge path from ``start`` to the source node ``target_node``.

        FIX-R2 (P1-R2-01): the witness targets the concrete bound source
        node, so a vendor_b record can never produce a path through
        vendor_a. Returns ``[start]`` when the target is not reachable
        (callers only ask for bound, hence reachable, targets; the
        fallback keeps the function total). Cached per (start, target).
        """
        start = str.__str__(start)
        target_node = str.__str__(target_node)
        if start not in self.nodes:
            raise ValueError(f"unknown feature {start!r}")
        cache: dict[tuple[str, str], list[str]] = self.__dict__.setdefault(
            "_witness_node_cache", {}
        )
        key = (start, target_node)
        if key in cache:
            return list(cache[key])
        queue: deque[list[str]] = deque([[start]])
        seen = {start}
        result = [start]
        while queue:
            path = queue.popleft()
            node = path[-1]
            if node == target_node:
                result = path
                break
            for nxt in sorted(self.parents.get(node, [])):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(path + [nxt])
        cache[key] = result
        return list(result)

    def shortest_path_to_field(self, start: str, target_field: str) -> list[str]:
        """BFS fewest-edge path from ``start`` to a source node for ``target_field``.

        Returns ``[start]`` when no such source node is reachable. Results
        are cached on the graph: the path depends only on (start, field),
        and a large audit asks for the same pairs once per decision.
        """
        start = str.__str__(start)
        target_field = str.__str__(target_field)
        if start not in self.nodes:
            raise ValueError(f"unknown feature {start!r}")
        cache: dict[tuple[str, str], list[str]] = self.__dict__.setdefault(
            "_witness_cache", {}
        )
        key = (start, target_field)
        if key in cache:
            return list(cache[key])
        fields = self.source_fields()
        queue: deque[list[str]] = deque([[start]])
        seen = {start}
        result = [start]
        while queue:
            path = queue.popleft()
            node = path[-1]
            if node in fields and fields[node] == target_field:
                result = path
                break
            for nxt in sorted(self.parents.get(node, [])):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(path + [nxt])
        cache[key] = result
        return list(result)


def build_feature_graph(manifest: FeatureManifest) -> FeatureGraph:
    """Build and validate the feature DAG. Raises ValueError on any defect."""
    if not isinstance(manifest, FeatureManifest):
        raise ValueError(
            f"manifest must be a FeatureManifest; got {type(manifest).__name__}"
        )
    if type(getattr(manifest, "nodes", None)) is not list:
        raise ValueError("manifest.nodes must be a list")
    seen: set[str] = set()
    for n in manifest.nodes:
        if not isinstance(n, FeatureNode) or not feature_node_field_types_ok(n):
            raise ValueError(f"feature node has invalid field types: {n!r}")
        if n.feature_id in seen:
            raise ValueError(f"duplicate feature_id: {n.feature_id!r}")
        seen.add(n.feature_id)
        invariant_errors = feature_node_invariant_errors(
            kind=n.kind,
            op=n.op,
            parents=n.parents,
            scope=n.scope,
            universe_id=n.universe_id,
            window=n.window,
        )
        if invariant_errors:
            raise ValueError(
                f"feature {n.feature_id!r}: {invariant_errors[0]}"
            )
    nodes = {n.feature_id: n.model_dump(by_alias=True) for n in manifest.nodes}
    parents: dict[str, list[str]] = {}
    children: dict[str, list[str]] = {nid: [] for nid in nodes}
    for nid, node in nodes.items():
        ps = list(node.get("parents") or [])
        for p in ps:
            if p not in nodes:
                raise ValueError(f"feature {nid!r} references unknown parent {p!r}")
        parents[nid] = ps
        for p in ps:
            children[p].append(nid)

    # Kahn topological sort; a leftover set means a cycle (fail closed).
    indegree = {nid: len(ps) for nid, ps in parents.items()}
    queue: deque[str] = deque(sorted(n for n, d in indegree.items() if d == 0))
    topo: list[str] = []
    while queue:
        current = queue.popleft()
        topo.append(current)
        for child in sorted(children[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    if len(topo) != len(nodes):
        cyclic = sorted(set(nodes) - set(topo))
        raise ValueError(f"feature DAG contains a cycle involving {cyclic}")
    return FeatureGraph(nodes=nodes, parents=parents, children=children, topo_order=topo)


__all__ = ["FeatureGraph", "build_feature_graph"]
