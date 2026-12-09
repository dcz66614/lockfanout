import unittest
from itertools import combinations, count
from pathlib import Path
from unittest.mock import patch

from lockfanout.conflict_graph import build_conflict_graph
from lockfanout.discovery import discover_workspace
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.pyproject_reader import read_pyproject
from lockfanout.report_model import (
    ConflictDeclaration,
    CountStatus,
    ScenarioCount,
    Selector,
    SelectorKind,
)
from lockfanout.scenario_count import count_scenarios


def make_graph(vertex_count, edges=()):
    vertices = tuple(
        Selector("demo", SelectorKind.EXTRA, str(i), "demo") for i in range(vertex_count)
    )
    groups = [(vertex,) for vertex in vertices]
    groups.extend((vertices[left], vertices[right]) for left, right in edges)
    declarations = [
        ConflictDeclaration("pyproject.toml", "demo", i, group)
        for i, group in enumerate(groups)
    ]
    graph, _ = build_conflict_graph(declarations)
    return graph


def brute_force_independent_sets(graph):
    vertices = range(len(graph.vertices))
    assert len(vertices) <= 18
    return sum(
        1
        for size in range(len(vertices) + 1)
        for subset in combinations(vertices, size)
        if all(left not in subset or right not in subset for left, right in graph.unique_edges)
    )


class ScenarioCountTest(unittest.TestCase):
    def test_empty_graph(self):
        result = count_scenarios(make_graph(0))
        self.assertEqual(result, ScenarioCount("1", "1", CountStatus.EXACT, 0))

    def test_single_isolated_vertex(self):
        result = count_scenarios(make_graph(1))
        self.assertEqual(result, ScenarioCount("2", "2", CountStatus.EXACT, 2))

    def test_single_edge_fixture_a(self):
        result = count_scenarios(make_graph(2, [(0, 1)]))
        self.assertEqual(result, ScenarioCount("4", "3", CountStatus.EXACT, 3))

    def test_two_disjoint_edges_fixture_b(self):
        graph = make_graph(4, [(0, 1), (2, 3)])
        result = count_scenarios(graph, max_states_per_component=3)
        self.assertEqual(result, ScenarioCount("16", "9", CountStatus.EXACT, 6))

    def test_path_graph(self):
        result = count_scenarios(make_graph(5, [(i, i + 1) for i in range(4)]))
        self.assertEqual(result, ScenarioCount("32", "13", CountStatus.EXACT, 6))

    def test_complete_graph_k4(self):
        result = count_scenarios(make_graph(4, combinations(range(4), 2)))
        self.assertEqual(result, ScenarioCount("16", "5", CountStatus.EXACT, 5))

    def test_two_different_components_multiply(self):
        # The components interleave in index order: an edge and a four-vertex path.
        graph = make_graph(6, [(1, 3), (0, 2), (2, 4), (4, 5)])
        result = count_scenarios(graph)
        self.assertEqual(result, ScenarioCount("64", "24", CountStatus.EXACT, 8))

    def test_tiny_budget_stops_and_includes_states_from_prior_components(self):
        cycle = [(i, i + 1) for i in range(2, 7)] + [(7, 2)]
        graph = make_graph(8, [(0, 1), *cycle])
        expected = ScenarioCount("256", None, CountStatus.COUNT_LIMIT_REACHED, 8)
        for _ in range(2):
            self.assertEqual(count_scenarios(graph, max_states_per_component=5), expected)

    def test_requested_budget_is_clamped_to_the_hard_cap(self):
        graph = make_graph(4, combinations(range(4), 2))
        with patch("lockfanout.scenario_count._MAX_STATES_PER_COMPONENT", 3):
            result = count_scenarios(graph, max_states_per_component=200_000)
        self.assertEqual(result, ScenarioCount("16", None, CountStatus.COUNT_LIMIT_REACHED, 3))

    def test_zero_time_limit_preserves_raw_count(self):
        result = count_scenarios(make_graph(20), time_limit_seconds=0)
        self.assertEqual(result, ScenarioCount("1048576", None, CountStatus.COUNT_LIMIT_REACHED, 0))

    def test_time_limit_is_shared_across_components(self):
        graph = make_graph(4, [(0, 1), (2, 3)])
        with patch("lockfanout.scenario_count.monotonic", side_effect=count()):
            result = count_scenarios(graph, time_limit_seconds=15)
        self.assertEqual(result.status, CountStatus.COUNT_LIMIT_REACHED)
        self.assertEqual(result.raw_candidate_subsets, "16")
        self.assertIsNone(result.valid_activation_sets)
        self.assertLess(3, result.states_visited)
        self.assertLess(result.states_visited, 6)

    def test_twenty_isolates_produce_decimal_strings(self):
        result = count_scenarios(make_graph(20))
        self.assertEqual(result, ScenarioCount("1048576", "1048576", CountStatus.EXACT, 40))

    def test_counts_can_exceed_pythons_default_integer_string_limit(self):
        vertex_count = 15_000
        result = count_scenarios(make_graph(vertex_count))
        self.assertEqual(result.status, CountStatus.EXACT)
        self.assertEqual(result.raw_candidate_subsets, result.valid_activation_sets)
        self.assertEqual(len(result.raw_candidate_subsets), 4516)
        self.assertEqual(int(result.raw_candidate_subsets[-12:]), pow(2, vertex_count, 10**12))

    def test_matches_brute_force_on_all_graphs_up_to_five_vertices(self):
        for vertex_count in range(6):
            possible_edges = tuple(combinations(range(vertex_count), 2))
            for edge_count in range(len(possible_edges) + 1):
                for edges in combinations(possible_edges, edge_count):
                    with self.subTest(vertex_count=vertex_count, edges=edges):
                        graph = make_graph(vertex_count, edges)
                        result = count_scenarios(graph)
                        self.assertEqual(result.status, CountStatus.EXACT)
                        self.assertEqual(
                            result.valid_activation_sets, str(brute_force_independent_sets(graph)),
                        )

    def test_deep_component_is_counted_within_budget(self):
        vertex_count = 1_500
        graph = make_graph(vertex_count, [(i, i + 1) for i in range(vertex_count - 1)])
        previous, expected = 1, 2
        for _ in range(vertex_count - 1):
            previous, expected = expected, previous + expected
        result = count_scenarios(graph)
        self.assertEqual(
            result, ScenarioCount(str(2**vertex_count), str(expected), CountStatus.EXACT, 1501),
        )

    def test_wf01_end_to_end(self):
        fixture = Path(__file__).resolve().parent / "fixtures" / "WF01"
        declarations = []
        for member in discover_workspace(fixture):
            project_path = fixture / member.relative_path / "pyproject.toml"
            _, conflicts = read_pyproject(
                project_path, source_file=project_path.relative_to(fixture).as_posix(),
            )
            declarations.extend(conflicts)
        declarations.extend(read_lockfile(fixture / "uv.lock").conflicts)
        graph, _ = build_conflict_graph(declarations)
        self.assertEqual(len(graph.vertices), 2)
        self.assertEqual(len(graph.unique_edges), 1)
        self.assertEqual(count_scenarios(graph), ScenarioCount("4", "3", CountStatus.EXACT, 3))
