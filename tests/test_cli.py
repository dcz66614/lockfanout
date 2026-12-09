import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from hashlib import sha256
from html import unescape
from itertools import combinations
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from lockfanout.analysis import analyze_project
from lockfanout.errors import ErrorCode, ExitCode
from lockfanout.render_json import render_json
from lockfanout.report_model import COUNT_NOTE
from scripts.verify_fixtures import input_hashes


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
WF01 = FIXTURES / "WF01"


class CLITest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_cli(self, *args, code=ExitCode.OK, command=None):
        if command is None:
            command = [sys.executable, "-m", "lockfanout"]
        result = subprocess.run(
            [*command, *map(str, args)], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        if code == ExitCode.OK:
            self.assertEqual(result.stderr, "")
        else:
            self.assertEqual(result.stdout, "")
        return result

    def write_project(self, tail=""):
        (self.temp / "pyproject.toml").write_text('[project]\nname = "demo"\n' + tail, encoding="utf-8")

    def test_version(self):
        result = self.run_cli("--version")
        self.assertEqual(result.stdout, "lockfanout 1.0.0\n")

    def test_console_script(self):
        scripts = Path(sys.executable).parent
        console = shutil.which("lockfanout", path=str(scripts))
        if console is None:
            self.skipTest("LockFanout console script is not installed in the active environment")
        result = self.run_cli("--version", command=[console])
        self.assertEqual(result.stdout, "lockfanout 1.0.0\n")
        result = self.run_cli("validate", "--project", WF01, command=[console])
        self.assertIn("Validation passed", result.stdout)

    def test_validate_wf01(self):
        project = shutil.copytree(WF01, self.temp / "workspace")
        contents = set(project.rglob("*"))
        result = self.run_cli("validate", "--project", project)
        self.assertIn("Workspace members: 2. Warnings: 0.", result.stdout)
        self.assertEqual(set(project.rglob("*")), contents)

    def test_validate_with_warning(self):
        self.write_project()
        result = self.run_cli("validate", "--project", self.temp)
        self.assertIn("Warnings: 1.", result.stdout)

    def test_validate_missing_project(self):
        result = self.run_cli("validate", "--project", self.temp / "missing", code=ExitCode.INPUT_ERROR)
        self.assertIn(ErrorCode.INPUT_ERROR, result.stderr)
        self.assertIn("pyproject.toml", result.stderr)

    def test_validate_invalid_toml_and_workspace(self):
        for tail, message in (
            ("bad = [\n", "invalid TOML"),
            ('\n[tool.uv]\nconflicts = [[{ package = "other" }]]\n', "unknown workspace package"),
        ):
            with self.subTest(message=message):
                self.write_project(tail)
                result = self.run_cli("validate", "--project", self.temp, code=ExitCode.INPUT_ERROR)
                self.assertIn(ErrorCode.INPUT_ERROR, result.stderr)
                self.assertIn(message, result.stderr)

    def test_validate_unsupported_lock_schema(self):
        self.write_project()
        (self.temp / "uv.lock").write_text("version = 99\n", encoding="utf-8")
        result = self.run_cli("validate", "--project", self.temp, code=ExitCode.UNSUPPORTED_LOCK_SCHEMA)
        self.assertIn(ErrorCode.UNSUPPORTED_LOCK_SCHEMA, result.stderr)
        self.assertIn("unsupported uv.lock version 99", result.stderr)

    def test_analyze_wf01_all_formats_and_input_hashes(self):
        project = shutil.copytree(WF01, self.temp / "workspace")
        inputs = sorted(path for path in project.rglob("*") if path.is_file())
        before = {path: sha256(path.read_bytes()).hexdigest() for path in inputs}
        expected = json.loads(render_json(analyze_project(project)))
        self.assertEqual(expected["conflicts"]["valid_activation_sets"], "3")

        for fmt in ("json", "md", "html"):
            with self.subTest(format=fmt):
                output = self.temp / f"report.{fmt}"
                output.write_text("old report", encoding="utf-8")
                self.run_cli("analyze", "--project", project, "--format", fmt, "--output", output)
                self.assertTrue(output.is_file())
                report = output.read_text(encoding="utf-8")
                self.assertIn(COUNT_NOTE, report)
                self.assertNotIn(project.as_posix(), report)
                if fmt == "json":
                    self.assertEqual(json.loads(report), expected)
                elif fmt == "md":
                    self.assertIn("| Compatible activation sets | 3 |", report)
                else:
                    embedded = re.search(r'<template id="report-json">(.*?)</template>', report, re.DOTALL)
                    self.assertIsNotNone(embedded)
                    self.assertEqual(json.loads(unescape(embedded[1])), expected)
                    self.assertNotRegex(
                        report, r"(?i)https?://|//cdn|<link\b|\b(?:src|srcset|href)\s*=\s*['\"]|"
                        r"\bfetch\s*\(|XMLHttpRequest|@import\b|\burl\s*\(",
                    )
                self.assertEqual({path: sha256(path.read_bytes()).hexdigest() for path in inputs}, before)

    def test_analyze_all_fixtures_matches_manifest_and_preserves_inputs(self):
        fixtures = shutil.copytree(FIXTURES, self.temp / "fixtures")
        entries = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
        before = input_hashes(fixtures)
        error_exits = {"INPUT_ERROR": 2, "UNSUPPORTED_LOCK_SCHEMA": 3}

        for entry in entries:
            fixture_id = entry["id"]
            with self.subTest(fixture=fixture_id):
                expected = entry["expected"]
                diagnostic = expected["error_contains"]
                code = error_exits[expected["outcome"]] if diagnostic is not None else 0
                output = self.temp / f"{fixture_id}.json"
                result = self.run_cli(
                    "analyze", "--project", fixtures / fixture_id, "--format", "json",
                    "--output", output, code=code,
                )
                if diagnostic is None:
                    self.assertTrue(output.is_file())
                else:
                    self.assertIn(diagnostic, result.stderr.replace("\\", "/"))
                    self.assertFalse(output.exists())

        self.assertDictEqual(input_hashes(fixtures), before)

    def test_stdout_and_absolute_paths_opt_in(self):
        project = shutil.copytree(WF01, self.temp / "workspace")
        for fmt in ("json", "md", "html"):
            with self.subTest(format=fmt):
                args = ("analyze", "--project", project, "--format", fmt)
                default = self.run_cli(*args).stdout
                self.assertNotIn(project.as_posix(), default)
                self.assertIn(COUNT_NOTE, default)
                if fmt == "json":
                    self.assertEqual(json.loads(default), json.loads(render_json(analyze_project(project))))
                included = self.run_cli(*args, "--include-absolute-paths").stdout
                self.assertIn(project.as_posix(), included)

    def test_invalid_format_and_output_argument_show_usage(self):
        for args in (("--format", "xml"), ("--format", "json", "--output")):
            with self.subTest(args=args):
                result = self.run_cli("analyze", "--project", WF01, *args, code=ExitCode.INPUT_ERROR)
                self.assertIn("usage:", result.stderr)
                self.assertIn(ErrorCode.INPUT_ERROR, result.stderr)

    def test_strict_count_limit_with_production_budget(self):
        # This connected, seeded graph reaches the unmodified 100,000-state cap.
        rng = Random(42)
        edges = [(left, right) for left, right in combinations(range(60), 2) if rng.random() < 0.15]
        self.write_project("\n[tool.uv]\nconflicts = [\n" + "".join(
            f'  [{{ extra = "{left}" }}, {{ extra = "{right}" }}],\n' for left, right in edges
        ) + "]\n")
        args = ("analyze", "--project", self.temp, "--format", "json")
        data = json.loads(self.run_cli(*args).stdout)
        self.assertEqual(data["conflicts"]["count_status"], ErrorCode.COUNT_LIMIT_REACHED)
        self.assertIsNone(data["conflicts"]["valid_activation_sets"])
        output = self.temp / "report.json"
        failure = self.run_cli(*args, "--strict", "--output", output, code=ExitCode.STRICT_ANALYSIS_FAILURE)
        self.assertIn(ErrorCode.COUNT_LIMIT_REACHED, failure.stderr)
        self.assertIn("analysis budget", failure.stderr)
        self.assertFalse(output.exists())

    def test_output_write_failure(self):
        parent = self.temp / "regular-file"
        parent.write_text("keep", encoding="utf-8")
        result = self.run_cli(
            "analyze", "--project", WF01, "--format", "json", "--output", parent / "report.json",
            code=ExitCode.OUTPUT_WRITE_FAILURE,
        )
        self.assertIn(ErrorCode.OUTPUT_WRITE_FAILURE, result.stderr)
        self.assertEqual(parent.read_text(encoding="utf-8"), "keep")

    def test_stdout_write_failure(self):
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as pipe:
            result = subprocess.run(
                [sys.executable, "-m", "lockfanout", "analyze", "--project", str(WF01), "--format", "json"],
                cwd=ROOT, stdout=pipe, stderr=subprocess.PIPE, encoding="utf-8", timeout=15,
            )
        self.assertEqual(result.returncode, ExitCode.OUTPUT_WRITE_FAILURE, result.stderr)
        self.assertIn(ErrorCode.OUTPUT_WRITE_FAILURE, result.stderr)

    def test_output_refuses_input_files_and_aliases(self):
        project = shutil.copytree(WF01, self.temp / "workspace")
        root = project / "pyproject.toml"
        member = project / "packages" / "member" / "pyproject.toml"
        lock = project / "uv.lock"
        symlink = self.temp / "symlink.json"
        symlink.symlink_to(member)
        hardlink = self.temp / "hardlink.json"
        hardlink.hardlink_to(lock)
        for output in (root, member, lock, symlink, hardlink):
            with self.subTest(output=output):
                before = sha256(output.read_bytes()).hexdigest()
                result = self.run_cli(
                    "analyze", "--project", project, "--format", "json", "--output", output,
                    code=ExitCode.OUTPUT_WRITE_FAILURE,
                )
                self.assertIn("would overwrite workspace input", result.stderr)
                self.assertEqual(sha256(output.read_bytes()).hexdigest(), before)
