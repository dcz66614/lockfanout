"""Render a readable Markdown report for an analyzed workspace."""

from html import escape

from .analysis import ProjectAnalysisReport
from .report_model import AnalysisReport, Selector


_MARKDOWN_ESCAPES = str.maketrans({char: f"&#{ord(char)};" for char in r"\|`*[~"})


def _display(value: str | int | None) -> str:
    return "null" if value is None else str(value)


def _text(value: str) -> str:
    """Keep input text literal and on one line, including in table cells."""
    escaped = escape(value.replace("\r", r"\r").replace("\n", r"\n"), quote=False)
    return escaped.translate(_MARKDOWN_ESCAPES)


def _selector_text(selector: Selector) -> str:
    package = selector.package_name or "(unknown package)"
    if selector.value is None:
        return package
    return f"{package} {selector.kind} {selector.value}"


def render_markdown(report: AnalysisReport) -> str:
    """Render the same metrics as JSON, with declaration details when available."""
    inputs = report.inputs
    conflicts = report.conflicts
    lockfile = report.lockfile
    attribution = report.attribution
    lines = [
        "# LockFanout report",
        "",
        f"LockFanout {_text(report.tool_version)} · `{report.schema}`",
        "",
        f"- Root `pyproject.toml` SHA-256 — `{inputs['pyproject_sha256']}`",
        f"- `uv.lock` SHA-256 — `{_display(inputs['uv_lock_sha256'])}`",
        "",
        "## Metrics",
        "",
        "| Metric | Value |",
        "| --- | --- |",
    ]
    metrics = (
        ("Workspace members", report.workspace["member_count"]),
        ("Conflict groups", conflicts["group_count"]),
        ("Selectors", conflicts["selector_count"]),
        ("Unique conflict edges", conflicts["unique_edge_count"]),
        ("Candidate subsets", conflicts["raw_candidate_subsets"]),
        ("Compatible activation sets", conflicts["valid_activation_sets"]),
        ("Count status", conflicts["count_status"]),
        ("Lock schema version", inputs["lock_schema_version"]),
        ("Lockfile bytes", lockfile["raw_bytes"]),
        ("Repeated group bytes (raw)", lockfile["repeated_group_bytes_raw"]),
        ("Repeated group bytes (canonical)", lockfile["repeated_group_bytes_canonical"]),
        ("Unattributed bytes", attribution["unattributed_bytes"]),
    )
    lines.extend(f"| {label} | {_display(value)} |" for label, value in metrics)

    lines.extend(["", "## Conflict groups", ""])
    if isinstance(report, ProjectAnalysisReport) and report.conflict_groups:
        lines.extend([
            "Group indices are zero-based within each source file.",
            "",
            "| Source | Group index | Selectors | Canonical signature | Raw bytes | Repeat ordinal |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for group, measurement in report.conflict_groups:
            selectors = ", ".join(map(_selector_text, group.selectors)) or "None"
            signature = None if measurement is None else measurement.canonical_signature
            raw_bytes = None if measurement is None else measurement.raw_bytes
            ordinal = None if measurement is None else measurement.repeat_ordinal
            lines.append(
                f"| {_text(group.source_file)} | {group.group_index} | {_text(selectors)} | "
                f"{_text(_display(signature))} | {_display(raw_bytes)} | {_display(ordinal)} |"
            )
    elif conflicts["group_count"]:
        lines.append("Conflict group details are unavailable.")
    else:
        lines.append("No conflict groups.")

    lines.extend([
        "",
        "## Member contribution ranking",
        "",
        "| Member | Attributed raw bytes |",
        "| --- | --- |",
    ])
    for member in attribution["members"]:
        lines.append(f"| {_text(str(member['name']))} | {member['bytes']} |")
    if not attribution["members"]:
        lines.append("\nNo member contributions recorded.")

    lines.extend(["", "## Warnings", ""])
    lines.extend(f"- {_text(warning)}" for warning in report.warnings)
    if not report.warnings:
        lines.append("None.")
    lines.extend(["", report.count_note, ""])
    return "\n".join(lines)
