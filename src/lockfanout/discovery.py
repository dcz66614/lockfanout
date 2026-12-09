"""Discover and validate a local uv workspace."""

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Iterator

from .pyproject_reader import (
    InputError,
    _load_toml,
    _parse_project,
    _table,
    _uv_table,
    read_pyproject,
)
from .report_model import ConflictDeclaration, WorkspaceMember


MAX_WORKSPACE_MEMBERS = 200
_PYPROJECT = "pyproject.toml"


def _glob_patterns(value: object, field: str) -> list[tuple[str, ...]]:
    location = f"{_PYPROJECT}: tool.uv.workspace.{field}"
    if not isinstance(value, list):
        raise InputError(f"{location}: expected an array of workspace globs")
    patterns = []
    for pattern in value:
        if not isinstance(pattern, str) or not pattern.strip() or "\0" in pattern:
            raise InputError(f"{location}: expected a nonempty glob string")
        path = Path(pattern)
        if path.anchor:
            raise InputError(f"{location}: glob must be workspace-relative: {pattern!r}")
        patterns.append(path.parts)
    return patterns


def _resolve_inside(root: Path, path: Path) -> Path:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError) as exc:
        raise InputError(f"{path}: cannot resolve workspace path: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise InputError(f"{path}: resolves outside the workspace root: {resolved}")
    return resolved


def _glob_directories(root: Path, pattern: tuple[str, ...]) -> Iterator[tuple[Path, Path]]:
    # Check each component before listing or testing the type of its target.
    pending = [(root, root, 0, frozenset({root}))]
    visited = set()
    while pending:
        path, resolved, index, ancestors = pending.pop()
        state = (path, index)
        if state in visited:
            continue
        visited.add(state)
        if index == len(pattern):
            yield path, resolved
            continue

        part = pattern[index]
        recursive = part == "**"
        if recursive or any(char in part for char in "*?["):
            children = sorted(
                (child for child in path.iterdir() if fnmatchcase(child.name, part)),
                reverse=True,
            )
        else:
            children = [path / part]

        next_index = index if recursive else index + 1
        for child in children:
            target = _resolve_inside(root, child)
            if target.is_dir() and (not recursive or target not in ancestors):
                pending.append((child, target, next_index, ancestors | {target}))
        if recursive:
            pending.append((path, resolved, index + 1, ancestors))


def _matches(parts: tuple[str, ...], pattern: tuple[str, ...]) -> bool:
    # Each position is the number of path components matched so far.
    positions = {0}
    for part in pattern:
        if not positions:
            break
        if part == "**":
            positions = set(range(min(positions), len(parts) + 1))
        else:
            positions = {
                index + 1 for index in positions
                if index < len(parts) and fnmatchcase(parts[index], part)
            }
    return len(parts) in positions


def _member_files(
    root: Path, workspace: dict[str, Any], root_file: Path
) -> dict[Path, Path]:
    includes = _glob_patterns(workspace.get("members", []), "members")
    excludes = _glob_patterns(workspace.get("exclude", []), "exclude")
    files = {root: root_file}
    for pattern in includes:
        for path, resolved in _glob_directories(root, pattern):
            relative_paths = (path.relative_to(root).parts, resolved.relative_to(root).parts)
            if any(_matches(parts, exclude) for exclude in excludes for parts in relative_paths):
                continue
            project_file = _resolve_inside(root, path / _PYPROJECT)
            try:
                project_file.stat()
            except FileNotFoundError:
                if not (path / _PYPROJECT).is_symlink():
                    continue
                raise InputError(f"{path / _PYPROJECT}: broken project file symlink") from None
            if resolved in files:
                raise InputError(f"{path}: duplicate member path resolves to {resolved}")
            if len(files) - 1 >= MAX_WORKSPACE_MEMBERS:
                raise InputError(f"{root}: workspace exceeds {MAX_WORKSPACE_MEMBERS} members")
            files[resolved] = project_file
    return files


def _validate_packages(
    declarations: list[ConflictDeclaration], known_packages: dict[str, str]
) -> None:
    for declaration in declarations:
        for index, selector in enumerate(declaration.selectors):
            if selector.package_name not in known_packages:
                raise InputError(
                    f"{declaration.source_file}: tool.uv.conflicts"
                    f"[{declaration.group_index}][{index}].package: "
                    f"unknown workspace package {selector.package_name!r}"
                )


def discover_workspace(root: str | Path) -> list[WorkspaceMember]:
    """Return the root followed by members sorted by resolved relative path.

    Validate conflict references against all discovered project names before returning.
    The member limit counts the entries in addition to the root project.
    """
    root = Path(root)
    try:
        root = root.resolve()
        root_file = _resolve_inside(root, root / _PYPROJECT)
        root_document, root_digest = _load_toml(root_file)
        uv = _uv_table(root_document, _PYPROJECT)
        workspace = _table(uv, "workspace", f"{_PYPROJECT}: tool.uv.workspace")
        files = _member_files(root, workspace, root_file)
    except (OSError, RuntimeError) as exc:
        raise InputError(f"{root}: cannot discover workspace: {exc}") from exc

    members = []
    known_packages = {}
    declarations = []
    member_dirs = sorted(
        files.keys() - {root}, key=lambda path: path.relative_to(root).as_posix()
    )
    for directory in (root, *member_dirs):
        relative = directory.relative_to(root)
        source_file = (relative / _PYPROJECT).as_posix()
        is_root = directory == root
        if is_root:
            project, conflicts = _parse_project(root_document, root_digest, source_file)
        else:
            project, conflicts = read_pyproject(files[directory], source_file=source_file)
        name = project.normalized_name
        if name in known_packages:
            raise InputError(
                f"{source_file}: duplicate normalized project name {name!r} "
                f"(also declared in {known_packages[name]})"
            )
        known_packages[name] = source_file
        members.append(
            WorkspaceMember(name, relative.as_posix(), is_root, project.project_file_sha256)
        )
        declarations.extend(conflicts)
    _validate_packages(declarations, known_packages)
    return members
