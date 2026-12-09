import json
import tomllib
import unittest
from pathlib import Path

from lockfanout.duplication import measure_duplication
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.report_model import ConflictDeclaration, Selector, SelectorKind
from lockfanout.toml_spans import find_conflicts_spans


_WF01 = Path(__file__).resolve().parent / "fixtures" / "WF01" / "uv.lock"


def _declaration(index, package, *values):
    selectors = tuple(Selector(package, SelectorKind.EXTRA, value, None) for value in values)
    return ConflictDeclaration("uv.lock", None, index, selectors)


class ConflictsSpanTests(unittest.TestCase):
    def test_wf01_exact_array_and_group_byte_spans(self):
        raw = _WF01.read_bytes()
        assignment = raw.index(b"conflicts = ")
        expected_start = raw.index(b"[[", assignment)
        expected_end = raw.index(b"]]", expected_start) + len(b"]]")
        expected_array = raw[expected_start:expected_end]

        [(start, end)] = find_conflicts_spans(raw)
        self.assertEqual((start, end), (expected_start, expected_end))
        self.assertEqual(end - start, len(expected_array.decode("utf-8").encode("utf-8")))
        self.assertEqual(raw[start:end], expected_array)
        self.assertEqual(
            tomllib.loads("value = " + raw[start:end].decode("utf-8"))["value"],
            tomllib.loads(raw.decode("utf-8"))["conflicts"],
        )

        result = measure_duplication(raw, read_lockfile(_WF01).conflicts)
        self.assertEqual(result.raw_span_status, "OK")
        [group] = result.groups
        self.assertEqual((group.raw_start, group.raw_end), (expected_start + 1, expected_end - 1))
        self.assertEqual(group.raw_bytes, len(expected_array[1:-1].decode("utf-8").encode("utf-8")))
        self.assertEqual(group.member_owners, ("wf01-member", "wf01-member"))
        self.assertEqual(result.repeated_group_bytes_raw, 0)

    def test_decoys_are_excluded_in_root_and_named_tables(self):
        decoys = {
            "basic string": b'value = "conflicts = [[0]]"\n',
            "line comment": b"# conflicts = [[0]]\n",
            "multiline basic string": b'value = """\nconflicts = [[0]]\n"""\n',
            "multiline literal string": b"value = '''\nconflicts = [[0]]\n'''\n",
            "array of tables": b'[[package]]\nconflicts = [[0]]\n',
            "named table": b'[package]\nconflicts = [[0]]\n',
            "escaped quote": br'value = "\" conflicts = [[0]]"' + b"\n",
            "nested key": b'options."conflicts" = [[0]]\n',
            "nested array": b'options = [\n  {conflicts = [[0]]},\n]\n',
        }
        real = b"conflicts = [[1]]\n"
        for name, decoy in decoys.items():
            with self.subTest(name=name):
                self.assertNotIn("conflicts", tomllib.loads(decoy.decode("utf-8")))
                self.assertEqual(find_conflicts_spans(decoy), [])

                if decoy.startswith(b"["):
                    raw = real + decoy
                    start = len(b"conflicts = ")
                else:
                    raw = decoy + real
                    start = len(decoy) + len(b"conflicts = ")
                self.assertEqual(find_conflicts_spans(raw), [(start, start + len(b"[[1]]"))])

    def test_multiline_strings_keep_brackets_and_escaped_delimiters_inside_values(self):
        array = (
            b'[[{extra = """line\n'
            br'\""" ] # text' + b'\ncontinued""""}, '
            b"{group = '''\n] # text\ncontinued''''' }]]"
        )
        raw = b"conflicts = " + array
        self.assertEqual(
            tomllib.loads(raw.decode("utf-8"))["conflicts"][0],
            [{"extra": 'line\n""" ] # text\ncontinued"'}, {"group": "] # text\ncontinued''"}],
        )
        self.assertEqual(find_conflicts_spans(raw), [(len(b"conflicts = "), len(raw))])

    def test_quoted_root_keys_and_multiple_spans(self):
        raw = b"'conflicts' = [[1]]\n" + br'"confl\u0069cts" = [[2]]'
        expected = [
            (raw.index(array), raw.index(array) + len(array)) for array in (b"[[1]]", b"[[2]]")
        ]
        self.assertEqual(find_conflicts_spans(raw), expected)

    def test_malformed_array_does_not_return_a_partial_span(self):
        malformed = [
            b"[[1]",
            b'[[{extra = "unterminated}]]',
            b"[[{extra = '''unterminated}]]",
            b"[[{extra = 'newline\n'}]]",
            b"[[{extra = 1]]}",
            b"[[1]]]",
        ]
        for array in malformed:
            with self.subTest(array=array):
                self.assertEqual(find_conflicts_spans(b"conflicts = " + array), [])


class DuplicateBytesTests(unittest.TestCase):
    def test_lf_and_crlf_preserve_original_byte_offsets_and_lengths(self):
        prefix = 'description = "é"\nconflicts = [\n'.encode("utf-8")
        first = '[{extra = "café"}]'.encode("utf-8")
        second = '[\n  # ] decoy\n  {extra = "café"},\n]'.encode("utf-8")
        declarations = [_declaration(i, "", "café") for i in range(2)]
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                raw = (prefix + first + b",\n" + second + b",\n]\n").replace(b"\n", newline)
                expected_group = second.replace(b"\n", newline)
                expected_start = raw.index(b"conflicts = ") + len(b"conflicts = ")
                expected_array = raw[expected_start:-len(newline)]
                [(start, end)] = find_conflicts_spans(raw)
                self.assertEqual(start, expected_start)
                self.assertEqual(raw[start:end], expected_array)

                result = measure_duplication(raw, declarations)
                self.assertEqual(result.raw_span_status, "OK")
                group = result.groups[1]
                self.assertEqual(group.raw_start, raw.index(expected_group))
                self.assertEqual(raw[group.raw_start:group.raw_end], expected_group)
                self.assertEqual(result.repeated_group_bytes_raw, len(expected_group))
                self.assertEqual(group.member_owners, (None,))

    def test_two_identical_groups_count_only_the_second_span(self):
        group = b'[{package = "demo", extra = "cpu"}]'
        raw = b"conflicts = [" + group + b", " + group + b"]"
        declarations = [_declaration(i, "demo", "cpu") for i in range(2)]
        result = measure_duplication(raw, declarations)
        self.assertEqual(result.raw_span_status, "OK")
        self.assertEqual([item.repeat_ordinal for item in result.groups], [0, 1])
        self.assertEqual(result.groups[1].raw_start, raw.rindex(group))
        self.assertEqual(result.repeated_group_bytes_raw, len(group))
        self.assertEqual(result.repeated_group_bytes_canonical, result.groups[1].canonical_bytes)

    def test_fixture_c_structure_repeats_across_members_and_formatting(self):
        first = '[{package="Zeta",extra="cpu"},{package="Zeta",extra="café"}]'
        second = '''[
  {extra = "café", package = "Alpha_Member"},
  # Selector order and whitespace can differ across members.
  {extra = "cpu", package = "Alpha_Member"},
]'''
        raw = f"conflicts = [\n{first},\n{second},\n]\n".encode("utf-8")
        declarations = [
            _declaration(0, "Zeta", "cpu", "café"),
            _declaration(1, "Alpha_Member", "café", "cpu"),
        ]
        result = measure_duplication(raw, declarations)
        self.assertEqual(result.raw_span_status, "OK")
        baseline, repeat = result.groups
        signature = (
            '[{"kind":"extra","package":"$MEMBER","value":"café"},'
            '{"kind":"extra","package":"$MEMBER","value":"cpu"}]'
        )
        self.assertEqual(baseline.canonical_signature, signature)
        self.assertEqual(repeat.canonical_signature, signature)
        self.assertEqual(baseline.member_owners, ("zeta", "zeta"))
        self.assertEqual(repeat.member_owners, ("alpha-member", "alpha-member"))
        expected = second.encode("utf-8")
        self.assertEqual(raw[repeat.raw_start:repeat.raw_end], expected)
        self.assertEqual(result.repeated_group_bytes_raw, len(expected))
        self.assertEqual(result.repeated_group_bytes_canonical, len(signature.encode("utf-8")))

    def test_selector_kind_and_value_distinguish_signatures(self):
        raw = b'conflicts = [[{package="demo"}], [{extra="cpu"}], [{group="cpu"}], [{extra="gpu"}]]'
        declarations = [
            ConflictDeclaration("uv.lock", None, index, (Selector("demo", kind, value, None),))
            for index, (kind, value) in enumerate([
                (SelectorKind.PACKAGE, None),
                (SelectorKind.EXTRA, "cpu"),
                (SelectorKind.GROUP, "cpu"),
                (SelectorKind.EXTRA, "gpu"),
            ])
        ]
        result = measure_duplication(raw, declarations)
        self.assertEqual([group.repeat_ordinal for group in result.groups], [0, 0, 0, 0])
        self.assertIsNone(json.loads(result.groups[0].canonical_signature)[0]["value"])
        self.assertEqual(result.repeated_group_bytes_canonical, 0)
        self.assertEqual(result.repeated_group_bytes_raw, 0)

    def test_repeat_ordinals_advance_past_intervening_signatures(self):
        cpu = b'[{extra="cpu"}]'
        gpu = b'[{extra="gpu"}]'
        raw = b"conflicts = [" + b", ".join((cpu, gpu, cpu, cpu)) + b"]"
        declarations = [
            _declaration(i, "", value) for i, value in enumerate(("cpu", "gpu", "cpu", "cpu"))
        ]
        result = measure_duplication(raw, declarations)
        self.assertEqual([group.repeat_ordinal for group in result.groups], [0, 0, 1, 2])
        self.assertEqual(result.repeated_group_bytes_raw, 2 * len(cpu))
        self.assertEqual(result.repeated_group_bytes_canonical, 2 * result.groups[0].canonical_bytes)

    def test_unavailable_raw_spans_leave_canonical_totals_intact(self):
        declarations = [_declaration(i, "", "cpu") for i in range(2)]
        malformed = b'conflicts = [[{extra = "cpu"}], [{extra = "cpu"}]'
        too_few_groups = b'conflicts = [[{extra = "cpu"}]]'
        missing_separator = b'conflicts = [[{extra = "cpu"}] [{extra = "cpu"}]]'
        for raw in (malformed, too_few_groups, missing_separator):
            with self.subTest(raw=raw):
                result = measure_duplication(raw, declarations)
                self.assertEqual(result.raw_span_status, "RAW_SPAN_UNAVAILABLE")
                self.assertEqual(result.repeated_group_bytes_raw, 0)
                self.assertGreater(result.repeated_group_bytes_canonical, 0)
                self.assertEqual(
                    result.repeated_group_bytes_canonical, result.groups[1].canonical_bytes
                )
                self.assertEqual(
                    [(group.raw_start, group.raw_end, group.raw_bytes) for group in result.groups],
                    [(None, None, None), (None, None, None)],
                )

    def test_empty_input_groups_distinguish_absence_from_scan_failure(self):
        for raw in (b"version = 1\n", b"conflicts = []"):
            with self.subTest(raw=raw):
                self.assertEqual(measure_duplication(raw, []).raw_span_status, "OK")
        self.assertEqual(
            measure_duplication(b"conflicts = [", []).raw_span_status, "RAW_SPAN_UNAVAILABLE"
        )
