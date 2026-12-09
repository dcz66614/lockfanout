import unittest
from pathlib import Path

from lockfanout.conflict_graph import build_conflict_graph, graph_stats
from lockfanout.discovery import discover_workspace
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.pyproject_reader import InputError, read_pyproject
from lockfanout.report_model import ConflictDeclaration, ConflictGraph, Selector, SelectorKind
from lockfanout.selectors import normalize_selector, selector_key


def extra(value):
    return Selector("demo", SelectorKind.EXTRA, value, "demo")


def declaration(*selectors, source_file="pyproject.toml", source_member="demo", group_index=0):
    return ConflictDeclaration(source_file, source_member, group_index, selectors)


class ConflictGraphTest(unittest.TestCase):
    def test_three_selectors_create_a_clique(self):
        selectors = (extra("a"), extra("b"), extra("c"))
        graph, _ = build_conflict_graph([declaration(*selectors)])

        self.assertEqual(graph.vertices, selectors)
        self.assertEqual(graph.unique_edges, ((0, 1), (0, 2), (1, 2)))
        self.assertEqual(graph.components, ((0, 1, 2),))

    def test_duplicate_edge_keeps_every_declaration(self):
        a, b = extra("a"), extra("b")
        graph, warnings = build_conflict_graph([
            declaration(a, a, b, source_file="packages/demo/pyproject.toml"),
            declaration(a, b, group_index=1),
            declaration(b, a, source_file="uv.lock", source_member=None, group_index=2),
        ])

        self.assertEqual(graph.unique_edges, ((0, 1),))
        self.assertEqual([
            (origin.source_file, origin.source_member, origin.group_index, origin.source_kind)
            for origin in graph.edge_provenance[(0, 1)]
        ], [
            ("packages/demo/pyproject.toml", "demo", 0, "pyproject"),
            ("pyproject.toml", "demo", 1, "pyproject"),
            ("uv.lock", None, 2, "lockfile"),
        ])
        self.assertEqual(warnings, [])

    def test_same_selector_from_both_sources_is_one_vertex(self):
        project_selector = extra("a")
        lock_selector = Selector("DEMO", SelectorKind.EXTRA, "a", None)
        graph, warnings = build_conflict_graph([
            declaration(project_selector),
            declaration(lock_selector, source_file="uv.lock", source_member=None),
        ])

        self.assertEqual(graph.vertices, (project_selector,))
        self.assertEqual(warnings, [])

    def test_single_selector_is_an_isolated_vertex(self):
        graph, _ = build_conflict_graph([declaration(extra("a"))])

        self.assertEqual(graph, ConflictGraph((extra("a"),), (), {}, ((0,),)))
        self.assertEqual(graph_stats(graph), {
            "vertex_count": 1, "unique_edge_count": 0, "component_count": 1,
        })

    def test_empty_graph(self):
        graph, warnings = build_conflict_graph([])

        self.assertEqual(graph, ConflictGraph((), (), {}, ()))
        self.assertEqual(warnings, [])
        self.assertEqual(graph_stats(graph), {
            "vertex_count": 0, "unique_edge_count": 0, "component_count": 0,
        })

    def test_components_are_sorted_and_include_isolates(self):
        a, b, c, d, e, f = map(extra, "abcdef")
        graph, _ = build_conflict_graph([
            declaration(a), declaration(b), declaration(c),
            declaration(e, b), declaration(d, a), declaration(f, d),
        ])

        self.assertEqual(graph.vertices, (a, b, c, e, d, f))
        self.assertEqual(graph.components, ((0, 4, 5), (1, 3), (2,)))

    def test_mismatch_warns_and_keeps_both_sources(self):
        a, b, c = map(extra, "abc")
        graph, warnings = build_conflict_graph([
            declaration(a, b),
            declaration(b, c, source_file="uv.lock"),
        ])

        self.assertEqual(graph.vertices, (a, b, c))
        self.assertEqual(graph.unique_edges, ((0, 1), (1, 2)))
        self.assertEqual(warnings, [
            "Conflict groups differ between pyproject.toml and uv.lock "
            "(1 pyproject-only, 1 lockfile-only).",
        ])

    def test_group_comparison_detects_differences_with_the_same_edges(self):
        a, b, c = map(extra, "abc")
        graph, warnings = build_conflict_graph([
            declaration(a, b, c),
            declaration(a, b, source_file="uv.lock"),
            declaration(a, c, source_file="uv.lock", group_index=1),
            declaration(b, c, source_file="uv.lock", group_index=2),
        ])

        self.assertEqual(graph.unique_edges, ((0, 1), (0, 2), (1, 2)))
        self.assertEqual(warnings, [
            "Conflict groups differ between pyproject.toml and uv.lock "
            "(1 pyproject-only, 3 lockfile-only).",
        ])

    def test_selector_identity_uses_package_kind_and_value(self):
        known = {"Demo._Pkg"}
        package = normalize_selector({"package": "DEMO-PKG"}, "owner", known)
        named_package = Selector("Demo.Pkg", SelectorKind.PACKAGE, "demo-pkg", None)
        extra_selector = normalize_selector({"extra": "demo-pkg"}, "DEMO_PKG", known)
        same_extra = normalize_selector(
            {"package": "Demo..Pkg", "extra": "demo-pkg"}, "owner", known,
        )
        self.assertEqual(selector_key(package), ("demo-pkg", SelectorKind.PACKAGE, None))
        self.assertEqual(
            selector_key(named_package), ("demo-pkg", SelectorKind.PACKAGE, "demo-pkg"),
        )
        self.assertEqual(selector_key(extra_selector), selector_key(same_extra))
        self.assertEqual(extra_selector.owner_member, "demo-pkg")

        graph, _ = build_conflict_graph([
            declaration(package, named_package, extra_selector, same_extra),
        ])
        self.assertEqual(len(graph.vertices), 3)
        self.assertEqual(graph.vertices[1].package_name, "demo-pkg")
        self.assertEqual(graph.unique_edges, ((0, 1), (0, 2), (1, 2)))

    def test_normalization_rejects_an_unknown_explicit_package(self):
        with self.assertRaisesRegex(InputError, "unknown workspace package 'unknown-pkg'"):
            normalize_selector({"package": "Unknown_Pkg", "group": "test"}, "demo", {"demo"})

    def test_wf01_merges_both_readers(self):
        fixture = Path(__file__).resolve().parent / "fixtures" / "WF01"
        declarations = []
        for member in discover_workspace(fixture):
            path = fixture / member.relative_path / "pyproject.toml"
            _, conflicts = read_pyproject(path, source_file=path.relative_to(fixture).as_posix())
            declarations.extend(conflicts)
        declarations.extend(read_lockfile(fixture / "uv.lock").conflicts)

        graph, warnings = build_conflict_graph(declarations)

        self.assertEqual(graph_stats(graph), {
            "vertex_count": 2, "unique_edge_count": 1, "component_count": 1,
        })
        self.assertEqual([selector_key(vertex) for vertex in graph.vertices], [
            ("wf01-member", SelectorKind.EXTRA, "cpu"),
            ("wf01-member", SelectorKind.EXTRA, "cuda"),
        ])
        self.assertEqual(graph.unique_edges, ((0, 1),))
        self.assertEqual([origin.source_kind for origin in graph.edge_provenance[(0, 1)]], [
            "pyproject", "lockfile",
        ])
        self.assertEqual(warnings, [])
