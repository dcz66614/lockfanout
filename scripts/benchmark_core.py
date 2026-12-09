"""Time the production LockFanout core on the frozen P042 Day 1 graph."""

import argparse
from collections import Counter
import cProfile
from dataclasses import replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import pstats
import random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from check_t014_security import scan_html
from lockfanout.analysis import analyze_project
from lockfanout.attribution import attribute_bytes
from lockfanout.conflict_graph import build_conflict_graph
from lockfanout.discovery import discover_workspace
from lockfanout.duplication import measure_duplication
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.pyproject_reader import read_pyproject
from lockfanout.render_html import render_html
from lockfanout.report_model import CountStatus
from lockfanout.scenario_count import count_scenarios


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/performance"
MEMBERS = 80
COMPONENTS = 8
VERTICES_PER_COMPONENT = 20
EDGES_PER_COMPONENT = 40
FIRST_COMPONENT_SEED = 2000
ISOLATED_VERTEX_SEED = 2004
REPLACED_EDGE = (2, 6)
CONNECTING_EDGE = (6, 7)
P95_LIMIT_MS = 100


def write_workspace(root):
    names = [f"bench-{index:02d}" for index in range(MEMBERS)]
    member_groups = [[] for _ in names]
    lock_groups = []

    def selector(vertex):
        return f'{{ package = "{names[vertex // 2]}", extra = "choice-{vertex % 2}" }}'

    for component in range(COMPONENTS):
        seed = FIRST_COMPONENT_SEED + component
        rng = random.Random(seed)
        edges = set()
        # Use the same draws and rejection rules as the Day 1 A2 probe.
        while len(edges) < EDGES_PER_COMPONENT:
            left = rng.randrange(VERTICES_PER_COMPONENT)
            right = rng.randrange(VERTICES_PER_COMPONENT)
            if left != right:
                edges.add(tuple(sorted((left, right))))
        if seed == ISOLATED_VERTEX_SEED:
            # The probe isolates vertex 7. Vertices 2 and 6 stay connected via
            # vertex 15 after the swap, and the component keeps all 40 edges.
            edges.remove(REPLACED_EDGE)
            edges.add(CONNECTING_EDGE)
        offset = component * VERTICES_PER_COMPONENT
        for left, right in sorted(edges):
            group = f"[{selector(offset + left)}, {selector(offset + right)}]"
            member_groups[(offset + left) // 2].append(group)
            lock_groups.append(group)

    def conflict_array(groups):
        return "conflicts = [\n" + "".join(f"  {group},\n" for group in groups) + "]\n"

    for index, (name, groups) in enumerate(zip(names, member_groups, strict=True)):
        directory = root if index == 0 else root / "members" / name
        directory.mkdir(parents=True, exist_ok=True)
        document = (
            f'[project]\nname = "{name}"\nversion = "0.1.0"\n'
            '[project.optional-dependencies]\nchoice-0 = []\nchoice-1 = []\n'
            "[tool.uv]\n" + conflict_array(groups)
        )
        if index == 0:
            document += '[tool.uv.workspace]\nmembers = ["members/*"]\n'
        (directory / "pyproject.toml").write_text(document, encoding="utf-8")

    lock = "version = 1\nrevision = 1\n" + conflict_array(lock_groups)
    lock += "".join(
        f'\n[[package]]\nname = "{name}"\nversion = "0.1.0"\n' for name in names
    )
    (root / "uv.lock").write_text(lock, encoding="utf-8")


def load_workspace(root):
    members = discover_workspace(root)
    declarations = []
    for member in members:
        path = Path(member.relative_path) / "pyproject.toml"
        _, groups = read_pyproject(root / path, source_file=path.as_posix())
        declarations.extend(groups)
    lock_path = root / "uv.lock"
    lock = read_lockfile(lock_path)
    lock_groups = [replace(group, source_file="uv.lock") for group in lock.conflicts]
    return members, declarations + lock_groups, lock_path.read_bytes(), lock_groups


def analyze_core(declarations, lock_bytes, lock_groups):
    graph, warnings = build_conflict_graph(declarations)
    count = count_scenarios(graph)
    duplication = measure_duplication(lock_bytes, lock_groups)
    # Every selector belongs to a known workspace member in this workload.
    attribution = attribute_bytes(duplication)
    return graph, warnings, count, duplication, attribution


def validate_shape(members, graph):
    sizes = [len(component) for component in graph.components]
    owners = [
        Counter(graph.vertices[vertex].package_name for vertex in component)
        for component in graph.components
    ]
    component_for = {
        vertex: index
        for index, component in enumerate(graph.components)
        for vertex in component
    }
    edge_counts = Counter(component_for[left] for left, _ in graph.unique_edges)
    edges_per_component = [edge_counts[index] for index in range(len(sizes))]
    all_owners = Counter(vertex.package_name for vertex in graph.vertices)
    expected_owners = {member.normalized_name: 2 for member in members}
    if (
        len(members) != MEMBERS
        or sum(member.is_root for member in members) != 1
        or sizes != [VERTICES_PER_COMPONENT] * COMPONENTS
        or edges_per_component != [EDGES_PER_COMPONENT] * COMPONENTS
        or all_owners != expected_owners
        or any(sorted(group.values()) != [2] * 10 for group in owners)
    ):
        raise RuntimeError("Generated workspace did not match the frozen benchmark shape")
    return {
        "members": len(members),
        "root_projects": 1,
        "workspace_member_directories": len(members) - 1,
        "selectors": len(graph.vertices),
        "unique_edges": len(graph.unique_edges),
        "components": len(sizes),
        "vertices_per_component": sizes,
        "edges_per_component": edges_per_component,
        "members_per_component": [len(group) for group in owners],
        "selectors_per_member": 2,
        "component_seeds": list(range(FIRST_COMPONENT_SEED, FIRST_COMPONENT_SEED + COMPONENTS)),
        "connectivity_correction": {
            "seed": ISOLATED_VERTEX_SEED,
            "removed_edge": REPLACED_EDGE,
            "added_edge": CONNECTING_EDGE,
            "vertex_indices": "zero-based within the component",
        },
    }


def environment():
    memory = None
    if hasattr(os, "sysconf"):
        memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return {
        "python": platform.python_version(),
        "os": platform.platform(),
        "distribution": platform.freedesktop_os_release().get("PRETTY_NAME")
        if platform.system() == "Linux" else None,
        "cpu_count": os.cpu_count(),
        "affinity_cpu_count": len(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity") else None,
        "physical_memory_bytes": memory,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--members", type=int, default=MEMBERS, choices=[MEMBERS])
    parser.add_argument("--runs", type=int, default=30)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")

    timings = []
    with TemporaryDirectory(prefix="lockfanout-benchmark-") as directory:
        root = Path(directory)
        write_workspace(root)
        members, *inputs = load_workspace(root)
        for _ in range(args.runs):
            start = perf_counter_ns()
            result = analyze_core(*inputs)
            timings.append((perf_counter_ns() - start) / 1_000_000)
            graph, warnings, count, duplication, attribution = result
            if (
                warnings or count.status != CountStatus.EXACT
                or count.valid_activation_sets is None or duplication.raw_span_status != "OK"
                or attribution.total_repeated_bytes <= 0
            ):
                raise RuntimeError("Benchmark did not exercise exact counting and raw-byte attribution")
            del result, graph, warnings, count, duplication, attribution

        # Inspect shape and prepare the real report outside the timed runs.
        graph, _, count, duplication, _ = analyze_core(*inputs)
        shape = validate_shape(members, graph)
        report = analyze_project(root)
        if (
            report.conflicts["valid_activation_sets"] != count.valid_activation_sets
            or report.lockfile["repeated_group_bytes_raw"] != duplication.repeated_group_bytes_raw
        ):
            raise RuntimeError("Timed analysis disagreed with the production report")
        start = perf_counter_ns()
        markup = render_html(report)
        html_ms = (perf_counter_ns() - start) / 1_000_000

    p50 = median(timings)
    p95 = sorted(timings)[math.ceil(0.95 * args.runs) - 1]
    passed = p95 < P95_LIMIT_MS
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    output = EVIDENCE / f"benchmark-{args.members}x{args.runs}.json"
    evidence = {
        "benchmark_shape": shape,
        "runs": args.runs,
        "raw_ms": timings,
        "p50_ms": p50,
        "p95_ms": p95,
        "p95_limit_ms": P95_LIMIT_MS,
        "result": "PASS" if passed else "FAIL",
        "percentiles": "p50 uses the median; p95 uses nearest rank (ceil(0.95 × runs)).",
        "timing_scope": (
            "Core only: production graph build, exact independent-set count, raw spans, "
            "duplicate-byte measurement and attribution. Workspace creation, reads, TOML parsing, "
            "process startup, report assembly and HTML generation are outside the core timer."
        ),
        "environment": environment(),
        "valid_activation_sets": count.valid_activation_sets,
        "count_status": count.status,
        "states_visited": count.states_visited,
        "repeated_group_bytes_raw": duplication.repeated_group_bytes_raw,
        "html_generation_ms": html_ms,
        "html_offline_scan": {
            "sha256": sha256(markup.encode("utf-8")).hexdigest(),
            "matches": scan_html(markup),
        },
    }
    output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(
        f"{evidence['result']}: {args.runs} runs, {shape['members']} members, "
        f"{shape['selectors']} selectors, {shape['unique_edges']} edges, "
        f"{shape['components']} components of {VERTICES_PER_COMPONENT}. "
        f"Core p50 {p50:.3f} ms, p95 {p95:.3f} ms. HTML {html_ms:.3f} ms."
    )
    print(f"Evidence: {output.relative_to(ROOT)}")
    if not passed:
        with (EVIDENCE / f"{output.stem}-profile.txt").open("w", encoding="utf-8") as stream:
            profile = cProfile.Profile()
            profile.runcall(analyze_core, *inputs)
            pstats.Stats(profile, stream=stream).strip_dirs().sort_stats("cumulative").print_stats(30)
        print(f"Hotspot profile: {(EVIDENCE / (output.stem + '-profile.txt')).relative_to(ROOT)}")
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
