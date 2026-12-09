import json
import tempfile
import unittest
from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from lockfanout import COUNT_NOTE, __version__
from lockfanout.analysis import analyze_project
from lockfanout.lockfile_reader import UnsupportedLockSchemaError
from lockfanout.pyproject_reader import InputError
from lockfanout.render_json import render_json
from lockfanout.render_markdown import render_markdown
from lockfanout.scenario_count import count_scenarios


WF01 = Path(__file__).resolve().parent / "fixtures" / "WF01"
PROJECT = '''[project]
name = "{name}"

[tool.uv]
conflicts = [[{{ extra = "cpu" }}, {{ extra = "cuda" }}]]
'''


def write_workspace(root, *, include_lock=True, repeated_owner="peer"):
    (root / "pyproject.toml").write_text(
        PROJECT.format(name="root") + '\n[tool.uv.workspace]\nmembers = ["peer"]\n',
        encoding="utf-8",
    )
    (root / "peer").mkdir()
    (root / "peer/pyproject.toml").write_text(PROJECT.format(name="peer"), encoding="utf-8")
    second_group = (
        f'[{{ extra = "cuda", package = "{repeated_owner}" }},\n'
        f'  {{ extra = "cpu", package = "{repeated_owner}" }}]'
    ).encode("utf-8")
    if include_lock:
        (root / "uv.lock").write_bytes(
            b'version = 1\nconflicts = [\n'
            b'[{package="root",extra="cpu"},{package="root",extra="cuda"}],\n'
            + second_group + b',\n]\n'
            b'[[package]]\nname = "root"\nversion = "0.1.0"\nsource = {virtual = "."}\n'
            b'[[package]]\nname = "peer"\nversion = "0.1.0"\nsource = {virtual = "peer"}\n'
        )
    return second_group


def table_rows(markdown, heading):
    section = markdown.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    rows = [line.strip("|").split("|") for line in section.splitlines() if line.startswith("|")]
    return [tuple(cell.strip() for cell in row) for row in rows[2:]]


class RendererTests(unittest.TestCase):
    def assert_metrics_match(self, data, markdown):
        conflicts = data["conflicts"]
        lockfile = data["lockfile"]
        expected = {
            "Workspace members": data["workspace"]["member_count"],
            "Conflict groups": conflicts["group_count"],
            "Selectors": conflicts["selector_count"],
            "Unique conflict edges": conflicts["unique_edge_count"],
            "Candidate subsets": conflicts["raw_candidate_subsets"],
            "Compatible activation sets": conflicts["valid_activation_sets"],
            "Count status": conflicts["count_status"],
            "Lock schema version": data["inputs"]["lock_schema_version"],
            "Lockfile bytes": lockfile["raw_bytes"],
            "Repeated group bytes (raw)": lockfile["repeated_group_bytes_raw"],
            "Repeated group bytes (canonical)": lockfile["repeated_group_bytes_canonical"],
            "Unattributed bytes": data["attribution"]["unattributed_bytes"],
        }
        self.assertEqual(dict(table_rows(markdown, "Metrics")), {
            key: "null" if value is None else str(value) for key, value in expected.items()
        })
        self.assertEqual(table_rows(markdown, "Member contribution ranking"), [
            (member["name"], str(member["bytes"])) for member in data["attribution"]["members"]
        ])

    def test_json_matches_spec_and_is_deterministic(self):
        report = analyze_project(WF01)
        output = render_json(report)
        self.assertEqual(output, render_json(report))
        data = json.loads(output)
        self.assertEqual(output, json.dumps(data, sort_keys=True, indent=2))
        self.assertEqual(data, {
            "schema": "lockfanout.report/1",
            "tool_version": __version__,
            "inputs": {
                "pyproject_sha256": sha256((WF01 / "pyproject.toml").read_bytes()).hexdigest(),
                "uv_lock_sha256": sha256((WF01 / "uv.lock").read_bytes()).hexdigest(),
                "lock_schema_version": 1,
            },
            "workspace": {
                "member_count": 2,
                "members": [
                    {"normalized_name": "wf01-root", "relative_path": ".", "is_root": True},
                    {"normalized_name": "wf01-member", "relative_path": "packages/member", "is_root": False},
                ],
            },
            "conflicts": {
                "group_count": 1,
                "selector_count": 2,
                "unique_edge_count": 1,
                "raw_candidate_subsets": "4",
                "valid_activation_sets": "3",
                "count_status": "EXACT",
            },
            "lockfile": {
                "raw_bytes": (WF01 / "uv.lock").stat().st_size,
                "repeated_group_bytes_raw": 0,
                "repeated_group_bytes_canonical": 0,
            },
            "attribution": {"members": [], "unattributed_bytes": 0},
            "warnings": [COUNT_NOTE],
        })
        for key in ("group_count", "selector_count", "unique_edge_count"):
            self.assertIs(type(data["conflicts"][key]), int)
        for key in ("raw_candidate_subsets", "valid_activation_sets"):
            self.assertIs(type(data["conflicts"][key]), str)
        for member in data["workspace"]["members"]:
            self.assertIs(type(member["is_root"]), bool)

    def test_wf01_markdown_matches_json_and_lists_group_sources(self):
        report = analyze_project(WF01)
        markdown = render_markdown(report)
        data = json.loads(render_json(report))
        self.assert_metrics_match(data, markdown)
        self.assertTrue(markdown.startswith("# LockFanout report\n"))
        self.assertIn(COUNT_NOTE, markdown)
        group_rows = table_rows(markdown, "Conflict groups")
        self.assertEqual([row[:2] for row in group_rows], [
            ("packages/member/pyproject.toml", "0"), ("uv.lock", "0")
        ])
        for digest in ("pyproject_sha256", "uv_lock_sha256"):
            self.assertIn(data["inputs"][digest], markdown)

    def test_duplicate_fixture_markdown_matches_json_with_nonzero_attribution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repeated_group = write_workspace(root)
            report = analyze_project(root)

        data = json.loads(render_json(report))
        self.assertEqual(data["conflicts"]["valid_activation_sets"], "9")
        self.assertEqual(data["conflicts"]["raw_candidate_subsets"], "16")
        self.assertEqual(data["lockfile"]["repeated_group_bytes_raw"], len(repeated_group))
        self.assertGreater(data["lockfile"]["repeated_group_bytes_canonical"], 0)
        self.assertEqual(data["attribution"]["members"], [{"name": "peer", "bytes": len(repeated_group)}])
        self.assert_metrics_match(data, render_markdown(report))

    def test_two_source_files_count_two_distinct_groups(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(PROJECT.format(name="root"), encoding="utf-8")
            (root / "uv.lock").write_text(
                'version = 1\nconflicts = [\n'
                '[{package="root", extra="cpu"}, {package="root", extra="cuda"}],\n'
                '[{package="root", extra="cpu"}, {package="root", group="cuda"}],\n]\n'
                '[[package]]\nname = "root"\nversion = "0.1.0"\nsource = {virtual = "."}\n',
                encoding="utf-8",
            )
            report = analyze_project(root)

        self.assertEqual(report.conflicts["group_count"], 2)

    def test_same_group_in_three_source_files_counts_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_workspace(root, include_lock=False)
            (root / "peer/pyproject.toml").write_text(
                '[project]\nname = "peer"\n'
                '[tool.uv]\nconflicts = [[{package="ROOT", extra="cuda"}, '
                '{package="root", extra="cpu"}, {package="root", extra="cpu"}]]\n',
                encoding="utf-8",
            )
            (root / "uv.lock").write_text(
                'version = 1\nconflicts = [[{package="root", extra="cpu"}, '
                '{package="root", extra="cuda"}]]\n'
                '[[package]]\nname = "root"\nversion = "0.1.0"\nsource = {virtual = "."}\n',
                encoding="utf-8",
            )
            report = analyze_project(root)

        self.assertEqual(report.conflicts["group_count"], 1)
        self.assertEqual(report.conflicts["selector_count"], 2)
        self.assertEqual(report.conflicts["unique_edge_count"], 1)
        self.assertEqual(report.conflicts["valid_activation_sets"], "3")
        self.assertEqual(report.warnings, ())
        self.assertEqual([row[0] for row in table_rows(render_markdown(report), "Conflict groups")], [
            "pyproject.toml", "peer/pyproject.toml", "uv.lock",
        ])

    def test_missing_lock_is_allowed_and_measurements_are_null(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_workspace(root, include_lock=False)
            report = analyze_project(root)

        data = json.loads(render_json(report))
        markdown = render_markdown(report)
        self.assertIsNone(data["inputs"]["uv_lock_sha256"])
        self.assertIsNone(data["inputs"]["lock_schema_version"])
        self.assertTrue(all(value is None for value in data["lockfile"].values()))
        self.assertEqual(data["conflicts"]["valid_activation_sets"], "9")
        [warning] = report.warnings
        self.assertIn("uv.lock is absent", warning)
        self.assertEqual(data["warnings"], [warning, COUNT_NOTE])
        self.assertIn(warning, markdown)
        self.assert_metrics_match(data, markdown)

    def test_count_limit_renders_null_in_both_formats(self):
        limited_counter = partial(count_scenarios, max_states_per_component=0)
        with patch("lockfanout.analysis.count_scenarios", limited_counter):
            report = analyze_project(WF01)
        data = json.loads(render_json(report))
        self.assertIsNone(data["conflicts"]["valid_activation_sets"])
        self.assertEqual(data["conflicts"]["count_status"], "COUNT_LIMIT_REACHED")
        self.assertIn("COUNT_LIMIT_REACHED", report.warnings)
        self.assert_metrics_match(data, render_markdown(report))

    def test_large_counts_stay_decimal_strings(self):
        report = analyze_project(WF01)
        raw = "1" + "0" * 5000
        valid = "9" * 5000
        report = replace(report, conflicts={
            **report.conflicts, "raw_candidate_subsets": raw, "valid_activation_sets": valid,
        })
        data = json.loads(render_json(report))
        self.assertEqual(data["conflicts"]["raw_candidate_subsets"], raw)
        self.assertEqual(data["conflicts"]["valid_activation_sets"], valid)
        self.assert_metrics_match(data, render_markdown(report))

    def test_mismatch_warnings_survive_and_unknown_member_bytes_are_unattributed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repeated_group = write_workspace(root, repeated_owner="outside")
            report = analyze_project(root)

        data = json.loads(render_json(report))
        markdown = render_markdown(report)
        self.assertEqual(data["warnings"], [*report.warnings, COUNT_NOTE])
        self.assertTrue(any("unknown lockfile package" in warning for warning in report.warnings))
        self.assertIn("uv.lock: conflict selector refers to unknown workspace member 'outside'.", report.warnings)
        self.assertIn(
            "Conflict groups differ between pyproject.toml and uv.lock (1 pyproject-only, 1 lockfile-only).",
            report.warnings,
        )
        for warning in report.warnings:
            self.assertIn(warning.replace("[", "&#91;"), markdown)
            self.assertNotIn(str(root), warning)
        self.assertEqual(data["conflicts"]["valid_activation_sets"], "27")
        self.assertEqual(data["attribution"], {"members": [], "unattributed_bytes": len(repeated_group)})

    def test_unavailable_raw_spans_stay_null(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_workspace(root)
            with patch("lockfanout.duplication._conflict_group_spans", return_value=None):
                report = analyze_project(root)

        data = json.loads(render_json(report))
        markdown = render_markdown(report)
        self.assertIsNone(data["lockfile"]["repeated_group_bytes_raw"])
        self.assertGreater(data["lockfile"]["repeated_group_bytes_canonical"], 0)
        self.assertIn("RAW_SPAN_UNAVAILABLE", data["warnings"])
        self.assertIn("- RAW_SPAN_UNAVAILABLE", markdown)
        self.assert_metrics_match(data, markdown)

    def test_invalid_input_and_unsupported_schema_raise_existing_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(InputError) as missing:
                analyze_project(root)
            self.assertEqual(missing.exception.exit_code, 2)

            write_workspace(root, include_lock=False)
            (root / "uv.lock").write_bytes(b"version = 99\n")
            with self.assertRaises(UnsupportedLockSchemaError) as unsupported:
                analyze_project(root)
            self.assertEqual(unsupported.exception.exit_code, 3)

            (root / "uv.lock").write_bytes(b"version = [\n")
            with self.assertRaises(InputError) as malformed:
                analyze_project(root)
            self.assertEqual(malformed.exception.exit_code, 2)
