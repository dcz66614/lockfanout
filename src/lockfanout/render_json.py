"""Render the frozen LockFanout JSON schema."""

import json

from .report_model import AnalysisReport


def render_json(report: AnalysisReport) -> str:
    """Serialize report fields deterministically with decimal-string counts."""
    members = [
        {
            "normalized_name": member.normalized_name,
            "relative_path": member.relative_path,
            "is_root": member.is_root,
        }
        for member in report.workspace["members"]
    ]
    payload = {
        "schema": report.schema,
        "tool_version": report.tool_version,
        "inputs": report.inputs,
        "workspace": {"member_count": report.workspace["member_count"], "members": members},
        "conflicts": report.conflicts,
        "lockfile": report.lockfile,
        "attribution": report.attribution,
        # The wire schema has no separate field for the required wording.
        "warnings": [*report.warnings, report.count_note],
    }
    return json.dumps(payload, sort_keys=True, indent=2)
