# LockFanout review pack 04

Scope: Analysis orchestration, CLI, and renderers.

Tool version: 1.0.0 (SPEC 1.0.0 FROZEN). Each file below is reproduced
in full between `START FILE: <path>` / `END FILE: <path>` markers,
with its SHA-256 recorded before its contents. Paths are relative to
the product root (`lockfanout/`).

## Files in this pack

| File | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `src/lockfanout/analysis.py` | 6263 | `f6f74a81f6955b3e2aa5f1ca9c11c3be1eeb4de8154d4790fab27244c0a20f53` |
| `src/lockfanout/cli.py` | 5708 | `9e85574f3ae58cf984b6182c6407946fabe0a78faf4dc2560fbe79cccfd866ca` |
| `src/lockfanout/render_json.py` | 1005 | `2175efedbd06d17c56645cc6304c87e829a192b33250fe5dbbdbc48e37b9b154` |
| `src/lockfanout/render_markdown.py` | 4187 | `ed9cb9a0d0a01da8c341b903503281434750909160b376694ffc235ae40250be` |
| `src/lockfanout/render_html.py` | 21745 | `1b7a75a0f672161cb130949943edba9b55847bc22f89b78c51cad7183f84490f` |

---

START FILE: src/lockfanout/analysis.py
SHA-256: f6f74a81f6955b3e2aa5f1ca9c11c3be1eeb4de8154d4790fab27244c0a20f53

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
END FILE: src/lockfanout/analysis.py

START FILE: src/lockfanout/cli.py
SHA-256: 9e85574f3ae58cf984b6182c6407946fabe0a78faf4dc2560fbe79cccfd866ca

"""Command-line interface for local workspace diagnostics."""

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import __version__
from .analysis import analyze_project
from .errors import ErrorCode, ExitCode, exit_code_for
from .pyproject_reader import InputError
from .render_html import render_html
from .render_json import render_json
from .render_markdown import render_markdown
from .report_model import AnalysisReport, CountStatus


_RENDERERS = {"json": render_json, "md": render_markdown, "html": render_html}


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(ExitCode.INPUT_ERROR, f"{ErrorCode.INPUT_ERROR}: {message}\n")


def _parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="lockfanout", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="Validate and analyze workspace inputs.")
    analyze = commands.add_parser("analyze", help="Generate a workspace report.")
    for command in (validate, analyze):
        command.add_argument("--project", required=True, type=Path, help="Workspace directory.")
    analyze.add_argument("--format", required=True, choices=_RENDERERS, help="Report format.")
    analyze.add_argument("--output", type=Path, help="Report file. Defaults to stdout.")
    analyze.add_argument(
        "--strict", action="store_true", help="Fail when the count or lockfile raw spans are unavailable.",
    )
    analyze.add_argument(
        "--include-absolute-paths", action="store_true", help="Include the absolute workspace path in the report.",
    )
    return parser


def _write_report(output: Path, content: str, root: Path, report: AnalysisReport) -> None:
    destination = output.resolve()
    inputs = [root / "uv.lock"]
    inputs.extend(
        root / member.relative_path / "pyproject.toml" for member in report.workspace["members"]
    )
    for source in inputs:
        if destination == source.resolve():
            raise OSError(f"output would overwrite workspace input {source.relative_to(root)}")

    if destination.exists():
        if not destination.is_file():
            raise OSError("output path must be a regular file")
        for source in inputs:
            if source.exists() and destination.samefile(source):
                raise OSError(f"output would overwrite workspace input {source.relative_to(root)}")

    # Replace the directory entry only after the complete report has been written.
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content.encode("utf-8"))
        temporary.replace(destination)
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> ExitCode:
    """Run a CLI command and return its process exit code."""
    args = _parser().parse_args(argv)
    try:
        try:
            root = args.project.resolve()
        except (OSError, RuntimeError) as exc:
            raise InputError(f"{args.project}: cannot resolve workspace root: {exc}") from exc
        report = analyze_project(root)
    except InputError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return exc.exit_code

    if args.command == "validate":
        print(
            f"Validation passed. Workspace members: {report.workspace['member_count']}. "
            f"Warnings: {len(report.warnings)}."
        )
        return ExitCode.OK

    if args.strict:
        failures = []
        if report.conflicts["count_status"] == CountStatus.COUNT_LIMIT_REACHED:
            failures.append((
                ErrorCode.COUNT_LIMIT_REACHED, "The independent-set count exceeded its analysis budget.",
            ))
        if ErrorCode.RAW_SPAN_UNAVAILABLE in report.warnings:
            failures.append((
                ErrorCode.RAW_SPAN_UNAVAILABLE, "The raw byte spans of lockfile conflict groups are unavailable.",
            ))
        if failures:
            for code, message in failures:
                print(f"{code}: {message}", file=sys.stderr)
            return exit_code_for(failures[0][0], strict=True)

    try:
        if args.include_absolute_paths:
            # Use the existing notes list so relative path fields keep their schema meaning.
            report = replace(report, warnings=(*report.warnings, f"Workspace path: {root.as_posix()}"))
        content = _RENDERERS[args.format](report).removesuffix("\n") + "\n"
        if args.output is None:
            sys.stdout.write(content)
            sys.stdout.flush()
        else:
            _write_report(args.output, content, root, report)
            print(f"Wrote {args.format.upper()} report.", flush=True)
    except (OSError, RuntimeError, UnicodeError) as exc:
        target = "stdout" if args.output is None or isinstance(exc, BrokenPipeError) else str(args.output)
        if isinstance(exc, BrokenPipeError):
            # Prevent a second flush of the broken pipe during interpreter shutdown.
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
        print(f"{ErrorCode.OUTPUT_WRITE_FAILURE}: Could not write report to {target}: {exc}", file=sys.stderr)
        return exit_code_for(ErrorCode.OUTPUT_WRITE_FAILURE)
    return ExitCode.OK
END FILE: src/lockfanout/cli.py

START FILE: src/lockfanout/render_json.py
SHA-256: 2175efedbd06d17c56645cc6304c87e829a192b33250fe5dbbdbc48e37b9b154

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
END FILE: src/lockfanout/render_json.py

START FILE: src/lockfanout/render_markdown.py
SHA-256: ed9cb9a0d0a01da8c341b903503281434750909160b376694ffc235ae40250be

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
END FILE: src/lockfanout/render_markdown.py

START FILE: src/lockfanout/render_html.py
SHA-256: 1b7a75a0f672161cb130949943edba9b55847bc22f89b78c51cad7183f84490f

"""Render the frozen LockFanout report as a standalone HTML document."""

from datetime import datetime, timezone
from html import escape

from .analysis import ProjectAnalysisReport
from .conflict_graph import build_conflict_graph
from .render_json import render_json
from .report_model import AnalysisReport, ConflictDeclaration, CountStatus, Selector
from .selectors import selector_key


_STYLE = """
:root {
  color-scheme: light dark;
  --page: #edf1f1; --panel: #fff; --ink: #172b30; --muted: #496168;
  --line: #c7d3d6; --accent: #075c61; --tint: #e0f2ef; --edge: #607d85;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #101b20; --panel: #16262d; --ink: #eff7f7; --muted: #b8ced2;
    --line: #39525a; --accent: #9ae6dd; --tint: #203b40; --edge: #a6bfc6;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 1rem/1.5 system-ui, sans-serif; }
main, .top { max-width: 86rem; margin: auto; padding: 1.5rem clamp(1rem, 4vw, 3rem); }
header { background: var(--panel); border-bottom: 1px solid var(--line); }
h1, h2, h3, p, dl { margin: 0; }
h1 { font-size: 2rem; letter-spacing: -.04em; }
h2 { font-size: 1.15rem; margin-bottom: .75rem; }
h3 { font-size: 1rem; }
code, .metric dd, .bytes { font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
dd { margin: 0; overflow-wrap: anywhere; }
dt, .muted { color: var(--muted); }
.identity, .toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem 1rem; }
.identity { justify-content: space-between; }
.metadata { display: flex; flex-wrap: wrap; gap: .5rem 1.5rem; margin-top: .75rem; font-size: .875rem; }
.metadata > div { min-width: 0; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: .75rem; }
.metric, .panel { border: 1px solid var(--line); background: var(--panel); border-radius: .65rem; }
.metric { padding: .75rem 1rem; }
.metric dd { color: var(--accent); font-size: 1.6rem; font-weight: 700; }
.metric small { color: var(--muted); }
.panel { padding: 1rem; min-width: 0; margin-top: 1rem; }
.overview, .notes { display: grid; grid-template-columns: minmax(0, 3fr) minmax(16rem, 1fr); gap: 1rem; }
.notes { grid-template-columns: repeat(2, minmax(0, 1fr)); }
@media (max-width: 58rem) { .overview, .notes { grid-template-columns: minmax(0, 1fr); gap: 0; } }
.scroll { overflow: auto; }
.graph-scroll { margin-top: .75rem; max-height: 36rem; border: 1px solid var(--line); border-radius: .4rem; }
svg { display: block; }
.member-box { fill: var(--tint); stroke: var(--line); }
.member-name { fill: var(--ink); font-size: 14px; font-weight: 650; }
.conflict-edge { stroke: var(--edge); stroke-width: 2; cursor: pointer; }
.conflict-edge:hover, .conflict-edge:focus-visible, .conflict-edge.is-selected { stroke: var(--accent); stroke-width: 5; }
.selector-node { cursor: pointer; }
.selector-node rect { fill: var(--panel); stroke: var(--accent); stroke-width: 1.5; }
.selector-node text { fill: var(--ink); font: 12px ui-monospace, monospace; pointer-events: none; }
.selector-node:hover rect, .selector-node:focus-visible rect, .selector-node.is-selected rect { stroke-width: 4; }
.is-dimmed { opacity: .25; }
.details { margin-top: .75rem; padding: .75rem; border: 1px solid var(--line); border-radius: .4rem; }
.details dl, .facts { display: grid; grid-template-columns: minmax(0, max-content) minmax(0, 1fr); gap: .35rem .8rem; margin-top: .45rem; }
.details ul, .warnings { margin: 0; padding-left: 1.2rem; overflow-wrap: anywhere; }
button, select { font: inherit; color: var(--ink); border: 1px solid var(--line); border-radius: .35rem; background: var(--panel); padding: .3rem .6rem; }
button { cursor: pointer; }
button:hover, button[aria-pressed="true"] { background: var(--tint); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#member-filter { max-width: 100%; }
.contributions { list-style: none; margin: 0; padding: 0; }
.contributions li + li { margin-top: .45rem; }
.contribution { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: .25rem .6rem; width: 100%; text-align: left; overflow-wrap: anywhere; }
.bar-track { grid-column: 1 / -1; height: .4rem; background: var(--line); border-radius: 1rem; overflow: hidden; }
.bar { display: block; height: 100%; background: var(--accent); }
.unattributed { margin-top: .75rem; }
table { width: 100%; border-collapse: collapse; text-align: left; }
caption { text-align: left; color: var(--muted); margin-bottom: .5rem; }
th, td { padding: .55rem .7rem; border-bottom: 1px solid var(--line); vertical-align: top; }
thead { background: var(--tint); }
td { overflow-wrap: anywhere; }
td:first-child, td:nth-last-child(-n+2) { white-space: nowrap; }
.count-note, .warnings { margin-top: .75rem; }
@media print {
  :root { color-scheme: light; --page: #fff; --panel: #fff; --ink: #111; --muted: #333; --line: #bbb; --accent: #15484a; --tint: #eee; --edge: #555; }
  main, .top { padding: .5rem; }
  .actions, .filter { display: none; }
  .overview, .notes { display: block; }
  .graph-scroll { max-height: none; }
  svg { width: 100%; height: auto; }
  .is-dimmed { opacity: 1; }
}
"""

_SCRIPT = """
const graph = document.getElementById('conflict-graph');
const filter = document.getElementById('member-filter');
const bars = document.querySelectorAll('button[data-filter-member]');

if (graph) {
  const items = graph.querySelectorAll('[data-detail]');
  const detail = document.getElementById('graph-details');
  let selected = null;

  function openDetails(item) {
    if (selected) selected.classList.remove('is-selected');
    selected = item;
    selected.classList.add('is-selected');
    const template = document.getElementById(item.dataset.detail);
    detail.replaceChildren(template.content.cloneNode(true));
  }

  graph.addEventListener('click', event => {
    const item = event.target.closest('[data-detail]');
    if (item) openDetails(item);
  });
  graph.addEventListener('keydown', event => {
    const item = event.target.closest('[data-detail]');
    if (item && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      openDetails(item);
    }
  });

  function highlightMember(member) {
    filter.value = member;
    for (const item of items) {
      const related = item.dataset.member === member || item.dataset.otherMember === member;
      item.classList.toggle('is-dimmed', member !== '' && !related);
    }
    for (const bar of bars) {
      bar.setAttribute('aria-pressed', String(bar.dataset.filterMember === member));
    }
    document.getElementById('filter-status').textContent = member === ''
      ? 'Showing all members.' : 'Highlighted ' + filter.selectedOptions[0].textContent + '.';
  }

  filter.addEventListener('change', () => highlightMember(filter.value));
  for (const bar of bars) {
    bar.addEventListener('click', () => {
      const member = bar.dataset.filterMember;
      highlightMember(filter.value === member ? '' : member);
    });
  }
}

document.getElementById('print-report').addEventListener('click', () => window.print());
document.getElementById('download-report').addEventListener('click', () => {
  const json = document.getElementById('report-json').content.textContent;
  const url = URL.createObjectURL(new Blob([json], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'lockfanout-report.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
"""


def _value(value: str | int | None) -> str:
    return "Unavailable" if value is None else escape(str(value))


def _selector_text(selector: Selector) -> str:
    package = selector.package_name or "Unknown package"
    if selector.value is None:
        return package
    return f"{package} {selector.kind} {selector.value}"


def _source_text(group: ConflictDeclaration) -> str:
    return f"{group.source_file} (group {group.group_index})"


def _details(detail_id: str, heading: str, fields: str, sources: list[str]) -> str:
    source_list = "".join(f"<li><code>{escape(source)}</code></li>" for source in sources)
    return (
        f'<template id="{detail_id}"><h3>{heading}</h3><dl>{fields}'
        f'<dt>Declaration sources</dt><dd><ul>{source_list}</ul></dd></dl></template>'
    )


def _render_graph(report: AnalysisReport) -> tuple[str, dict[str | None, int]]:
    if not report.conflicts["selector_count"]:
        return '<p id="graph-empty">No conflicts found in this workspace.</p>', {}
    if not isinstance(report, ProjectAnalysisReport) or not report.conflict_groups:
        return '<p>Conflict graph details are unavailable.</p>', {}

    declarations = [group for group, _ in report.conflict_groups]
    graph, _ = build_conflict_graph(declarations)
    known_members = {member.normalized_name for member in report.workspace["members"]}
    grouped: dict[str | None, list[int]] = {}
    for index, selector in enumerate(graph.vertices):
        member = selector.owner_member if selector.owner_member in known_members else None
        grouped.setdefault(member, []).append(index)
    members = sorted(grouped, key=lambda member: (member is None, member or ""))
    member_ids = {member: index for index, member in enumerate(members)}
    labels = {member: "Unknown member" if member is None else member for member in members}

    if not members:
        return '<p>Conflict graph details are unavailable.</p>', {}

    sources_by_key: dict[tuple, dict[str, None]] = {}
    for group in declarations:
        for selector in group.selectors:
            sources_by_key.setdefault(selector_key(selector), {})[_source_text(group)] = None

    # Lay out member cards in rows. Each card holds a two-column grid of selectors.
    columns = min(3, len(members))
    positions = {}
    cards, nodes, templates = [], [], []
    top = 12
    for start in range(0, len(members), columns):
        row = members[start:start + columns]
        card_height = 48 + 40 * max((len(grouped[member]) + 1) // 2 for member in row)
        for column, member in enumerate(row):
            left = 12 + column * 306
            label = labels[member]
            card_label = label if len(label) <= 29 else label[:28] + "…"
            cards.append(
                f'<g><title>{escape(label)}</title>'
                f'<rect class="member-box" x="{left}" y="{top}" width="294" height="{card_height}" rx="8"/>'
                f'<text class="member-name" x="{left + 12}" y="{top + 24}">{escape(card_label)}</text></g>'
            )
            for offset, index in enumerate(grouped[member]):
                x = left + 77 + offset % 2 * 140
                y = top + 54 + offset // 2 * 40
                positions[index] = x, y, member_ids[member]
                selector = graph.vertices[index]
                name = _selector_text(selector)
                short = f"{selector.kind} {selector.value}" if selector.value is not None else str(selector.kind)
                if len(short) > 15:
                    short = short[:14] + "…"
                sources = list(sources_by_key[selector_key(selector)])
                title = escape("\n".join([name, f"Member: {label}", *sources]))
                detail_id = f"selector-detail-{index}"
                nodes.append(
                    f'<g class="selector-node" role="button" tabindex="0" '
                    f'aria-label="{escape(f"Selector {name}, member {label}")}" '
                    f'data-member="{member_ids[member]}" data-detail="{detail_id}">'
                    f'<title>{title}</title>'
                    f'<rect x="{x - 58}" y="{y - 14}" width="116" height="28" rx="6"/>'
                    f'<text x="{x}" y="{y}" text-anchor="middle" dominant-baseline="middle">'
                    f'{escape(short)}</text></g>'
                )
                templates.append(_details(
                    detail_id, "Selector details",
                    f'<dt>Selector</dt><dd><code>{escape(name)}</code></dd>'
                    f'<dt>Member</dt><dd>{escape(label)}</dd>',
                    sources,
                ))
        top += card_height + 12

    edges = []
    for index, (left, right) in enumerate(graph.unique_edges):
        x1, y1, member1 = positions[left]
        x2, y2, member2 = positions[right]
        name = escape(f"{_selector_text(graph.vertices[left])} ↔ {_selector_text(graph.vertices[right])}")
        detail_id = f"edge-detail-{index}"
        edges.append(
            f'<line class="conflict-edge" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'role="button" tabindex="0" aria-label="Conflict {name}" '
            f'data-member="{member1}" data-other-member="{member2}" data-detail="{detail_id}">'
            f'<title>{name}</title></line>'
        )
        sources = list(dict.fromkeys(map(_source_text, graph.edge_provenance[left, right])))
        templates.append(_details(detail_id, "Conflict details", f"<dt>Selectors</dt><dd>{name}</dd>", sources))

    width = columns * 306 + 12
    options = "".join(f'<option value="{member_ids[m]}">{escape(labels[m])}</option>' for m in members)
    no_edges = '<p id="graph-empty">No conflict edges found in this workspace.</p>' if not edges else ""
    return f"""
<div class="toolbar">
  <label class="filter">Highlight member <select id="member-filter" aria-label="Highlight member">
    <option value="">All members</option>{options}</select></label>
  <span id="filter-status" role="status" class="muted"></span>
</div>
<p id="graph-legend" class="muted">Each box groups selectors by member. Lines show conflicts.</p>
{no_edges}
<div class="scroll graph-scroll" role="region" aria-label="Scrollable conflict graph" tabindex="0">
  <svg id="conflict-graph" width="{width}" height="{top}" viewBox="0 0 {width} {top}"
       role="group" aria-label="Selector conflict graph" aria-describedby="graph-legend">
    {''.join(cards)}
    {''.join(edges)}
    {''.join(nodes)}
  </svg>
</div>
<div class="details" id="graph-details" role="region" aria-label="Graph details" aria-live="polite">
  <p class="muted">Select a selector or conflict line to view its declaration sources.</p>
</div>
{''.join(templates)}""", member_ids


def _render_contributions(report: AnalysisReport, member_ids: dict[str | None, int]) -> str:
    ranking = report.attribution["members"]
    unattributed = report.attribution["unattributed_bytes"]
    if report.lockfile["repeated_group_bytes_raw"] is None:
        return '<p class="muted">Raw byte attribution is unavailable.</p>'
    peak = max((int(item["bytes"]) for item in ranking), default=0)
    rows = []
    for item in ranking:
        name, size = str(item["name"]), int(item["bytes"])
        width = size * 100 / peak if peak else 0
        content = (
            f'<span>{escape(name)}</span><span class="bytes">{size} B</span>'
            f'<span class="bar-track" aria-hidden="true"><span class="bar" style="width:{width:.4f}%"></span></span>'
        )
        if name in member_ids:
            label = escape(f"Highlight {name}, {size} attributed bytes")
            content = (
                f'<button type="button" class="contribution" data-filter-member="{member_ids[name]}" '
                f'aria-pressed="false" aria-label="{label}">{content}</button>'
            )
        else:
            content = f'<div class="contribution">{content}</div>'
        rows.append(f"<li>{content}</li>")
    ranking_html = (
        f'<ol class="contributions">{"".join(rows)}</ol>' if rows
        else '<p class="muted">No member contributions recorded.</p>'
    )
    return f'{ranking_html}<p class="unattributed muted">Unattributed <strong>{unattributed} B</strong></p>'


def _render_group_table(report: AnalysisReport) -> str:
    if not isinstance(report, ProjectAnalysisReport) or not report.conflict_groups:
        if report.conflicts["group_count"]:
            return '<p class="muted">Conflict group details are unavailable.</p>'
        return '<p class="muted">No conflict groups.</p>'
    rows = []
    for group, measurement in report.conflict_groups:
        selectors = ", ".join(map(_selector_text, group.selectors)) or "None"
        signature = "—" if measurement is None else escape(measurement.canonical_signature)
        raw_bytes = "—" if measurement is None else _value(measurement.raw_bytes)
        ordinal = "—" if measurement is None else _value(measurement.repeat_ordinal)
        rows.append(
            f'<tr><th scope="row">{group.group_index}</th><td>{escape(selectors)}</td>'
            f'<td><code>{escape(group.source_file)}</code></td><td><code>{signature}</code></td>'
            f'<td>{raw_bytes}</td><td>{ordinal}</td></tr>'
        )
    columns = ("Group ID", "Selectors", "Source file", "Canonical signature", "Raw bytes", "Repeat ordinal")
    headers = "".join(f'<th scope="col">{column}</th>' for column in columns)
    return f"""
<div class="scroll" role="region" aria-label="Scrollable conflict group table" tabindex="0">
  <table>
    <caption>Group IDs are zero-based within each source file.</caption>
    <thead><tr>{headers}</tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</div>"""


def render_html(report: AnalysisReport) -> str:
    """Render the supplied report with inline SVG, styles, and interaction."""
    conflicts = report.conflicts
    inputs = report.inputs
    project = next((m.relative_path for m in report.workspace["members"] if m.is_root), ".")
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    valid = conflicts["valid_activation_sets"]
    status = conflicts["count_status"]
    raw_bytes = report.lockfile["repeated_group_bytes_raw"]
    metrics = (
        ("member_count", "Workspace members", report.workspace["member_count"], ""),
        ("group_count", "Conflict groups", conflicts["group_count"], ""),
        ("selector_count", "Selectors", conflicts["selector_count"], ""),
        ("unique_edge_count", "Unique conflict edges", conflicts["unique_edge_count"], ""),
        ("valid_activation_sets", "Compatible activation sets", valid,
         status if status == CountStatus.COUNT_LIMIT_REACHED else ""),
        ("repeated_group_bytes_raw", "Repeated group bytes (raw)", raw_bytes, ""),
    )
    kpis = "".join(
        f'<div class="metric"><dt>{label}</dt><dd data-metric="{key}">{_value(value)}</dd>'
        f'{f"<dd><small>{escape(note)}</small></dd>" if note else ""}</div>'
        for key, label, value, note in metrics
    )
    graph, member_ids = _render_graph(report)
    warnings = "".join(f"<li>{escape(warning)}</li>" for warning in report.warnings)
    warnings_html = f'<ul class="warnings">{warnings}</ul>' if warnings else '<p class="warnings">No warnings.</p>'
    span_status = "Available"
    if raw_bytes is None:
        span_status = "RAW_SPAN_UNAVAILABLE" if "RAW_SPAN_UNAVAILABLE" in report.warnings else "Unavailable"
    result = _value(valid) if status == CountStatus.EXACT else escape(status)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>LockFanout report</title>
<style>{_STYLE}</style>
</head>
<body>
<header>
  <div class="top">
    <div class="identity">
      <h1>LockFanout</h1>
      <div class="toolbar actions">
        <button type="button" id="print-report">Print report</button>
        <button type="button" id="download-report">Download JSON</button>
      </div>
    </div>
    <dl class="metadata">
      <div><dt>Workspace-relative project path</dt><dd><code>{escape(project)}</code></dd></div>
      <div><dt>Generated (UTC)</dt><dd><time id="generation-time" datetime="{generated}">{generated}</time></dd></div>
      <div><dt>Tool version</dt><dd>{escape(report.tool_version)}</dd></div>
      <div><dt>Root pyproject.toml SHA-256</dt><dd><code>{_value(inputs['pyproject_sha256'])}</code></dd></div>
      <div><dt>uv.lock SHA-256</dt><dd><code>{_value(inputs['uv_lock_sha256'])}</code></dd></div>
    </dl>
  </div>
</header>
<main>
  <dl class="kpis" aria-label="Key metrics">{kpis}</dl>
  <div class="overview">
    <section class="panel" aria-labelledby="graph-heading">
      <h2 id="graph-heading">Conflict graph</h2>{graph}
    </section>
    <section class="panel" aria-labelledby="ranking-heading">
      <h2 id="ranking-heading">Member contributions</h2>
      <p class="muted">Attributed repeated raw bytes</p>
      {_render_contributions(report, member_ids)}
    </section>
  </div>
  <section class="panel" aria-labelledby="groups-heading">
    <h2 id="groups-heading">Conflict groups</h2>{_render_group_table(report)}
  </section>
  <div class="notes">
    <section class="panel" aria-labelledby="count-heading">
      <h2 id="count-heading">Counting activation sets</h2>
      <dl class="facts">
        <dt>Raw candidates (2<sup>V</sup>)</dt><dd>{_value(conflicts['raw_candidate_subsets'])}</dd>
        <dt>Independent-set count</dt><dd>{result}</dd>
      </dl>
      <p class="count-note">{escape(report.count_note)}</p>
    </section>
    <section class="panel" aria-labelledby="quality-heading">
      <h2 id="quality-heading">Data quality and warnings</h2>
      <dl class="facts">
        <dt>Lock schema version</dt><dd>{_value(inputs['lock_schema_version'])}</dd>
        <dt>Raw byte spans</dt><dd>{span_status}</dd>
      </dl>
      {warnings_html}
    </section>
  </div>
</main>
<template id="report-json">{escape(render_json(report))}</template>
<script>{_SCRIPT}</script>
</body>
</html>
"""
END FILE: src/lockfanout/render_html.py

