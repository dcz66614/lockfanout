# LockFanout review pack 03

Scope: Conflict graph, counting, byte spans, duplication, attribution.

Tool version: 1.0.0 (SPEC 1.0.0 FROZEN). Each file below is reproduced
in full between `START FILE: <path>` / `END FILE: <path>` markers,
with its SHA-256 recorded before its contents. Paths are relative to
the product root (`lockfanout/`).

## Files in this pack

| File | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `src/lockfanout/toml_spans.py` | 4693 | `8cc5814b2fdb517f4d66f4df404f1317c709417b288a8a9ac3b0cffb59536842` |
| `src/lockfanout/conflict_graph.py` | 3862 | `6efd2e96d53ca4bf62513dd9b5d403024dcc5f6a80ce9ea7ccab36683dae4494` |
| `src/lockfanout/scenario_count.py` | 4277 | `dc2f0b68c056965a2d997a09320e12d9987ad0a1330ef703942fc9a46d44d0b8` |
| `src/lockfanout/duplication.py` | 2892 | `45e6fd2a211ca03ae39fa9e5ac921d2b876d2f401c5466b5121cca62dbd04b55` |
| `src/lockfanout/attribution.py` | 2662 | `cb682eba3e3bb7d83da91ea4edf26bbdf95bd889ab0ebb2def0abbce3a5d57f2` |

---

START FILE: src/lockfanout/toml_spans.py
SHA-256: 8cc5814b2fdb517f4d66f4df404f1317c709417b288a8a9ac3b0cffb59536842

"""Locate conflict arrays in the original TOML bytes."""

import re
import tomllib


_KEY_PART = re.compile(rb'''[A-Za-z0-9_-]+|'[^'\r\n]*'|"(?:[^"\\\r\n]|\\[^\r\n])*"''')
_SPACE = re.compile(rb"[ \t]*")
_TRIVIA = re.compile(rb"(?:[ \t\r\n]+|#[^\n]*)*")
_LINE_END = re.compile(rb"[ \t]*(?:#[^\n]*)?(?:\r?\n|\Z)")
_CONTAINER_EVENT = re.compile(rb"[][{}\"'#]")
_STRING_EVENT = {b'"': re.compile(rb'"+|[\\\r\n]'), b"'": re.compile(rb"'+|[\r\n]")}
_CLOSING = {b"[": b"]", b"{": b"}"}


def _string_end(raw: bytes, start: int) -> int | None:
    quote = raw[start : start + 1]
    multiline = raw.startswith(quote * 3, start)
    pos = start + (3 if multiline else 1)
    while (event := _STRING_EVENT[quote].search(raw, pos)) is not None:
        token = event.group()
        pos = event.end()
        if token.startswith(quote):
            if not multiline:
                return event.start() + 1
            if len(token) >= 3:
                return pos if len(token) <= 5 else None
        elif token == b"\\":
            if not multiline and raw[pos : pos + 1] in (b"\r", b"\n"):
                return None
            pos += 1
        elif not multiline:
            return None
    return None


def _next_line(raw: bytes, start: int) -> int:
    newline = raw.find(b"\n", start)
    return len(raw) if newline == -1 else newline + 1


def _container_end(raw: bytes, start: int) -> int | None:
    closing = [_CLOSING[raw[start : start + 1]]]
    pos = start + 1
    while (event := _CONTAINER_EVENT.search(raw, pos)) is not None:
        token = event.group()
        pos = event.end()
        if token in _CLOSING:
            closing.append(_CLOSING[token])
        elif token in (b"]", b"}"):
            if token != closing.pop():
                return None
            if not closing:
                return pos
        elif token == b"#":
            pos = _next_line(raw, pos)
        else:
            end = _string_end(raw, event.start())
            if end is None:
                return None
            pos = end
    return None


def _is_conflicts_key(key: bytes) -> bool:
    if key[:1] not in _STRING_EVENT:
        return key == b"conflicts"
    try:
        return "conflicts" in tomllib.loads(key.decode("utf-8") + " = 0")
    except ValueError:
        return False


def _conflicts_spans(raw: bytes) -> list[tuple[int, int]] | None:
    spans = []
    pos = 0
    while (pos := _TRIVIA.match(raw, pos).end()) < len(raw):
        if raw[pos : pos + 1] == b"[":
            # A table or array-of-tables header permanently leaves the root table.
            break

        key_start = pos
        while True:
            part = _KEY_PART.match(raw, pos)
            if part is None:
                return None
            pos = _SPACE.match(raw, part.end()).end()
            if raw[pos : pos + 1] != b".":
                break
            pos = _SPACE.match(raw, pos + 1).end()
        if raw[pos : pos + 1] != b"=":
            return None

        start = _SPACE.match(raw, pos + 1).end()
        token = raw[start : start + 1]
        if token in _CLOSING:
            end = _container_end(raw, start)
        elif token in _STRING_EVENT:
            end = _string_end(raw, start)
        elif token in (b"", b"#", b"\r", b"\n"):
            return None
        else:
            pos = _next_line(raw, start)
            continue

        if end is None or (line_end := _LINE_END.match(raw, end)) is None:
            return None
        if token == b"[" and key_start == part.start() and _is_conflicts_key(part.group()):
            spans.append((start, end))
        pos = line_end.end()
    return spans


def find_conflicts_spans(raw_bytes: bytes) -> list[tuple[int, int]]:
    """Return half-open byte spans of root conflicts arrays, or [] on failure."""
    return _conflicts_spans(raw_bytes) or []


def _conflict_group_spans(raw: bytes) -> list[tuple[int, int]] | None:
    """Return the group spans for one uv.lock, or None on a scan failure."""
    arrays = _conflicts_spans(raw)
    if arrays is None or len(arrays) > 1:
        return None
    if not arrays:
        return []

    start, end = arrays[0]
    groups = []
    pos = _TRIVIA.match(raw, start + 1).end()
    while pos < end - 1:
        if raw[pos : pos + 1] != b"[":
            return None
        group_end = _container_end(raw, pos)
        if group_end is None:
            return None
        groups.append((pos, group_end))
        pos = _TRIVIA.match(raw, group_end).end()
        if pos == end - 1:
            break
        if raw[pos : pos + 1] != b",":
            return None
        pos = _TRIVIA.match(raw, pos + 1).end()
    return groups if pos == end - 1 else None
END FILE: src/lockfanout/toml_spans.py

START FILE: src/lockfanout/conflict_graph.py
SHA-256: 6efd2e96d53ca4bf62513dd9b5d403024dcc5f6a80ce9ea7ccab36683dae4494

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
END FILE: src/lockfanout/conflict_graph.py

START FILE: src/lockfanout/scenario_count.py
SHA-256: dc2f0b68c056965a2d997a09320e12d9987ad0a1330ef703942fc9a46d44d0b8

"""Count independent sets in the declared conflict graph."""

from decimal import Decimal
from math import isfinite
from time import monotonic

from .report_model import ConflictGraph, CountStatus, ScenarioCount


_MAX_STATES_PER_COMPONENT = 100_000
_DEFAULT_TIME_LIMIT_SECONDS = 10.0


def _count_component(
    closed_neighborhoods: list[int], state_budget: int, deadline: float,
) -> tuple[int | None, int]:
    full_mask = (1 << len(closed_neighborhoods)) - 1
    # None marks a state whose children are still being evaluated.
    memo: dict[int, int | None] = {}
    pending = [full_mask]
    while pending:
        if monotonic() >= deadline:
            return None, len(memo)

        mask = pending[-1]
        if mask not in memo:
            if len(memo) >= state_budget:
                return None, len(memo)
            memo[mask] = None

        if mask == 0:
            memo[mask] = 1
        else:
            # The lowest set bit represents the lowest remaining vertex index.
            vertex_bit = mask & -mask
            without_vertex = mask ^ vertex_bit
            excluded = memo.get(without_vertex)
            if excluded is None:
                pending.append(without_vertex)
                continue

            without_neighborhood = mask & ~closed_neighborhoods[vertex_bit.bit_length() - 1]
            included = memo.get(without_neighborhood)
            if included is None:
                pending.append(without_neighborhood)
                continue
            memo[mask] = excluded + included
        pending.pop()

    return memo[full_mask], len(memo)


def count_scenarios(
    graph: ConflictGraph,
    max_states_per_component: int = _MAX_STATES_PER_COMPONENT,
    time_limit_seconds: float = _DEFAULT_TIME_LIMIT_SECONDS,
) -> ScenarioCount:
    """Count compatible activation sets, including the empty set.

    The default and maximum state budget is 100,000 per component. Each
    distinct mask entered counts once per component, including the empty mask
    and states whose evaluation is interrupted. The default wall-clock limit
    is 10 seconds total. Either limit returns the raw subset count and a null
    activation-set count.
    """
    if max_states_per_component < 0:
        raise ValueError("max_states_per_component must be non-negative")
    if not isfinite(time_limit_seconds) or time_limit_seconds < 0:
        raise ValueError("time_limit_seconds must be finite and non-negative")

    deadline = monotonic() + time_limit_seconds
    state_budget = min(_MAX_STATES_PER_COMPONENT, max_states_per_component)
    # Decimal converts integers exactly without Python's int-to-str digit limit.
    raw = str(Decimal(1 << len(graph.vertices)))
    states_visited = 0
    valid = 1

    neighbors: dict[int, list[int]] = {}
    for left, right in graph.unique_edges:
        if monotonic() >= deadline:
            return ScenarioCount(raw, None, CountStatus.COUNT_LIMIT_REACHED, states_visited)
        neighbors.setdefault(left, []).append(right)
        neighbors.setdefault(right, []).append(left)

    for component in graph.components:
        if monotonic() >= deadline:
            return ScenarioCount(raw, None, CountStatus.COUNT_LIMIT_REACHED, states_visited)
        positions = {vertex: index for index, vertex in enumerate(sorted(component))}
        closed_neighborhoods = []
        for vertex, index in positions.items():
            neighborhood = 1 << index
            for neighbor in neighbors.get(vertex, ()):
                if monotonic() >= deadline:
                    return ScenarioCount(raw, None, CountStatus.COUNT_LIMIT_REACHED, states_visited)
                neighborhood |= 1 << positions[neighbor]
            closed_neighborhoods.append(neighborhood)

        count, component_states = _count_component(closed_neighborhoods, state_budget, deadline)
        states_visited += component_states
        if count is None:
            return ScenarioCount(raw, None, CountStatus.COUNT_LIMIT_REACHED, states_visited)
        valid *= count

    valid_decimal = str(Decimal(valid))
    if monotonic() >= deadline:
        return ScenarioCount(raw, None, CountStatus.COUNT_LIMIT_REACHED, states_visited)
    return ScenarioCount(raw, valid_decimal, CountStatus.EXACT, states_visited)
END FILE: src/lockfanout/scenario_count.py

START FILE: src/lockfanout/duplication.py
SHA-256: 45e6fd2a211ca03ae39fa9e5ac921d2b876d2f401c5466b5121cca62dbd04b55

"""Measure repeated conflict groups in raw TOML and canonical JSON."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .errors import ErrorCode
from .report_model import ConflictDeclaration, DuplicateGroup
from .selectors import selector_key
from .toml_spans import _conflict_group_spans


@dataclass(frozen=True)
class DuplicationResult:
    """An unavailable raw scan leaves a zero aggregate and null group spans."""

    groups: list[DuplicateGroup]
    repeated_group_bytes_raw: int
    repeated_group_bytes_canonical: int
    raw_span_status: Literal["OK", "RAW_SPAN_UNAVAILABLE"]


def measure_duplication(
    lockfile_bytes: bytes, parsed_groups: Sequence[ConflictDeclaration]
) -> DuplicationResult:
    """Measure the lockfile reader's conflict groups in their original order."""
    spans = _conflict_group_spans(lockfile_bytes)
    if spans is not None and len(spans) != len(parsed_groups):
        spans = None
    groups = []
    ordinals: dict[str, int] = {}
    repeated_raw = 0
    repeated_canonical = 0

    for index, declaration in enumerate(parsed_groups):
        selectors = [selector_key(selector) for selector in declaration.selectors]
        # Keep one entry per selector so attribution can use selector counts.
        owners = tuple(package or None for package, _, _ in selectors)
        kinds_and_values = sorted(
            ((kind, value) for _, kind, value in selectors),
            key=lambda item: (item[0], item[1] is not None, item[1] or ""),
        )
        canonical = json.dumps(
            [
                {"package": "$MEMBER", "kind": kind, "value": value}
                for kind, value in kinds_and_values
            ],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        signature = canonical.decode("utf-8")
        ordinal = ordinals.get(signature, 0)
        ordinals[signature] = ordinal + 1
        raw_start = raw_end = raw_bytes = None
        if spans is not None:
            raw_start, raw_end = spans[index]
            raw_bytes = raw_end - raw_start
        if ordinal:
            repeated_raw += raw_bytes or 0
            repeated_canonical += len(canonical)

        groups.append(
            DuplicateGroup(
                canonical_signature=signature,
                raw_start=raw_start,
                raw_end=raw_end,
                raw_bytes=raw_bytes,
                canonical_bytes=len(canonical),
                repeat_ordinal=ordinal,
                member_owners=owners,
            )
        )

    return DuplicationResult(
        groups=groups,
        repeated_group_bytes_raw=repeated_raw,
        repeated_group_bytes_canonical=repeated_canonical,
        raw_span_status="OK" if spans is not None else ErrorCode.RAW_SPAN_UNAVAILABLE.value,
    )
END FILE: src/lockfanout/duplication.py

START FILE: src/lockfanout/attribution.py
SHA-256: cb682eba3e3bb7d83da91ea4edf26bbdf95bd889ab0ebb2def0abbce3a5d57f2

"""Allocate repeated raw group bytes using per-selector member ownership.

Ownership comes from ``DuplicateGroup.member_owners``. Names are normalized
upstream, and ``None`` represents a selector without a resolved member.

``Attribution`` has no status field. For ``RAW_SPAN_UNAVAILABLE``, the empty
member mapping and zero totals represent unavailable attribution. Callers can
distinguish this state from a measured zero through ``DuplicationResult.raw_span_status``.
"""

from collections import Counter

from .duplication import DuplicationResult
from .errors import ErrorCode
from .report_model import Attribution


def attribute_bytes(duplication_result: DuplicationResult) -> Attribution:
    """Allocate raw repeat bytes proportionally and verify byte conservation."""
    if duplication_result.raw_span_status == ErrorCode.RAW_SPAN_UNAVAILABLE:
        return Attribution({}, 0, 0)

    member_bytes: Counter[str] = Counter()
    unattributed_bytes = 0
    for group in duplication_result.groups:
        if group.repeat_ordinal < 1:
            continue
        raw_bytes = group.raw_bytes
        if raw_bytes is None:
            raise AssertionError("Repeated group is missing raw bytes after a successful scan")
        owners = group.member_owners
        if not owners:
            unattributed_bytes += raw_bytes
            continue

        selector_counts = Counter(owner for owner in owners if owner is not None)
        unknown_share = raw_bytes * owners.count(None) // len(owners)
        unattributed_bytes += unknown_share
        shares = {
            member: raw_bytes * count // len(owners)
            for member, count in selector_counts.items()
        }
        remainder = raw_bytes - unknown_share - sum(shares.values())
        member_bytes.update(shares)
        # Each owner bucket contributes less than one byte of rounding loss.
        # Even with an unknown-owner bucket, the named members can take the remainder.
        member_bytes.update(sorted(shares)[:remainder])

    total_repeated_bytes = duplication_result.repeated_group_bytes_raw
    allocated_bytes = sum(member_bytes.values()) + unattributed_bytes
    if allocated_bytes != total_repeated_bytes:
        raise AssertionError(
            f"Attribution allocated {allocated_bytes} bytes, expected {total_repeated_bytes}"
        )
    return Attribution(dict(member_bytes), unattributed_bytes, total_repeated_bytes)


def ranked_members(attribution: Attribution) -> list[tuple[str, int]]:
    """Return members by descending attributed bytes, then ascending name."""
    return sorted(attribution.member_bytes.items(), key=lambda item: (-item[1], item[0]))
END FILE: src/lockfanout/attribution.py

