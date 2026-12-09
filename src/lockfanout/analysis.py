"""Assemble a report from the workspace readers and analysis modules."""

from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import cast

from . import __version__
from .attribution import attribute_bytes, ranked_members
from .conflict_graph import build_conflict_graph, graph_stats
from .discovery import _resolve_inside, discover_workspace
from .duplication import measure_duplication
from .errors import ErrorCode
from .lockfile_reader import _read_bytes, read_lockfile
from .pyproject_reader import InputError, read_pyproject
from .report_model import (
    AnalysisReport,
    Attribution,
    ConflictDeclaration,
    CountStatus,
    DuplicateGroup,
    ReportInputs,
    ReportLockfile,
)
from .scenario_count import count_scenarios
from .selectors import selector_key


@dataclass(frozen=True)
class ProjectAnalysisReport(AnalysisReport):
    """An analysis report with source details for human-readable rendering."""

    conflict_groups: tuple[tuple[ConflictDeclaration, DuplicateGroup | None], ...]


def analyze_project(project_root: str | Path) -> AnalysisReport:
    """Read a workspace and analyze its declarations and optional lockfile."""
    try:
        root = Path(project_root).resolve()
    except (OSError, RuntimeError) as exc:
        raise InputError(f"{project_root}: cannot resolve workspace root: {exc}") from exc

    members = discover_workspace(root)
    known_members = {member.normalized_name for member in members}
    declarations = []
    for member in members:
        source = Path(member.relative_path) / "pyproject.toml"
        target = _resolve_inside(root, root / source)
        project, groups = read_pyproject(target, source_file=source.as_posix())
        if project.project_file_sha256 != member.project_file_sha256:
            raise InputError(f"{source.as_posix()}: changed during analysis")
        declarations.extend(groups)

    warnings = []
    lock_path = root / "uv.lock"
    try:
        lock_path.lstat()
    except FileNotFoundError:
        lock = None
    except OSError as exc:
        raise InputError(f"uv.lock: cannot inspect lockfile: {exc}") from exc
    else:
        lock = read_lockfile(lock_path)

    group_details: list[tuple[ConflictDeclaration, DuplicateGroup | None]] = [
        (group, None) for group in declarations
    ]
    lock_digest: str | None = None
    lock_version: int | None = None
    raw_bytes: int | None = None
    repeated_raw: int | None = None
    repeated_canonical: int | None = None
    attribution = Attribution({}, 0, 0)
    if lock is None:
        warnings.append("uv.lock is absent. Lockfile byte measurements are unavailable.")
    else:
        lock_groups = [replace(group, source_file="uv.lock") for group in lock.conflicts]
        declarations.extend(lock_groups)
        for warning in lock.warnings:
            warnings.append("uv.lock" + warning.removeprefix(lock_path.as_posix()))

        unknown_members = {
            selector.package_name
            for group in lock_groups
            for selector in group.selectors
            if selector.package_name and selector.package_name not in known_members
        }
        for name in sorted(unknown_members):
            warnings.append(f"uv.lock: conflict selector refers to unknown workspace member {name!r}.")

        content = _read_bytes(lock_path)
        if sha256(content).hexdigest() != lock.sha256:
            raise InputError("uv.lock: changed during analysis")
        duplication = measure_duplication(content, lock_groups)
        group_details.extend(zip(lock_groups, duplication.groups, strict=True))
        # The duplication layer identifies owners by package name. Resolve them
        # against the workspace before allocating any repeated bytes.
        resolved_groups = [
            replace(group, member_owners=tuple(
                owner if owner in known_members else None for owner in group.member_owners
            ))
            for group in duplication.groups
        ]
        attribution = attribute_bytes(replace(duplication, groups=resolved_groups))
        lock_digest = lock.sha256
        lock_version = lock.lock_schema_version
        raw_bytes = lock.raw_bytes
        repeated_canonical = duplication.repeated_group_bytes_canonical
        if duplication.raw_span_status == ErrorCode.RAW_SPAN_UNAVAILABLE:
            warnings.append(ErrorCode.RAW_SPAN_UNAVAILABLE.value)
        else:
            repeated_raw = duplication.repeated_group_bytes_raw

    distinct_groups = {
        frozenset(selector_key(selector) for selector in declaration.selectors)
        for declaration in declarations
    }
    graph, graph_warnings = build_conflict_graph(declarations)
    if lock is not None:
        warnings.extend(graph_warnings)
    stats = graph_stats(graph)
    count = count_scenarios(graph)
    if count.status == CountStatus.COUNT_LIMIT_REACHED:
        warnings.append(count.status.value)

    # The frozen typed dictionaries predate support for an absent lockfile.
    return ProjectAnalysisReport(
        tool_version=__version__,
        inputs=cast(ReportInputs, {
            "pyproject_sha256": members[0].project_file_sha256,
            "uv_lock_sha256": lock_digest,
            "lock_schema_version": lock_version,
        }),
        workspace={"member_count": len(members), "members": tuple(members)},
        conflicts={
            "group_count": len(distinct_groups),
            "selector_count": stats["vertex_count"],
            "unique_edge_count": stats["unique_edge_count"],
            "raw_candidate_subsets": count.raw_candidate_subsets,
            "valid_activation_sets": count.valid_activation_sets,
            "count_status": count.status,
        },
        lockfile=cast(ReportLockfile, {
            "raw_bytes": raw_bytes,
            "repeated_group_bytes_raw": repeated_raw,
            "repeated_group_bytes_canonical": repeated_canonical,
        }),
        attribution={
            "members": [{"name": name, "bytes": size} for name, size in ranked_members(attribution)],
            "unattributed_bytes": attribution.unattributed_bytes,
        },
        warnings=tuple(warnings),
        conflict_groups=tuple(group_details),
    )
