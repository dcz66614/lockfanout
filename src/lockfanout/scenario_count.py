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
