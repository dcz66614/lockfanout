import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest.mock import patch

from lockfanout import (
    ConflictDeclaration,
    ErrorCode,
    ExitCode,
    Selector,
    SelectorKind,
    WorkspaceMember,
)
from lockfanout.discovery import discover_workspace
from lockfanout.pyproject_reader import InputError, read_pyproject


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory(dir=Path(__file__).resolve().parent))
        self.root = Path(temporary) / "workspace"

    def project(self, directory, name, tables=""):
        path = directory / "pyproject.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[project]\nname = {json.dumps(name)}\n" + dedent(tables), encoding="utf-8")
        return path

    def workspace(self, *members, exclude=()):
        return self.project(
            self.root,
            "Root_Project",
            f"\n[tool.uv.workspace]\nmembers = {json.dumps(members)}\nexclude = {json.dumps(exclude)}\n",
        )

    def assert_input_error(self, message, operation, *args):
        with self.assertRaisesRegex(InputError, message) as caught:
            operation(*args)
        self.assertEqual(caught.exception.code, ErrorCode.INPUT_ERROR)
        self.assertEqual(caught.exception.exit_code, ExitCode.INPUT_ERROR)

    def test_glob_sorting_and_exclusion(self):
        self.workspace("packages/**/p-*", "-first", exclude=("packages/**/p-skip*",))
        for path, name in (
            ("packages/z/p-z", "z"),
            ("packages/p-a", "a"),
            ("packages/p-skip-top", "excluded_top"),
            ("packages/z/p-skip-nested", "excluded_nested"),
            ("-first", "first"),
        ):
            self.project(self.root / path, name)
        (self.root / "packages/p-unrelated").mkdir()
        (self.root / "packages/p-file").touch()

        self.assertEqual(
            [member.relative_path for member in discover_workspace(self.root)],
            [".", "-first", "packages/p-a", "packages/z/p-z"],
        )

    def test_end_to_end_root_and_two_members(self):
        root_file = self.project(
            self.root,
            "Root...__Project",
            """
            [tool.uv]
            conflicts = [[{package = "MEMBER..Z", extra = "fast"}, {group = "dev"}]]

            [tool.uv.workspace]
            members = ["packages/*"]

            [dependency-groups]
            dev = []
            """,
        )
        z_file = self.project(self.root / "packages/z", "Member_.-Z", """
            [project.optional-dependencies]
            fast = []
            """)
        a_file = self.project(self.root / "packages/a", "MEMBER_A", """
            [project.optional-dependencies]
            tiny = []

            [dependency-groups]
            qa = []

            [tool.uv]
            conflicts = [
                [{extra = "tiny"}, {package = "ROOT_PROJECT", group = "dev"}],
                [{package = "member-z"}, {group = "qa"}],
            ]
            """)
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (root_file, a_file, z_file)}

        self.assertEqual(discover_workspace(self.root), [
            WorkspaceMember("root-project", ".", True, before[root_file]),
            WorkspaceMember("member-a", "packages/a", False, before[a_file]),
            WorkspaceMember("member-z", "packages/z", False, before[z_file]),
        ])
        root, root_declarations = read_pyproject(root_file, source_file="pyproject.toml")
        self.assertEqual(root.dependency_groups, ("dev",))
        self.assertEqual(root_declarations, [
            ConflictDeclaration("pyproject.toml", "root-project", 0, (
                Selector("member-z", SelectorKind.EXTRA, "fast", "member-z"),
                Selector("root-project", SelectorKind.GROUP, "dev", "root-project"),
            )),
        ])
        project, declarations = read_pyproject(a_file, source_file="packages/a/pyproject.toml")
        self.assertEqual(project.normalized_name, "member-a")
        self.assertEqual(project.extras, ("tiny",))
        self.assertEqual(project.dependency_groups, ("qa",))
        self.assertEqual(project.project_file_sha256, before[a_file])
        self.assertEqual(declarations, [
            ConflictDeclaration("packages/a/pyproject.toml", "member-a", 0, (
                Selector("member-a", SelectorKind.EXTRA, "tiny", "member-a"),
                Selector("root-project", SelectorKind.GROUP, "dev", "root-project"),
            )),
            ConflictDeclaration("packages/a/pyproject.toml", "member-a", 1, (
                Selector("member-z", SelectorKind.PACKAGE, None, "member-z"),
                Selector("member-a", SelectorKind.GROUP, "qa", "member-a"),
            )),
        ])
        for path, digest in before.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_rejects_duplicate_normalized_names(self):
        self.workspace("packages/*")
        self.project(self.root / "packages/a", "Root..._Project")
        self.assert_input_error("duplicate normalized project name 'root-project'", discover_workspace, self.root)

    def test_rejects_duplicate_member_paths_from_overlapping_globs(self):
        self.workspace("packages/*", "packages/a")
        self.project(self.root / "packages/a", "member-a")
        self.assert_input_error("duplicate member path", discover_workspace, self.root)

    def test_rejects_duplicate_resolved_member_path(self):
        self.workspace("packages/*")
        member = self.project(self.root / "packages/a", "member-a")
        (member.parent.parent / "alias").symlink_to(member.parent, target_is_directory=True)
        self.assert_input_error("duplicate member path", discover_workspace, self.root)

    def test_accepts_member_symlink_inside_root(self):
        self.workspace("linked")
        member = self.project(self.root / "packages/a", "member-a")
        (self.root / "linked").symlink_to(member.parent, target_is_directory=True)
        self.assertEqual(
            [entry.relative_path for entry in discover_workspace(self.root)],
            [".", "packages/a"],
        )

    def test_rejects_selector_with_extra_and_group(self):
        path = self.project(self.root, "root", """
            [tool.uv]
            conflicts = [[{extra = "fast", group = "test"}]]
            """)
        self.assert_input_error(
            r"conflicts\[0\]\[0\].*both extra and group", read_pyproject, path,
        )

    def test_rejects_other_invalid_selector_shapes(self):
        for selector in ('{}', '{unexpected = "x"}', '{extra = 1}', '{package = ""}', '"fast"'):
            with self.subTest(selector=selector):
                path = self.project(self.root, "root", f"""
                    [tool.uv]
                    conflicts = [[{selector}]]
                    """)
                self.assert_input_error(r"conflicts\[0\]\[0\]", read_pyproject, path)

    def test_rejects_unknown_package_in_member_conflict(self):
        self.workspace("member")
        self.project(self.root / "member", "member", """
            [tool.uv]
            conflicts = [[{extra = "fast"}, {package = "Missing_Package", group = "dev"}]]
            """)
        self.assert_input_error(
            r"member/pyproject.toml: tool.uv.conflicts\[0\]\[1\].*'missing-package'",
            discover_workspace,
            self.root,
        )

    def test_rejects_escaping_member_symlink_before_traversal(self):
        outside = self.root.parent / "outside"
        self.project(outside / "nested", "outside")
        self.workspace("packages/*/nested")
        packages = self.root / "packages"
        packages.mkdir()
        (packages / "escape").symlink_to(outside, target_is_directory=True)
        self.assert_input_error("escape.*outside the workspace root", discover_workspace, self.root)

    def test_rejects_escaping_pyproject_symlinks(self):
        outside = self.project(self.root.parent / "outside", "outside")
        root_file = self.workspace("member")
        member = self.root / "member"
        member.mkdir()
        (member / "pyproject.toml").symlink_to(outside)
        self.assert_input_error("member/pyproject.toml.*outside the workspace root", discover_workspace, self.root)
        root_file.unlink()
        root_file.symlink_to(outside)
        self.assert_input_error("workspace/pyproject.toml.*outside the workspace root", discover_workspace, self.root)

    def test_rejects_escaping_literal_path(self):
        self.workspace("../outside")
        self.assert_input_error("outside the workspace root", discover_workspace, self.root)

    def test_rejects_invalid_toml(self):
        path = self.project(self.root, "root", "[tool.uv")
        self.assert_input_error("pyproject.toml: invalid TOML", read_pyproject, path)

    def test_toml_byte_limit_at_boundary_and_above(self):
        path = self.project(self.root, "root")
        size = path.stat().st_size
        with patch("lockfanout.pyproject_reader.MAX_TOML_BYTES", size):
            self.assertEqual(read_pyproject(path)[0].normalized_name, "root")
            with path.open("ab") as stream:
                stream.write(b" ")
            self.assert_input_error(f"exceeds {size} bytes", read_pyproject, path)
            self.assert_input_error(f"exceeds {size} bytes", discover_workspace, self.root)

    def test_workspace_member_limit_at_boundary_and_above(self):
        self.workspace("packages/*")
        self.project(self.root / "packages/a", "a")
        self.project(self.root / "packages/b", "b")
        with patch("lockfanout.discovery.MAX_WORKSPACE_MEMBERS", 2):
            self.assertEqual(len(discover_workspace(self.root)), 3)
            self.project(self.root / "packages/c", "c")
            self.assert_input_error("workspace exceeds 2 members", discover_workspace, self.root)

    def test_fixture_wf01(self):
        root = Path(__file__).resolve().parent / "fixtures" / "WF01"
        self.assertEqual(
            [member.normalized_name for member in discover_workspace(root)],
            ["wf01-root", "wf01-member"],
        )
        project, declarations = read_pyproject(root / "packages/member/pyproject.toml")
        self.assertEqual(project.extras, ("cpu", "cuda"))
        self.assertEqual(len(declarations), 1)
        self.assertEqual(
            [(selector.kind, selector.value) for selector in declarations[0].selectors],
            [(SelectorKind.EXTRA, "cpu"), (SelectorKind.EXTRA, "cuda")],
        )
