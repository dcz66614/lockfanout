import unittest
from pathlib import Path

from lockfanout.attribution import attribute_bytes, ranked_members
from lockfanout.discovery import discover_workspace
from lockfanout.duplication import DuplicationResult, measure_duplication
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.report_model import Attribution, DuplicateGroup


_WF01 = Path(__file__).resolve().parent / "fixtures" / "WF01"


def _group(raw_bytes, *owners, ordinal=1, signature="signature"):
    return DuplicateGroup(
        canonical_signature=signature,
        raw_start=0 if raw_bytes is not None else None,
        raw_end=raw_bytes,
        raw_bytes=raw_bytes,
        canonical_bytes=50,
        repeat_ordinal=ordinal,
        member_owners=owners,
    )


class AttributionTests(unittest.TestCase):
    def test_single_member_gets_all_repeat_bytes_and_baseline_is_excluded(self):
        baseline = _group(103, "baseline", "baseline", ordinal=0)
        repeat = _group(91, "member-a", "member-a")
        result = DuplicationResult([baseline, repeat], 91, 50, "OK")

        self.assertEqual(attribute_bytes(result), Attribution({"member-a": 91}, 0, 91))

    def test_members_with_equal_selector_counts_split_evenly(self):
        repeat = _group(96, "member-b", "member-a", "member-b", "member-a")
        result = DuplicationResult([repeat], 96, 50, "OK")

        self.assertEqual(
            attribute_bytes(result), Attribution({"member-a": 48, "member-b": 48}, 0, 96)
        )

    def test_member_shares_are_proportional_to_selector_counts(self):
        repeat = _group(96, "member-a", "member-b", "member-b")
        result = DuplicationResult([repeat], 96, 50, "OK")

        self.assertEqual(
            attribute_bytes(result), Attribution({"member-a": 32, "member-b": 64}, 0, 96)
        )

    def test_odd_bytes_go_one_each_in_normalized_name_order(self):
        repeat = _group(101, "zeta", "beta-member", "alpha-member")
        result = DuplicationResult([repeat], 101, 50, "OK")

        self.assertEqual(
            attribute_bytes(result),
            Attribution({"alpha-member": 34, "beta-member": 34, "zeta": 33}, 0, 101),
        )

    def test_unmapped_selectors_receive_their_share(self):
        repeat = _group(101, None, "member-a", None, "member-a")
        result = DuplicationResult([repeat], 101, 50, "OK")

        self.assertEqual(attribute_bytes(result), Attribution({"member-a": 51}, 50, 101))

    def test_no_mapped_selectors_leaves_all_bytes_unattributed(self):
        for owners in [(), (None, None)]:
            with self.subTest(owners=owners):
                result = DuplicationResult([_group(81, *owners)], 81, 50, "OK")
                self.assertEqual(attribute_bytes(result), Attribution({}, 81, 81))

    def test_mixed_groups_conserve_total_raw_bytes(self):
        groups = [
            _group(90, "member-a", "member-a", "member-a", ordinal=0),
            _group(91, "member-b", "member-a", None),
            _group(93, "member-b", "member-b", None, ordinal=2),
            _group(58, "member-a", ordinal=0, signature="other"),
            _group(55, None, signature="other"),
        ]
        result = DuplicationResult(groups, 239, 150, "OK")

        attribution = attribute_bytes(result)

        self.assertEqual(attribution, Attribution({"member-a": 31, "member-b": 92}, 116, 239))
        self.assertEqual(
            sum(attribution.member_bytes.values()) + attribution.unattributed_bytes,
            result.repeated_group_bytes_raw,
        )

    def test_inconsistent_total_raises(self):
        result = DuplicationResult([_group(90, "member-a")], 91, 50, "OK")

        with self.assertRaises(AssertionError):
            attribute_bytes(result)

    def test_successful_scan_with_missing_repeat_bytes_raises(self):
        result = DuplicationResult([_group(None, "member-a")], 0, 50, "OK")

        with self.assertRaises(AssertionError):
            attribute_bytes(result)

    def test_empty_duplication_has_zero_attribution(self):
        self.assertEqual(attribute_bytes(DuplicationResult([], 0, 0, "OK")), Attribution({}, 0, 0))

    def test_unavailable_raw_spans_do_not_use_canonical_bytes(self):
        result = DuplicationResult(
            [_group(None, "member-a")], 0, 50, "RAW_SPAN_UNAVAILABLE"
        )

        self.assertEqual(attribute_bytes(result), Attribution({}, 0, 0))

    def test_ranking_is_by_descending_bytes_then_ascending_name(self):
        attribution = Attribution({"zeta": 60, "beta-member": 11, "alpha-member": 11}, 8, 90)

        self.assertEqual(
            ranked_members(attribution), [("zeta", 60), ("alpha-member", 11), ("beta-member", 11)]
        )

    def test_wf01_single_occurrence_has_zero_attribution(self):
        members = {member.normalized_name for member in discover_workspace(_WF01)}
        path = _WF01 / "uv.lock"
        result = measure_duplication(path.read_bytes(), read_lockfile(path).conflicts)

        self.assertEqual(result.raw_span_status, "OK")
        self.assertEqual(len(result.groups), 1)
        group = result.groups[0]
        self.assertEqual(group.repeat_ordinal, 0)
        self.assertGreater(group.raw_bytes, 0)
        self.assertTrue(set(group.member_owners) <= members)
        self.assertEqual(result.repeated_group_bytes_raw, 0)
        self.assertEqual(attribute_bytes(result), Attribution({}, 0, 0))
