"""Contraction Hierarchies preprocessing and point-to-point routing."""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from math import inf
from typing import TYPE_CHECKING
from time import perf_counter

from road_network import RoadNetwork

if TYPE_CHECKING:
    from graph_services import Counters


@dataclass(frozen=True)
class _CHEdge:
    """A directed CH edge; child edges retain the route represented by a shortcut."""

    source: int
    target: int
    weight: int
    middle_node: int | None = None
    left: _CHEdge | None = None
    right: _CHEdge | None = None


class ContractionHierarchy:
    """Preprocess a road network for repeated shortest-path queries."""

    def __init__(self, network: RoadNetwork) -> None:
        self.network = network
        self.contracted_graph: dict[int, dict[int, _CHEdge]] = {
            node_id: {} for node_id in network.nodes
        }
        self.rank: dict[int, int] = {}
        self.node_order: list[int] = []
        self.forward_upward: dict[int, dict[int, _CHEdge]] = {
            node_id: {} for node_id in network.nodes
        }
        # Edges are reversed here so a search from the target follows incoming
        # original-graph edges while still using ordinary outgoing adjacency.
        self.backward_upward: dict[int, dict[int, _CHEdge]] = {
            node_id: {} for node_id in network.nodes
        }
        # New: downward graph for backward search from target
        # Contains shortcuts where rank[source] > rank[target], stored in natural
        # direction (source -> target, going from higher rank to lower rank)
        self.downward_graph: dict[int, dict[int, _CHEdge]] = {
            node_id: {} for node_id in network.nodes
        }
        self.shortcuts_added = 0
        self.is_preprocessed = False
        self._contracted: set[int] = set()

    def _build_contracted_graph(self, counter: Counters | None = None) -> None:
        """Load original directed arcs and their effective travel-time weights."""
        if counter is not None:
            counter.progress("CH: initializing the graph used for contraction.")
        self.contracted_graph = {node_id: {} for node_id in self.network.nodes}

        arc_count = 0
        for source, arcs in self.network.adjacency().items():
            for arc in arcs:
                if counter is not None:
                    counter.check_timeout()
                edge = _CHEdge(source, arc.target, arc.weight)
                old = self.contracted_graph[source].get(arc.target)
                if old is None or edge.weight < old.weight:
                    self.contracted_graph[source][arc.target] = edge
                arc_count += 1
        if counter is not None:
            counter.progress(f"CH: loaded {arc_count} directed arcs into the contraction graph.")

    def preprocess(self, counter: Counters | None = None) -> None:
        """Build the node hierarchy, shortcuts, and upward query graphs."""
        start_time = perf_counter()
        if counter is not None:
            counter.progress(f"CH: preprocessing started for {len(self.network.nodes)} nodes.")

        self._build_contracted_graph(counter=counter)
        self.rank.clear()
        self._contracted.clear()
        self.shortcuts_added = 0
        if counter is not None:
            counter.progress("CH: calculating node contraction order.")
        self.node_order = self.order_nodes(counter=counter)
        if counter is not None:
            counter.progress(f"CH: contraction order contains {len(self.node_order)} nodes.")

        for rank, node_id in enumerate(self.node_order):
            if counter is not None:
                counter.progress(f"CH: contracting node {rank + 1}/{len(self.node_order)} (node {node_id}).")   
    
            self._contract_node(node_id, rank, counter=counter)
        
            if counter is not None and (rank + 1) % 1000 == 0:
                counter.progress(f"CH: contracted {rank + 1}/{len(self.node_order)} nodes.")

        if counter is not None:
            counter.progress("CH: building upward and downward query graphs.")
        self._build_upward_graphs()
        self.is_preprocessed = True
        
        if counter is not None:
            counter.preprocessing_time += (perf_counter() - start_time)
            counter.original_edges = sum(map(len, self.network.adjacency().values()))
            counter.ch_shortcuts = self.shortcuts_added
            counter.ch_edges = sum(map(len, self.contracted_graph.values()))
            counter.ch_query_edges = (
                sum(map(len, self.forward_upward.values()))
                + sum(map(len, self.downward_graph.values()))
            )
            counter.progress(
                f"CH: preprocessing finished; {self.shortcuts_added} shortcuts, "
                f"{counter.ch_query_edges} query-graph edges."
            )

    def order_nodes(self, counter: Counters | None = None) -> list[int]:
        """Sort nodes by outgoing degree minus incoming degree in the road graph."""
        adjacency = self.network.adjacency()
        out_degree = {node: len(adjacency[node]) for node in self.network.nodes}
        in_degree = {node: 0 for node in self.network.nodes}
        for arcs in adjacency.values():
            for arc in arcs:
                in_degree[arc.target] += 1
        return sorted(
            self.network.nodes,
            key=lambda node: (out_degree[node] - in_degree[node], node),
        )

    def _edge_difference(self, node_id: int, counter: Counters | None = None) -> int:
        """Count required shortcuts minus incident active edges for a node."""
        incoming = [
            edge for source in self.contracted_graph
            if source not in self._contracted and source != node_id
            for target, edge in self.contracted_graph[source].items()
            if target == node_id
        ]
        outgoing = [
            edge for target, edge in self.contracted_graph[node_id].items()
            if target not in self._contracted and target != node_id
        ]
        shortcuts = 0
        for left in incoming:
            for right in outgoing:
                if left.source == right.target:
                    continue
                candidate = left.weight + right.weight
                if self._witness_search(
                    left.source, right.target, node_id, candidate
                ) > candidate:
                    shortcuts += 1
        return shortcuts - len(incoming) - len(outgoing)

    def _contract_node(
        self, node_id: int, rank: int, counter: Counters | None = None
    ) -> None:
        """Find required shortcuts through one node, then mark it contracted."""
        incoming = [
            edge for source in self.contracted_graph
            if source not in self._contracted and source != node_id
            for target, edge in self.contracted_graph[source].items()
            if target == node_id
        ]
        outgoing = [
            edge for target, edge in self.contracted_graph[node_id].items()
            if target not in self._contracted and target != node_id
        ]
        for left in incoming:
            for right in outgoing:
                if left.source == right.target:
                    continue
                candidate = left.weight + right.weight
                if self._witness_search(left.source, right.target, node_id, candidate) > candidate:
                    if self._add_shortcut(
                        left.source, right.target, candidate, node_id, left, right
                    ):
                        self.shortcuts_added += 1
        self.rank[node_id] = rank
        self._contracted.add(node_id)

    def _witness_search(
        self,
        source: int,
        target: int,
        avoided_node: int,
        max_distance: float,
        counter: Counters | None = None,
    ) -> float:
        """Find shortest uncontracted path avoiding a node, stopping above the candidate cost."""
        if source == avoided_node or target == avoided_node:
            return inf
        distances = {source: 0}
        heap = [(0, source)]
        if counter is not None:
            counter.pq_ops += 1
            
        settled: set[int] = set()
        while heap:
            if counter is not None:
                counter.check_timeout()
                
            distance, node = heapq.heappop(heap)
            if counter is not None:
                counter.pq_ops += 1
                
            if node in settled or distance != distances.get(node):
                continue
            # Since heap keys are ordered, no remaining route can be a witness
            # once its cheapest unsettled prefix already exceeds the candidate.
            if distance > max_distance:
                break
            if node == target:
                return distance
                
            settled.add(node)
            if counter is not None:
                counter.nodes_settled += 1
                
            for neighbor, edge in self.contracted_graph[node].items():
                if counter is not None:
                    counter.check_timeout()
                    counter.relaxations += 1
                    
                if neighbor == avoided_node or neighbor in self._contracted or neighbor in settled:
                    continue
                new_distance = distance + edge.weight
                if new_distance <= max_distance and new_distance < distances.get(neighbor, inf):
                    distances[neighbor] = new_distance
                    heapq.heappush(heap, (new_distance, neighbor))
                    if counter is not None:
                        counter.pq_ops += 1
        return inf

    def _add_shortcut(
        self, source: int, target: int, weight: int, middle_node: int,
        left: _CHEdge, right: _CHEdge,
    ) -> bool:
        """Store a cheaper shortcut and return whether the graph was updated."""
        old = self.contracted_graph[source].get(target)
        if old is not None and old.weight <= weight:
            return False
        self.contracted_graph[source][target] = _CHEdge(
            source, target, weight, middle_node, left, right
        )
        return True

    def _build_upward_graphs(self) -> None:
        """Split contracted edges into upward and downward query graphs."""
        self.forward_upward = {node: {} for node in self.network.nodes}
        self.backward_upward = {node: {} for node in self.network.nodes}
        self.downward_graph = {node: {} for node in self.network.nodes}
        for source, edges in self.contracted_graph.items():
            for target, edge in edges.items():
                if self.rank[source] < self.rank[target]:
                    self.forward_upward[source][target] = edge
                elif self.rank[source] > self.rank[target]:
                    self.downward_graph[source][target] = edge
                    # Retain the legacy reversed adjacency for callers that use it.
                    self.backward_upward[target][source] = _CHEdge(
                        target, source, edge.weight, edge.middle_node, edge.left, edge.right
                    )

    def _upward_search(
        self,
        source: int,
        adjacency: dict[int, dict[int, _CHEdge]],
        counter: Counters | None = None,
    ) -> tuple[dict[int, float], dict[int, _CHEdge]]:
        """Run Dijkstra on an upward query graph and retain predecessor edges."""
        distances = {node: inf for node in adjacency}
        parent: dict[int, _CHEdge] = {}
        distances[source] = 0
        heap = [(0, source)]
        if counter is not None:
            counter.pq_ops += 1
            
        while heap:
            if counter is not None:
                counter.check_timeout()
                
            distance, node = heapq.heappop(heap)
            if counter is not None:
                counter.pq_ops += 1
                
            if distance != distances[node]:
                continue
                
            if counter is not None:
                counter.nodes_settled += 1
                
            for target, edge in adjacency[node].items():
                if counter is not None:
                    counter.check_timeout()
                    counter.relaxations += 1
                    
                candidate = distance + edge.weight
                if candidate < distances[target]:
                    distances[target] = candidate
                    parent[target] = edge
                    heapq.heappush(heap, (candidate, target))
                    if counter is not None:
                        counter.pq_ops += 1
        return distances, parent

    def shortest_path(
        self, source: int, target: int, counter: Counters | None = None
    ) -> tuple[float, list[int] | None]:
        """Return shortest distance and node path, or (inf, None) if unreachable."""
        start_time = perf_counter()
        if counter is not None:
            counter.progress(f"CH: query started from {source} to {target}.")
        
        if source not in self.network.nodes or target not in self.network.nodes:
            raise ValueError("Illegal node entered")
        if not self.is_preprocessed:
            self.preprocess(counter=counter)
            
        if source == target:
            if counter is not None:
                counter.query_time += (perf_counter() - start_time)
            return 0, [source]
            
        if counter is not None:
            counter.progress("CH: searching upward from the source.")
        forward_dist, forward_parent = self._upward_search(
            source, self.forward_upward, counter
        )
        # Backward search from target follows incoming downward edges. Build the
        # reverse adjacency while preserving each edge's original orientation.
        reverse_downward = {node: {} for node in self.network.nodes}
        for edge_source, edges in self.downward_graph.items():
            for edge_target, edge in edges.items():
                reverse_downward[edge_target][edge_source] = _CHEdge(
                    edge_target, edge_source, edge.weight,
                    edge.middle_node, edge.left, edge.right,
                )
        if counter is not None:
            counter.progress("CH: searching upward from the target on reversed downward edges.")
        backward_dist, backward_parent = self._upward_search(
            target, reverse_downward, counter
        )
        meeting = min(
            self.network.nodes,
            key=lambda node: (forward_dist[node] + backward_dist[node], node),
        )
        distance = forward_dist[meeting] + backward_dist[meeting]
        
        if distance == inf:
            if counter is not None:
                counter.query_time += (perf_counter() - start_time)
            return inf, None

        left_edges: list[_CHEdge] = []
        node = meeting
        while node != source:
            edge = forward_parent[node]
            left_edges.append(edge)
            node = edge.source
        left_edges.reverse()

        # The backward search traversed reversed downward edges. Recover each
        # original CH edge, which runs from the current route node to the next.
        right_edges: list[_CHEdge] = []
        node = meeting
        while node != target:
            reverse_edge = backward_parent[node]
            original = self.downward_graph[reverse_edge.target][reverse_edge.source]
            right_edges.append(original)
            node = reverse_edge.source

        path = [source]
        for edge in left_edges + right_edges:
            part = self._unpack_edge(edge)
            path.extend(part[1:])
            
        if counter is not None:
            counter.query_time += (perf_counter() - start_time)
            counter.progress(f"CH: query finished; settled {counter.nodes_settled} nodes.")
            
        return distance, path

    def _unpack_edge(self, edge: _CHEdge) -> list[int]:
        """Expand a CH shortcut recursively into its original node sequence."""
        if edge.left is None or edge.right is None:
            return [edge.source, edge.target]
        left = self._unpack_edge(edge.left)
        right = self._unpack_edge(edge.right)
        return left + right[1:]
