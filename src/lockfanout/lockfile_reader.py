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
