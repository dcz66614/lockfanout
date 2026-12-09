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
