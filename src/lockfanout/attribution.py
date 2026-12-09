"""Allocate repeated raw group bytes using per-selector member ownership.

Ownership comes from ``DuplicateGroup.member_owners``. Names are normalized
upstream, and ``None`` represents a selector without a resolved member.

``Attribution`` has no status field. For ``RAW_SPAN_UNAVAILABLE``, the empty
member mapping and zero totals represent unavailable attribution. Callers can
distinguish this state from a measured zero through ``DuplicationResult.raw_span_status``.
"""

from collections import Counter

from .duplication import DuplicationResult
from .errors import ErrorCode
from .report_model import Attribution


def attribute_bytes(duplication_result: DuplicationResult) -> Attribution:
    """Allocate raw repeat bytes proportionally and verify byte conservation."""
    if duplication_result.raw_span_status == ErrorCode.RAW_SPAN_UNAVAILABLE:
        return Attribution({}, 0, 0)

    member_bytes: Counter[str] = Counter()
    unattributed_bytes = 0
    for group in duplication_result.groups:
        if group.repeat_ordinal < 1:
            continue
        raw_bytes = group.raw_bytes
        if raw_bytes is None:
            raise AssertionError("Repeated group is missing raw bytes after a successful scan")
        owners = group.member_owners
        if not owners:
            unattributed_bytes += raw_bytes
            continue

        selector_counts = Counter(owner for owner in owners if owner is not None)
        unknown_share = raw_bytes * owners.count(None) // len(owners)
        unattributed_bytes += unknown_share
        shares = {
            member: raw_bytes * count // len(owners)
            for member, count in selector_counts.items()
        }
        remainder = raw_bytes - unknown_share - sum(shares.values())
        member_bytes.update(shares)
        # Each owner bucket contributes less than one byte of rounding loss.
        # Even with an unknown-owner bucket, the named members can take the remainder.
        member_bytes.update(sorted(shares)[:remainder])

    total_repeated_bytes = duplication_result.repeated_group_bytes_raw
    allocated_bytes = sum(member_bytes.values()) + unattributed_bytes
    if allocated_bytes != total_repeated_bytes:
        raise AssertionError(
            f"Attribution allocated {allocated_bytes} bytes, expected {total_repeated_bytes}"
        )
    return Attribution(dict(member_bytes), unattributed_bytes, total_repeated_bytes)


def ranked_members(attribution: Attribution) -> list[tuple[str, int]]:
    """Return members by descending attributed bytes, then ascending name."""
    return sorted(attribution.member_bytes.items(), key=lambda item: (-item[1], item[0]))
