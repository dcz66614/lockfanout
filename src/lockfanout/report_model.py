"""Frozen core records and wire types for the LockFanout report."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypedDict


REPORT_SCHEMA = "lockfanout.report/1"
COUNT_NOTE = (
    "The compatible activation-set count is the number of independent sets in "
    "the declared conflict graph. The candidate subset count is the upper bound "
    "before conflicts are applied. Neither count measures uv resolver internal "
    "search nodes."
)


class SelectorKind(StrEnum):
    PACKAGE = "package"
    EXTRA = "extra"
    GROUP = "group"


class CountStatus(StrEnum):
    EXACT = "EXACT"
    COUNT_LIMIT_REACHED = "COUNT_LIMIT_REACHED"


@dataclass(frozen=True)
class WorkspaceMember:
    normalized_name: str
    relative_path: str
    is_root: bool
    project_file_sha256: str


@dataclass(frozen=True)
class Selector:
    package_name: str
    kind: SelectorKind
    value: str | None
    owner_member: str | None


@dataclass(frozen=True)
class ConflictDeclaration:
    source_file: str
    source_member: str | None
    group_index: int
    selectors: tuple[Selector, ...]


@dataclass(frozen=True)
class ConflictGraph:
    """Edges and components refer to positions in vertices."""

    vertices: tuple[Selector, ...]
    unique_edges: tuple[tuple[int, int], ...]
    edge_provenance: dict[tuple[int, int], tuple[ConflictDeclaration, ...]]
    components: tuple[tuple[int, ...], ...]


def _validate_counts(
    raw_candidate_subsets: str,
    valid_activation_sets: str | None,
    status: CountStatus,
) -> None:
    if not (
        isinstance(raw_candidate_subsets, str)
        and raw_candidate_subsets.isascii()
        and raw_candidate_subsets.isdecimal()
    ):
        raise ValueError("raw_candidate_subsets must be a decimal string")

    if status == CountStatus.COUNT_LIMIT_REACHED:
        if valid_activation_sets is not None:
            raise ValueError("valid_activation_sets must be null when the count limit is reached")
    elif status == CountStatus.EXACT:
        if not (
            isinstance(valid_activation_sets, str)
            and valid_activation_sets.isascii()
            and valid_activation_sets.isdecimal()
        ):
            raise ValueError("valid_activation_sets must be a decimal string for an exact count")
    else:
        raise ValueError(f"Unknown count status: {status!r}")


@dataclass(frozen=True)
class ScenarioCount:
    """Arbitrary-size counts are stored directly as ASCII decimal strings."""

    raw_candidate_subsets: str
    valid_activation_sets: str | None
    status: CountStatus
    states_visited: int

    def __post_init__(self) -> None:
        _validate_counts(self.raw_candidate_subsets, self.valid_activation_sets, self.status)


@dataclass(frozen=True)
class DuplicateGroup:
    """Raw offsets denote a half-open byte span, when available."""

    canonical_signature: str
    raw_start: int | None
    raw_end: int | None
    raw_bytes: int | None
    canonical_bytes: int
    repeat_ordinal: int
    member_owners: tuple[str | None, ...]


@dataclass(frozen=True)
class Attribution:
    member_bytes: dict[str, int]
    unattributed_bytes: int
    total_repeated_bytes: int


class ReportInputs(TypedDict):
    pyproject_sha256: str
    uv_lock_sha256: str
    lock_schema_version: int


class ReportWorkspace(TypedDict):
    member_count: int
    members: tuple[WorkspaceMember, ...]


class ReportConflicts(TypedDict):
    group_count: int
    selector_count: int
    unique_edge_count: int
    raw_candidate_subsets: str
    valid_activation_sets: str | None
    count_status: CountStatus


class ReportLockfile(TypedDict):
    raw_bytes: int
    repeated_group_bytes_raw: int | None
    repeated_group_bytes_canonical: int


class ReportAttribution(TypedDict):
    members: list[dict[str, str | int]]
    unattributed_bytes: int


@dataclass(frozen=True)
class AnalysisReport:
    schema: str = field(default=REPORT_SCHEMA, init=False)
    tool_version: str
    inputs: ReportInputs
    workspace: ReportWorkspace
    conflicts: ReportConflicts
    lockfile: ReportLockfile
    attribution: ReportAttribution
    warnings: tuple[str, ...]

    count_note: ClassVar[str] = COUNT_NOTE

    def __post_init__(self) -> None:
        _validate_counts(
            self.conflicts["raw_candidate_subsets"],
            self.conflicts["valid_activation_sets"],
            self.conflicts["count_status"],
        )
