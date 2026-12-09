"""Merge conflict declarations into an undirected simple graph."""

from dataclasses import dataclass, replace
from itertools import combinations
from typing import Literal

from .report_model import ConflictDeclaration, ConflictGraph, Selector
from .selectors import selector_key


@dataclass(frozen=True)
class ConflictProvenance(ConflictDeclaration):
    """An edge's source declaration with its reader's source kind."""

    source_kind: Literal["pyproject", "lockfile"]


def _connected_components(
    vertex_count: int, edges: tuple[tuple[int, int], ...]
) -> tuple[tuple[int, ...], ...]:
    neighbors: list[list[int]] = [[] for _ in range(vertex_count)]
    for left, right in edges:
        neighbors[left].append(right)
        neighbors[right].append(left)

    components = []
    visited = set()
    for start in range(vertex_count):
        if start in visited:
            continue
        visited.add(start)
        pending = [start]
        component = []
        while pending:
            vertex = pending.pop()
            component.append(vertex)
            for neighbor in neighbors[vertex]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    pending.append(neighbor)
        components.append(tuple(sorted(component)))
    return tuple(components)


def build_conflict_graph(
    declarations: list[ConflictDeclaration],
) -> tuple[ConflictGraph, list[str]]:
    """Return (graph, warnings) for declarations from both frozen readers.

    Source paths named uv.lock identify lockfile declarations. Other source
    paths identify pyproject declarations. Vertices follow first appearance,
    edges follow index order, and provenance follows declaration order.
    """
    vertex_indices = {}
    vertices: list[Selector] = []
    provenance: dict[tuple[int, int], list[ConflictProvenance]] = {}
    group_sets: dict[str, set[frozenset[int]]] = {"pyproject": set(), "lockfile": set()}

    for declaration in declarations:
        filename = declaration.source_file.replace("\\", "/").rsplit("/", 1)[-1]
        source_kind = "lockfile" if filename == "uv.lock" else "pyproject"
        group = set()
        for selector in declaration.selectors:
            key = selector_key(selector)
            if key not in vertex_indices:
                vertex_indices[key] = len(vertices)
                vertices.append(replace(selector, package_name=key[0]))
            group.add(vertex_indices[key])
        group_sets[source_kind].add(frozenset(group))

        origin = ConflictProvenance(
            declaration.source_file,
            declaration.source_member,
            declaration.group_index,
            declaration.selectors,
            source_kind,
        )
        for left, right in combinations(sorted(group), 2):
            provenance.setdefault((left, right), []).append(origin)

    edges = tuple(sorted(provenance))
    graph = ConflictGraph(
        vertices=tuple(vertices),
        unique_edges=edges,
        edge_provenance={edge: tuple(provenance[edge]) for edge in edges},
        components=_connected_components(len(vertices), edges),
    )

    warnings = []
    project_groups = group_sets["pyproject"]
    lockfile_groups = group_sets["lockfile"]
    if project_groups != lockfile_groups:
        warnings.append(
            "Conflict groups differ between pyproject.toml and uv.lock "
            f"({len(project_groups - lockfile_groups)} pyproject-only, "
            f"{len(lockfile_groups - project_groups)} lockfile-only)."
        )
    return graph, warnings


def graph_stats(graph: ConflictGraph) -> dict[str, int]:
    """Return the graph counts used by reporting."""
    return {
        "vertex_count": len(graph.vertices),
        "unique_edge_count": len(graph.unique_edges),
        "component_count": len(graph.components),
    }
