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
