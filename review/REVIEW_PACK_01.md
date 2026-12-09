# LockFanout review pack 01

Scope: Package metadata, contracts, and selector identity.

Tool version: 1.0.0 (SPEC 1.0.0 FROZEN). Each file below is reproduced
in full between `START FILE: <path>` / `END FILE: <path>` markers,
with its SHA-256 recorded before its contents. Paths are relative to
the product root (`lockfanout/`).

## Files in this pack

| File | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `pyproject.toml` | 397 | `2a3a9b0685cc5d52efa9ac4b7472c6d8f3df5929f234d2e873d64c30096f3537` |
| `src/lockfanout/__init__.py` | 943 | `b3a52036d0bf7fdb10b9e472a4d82e4431b2c62e5ac8a8ac3a0b19204a0bc4b1` |
| `src/lockfanout/__main__.py` | 122 | `e1e7405b2b4c67cc35863e3c6c76c932227c3655a499cc366e2198cb7e1d5289` |
| `src/lockfanout/errors.py` | 942 | `b3e23762b48d530c8c1045fea8cb1760d6e39af279ed1f5b686448620d44bd35` |
| `src/lockfanout/report_model.py` | 4447 | `71270a4ed663dfe6fdd850d1ae3a00aad44da00355afca7456f63a1fbcebda2e` |
| `src/lockfanout/selectors.py` | 1297 | `3fc6a40a2144e5d6163e294424450fd071e636058ca9479431d716b6edc9a38c` |

---

START FILE: pyproject.toml
SHA-256: 2a3a9b0685cc5d52efa9ac4b7472c6d8f3df5929f234d2e873d64c30096f3537

[build-system]
requires = ["setuptools==68.1.2", "wheel==0.42.0"]
build-backend = "setuptools.build_meta"

[project]
name = "lockfanout"
version = "1.0.0"
description = "Read-only diagnostics for uv workspace conflicts"
requires-python = ">=3.11"
dependencies = []
license = {file = "LICENSE"}

[project.scripts]
lockfanout = "lockfanout.cli:main"

[tool.setuptools.packages.find]
where = ["src"]
END FILE: pyproject.toml

START FILE: src/lockfanout/__init__.py
SHA-256: b3a52036d0bf7fdb10b9e472a4d82e4431b2c62e5ac8a8ac3a0b19204a0bc4b1

"""Read-only diagnostics for uv workspace conflicts."""

from .errors import ErrorCode, ExitCode, exit_code_for
from .report_model import (
    COUNT_NOTE,
    REPORT_SCHEMA,
    AnalysisReport,
    Attribution,
    ConflictDeclaration,
    ConflictGraph,
    CountStatus,
    DuplicateGroup,
    ReportAttribution,
    ReportConflicts,
    ReportInputs,
    ReportLockfile,
    ReportWorkspace,
    ScenarioCount,
    Selector,
    SelectorKind,
    WorkspaceMember,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "COUNT_NOTE",
    "REPORT_SCHEMA",
    "AnalysisReport",
    "Attribution",
    "ConflictDeclaration",
    "ConflictGraph",
    "CountStatus",
    "DuplicateGroup",
    "ErrorCode",
    "ExitCode",
    "ReportAttribution",
    "ReportConflicts",
    "ReportInputs",
    "ReportLockfile",
    "ReportWorkspace",
    "ScenarioCount",
    "Selector",
    "SelectorKind",
    "WorkspaceMember",
    "exit_code_for",
]
END FILE: src/lockfanout/__init__.py

START FILE: src/lockfanout/__main__.py
SHA-256: e1e7405b2b4c67cc35863e3c6c76c932227c3655a499cc366e2198cb7e1d5289

"""Run LockFanout as a Python module."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
END FILE: src/lockfanout/__main__.py

START FILE: src/lockfanout/errors.py
SHA-256: b3e23762b48d530c8c1045fea8cb1760d6e39af279ed1f5b686448620d44bd35

"""Named diagnostic conditions and the CLI exit-code contract."""

from enum import IntEnum, StrEnum


class ErrorCode(StrEnum):
    INPUT_ERROR = "INPUT_ERROR"
    UNSUPPORTED_LOCK_SCHEMA = "UNSUPPORTED_LOCK_SCHEMA"
    COUNT_LIMIT_REACHED = "COUNT_LIMIT_REACHED"
    RAW_SPAN_UNAVAILABLE = "RAW_SPAN_UNAVAILABLE"
    OUTPUT_WRITE_FAILURE = "OUTPUT_WRITE_FAILURE"


class ExitCode(IntEnum):
    OK = 0
    INPUT_ERROR = 2
    UNSUPPORTED_LOCK_SCHEMA = 3
    STRICT_ANALYSIS_FAILURE = 4
    OUTPUT_WRITE_FAILURE = 5


def exit_code_for(condition: ErrorCode | None = None, *, strict: bool = False) -> ExitCode:
    """Return the exit code for a completed analysis or a diagnostic condition."""
    if condition is None:
        return ExitCode.OK
    if condition in (ErrorCode.COUNT_LIMIT_REACHED, ErrorCode.RAW_SPAN_UNAVAILABLE):
        return ExitCode.STRICT_ANALYSIS_FAILURE if strict else ExitCode.OK
    return ExitCode[condition.name]
END FILE: src/lockfanout/errors.py

START FILE: src/lockfanout/report_model.py
SHA-256: 71270a4ed663dfe6fdd850d1ae3a00aad44da00355afca7456f63a1fbcebda2e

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
END FILE: src/lockfanout/report_model.py

START FILE: src/lockfanout/selectors.py
SHA-256: 3fc6a40a2144e5d6163e294424450fd071e636058ca9479431d716b6edc9a38c

"""Canonical identities for workspace conflict selectors."""

from collections.abc import Collection
from dataclasses import replace

from .pyproject_reader import InputError, _normalize_name, _parse_selector
from .report_model import Selector, SelectorKind


def normalize_selector(
    raw_selector: object, owner_member: str, known_packages: Collection[str]
) -> Selector:
    """Parse a TOML selector and resolve its package against the workspace."""
    selector = _parse_selector(raw_selector, owner_member, "selector")
    package = _normalize_name(selector.package_name, "selector.package")
    if package not in known_packages and not any(
        package == _normalize_name(name, "workspace package") for name in known_packages
    ):
        raise InputError(f"selector.package: unknown workspace package {package!r}")
    return replace(selector, package_name=package, owner_member=package)


def selector_key(selector: Selector) -> tuple[str, SelectorKind, str | None]:
    """Return package, kind, and value as the vertex identity.

    The lockfile reader uses an empty package name for unresolved selectors.
    """
    package = selector.package_name
    if package:
        package = _normalize_name(package, "selector.package")
    return package, selector.kind, selector.value
END FILE: src/lockfanout/selectors.py

