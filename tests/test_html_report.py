import json
import re
import tempfile
import unittest
from dataclasses import replace
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path

from lockfanout.analysis import analyze_project
from lockfanout.render_html import render_html
from lockfanout.render_json import render_json
from lockfanout.report_model import COUNT_NOTE, AnalysisReport, CountStatus
from tests.test_renderers import WF01, write_workspace


class ReportMarkup(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.tags = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def with_class(self, class_name):
        return [attrs for _, attrs in self.tags if class_name in attrs.get("class", "").split()]


class HTMLReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = analyze_project(WF01)
        cls.markup = render_html(cls.report)

    def test_no_external_resources(self):
        self.assertNotRegex(
            self.markup,
            r"(?i)https?://|//cdn|<link\b|<script\b[^>]*\bsrc\s*=|"
            r"<img\b[^>]*\bsrc\s*=|\bfetch\s*\(|XMLHttpRequest|@import\b|\burl\s*\(",
        )
        tags = ReportMarkup(self.markup).tags
        self.assertEqual([tag for tag, _ in tags if tag in ("style", "script")], ["style", "script"])
        for _, attrs in tags:
            self.assertTrue({"src", "srcset", "href", "xlink:href"}.isdisjoint(attrs))

    def test_kpis_match_json_for_wf01_and_nonzero_repeated_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_workspace(root)
            repeated = analyze_project(root)
        self.assertGreater(repeated.lockfile["repeated_group_bytes_raw"], 0)
        for report in (self.report, repeated):
            with self.subTest(attribution=report.attribution):
                data = json.loads(render_json(report))
                expected = {"member_count": data["workspace"]["member_count"]}
                expected.update({key: data["conflicts"][key] for key in (
                    "group_count", "selector_count", "unique_edge_count", "valid_activation_sets",
                )})
                expected["repeated_group_bytes_raw"] = data["lockfile"]["repeated_group_bytes_raw"]
                actual = dict(re.findall(r'<dd data-metric="([a-z_]+)">([^<]+)</dd>', render_html(report)))
                self.assertEqual(actual, {key: str(value) for key, value in expected.items()})

        document = render_html(repeated)
        [bar] = [attrs for tag, attrs in ReportMarkup(document).tags if tag == "button" and "data-filter-member" in attrs]
        self.assertEqual(bar["aria-pressed"], "false")
        size = repeated.lockfile["repeated_group_bytes_raw"]
        self.assertEqual(bar["aria-label"], f"Highlight peer, {size} attributed bytes")
        self.assertIn(f"<td>{size}</td><td>1</td>", document)

    def test_svg_nodes_and_edges_match_unique_totals(self):
        parsed = ReportMarkup(self.markup)
        nodes = parsed.with_class("selector-node")
        edges = parsed.with_class("conflict-edge")
        data = json.loads(render_json(self.report))["conflicts"]
        self.assertEqual(len(nodes), data["selector_count"])
        self.assertEqual(len(edges), data["unique_edge_count"])
        self.assertIn('class="member-name" x="24" y="36">wf01-member</text>', self.markup)
        self.assertIn("<title>wf01-member extra cpu\nMember: wf01-member", self.markup)
        self.assertIn("packages/member/pyproject.toml (group 0)", self.markup)
        self.assertIn("uv.lock (group 0)", self.markup)

    def test_click_details_and_keyboard_controls(self):
        parsed = ReportMarkup(self.markup)
        templates = {attrs["id"] for tag, attrs in parsed.tags if tag == "template"}
        for attrs in [*parsed.with_class("selector-node"), *parsed.with_class("conflict-edge")]:
            self.assertEqual(attrs["role"], "button")
            self.assertEqual(attrs["tabindex"], "0")
            self.assertTrue(attrs["aria-label"])
            self.assertIn(attrs["data-detail"], templates)
        self.assertIn(('select', {'id': 'member-filter', 'aria-label': 'Highlight member'}), parsed.tags)
        for fragment in (
            "graph.addEventListener('click'", "detail.replaceChildren(",
            "graph.addEventListener('keydown'", "event.key === 'Enter'", "event.key === ' '",
            "filter.addEventListener('change'", "bar.addEventListener('click'", ":focus-visible",
        ):
            self.assertIn(fragment, self.markup)

    def test_empty_workspace_displays_message(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text('[project]\nname = "empty"\n', encoding="utf-8")
            report = analyze_project(root)
        document = render_html(report)
        self.assertIn('<p id="graph-empty">No conflicts found in this workspace.</p>', document)
        self.assertNotIn('<svg', document)
        self.assertIn('<dd data-metric="valid_activation_sets">1</dd>', document)
        self.assertIn("uv.lock is absent", document)

    def test_escapes_names_paths_signatures_and_inlined_json(self):
        special = '< & " </template><script>alert(1)</script>'
        member = next(m for m in self.report.workspace["members"] if not m.is_root)
        members = tuple(
            replace(m, normalized_name=special) if m == member else m for m in self.report.workspace["members"]
        )
        groups = [
            (replace(group, source_file=f"{special}/pyproject.toml", selectors=tuple(
                replace(selector, owner_member=special, value=selector.value + special)
                for selector in group.selectors
            )), None) if measurement is None else (group, replace(measurement, canonical_signature=special))
            for group, measurement in self.report.conflict_groups
        ]
        report = replace(
            self.report, workspace={**self.report.workspace, "members": members},
            attribution={"members": [{"name": special, "bytes": 0}], "unattributed_bytes": 0},
            conflict_groups=tuple(groups), warnings=(special,),
        )
        document = render_html(report)
        self.assertIn(f'<option value="0">{escape(special)}</option>', document)
        self.assertIn(f'<td><code>{escape(special)}/pyproject.toml</code></td>', document)
        self.assertIn(f'<td><code>{escape(special)}</code></td>', document)
        self.assertIn(f"<li>{escape(special)}</li>", document)
        self.assertNotIn(special, document)
        [payload] = re.findall(r'<template id="report-json">(.*?)</template>', document, re.DOTALL)
        self.assertEqual(unescape(payload), render_json(report))

    def test_count_limit_and_fixed_wording(self):
        report = replace(self.report, conflicts={
            **self.report.conflicts,
            "valid_activation_sets": None,
            "count_status": CountStatus.COUNT_LIMIT_REACHED,
        })
        markup = render_html(report)
        self.assertIn('<dd data-metric="valid_activation_sets">Unavailable</dd>', markup)
        self.assertIn("<dt>Independent-set count</dt><dd>COUNT_LIMIT_REACHED</dd>", markup)
        self.assertIn("<dt>Raw candidates (2<sup>V</sup>)</dt><dd>4</dd>", markup)
        self.assertIn(f'<p class="count-note">{COUNT_NOTE}</p>', markup)
        self.assertIn(f'<p class="count-note">{COUNT_NOTE}</p>', self.markup)

    def test_summary_only_report_displays_metrics_without_inventing_details(self):
        report = AnalysisReport(**{
            field: getattr(self.report, field) for field in (
                "tool_version", "inputs", "workspace", "conflicts", "lockfile", "attribution", "warnings",
            )
        })
        markup = render_html(report)
        self.assertIn("Conflict graph details are unavailable.", markup)
        self.assertIn("Conflict group details are unavailable.", markup)
        self.assertIn('<dd data-metric="selector_count">2</dd>', markup)
        self.assertNotIn('<svg', markup)

    def test_deterministic_except_generation_time(self):
        pattern = r'<time id="generation-time" datetime="[^\"]+">[^<]+</time>'
        first, first_count = re.subn(pattern, "<time></time>", self.markup)
        second, second_count = re.subn(pattern, "<time></time>", render_html(self.report))
        self.assertEqual((first_count, second_count), (1, 1))
        self.assertEqual(first, second)
        self.assertIn('<code>.</code>', self.markup)
        self.assertNotIn(str(WF01), self.markup)
        for key in ("pyproject_sha256", "uv_lock_sha256"):
            self.assertIn(self.report.inputs[key], self.markup)
