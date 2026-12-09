#!/usr/bin/env python3
"""Verify the P042 fixtures from their TOML inputs and the frozen specification."""

import argparse
from collections import Counter, deque
from fnmatch import fnmatchcase
from itertools import combinations
import json
from pathlib import Path
import re
import tomllib


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
POWERSET_LIMIT = 18
COUNT_LIMIT = "COUNT_LIMIT_REACHED"
NO_LOCK = "uv.lock is absent. Lockfile byte measurements are unavailable."
ERROR_CATEGORIES = {
    "unknown workspace package": "unknown package",
    "unsupported uv.lock version": "unknown schema",
    "selector cannot contain both": "illegal selector",
    "duplicate normalized project name": "duplicate normalized project name",
    "resolves outside the workspace root": "path escape",
}
METRICS = (
    "member_count", "group_count", "selector_count", "unique_edge_count",
    "raw_candidate_subsets", "valid_activation_sets", "count_status",
    "lock_schema_version", "lockfile_raw_bytes", "repeated_group_bytes_raw",
    "repeated_group_bytes_canonical", "attribution_total", "member_attribution",
    "unattributed_bytes",
)

# Match strings and comments as whole tokens so their brackets are never structural.
TOML_TOKENS = re.compile(
    rb'(?m)^(?P<assignment>[ \t]*(?:conflicts|"conflicts"|\'conflicts\')[ \t]*=[ \t]*)'
    rb'|^(?P<header>[ \t]*\[)'
    rb'|#[^\n]*'
    rb'|"""(?:\\[\s\S]|"(?!"")|[^"\\])*"{3,5}'
    rb"|'''(?:'(?!'')|[^'])*'{3,5}"
    rb'|"(?:\\[^\n]|[^"\\\r\n])*"'
    rb"|'[^'\r\n]*'"
    rb'|[\[\]{}]'
)


class FixtureError(ValueError):
    def __init__(self, category, message, outcome="INPUT_ERROR"):
        super().__init__(message)
        self.category = category
        self.outcome = outcome


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def contained(root, path):
    if not path.resolve().is_relative_to(root):
        display = Path(root.name) / path.relative_to(root)
        raise FixtureError("path escape", f"{display}: resolves outside the workspace root")
    return path


def expand(root, directory, parts):
    """Expand a member glob while checking containment before descending."""
    if not parts:
        yield directory
        return

    part, *rest = parts
    if part == "**":
        yield from expand(root, directory, rest)
        for child in sorted(directory.iterdir()):
            if child.is_dir() and not child.is_symlink():
                yield from expand(root, child, parts)
        return

    if any(char in part for char in "*?["):
        candidates = (child for child in sorted(directory.iterdir()) if fnmatchcase(child.name, part))
    else:
        candidates = (directory / part,)
    for candidate in candidates:
        if contained(root, candidate).is_dir():
            yield from expand(root, candidate, rest)


def read_toml(raw, source):
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise FixtureError("invalid TOML", f"{source}: {error}") from error


def workspace_projects(root):
    root_file = contained(root, root / "pyproject.toml")
    root_doc = read_toml(root_file.read_bytes(), root_file.name)
    workspace = root_doc.get("tool", {}).get("uv", {}).get("workspace", {})
    directories = {}
    for field in ("members", "exclude"):
        directories[field] = set()
        patterns = workspace.get(field, [])
        if not isinstance(patterns, list) or any(not isinstance(p, str) for p in patterns):
            raise FixtureError("invalid workspace", f"pyproject.toml: {field} must be a list of paths")
        for pattern in patterns:
            if Path(pattern).is_absolute():
                raise FixtureError("path escape", f"{pattern}: resolves outside the workspace root")
            directories[field].update(path.resolve() for path in expand(root, root, Path(pattern).parts))

    projects = {}
    member_dirs = directories["members"] - directories["exclude"] - {root}
    for directory in (root, *sorted(member_dirs)):
        path = contained(root, directory / "pyproject.toml")
        if directory != root and not path.is_file():
            continue
        source = path.relative_to(root).as_posix()
        doc = root_doc if directory == root else read_toml(path.read_bytes(), source)
        name = doc.get("project", {}).get("name")
        if not isinstance(name, str) or not name:
            raise FixtureError("invalid project name", f"{source}: missing project name")
        name = normalize(name)
        if name in projects:
            first_source, _ = projects[name]
            raise FixtureError(
                "duplicate normalized project name",
                f"{source}: duplicate normalized project name {name!r} (also declared in {first_source})",
            )
        projects[name] = (source, doc.get("tool", {}).get("uv", {}).get("conflicts", []))
    return projects


def selectors(groups, source, default_package, projects):
    if not isinstance(groups, list):
        raise FixtureError("illegal selector", f"{source}: conflicts must be an array")
    for group_index, group in enumerate(groups):
        location = f"{source}[{group_index}]"
        if not isinstance(group, list):
            raise FixtureError("illegal selector", f"{location}: group must be an array")
        normalized = []
        for index, entry in enumerate(group):
            location = f"{source}[{group_index}][{index}]"
            if not isinstance(entry, dict) or not entry or entry.keys() - {"package", "extra", "group"}:
                raise FixtureError("illegal selector", f"{location}: invalid selector shape")
            if "extra" in entry and "group" in entry:
                raise FixtureError("illegal selector", f"{location}: selector cannot contain both extra and group")
            if any(not isinstance(value, str) or not value for value in entry.values()):
                raise FixtureError("illegal selector", f"{location}: selector values must be nonempty strings")
            package = entry.get("package", default_package)
            name = normalize(package)
            if name not in projects:
                raise FixtureError("unknown package", f"{location}.package: unknown workspace package {package!r}")
            kind = next((key for key in ("extra", "group") if key in entry), "package")
            value = "" if kind == "package" else entry[kind]
            normalized.append((name, kind, value))
        yield tuple(normalized)


def powerset_count(vertices, adjacency):
    vertices = sorted(vertices)
    bits = {vertex: 1 << index for index, vertex in enumerate(vertices)}
    conflicts = [bits[left] | bits[right] for left in vertices for right in adjacency[left] if left < right]
    return sum(
        all(subset & pair != pair for pair in conflicts)
        for subset in range(1 << len(vertices))
    )


def count_compatible(adjacency):
    if len(adjacency) <= POWERSET_LIMIT:
        return powerset_count(adjacency, adjacency)

    unseen = set(adjacency)
    total = 1
    for vertex in sorted(adjacency):
        if vertex not in unseen:
            continue
        component = {vertex}
        unseen.remove(vertex)
        queue = deque([vertex])
        while queue:
            neighbors = adjacency[queue.popleft()] & unseen
            queue.extend(sorted(neighbors))
            component.update(neighbors)
            unseen.difference_update(neighbors)
        if len(component) > POWERSET_LIMIT:
            return None
        total *= powerset_count(component, adjacency)
    return total


def raw_group_lengths(raw, parsed_groups):
    """Find the root conflicts array and confirm each group slice with tomllib."""
    if not parsed_groups:
        return []

    depth = 0
    in_conflicts = False
    group_start = None
    spans = []
    for match in TOML_TOKENS.finditer(raw):
        if not in_conflicts and depth == 0:
            if match.lastgroup == "assignment":
                in_conflicts = True
                continue
            if match.lastgroup == "header":
                break  # The first table header ends the root assignments.

        bracket = match.group().lstrip(b" \t")
        if bracket in (b"[", b"{"):
            if in_conflicts and depth == 1 and bracket == b"[":
                group_start = match.end() - 1
            depth += 1
        elif bracket in (b"]", b"}"):
            depth -= 1
            if in_conflicts and bracket == b"]":
                if depth == 1 and group_start is not None:
                    spans.append(raw[group_start:match.end()])
                    group_start = None
                if depth == 0:
                    break

    decoded = [span.decode("utf-8") for span in spans]
    try:
        extracted = [tomllib.loads("group = " + span)["group"] for span in decoded]
    except tomllib.TOMLDecodeError:
        return None
    if extracted != parsed_groups:
        return None
    return [len(span.encode("utf-8")) for span in decoded]


def canonical_signature(group):
    records = [
        {"package": "$MEMBER", "kind": kind, "value": value}
        for kind, value in sorted((kind, value) for _, kind, value in group)
    ]
    return json.dumps(records, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def duplicate_metrics(groups, lengths, projects):
    seen = set()
    attributed = Counter()
    unattributed = 0
    raw_total = canonical_total = 0
    for index, group in enumerate(groups):
        signature = canonical_signature(group)
        if signature not in seen:
            seen.add(signature)
            continue
        canonical_total += len(signature)
        if lengths is None:
            continue
        size = lengths[index]
        raw_total += size
        owners = Counter(package for package, _, _ in group)
        if not owners:
            unattributed += size
            continue
        shares = {name: size * count // len(group) for name, count in owners.items()}
        remainder = size - sum(shares.values())
        for rank, name in enumerate(sorted(shares)):
            amount = shares[name] + (rank < remainder)
            if name in projects:
                attributed[name] += amount
            else:
                unattributed += amount

    total = sum(attributed.values()) + unattributed
    if total != raw_total:
        raise RuntimeError(f"Attribution conservation failed ({total} != {raw_total})")
    return {
        "repeated_group_bytes_raw": raw_total if lengths is not None else None,
        "repeated_group_bytes_canonical": canonical_total,
        "attribution_total": total,
        "member_attribution": [
            {"name": name, "bytes": size}
            for name, size in sorted(attributed.items(), key=lambda item: (-item[1], item[0]))
            if size
        ],
        "unattributed_bytes": unattributed,
    }


def analyze(root):
    projects = workspace_projects(root)
    declared = {
        frozenset(group)
        for name, (source, groups) in projects.items()
        for group in selectors(groups, f"{source}: tool.uv.conflicts", name, projects)
    }
    warnings = []
    lock_path = contained(root, root / "uv.lock")
    version = lock_size = None
    lock_groups = []
    lengths = []
    if lock_path.exists():
        raw = lock_path.read_bytes()
        lock_size = len(raw)
        lock = read_toml(raw, "uv.lock")
        version = lock.get("version")
        if type(version) is not int or version != 1:
            raise FixtureError(
                "unknown schema", f"uv.lock: unsupported uv.lock version {version}", "UNSUPPORTED_LOCK_SCHEMA"
            )
        parsed_groups = lock.get("conflicts", [])
        root_name = next(iter(projects))  # Discovery inserts the root project first.
        lock_groups = list(selectors(parsed_groups, "uv.lock: conflicts", root_name, projects))
        lengths = raw_group_lengths(raw, parsed_groups)
        if lengths is None:
            warnings.append("RAW_SPAN_UNAVAILABLE")
    else:
        warnings.append(NO_LOCK)

    locked = {frozenset(group) for group in lock_groups}
    if lock_size is not None and locked != declared:
        warnings.append(
            "Conflict groups differ between pyproject.toml and uv.lock "
            f"({len(declared - locked)} pyproject-only, {len(locked - declared)} lockfile-only)."
        )

    groups = declared | locked
    adjacency = {vertex: set() for group in groups for vertex in group}
    for group in groups:
        for left, right in combinations(group, 2):
            adjacency[left].add(right)
            adjacency[right].add(left)
    valid = count_compatible(adjacency)
    if valid is None:
        warnings.append(COUNT_LIMIT)

    duplicates = duplicate_metrics(lock_groups, lengths, projects)
    if lock_size is None:
        duplicates.update(repeated_group_bytes_raw=None, repeated_group_bytes_canonical=None)
    return {
        "outcome": COUNT_LIMIT if valid is None else (warnings[0] if warnings else "ok"),
        "error_contains": None,
        "warnings": warnings,
        "member_count": len(projects),
        "group_count": len(groups),
        "selector_count": len(adjacency),
        "unique_edge_count": sum(map(len, adjacency.values())) // 2,
        "raw_candidate_subsets": str(1 << len(adjacency)),
        "valid_activation_sets": str(valid) if valid is not None else None,
        "count_status": "EXACT" if valid is not None else COUNT_LIMIT,
        "lock_schema_version": version,
        "lockfile_raw_bytes": lock_size,
        **duplicates,
    }


def run_fixture(path):
    try:
        return analyze(path.resolve()), None
    except FixtureError as error:
        return {
            "outcome": error.outcome,
            "error_contains": str(error),
            "warnings": None,
            **dict.fromkeys(METRICS),
        }, error.category
    except OSError as error:
        return {
            "outcome": "INPUT_ERROR",
            "error_contains": str(error),
            "warnings": None,
            **dict.fromkeys(METRICS),
        }, "file error"


def differences(expected, actual):
    mismatches = {}
    for field in sorted(expected.keys() | actual.keys()):
        wanted, observed = expected.get(field), actual.get(field)
        if field == "error_contains" and isinstance(wanted, str) and isinstance(observed, str):
            if wanted in observed:
                continue
        if field not in expected or field not in actual or type(wanted) is not type(observed) or wanted != observed:
            mismatches[field] = {"expected": wanted, "actual": observed}
    return mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture", type=Path)
    mode.add_argument("--all", action="store_true")
    args = parser.parse_args()

    if args.fixture is not None:
        result, error_class = run_fixture(args.fixture)
        if error_class:
            result["error_class"] = error_class
        print(json.dumps(result, ensure_ascii=False))
        return int(error_class is not None)

    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    failed = False
    for entry in manifest:
        fixture = entry["id"]
        result, error_class = run_fixture(FIXTURES / fixture)
        mismatches = differences(entry["expected"], result)
        diagnostic = entry["expected"]["error_contains"] or ""
        expected_class = next((category for phrase, category in ERROR_CATEGORIES.items() if phrase in diagnostic), None)
        if error_class != expected_class:
            mismatches["error_class"] = {"expected": expected_class, "actual": error_class}
        report = {"fixture": fixture, **result}
        if error_class is not None:
            report["error_class"] = error_class
        if mismatches:
            failed = True
            report.update(agreement="disagree", differences=mismatches)
        else:
            report["agreement"] = "error expected" if error_class is not None else "agree"
        print(json.dumps(report, ensure_ascii=False))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
