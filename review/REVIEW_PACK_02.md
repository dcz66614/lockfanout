# LockFanout review pack 02

Scope: Workspace discovery and input readers.

Tool version: 1.0.0 (SPEC 1.0.0 FROZEN). Each file below is reproduced
in full between `START FILE: <path>` / `END FILE: <path>` markers,
with its SHA-256 recorded before its contents. Paths are relative to
the product root (`lockfanout/`).

## Files in this pack

| File | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `src/lockfanout/discovery.py` | 6912 | `3177a80b8ea22afdf0a205e885225314fe5e8e70f4473560d6ad4131bafe3322` |
| `src/lockfanout/pyproject_reader.py` | 4991 | `31cbac29661afb98b8217c7ff7b1083170963b6b1527f5dbadf576dd93264067` |
| `src/lockfanout/lockfile_reader.py` | 5848 | `97e68ed9f46dd3d41c9e1bfb7a4c508e3f18f96736038a122b58a232710c424e` |

---

START FILE: src/lockfanout/discovery.py
SHA-256: 3177a80b8ea22afdf0a205e885225314fe5e8e70f4473560d6ad4131bafe3322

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
END FILE: src/lockfanout/discovery.py

START FILE: src/lockfanout/pyproject_reader.py
SHA-256: 31cbac29661afb98b8217c7ff7b1083170963b6b1527f5dbadf576dd93264067

"""Read project metadata and conflict declarations from local TOML files."""

import re
import stat
import tomllib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from .errors import ErrorCode, exit_code_for
from .report_model import ConflictDeclaration, Selector, SelectorKind


MAX_TOML_BYTES = 32 * 1024 * 1024
_PROJECT_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_NAME_SEPARATORS = re.compile(r"[-_.]+")
_SELECTOR_KEYS = {"package", "extra", "group"}


class InputError(ValueError):
    """An invalid or unreadable workspace input."""

    code = ErrorCode.INPUT_ERROR
    exit_code = exit_code_for(code)


@dataclass(frozen=True)
class ParsedProject:
    normalized_name: str
    extras: tuple[str, ...]
    dependency_groups: tuple[str, ...]
    project_file_sha256: str


def _load_toml(path: Path) -> tuple[dict[str, Any], str]:
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise InputError(f"{path}: expected a regular TOML file")
        with path.open("rb") as stream:
            content = stream.read(MAX_TOML_BYTES + 1)
    except OSError as exc:
        raise InputError(f"{path}: cannot read TOML: {exc}") from exc

    if len(content) > MAX_TOML_BYTES:
        raise InputError(f"{path}: TOML file exceeds {MAX_TOML_BYTES} bytes")
    try:
        document = tomllib.loads(content.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise InputError(f"{path}: invalid TOML: {exc}") from exc
    return document, sha256(content).hexdigest()


def _table(parent: dict[str, Any], name: str, location: str) -> dict[str, Any]:
    value = parent.get(name, {})
    if not isinstance(value, dict):
        raise InputError(f"{location}: expected a TOML table")
    return value


def _uv_table(document: dict[str, Any], source_file: str) -> dict[str, Any]:
    tool = _table(document, "tool", f"{source_file}: tool")
    return _table(tool, "uv", f"{source_file}: tool.uv")


def _normalize_name(value: object, location: str) -> str:
    if not isinstance(value, str) or not _PROJECT_NAME.fullmatch(value):
        raise InputError(f"{location}: expected a valid project name")
    return _NAME_SEPARATORS.sub("-", value.lower())


def _parse_selector(value: object, source_member: str, location: str) -> Selector:
    if not isinstance(value, dict) or not value or value.keys() - _SELECTOR_KEYS:
        raise InputError(f"{location}: invalid selector fields")
    if "extra" in value and "group" in value:
        raise InputError(f"{location}: selector cannot contain both extra and group")

    package = source_member
    if "package" in value:
        package = _normalize_name(value["package"], f"{location}.package")

    for kind in (SelectorKind.EXTRA, SelectorKind.GROUP):
        if kind in value:
            name = value[kind]
            if not isinstance(name, str) or not name.strip():
                raise InputError(f"{location}.{kind}: expected a nonempty string")
            return Selector(package, kind, name, package)
    return Selector(package, SelectorKind.PACKAGE, None, package)


def _parse_project(
    document: dict[str, Any], digest: str, source_file: str
) -> tuple[ParsedProject, list[ConflictDeclaration]]:
    project = _table(document, "project", f"{source_file}: project")
    name = _normalize_name(project.get("name"), f"{source_file}: project.name")
    extras = _table(
        project, "optional-dependencies", f"{source_file}: project.optional-dependencies"
    )
    groups = _table(document, "dependency-groups", f"{source_file}: dependency-groups")
    parsed = ParsedProject(name, tuple(extras), tuple(groups), digest)

    raw_conflicts = _uv_table(document, source_file).get("conflicts", [])
    location = f"{source_file}: tool.uv.conflicts"
    if not isinstance(raw_conflicts, list):
        raise InputError(f"{location}: expected an array of conflict groups")
    declarations = []
    for group_index, group in enumerate(raw_conflicts):
        group_location = f"{location}[{group_index}]"
        if not isinstance(group, list):
            raise InputError(f"{group_location}: expected an array of selectors")
        selectors = tuple(
            _parse_selector(value, name, f"{group_location}[{index}]")
            for index, value in enumerate(group)
        )
        declarations.append(ConflictDeclaration(source_file, name, group_index, selectors))
    return parsed, declarations


def read_pyproject(
    path: str | Path, *, source_file: str | None = None
) -> tuple[ParsedProject, list[ConflictDeclaration]]:
    """Parse one project file. Workspace discovery validates cross-project references.

    Use source_file to supply a workspace-relative path for declaration provenance.
    """
    path = Path(path)
    document, digest = _load_toml(path)
    if source_file is None:
        source_file = path.as_posix()
    return _parse_project(document, digest, source_file)
END FILE: src/lockfanout/pyproject_reader.py

START FILE: src/lockfanout/lockfile_reader.py
SHA-256: 97e68ed9f46dd3d41c9e1bfb7a4c508e3f18f96736038a122b58a232710c424e

"""Read the supported uv.lock schema without modifying the input."""

import stat
import tomllib
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any, TypedDict

from .discovery import _resolve_inside
from .errors import ErrorCode, exit_code_for
from .pyproject_reader import MAX_TOML_BYTES, InputError, _normalize_name, _parse_selector
from .report_model import ConflictDeclaration


SUPPORTED_LOCK_VERSIONS = (1,)
_WORKSPACE_SOURCES = {"editable", "virtual"}


class UnsupportedLockSchemaError(InputError):
    """The lockfile has no supported integer schema version."""

    code = ErrorCode.UNSUPPORTED_LOCK_SCHEMA
    exit_code = exit_code_for(code)


class LockPackage(TypedDict, total=False):
    version: str
    source: dict[str, Any]
    dependencies: list[dict[str, Any]]


@dataclass(frozen=True)
class LockfileRecord:
    lock_schema_version: int
    lock_revision: int | None
    raw_bytes: int
    sha256: str
    conflicts: list[ConflictDeclaration]
    package_map: dict[str, LockPackage]
    warnings: tuple[str, ...]


def _read_bytes(path: Path) -> bytes:
    try:
        target = _resolve_inside(path.parent.resolve(), path)
        if not stat.S_ISREG(target.stat().st_mode):
            raise InputError(f"{path}: expected a regular TOML file")
        with target.open("rb") as stream:
            content = stream.read(MAX_TOML_BYTES + 1)
    except (OSError, RuntimeError) as exc:
        raise InputError(f"{path}: cannot read TOML: {exc}") from exc
    if len(content) > MAX_TOML_BYTES:
        raise InputError(f"{path}: TOML file exceeds {MAX_TOML_BYTES} bytes")
    return content


def _read_package_map(value: object, source_file: str) -> dict[str, LockPackage]:
    packages: dict[str, LockPackage] = {}
    if not isinstance(value, list):
        return packages

    for index, package in enumerate(value):
        if not isinstance(package, dict) or not isinstance(package.get("version"), str):
            continue
        try:
            name = _normalize_name(package.get("name"), f"{source_file}: package[{index}].name")
        except InputError:
            continue

        entry: LockPackage = {"version": package["version"]}
        source = package.get("source")
        if isinstance(source, dict) and _WORKSPACE_SOURCES.intersection(source):
            entry["source"] = source
            dependencies = package.get("dependencies")
            if isinstance(dependencies, list):
                entry["dependencies"] = dependencies
            if "source" not in packages.get(name, {}):
                packages[name] = entry
        else:
            # A resolution can contain several registry versions of one name.
            packages.setdefault(name, entry)
    return packages


def _read_conflicts(
    value: object, source_file: str, package_map: dict[str, LockPackage]
) -> tuple[list[ConflictDeclaration], tuple[str, ...]]:
    location = f"{source_file}: conflicts"
    if not isinstance(value, list):
        raise InputError(f"{location}: expected an array of conflict groups")

    declarations = []
    warnings = []
    for group_index, group in enumerate(value):
        group_location = f"{location}[{group_index}]"
        if not isinstance(group, list):
            raise InputError(f"{group_location}: expected an array of selectors")
        selectors = tuple(
            _parse_selector(selector, "", f"{group_location}[{index}]")
            for index, selector in enumerate(group)
        )
        named_packages = {selector.package_name for selector in selectors if selector.package_name}
        owner = next(iter(named_packages)) if len(named_packages) == 1 else None
        selectors = tuple(
            selector if selector.package_name
            else replace(selector, package_name=owner or "", owner_member=owner)
            for selector in selectors
        )
        for index, selector in enumerate(selectors):
            package = selector.package_name
            if package and package not in package_map:
                warnings.append(
                    f"{group_location}[{index}].package: unknown lockfile package {package!r}"
                )
        declarations.append(ConflictDeclaration(source_file, owner, group_index, selectors))
    return declarations, tuple(warnings)


def read_lockfile(path: str | Path) -> LockfileRecord:
    """Read a uv.lock from the workspace root and preserve its byte identity.

    A group with one named package can supply the package for omitted selectors.
    Otherwise, omitted names use an empty string and carry no owner.
    """
    path = Path(path)
    content = _read_bytes(path)
    try:
        document = tomllib.loads(content.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise InputError(f"{path}: invalid TOML: {exc}") from exc

    version = document.get("version")
    if type(version) is not int or version not in SUPPORTED_LOCK_VERSIONS:
        supported = ", ".join(map(str, SUPPORTED_LOCK_VERSIONS))
        raise UnsupportedLockSchemaError(
            f"{path}: unsupported uv.lock version {version!r} (supported versions: {supported})"
        )
    revision = document.get("revision")
    if revision is not None and type(revision) is not int:
        raise InputError(f"{path}: revision must be an integer")

    source_file = path.as_posix()
    package_map = _read_package_map(document.get("package"), source_file)
    conflicts, warnings = _read_conflicts(document.get("conflicts", []), source_file, package_map)
    return LockfileRecord(
        lock_schema_version=version,
        lock_revision=revision,
        raw_bytes=len(content),
        sha256=sha256(content).hexdigest(),
        conflicts=conflicts,
        package_map=package_map,
        warnings=warnings,
    )
END FILE: src/lockfanout/lockfile_reader.py

