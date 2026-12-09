import json
import unittest
from dataclasses import asdict, fields

from lockfanout import (
    REPORT_SCHEMA,
    AnalysisReport,
    Attribution,
    ConflictDeclaration,
    ConflictGraph,
    CountStatus,
    DuplicateGroup,
    ErrorCode,
    ExitCode,
    ScenarioCount,
    Selector,
    SelectorKind,
    WorkspaceMember,
    exit_code_for,
)


class ContractTest(unittest.TestCase):
    def test_frozen_field_names(self):
        contracts = {
            WorkspaceMember: "normalized_name relative_path is_root project_file_sha256",
            Selector: "package_name kind value owner_member",
            ConflictDeclaration: "source_file source_member group_index selectors",
            ConflictGraph: "vertices unique_edges edge_provenance components",
            ScenarioCount: "raw_candidate_subsets valid_activation_sets status states_visited",
            DuplicateGroup: (
                "canonical_signature raw_start raw_end raw_bytes canonical_bytes "
                "repeat_ordinal member_owners"
            ),
            Attribution: "member_bytes unattributed_bytes total_repeated_bytes",
            AnalysisReport: "schema tool_version inputs workspace conflicts lockfile attribution warnings",
        }
        for model, names in contracts.items():
            with self.subTest(model=model.__name__):
                self.assertEqual([item.name for item in fields(model)], names.split())

    def test_enum_values(self):
        self.assertEqual({kind.value for kind in SelectorKind}, {"package", "extra", "group"})
        self.assertEqual(
            {status.value for status in CountStatus}, {"EXACT", "COUNT_LIMIT_REACHED"}
        )

    def test_exact_big_integers_round_trip_as_decimal_strings(self):
        raw = "1" + "0" * 5000
        valid = "9" * 4999
        result = ScenarioCount(raw, valid, CountStatus.EXACT, 7)
        self.assertEqual(
            json.loads(json.dumps(asdict(result))),
            {
                "raw_candidate_subsets": raw,
                "valid_activation_sets": valid,
                "status": "EXACT",
                "states_visited": 7,
            },
        )

    def test_limited_count_round_trips_as_null(self):
        result = ScenarioCount("18446744073709551616", None, CountStatus.COUNT_LIMIT_REACHED, 100)
        payload = json.loads(json.dumps(asdict(result)))
        self.assertEqual(payload["raw_candidate_subsets"], "18446744073709551616")
        self.assertEqual(payload["status"], "COUNT_LIMIT_REACHED")
        self.assertIsNone(payload["valid_activation_sets"])

    def test_invalid_counts_are_rejected(self):
        invalid_counts = (
            (2**64, "1", CountStatus.EXACT),
            ("4", 2**64, CountStatus.EXACT),
            ("4", None, CountStatus.EXACT),
            ("4", "3", CountStatus.COUNT_LIMIT_REACHED),
            ("4", "3", "UNKNOWN"),
            ("4e0", "3", CountStatus.EXACT),
            ("٤", "3", CountStatus.EXACT),
        )
        for raw, valid, status in invalid_counts:
            with self.subTest(raw=raw, valid=valid, status=status):
                with self.assertRaises(ValueError):
                    ScenarioCount(raw, valid, status, 0)

    def test_error_and_exit_code_mapping(self):
        self.assertEqual({code.value for code in ExitCode}, {0, 2, 3, 4, 5})
        self.assertEqual(ErrorCode.UNSUPPORTED_LOCK_SCHEMA.value, "UNSUPPORTED_LOCK_SCHEMA")
        self.assertEqual(ErrorCode.RAW_SPAN_UNAVAILABLE.value, "RAW_SPAN_UNAVAILABLE")
        expected = {
            None: (0, 0),
            ErrorCode.INPUT_ERROR: (2, 2),
            ErrorCode.UNSUPPORTED_LOCK_SCHEMA: (3, 3),
            ErrorCode.COUNT_LIMIT_REACHED: (0, 4),
            ErrorCode.RAW_SPAN_UNAVAILABLE: (0, 4),
            ErrorCode.OUTPUT_WRITE_FAILURE: (5, 5),
        }
        self.assertEqual(set(expected) - {None}, set(ErrorCode))
        for condition, (normal_exit, strict_exit) in expected.items():
            with self.subTest(condition=condition):
                self.assertEqual(exit_code_for(condition), normal_exit)
                self.assertEqual(exit_code_for(condition, strict=True), strict_exit)

    def test_report_schema_and_wire_shape(self):
        member = WorkspaceMember("root", ".", True, "a" * 64)
        report = self.make_report("18446744073709551616", None, CountStatus.COUNT_LIMIT_REACHED, member)
        payload = json.loads(json.dumps(asdict(report)))
        self.assertEqual(REPORT_SCHEMA, "lockfanout.report/1")
        self.assertEqual(payload["schema"], REPORT_SCHEMA)
        self.assertEqual(payload["tool_version"], "1.0.0")
        self.assertEqual(payload["inputs"]["pyproject_sha256"], member.project_file_sha256)
        self.assertEqual(payload["workspace"]["members"], [asdict(member)])
        self.assertEqual(payload["conflicts"]["raw_candidate_subsets"], "18446744073709551616")
        self.assertIsNone(payload["conflicts"]["valid_activation_sets"])
        self.assertEqual(payload["conflicts"]["count_status"], "COUNT_LIMIT_REACHED")
        self.assertEqual(payload["warnings"], ["COUNT_LIMIT_REACHED"])
        self.assertIn("number of independent sets", report.count_note)
        self.assertIn("Neither count measures uv resolver internal search nodes.", report.count_note)

    def test_report_rejects_numeric_big_counts(self):
        member = WorkspaceMember("root", ".", True, "a" * 64)
        with self.assertRaises(ValueError):
            self.make_report(2**64, None, CountStatus.COUNT_LIMIT_REACHED, member)

    @staticmethod
    def make_report(raw, valid, status, member):
        return AnalysisReport(
            tool_version="1.0.0",
            inputs={
                "pyproject_sha256": member.project_file_sha256,
                "uv_lock_sha256": "b" * 64,
                "lock_schema_version": 1,
            },
            workspace={"member_count": 1, "members": (member,)},
            conflicts={
                "group_count": 1,
                "selector_count": 64,
                "unique_edge_count": 2016,
                "raw_candidate_subsets": raw,
                "valid_activation_sets": valid,
                "count_status": status,
            },
            lockfile={
                "raw_bytes": 12345,
                "repeated_group_bytes_raw": 0,
                "repeated_group_bytes_canonical": 0,
            },
            attribution={"members": [], "unattributed_bytes": 0},
            warnings=("COUNT_LIMIT_REACHED",),
        )
