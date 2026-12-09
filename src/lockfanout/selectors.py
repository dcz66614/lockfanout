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
