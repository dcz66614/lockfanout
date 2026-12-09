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
