import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest.mock import patch

from lockfanout.errors import ErrorCode, ExitCode
from lockfanout.lockfile_reader import (
    MAX_TOML_BYTES,
    SUPPORTED_LOCK_VERSIONS,
    UnsupportedLockSchemaError,
    read_lockfile,
)
from lockfanout.pyproject_reader import InputError, read_pyproject
from lockfanout.report_model import ConflictDeclaration, Selector, SelectorKind


class LockfileSchemaTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory(dir=Path(__file__).resolve().parent))
        self.path = Path(temporary) / "uv.lock"

    def write_lock(self, content):
        self.path.write_bytes(dedent(content).encode("utf-8"))
        return self.path

    def test_version_one_with_revision_and_byte_identity(self):
        content = b"version = 1\r\nrevision = 5\r\n# caf\xc3\xa9\r\n"
        self.path.write_bytes(content)

        record = read_lockfile(str(self.path))

        self.assertEqual(SUPPORTED_LOCK_VERSIONS, (1,))
        self.assertEqual(record.lock_schema_version, 1)
        self.assertEqual(record.lock_revision, 5)
        self.assertEqual(record.raw_bytes, len(content))
        self.assertEqual(record.sha256, sha256(content).hexdigest())
        self.assertEqual(self.path.read_bytes(), content)

    def test_version_one_without_revision_or_conflicts(self):
        record = read_lockfile(self.write_lock("version = 1\n"))

        self.assertEqual(record.lock_schema_version, 1)
        self.assertIsNone(record.lock_revision)
        self.assertEqual(record.conflicts, [])
        self.assertEqual(record.package_map, {})
        self.assertEqual(record.warnings, ())

    def test_unsupported_versions_fail_before_parsing_conflicts(self):
        for version_line in ("", "version = 2\n", 'version = "1"\n',
                             "version = true\n", "version = 1.0\n"):
            with self.subTest(version_line=version_line):
                path = self.write_lock(version_line + 'conflicts = "invalid shape"\n')
                with self.assertRaises(UnsupportedLockSchemaError) as caught:
                    read_lockfile(path)
                self.assertEqual(caught.exception.code, ErrorCode.UNSUPPORTED_LOCK_SCHEMA)
                self.assertEqual(caught.exception.exit_code, ExitCode.UNSUPPORTED_LOCK_SCHEMA)

    def test_conflict_selectors_use_shared_normalization_and_provenance(self):
        path = self.write_lock("""
            version = 1
            conflicts = [
                [
                    { package = "Demo._Pkg", extra = "Fast_Path" },
                    { group = "Dev_Group" },
                    { package = "DEMO-PKG" },
                ],
                [
                    { package = "Demo._Pkg", group = "qa" },
                    { package = "other", extra = "tiny" },
                    { extra = "ambiguous" },
                ],
                [{ extra = "cpu" }, { group = "qa" }],
            ]

            [[package]]
            name = "demo-pkg"
            version = "1.0"
            source = { editable = "." }

            [[package]]
            name = "other"
            version = "1.0"
            source = { editable = "other" }
        """)

        record = read_lockfile(path)

        source = path.as_posix()
        self.assertEqual(record.conflicts, [
            ConflictDeclaration(source, "demo-pkg", 0, (
                Selector("demo-pkg", SelectorKind.EXTRA, "Fast_Path", "demo-pkg"),
                Selector("demo-pkg", SelectorKind.GROUP, "Dev_Group", "demo-pkg"),
                Selector("demo-pkg", SelectorKind.PACKAGE, None, "demo-pkg"),
            )),
            ConflictDeclaration(source, None, 1, (
                Selector("demo-pkg", SelectorKind.GROUP, "qa", "demo-pkg"),
                Selector("other", SelectorKind.EXTRA, "tiny", "other"),
                Selector("", SelectorKind.EXTRA, "ambiguous", None),
            )),
            ConflictDeclaration(source, None, 2, (
                Selector("", SelectorKind.EXTRA, "cpu", None),
                Selector("", SelectorKind.GROUP, "qa", None),
            )),
        ])
        self.assertEqual(record.warnings, ())

    def test_selector_rejects_extra_and_group(self):
        path = self.write_lock("""
            version = 1
            conflicts = [[{ extra = "fast", group = "dev" }]]
        """)
        with self.assertRaisesRegex(InputError, r"conflicts\[0\]\[0\].*both extra and group") as caught:
            read_lockfile(path)
        self.assertEqual(caught.exception.code, ErrorCode.INPUT_ERROR)

    def test_invalid_conflicts_shapes_are_input_errors(self):
        for conflicts in ('"invalid"', '[{ extra = "fast" }]', '[[{ extra = 1 }]]'):
            with self.subTest(conflicts=conflicts):
                path = self.write_lock(f"version = 1\nconflicts = {conflicts}\n")
                with self.assertRaisesRegex(InputError, "conflicts"):
                    read_lockfile(path)

    def test_workspace_packages_and_registry_versions(self):
        path = self.write_lock("""
            version = 1

            [[package]]
            name = "My_Lib"
            version = "1.2.3"
            source = { editable = "packages/lib" }
            dependencies = [{ name = "registry-lib" }]

            [[package]]
            name = "my-lib"
            version = "1.0.0"
            source = { registry = "https://example.invalid/simple" }

            [[package]]
            name = "registry-lib"
            version = "2.0"
            source = { registry = "https://example.invalid/simple" }
            dependencies = [{ name = "other" }]

            [[package]]
            name = "registry-lib"
            version = "3.0"
            source = { registry = "https://example.invalid/simple" }
        """)

        self.assertEqual(read_lockfile(path).package_map, {
            "my-lib": {
                "version": "1.2.3",
                "source": {"editable": "packages/lib"},
                "dependencies": [{"name": "registry-lib"}],
            },
            "registry-lib": {"version": "2.0"},
        })

    def test_unknown_packages_warn_when_package_tables_are_unavailable(self):
        for package_line in ("", "package = {}\n", "package = [{ name = 'Incomplete' }]\n"):
            with self.subTest(package_line=package_line):
                path = self.write_lock(
                    "version = 1\n"
                    'conflicts = [[{ package = "Missing_Pkg", extra = "fast" }]]\n'
                    + package_line
                )
                record = read_lockfile(path)
                self.assertEqual(record.package_map, {})
                self.assertEqual(record.conflicts[0].source_member, "missing-pkg")
                self.assertEqual(record.warnings, (
                    f"{path.as_posix()}: conflicts[0][0].package: "
                    "unknown lockfile package 'missing-pkg'",
                ))

    def test_conflicts_inside_package_table_are_ignored(self):
        path = self.write_lock("""
            version = 1
            [[package]]
            name = "demo"
            version = "0.1"
            conflicts = "package metadata"
        """)
        self.assertEqual(read_lockfile(path).conflicts, [])

    def test_byte_limit_at_boundary_and_above(self):
        self.assertEqual(MAX_TOML_BYTES, 32 * 1024 * 1024)
        content = "version = 1\n"
        limit = len(content.encode("utf-8"))
        with patch("lockfanout.lockfile_reader.MAX_TOML_BYTES", limit):
            path = self.write_lock(content)
            self.assertEqual(read_lockfile(path).raw_bytes, limit)
            path.write_bytes(content.encode("utf-8") + b" ")
            with self.assertRaisesRegex(InputError, f"exceeds {limit} bytes") as caught:
                read_lockfile(path)
            self.assertEqual(caught.exception.exit_code, ExitCode.INPUT_ERROR)

    def test_rejects_invalid_toml_and_revision(self):
        for content, message in (
            ("version = [", "invalid TOML"),
            ('version = 1\nrevision = "5"\n', "revision must be an integer"),
        ):
            with self.subTest(content=content):
                with self.assertRaisesRegex(InputError, message):
                    read_lockfile(self.write_lock(content))

    def test_rejects_lockfile_symlink_outside_workspace(self):
        target = self.write_lock("version = 1\n")
        workspace = target.parent / "workspace"
        workspace.mkdir()
        link = workspace / target.name
        link.symlink_to(target)

        with self.assertRaisesRegex(InputError, "outside the workspace root"):
            read_lockfile(link)

    def test_wf01_lockfile_matches_workspace_declaration(self):
        fixture = Path(__file__).resolve().parent / "fixtures" / "WF01"
        lockfile = read_lockfile(fixture / "uv.lock")
        _, project_conflicts = read_pyproject(fixture / "packages/member/pyproject.toml")

        self.assertEqual(lockfile.lock_schema_version, 1)
        self.assertEqual(lockfile.lock_revision, 5)
        self.assertEqual(set(lockfile.package_map), {"wf01-root", "wf01-member"})
        self.assertEqual(lockfile.package_map["wf01-member"]["source"], {"virtual": "packages/member"})
        self.assertEqual(len(lockfile.conflicts), 1)
        self.assertEqual(lockfile.conflicts[0].selectors, project_conflicts[0].selectors)
        self.assertEqual(lockfile.warnings, ())
