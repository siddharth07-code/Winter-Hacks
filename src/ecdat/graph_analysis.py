from __future__ import annotations

import heapq
from collections import defaultdict
from collections.abc import Iterable

import networkx as nx

from .graph_models import (
    EdgeKind,
    GraphEdge,
    GraphNode,
    ImpactReport,
    MigrationStep,
    NodeKind,
    Resolution,
    StrongComponent,
    stable_id,
)


class GraphAnalysis:
    def __init__(self, graph: nx.MultiDiGraph) -> None:
        self.nodes: dict[str, GraphNode] = {
            node_id: attrs["node"] for node_id, attrs in graph.nodes(data=True)
        }
        self.modules = {
            node_id for node_id, node in self.nodes.items() if node.type == NodeKind.MODULE
        }
        self.imports = nx.DiGraph()
        self.imports.add_nodes_from(
            node_id
            for node_id, node in self.nodes.items()
            if node.type in {NodeKind.MODULE, NodeKind.LIBRARY, NodeKind.UNRESOLVED}
        )
        self.confirmed = nx.DiGraph()
        self.confirmed.add_nodes_from(self.imports)
        self.ownership = nx.DiGraph()
        self.ownership.add_nodes_from(self.nodes)
        self.module_files: dict[str, set[str]] = defaultdict(set)
        self.file_modules: dict[str, set[str]] = defaultdict(set)
        self.import_files: dict[str, set[str]] = defaultdict(set)
        self.unresolved: dict[str, set[str]] = defaultdict(set)
        self.inferred_sources: set[str] = set()
        self.import_edges: list[GraphEdge] = []
        self._files_by_path = {
            node.data.path: node_id
            for node_id, node in self.nodes.items()
            if node.type == NodeKind.FILE
        }
        for _, _, attrs in graph.edges(data=True):
            edge: GraphEdge = attrs["edge"]
            if edge.type == EdgeKind.IMPORTS:
                self.import_files[edge.target].add(self._files_by_path[edge.data.evidence.path])
            if edge.type == EdgeKind.DEFINED_IN:
                self.module_files[edge.source].add(edge.target)
                self.file_modules[edge.target].add(edge.source)
            elif edge.type != EdgeKind.IMPORTS:
                self.ownership.add_edge(edge.source, edge.target)
            elif edge.data.resolution == Resolution.UNRESOLVED:
                self.unresolved[edge.source].add(edge.target)
            else:
                self.imports.add_edge(edge.source, edge.target)
                self.import_edges.append(edge)
                if edge.data.resolution == Resolution.CONFIRMED:
                    self.confirmed.add_edge(edge.source, edge.target)
                else:
                    self.inferred_sources.add(edge.source)

    def _subject(self, selector: str) -> str:
        if selector in self.nodes:
            return selector
        if selector in self._files_by_path:
            return self._files_by_path[selector]
        raise ValueError("impact subject must be a graph node ID or an indexed relative file path")

    def source_modules(self, path: str) -> tuple[str, ...]:
        file = self._files_by_path.get(path)
        return tuple(sorted(self.file_modules.get(file, ()))) if file else ()

    def impact(self, selector: str) -> ImpactReport:
        subject = self._subject(selector)
        kind = self.nodes[subject].type
        if kind == NodeKind.MODULE:
            files = self.module_files[subject]
            seed_modules = {subject}
            imports_roots = seed_modules
        elif kind in {NodeKind.LIBRARY, NodeKind.UNRESOLVED}:
            files = self.import_files[subject]
            seed_modules = set()
            imports_roots = {subject}
        else:
            files = {
                node
                for node in nx.ancestors(self.ownership, subject) | {subject}
                if self.nodes[node].type == NodeKind.FILE
            }
            seed_modules = {module for file in files for module in self.file_modules[file]}
            imports_roots = seed_modules
        direct_dependencies, dependencies = _neighbors(self.imports, imports_roots)
        direct_dependents, dependents = _neighbors(self.imports.reverse(copy=False), imports_roots)
        _, confirmed = _neighbors(self.confirmed.reverse(copy=False), imports_roots)
        unresolved = {
            target for source in imports_roots | dependencies for target in self.unresolved[source]
        }
        references = (
            {source for source, targets in self.unresolved.items() if subject in targets}
            if kind == NodeKind.UNRESOLVED
            else set()
        )
        return ImpactReport(
            subject,
            tuple(sorted(files)),
            tuple(sorted(seed_modules)),
            tuple(sorted(direct_dependencies)),
            tuple(sorted(dependencies - direct_dependencies)),
            tuple(sorted(direct_dependents)),
            tuple(sorted(dependents - direct_dependents)),
            tuple(sorted(seed_modules | (dependents & self.modules))),
            tuple(sorted(confirmed & self.modules)),
            tuple(sorted(unresolved)),
            tuple(sorted(references)),
        )

    def migration(
        self, scores: dict[str, int]
    ) -> tuple[tuple[StrongComponent, ...], tuple[MigrationStep, ...]]:
        internal = self.imports.subgraph(self.modules)
        groups = sorted(
            tuple(sorted(group)) for group in nx.strongly_connected_components(internal)
        )
        condensed = nx.condensation(internal, scc=groups)
        component_for = condensed.graph["mapping"]
        cycle_edges: dict[int, list[str]] = defaultdict(list)
        for edge in self.import_edges:
            group = component_for.get(edge.source)
            if group is not None and group == component_for.get(edge.target):
                cycle_edges[group].append(edge.id)
        components = tuple(
            StrongComponent(
                stable_id("scc", *group),
                group,
                bool(cycle_edges[index]),
                tuple(sorted(cycle_edges[index])),
            )
            for index, group in enumerate(groups)
        )
        outgoing = dict(condensed.out_degree())
        group_scores = {
            i: max((scores[module] for module in group if module in scores), default=None)
            for i, group in enumerate(groups)
        }
        ready: list[tuple[int, tuple[str, ...], int]] = []

        def push(component: int) -> None:
            score = group_scores[component]
            names = tuple(sorted(self.nodes[module].data.label for module in groups[component]))
            heapq.heappush(ready, (-(score if score is not None else -1), names, component))

        for index, degree in outgoing.items():
            if degree == 0:
                push(index)
        steps = []
        tied: set[int] = set()
        while ready:
            rank, _, index = heapq.heappop(ready)
            if ready and ready[0][0] == rank:
                tied.update((index, ready[0][2]))
            component = components[index]
            reasons = []
            if component.cyclic:
                reasons.append(
                    "Dependency cycle requires joint review; no internal order is implied."
                )
            if index in tied:
                reasons.append("Equally ranked ready components have no required relative order.")
            if any(module in self.inferred_sources for module in component.modules):
                reasons.append("One or more import relationships are inferred.")
            if any(self.unresolved[module] for module in component.modules):
                reasons.append("Unresolved imports may hide additional constraints.")
            if any(
                len(self.file_modules[file]) > 1
                for module in component.modules
                if module in scores
                for file in self.module_files[module]
            ):
                reasons.append("A source file defines multiple modules; confirm finding ownership.")
            steps.append(
                MigrationStep(
                    component.id,
                    component.modules,
                    group_scores[index],
                    tuple(sorted(components[item].id for item in condensed.successors(index))),
                    bool(reasons),
                    tuple(reasons),
                )
            )
            for dependent in condensed.predecessors(index):
                outgoing[dependent] -= 1
                if outgoing[dependent] == 0:
                    push(dependent)
        return components, tuple(steps)


def _reachable(graph: nx.DiGraph, roots: Iterable[str]) -> set[str]:
    visited = set(roots)
    pending = list(visited)
    while pending:
        for node in graph.successors(pending.pop()):
            if node not in visited:
                visited.add(node)
                pending.append(node)
    return visited


def _neighbors(graph: nx.DiGraph, roots: set[str]) -> tuple[set[str], set[str]]:
    direct = {target for root in roots for target in graph.successors(root)}
    return direct - roots, _reachable(graph, roots) - roots
