"""Run the local P042-T014 benchmark and security checks with fixture hashes."""

import argparse
from hashlib import file_digest, sha256
from html import unescape
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
EVIDENCE = ROOT / "evidence/security"
PYTHON = ".venv/bin/python"
BENCHMARK = [PYTHON, "scripts/benchmark_core.py", "--members", "80", "--runs", "30"]
BENCHMARK_JSON = ROOT / "evidence/performance/benchmark-80x30.json"
HTML_PATTERN = re.compile(
    r"https?://|(?:(?:[\w:-]*href|src(?:set)?)\s*=\s*[\"']?)//"
    r"|\bfetch\s*\(|\bXMLHttpRequest\b|@import\b|\bimport\s*\("
    r"|<\s*(?:script|link|img)\b[^>]*(?:src|href)\s*=|\burl\s*\(",
    re.IGNORECASE,
)
MEASUREMENT = "T014_RESOURCE "
CLI_PROBE = """\
import json, resource, sys, time
from lockfanout.cli import main
start = time.perf_counter()
code = main(sys.argv[1:])
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print("T014_RESOURCE " + json.dumps({
    "execution_ms": (time.perf_counter() - start) * 1000,
    "peak_rss_bytes": peak if sys.platform == "darwin" else peak * 1024,
}), file=sys.stderr)
raise SystemExit(code)
"""
COUNT_PROBE = """\
import json, resource, sys, time
from pathlib import Path
from lockfanout.conflict_graph import build_conflict_graph
from lockfanout.lockfile_reader import read_lockfile
from lockfanout.pyproject_reader import read_pyproject
from lockfanout.scenario_count import count_scenarios
root = Path(sys.argv[1])
_, groups = read_pyproject(root / "pyproject.toml")
graph, _ = build_conflict_graph(groups + read_lockfile(root / "uv.lock").conflicts)
start = time.perf_counter()
count = count_scenarios(graph)
elapsed = (time.perf_counter() - start) * 1000
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print("T014_RESOURCE " + json.dumps({
    "execution_ms": elapsed,
    "peak_rss_bytes": peak if sys.platform == "darwin" else peak * 1024,
}), file=sys.stderr)
print(json.dumps({
    "status": count.status,
    "valid": count.valid_activation_sets,
    "states_visited": count.states_visited,
    "vertices": len(graph.vertices),
    "edges": len(graph.unique_edges),
    "components": len(graph.components),
}))
"""


def scan_html(markup):
    """Find absolute HTTP(S) URLs and network-capable references in report HTML."""
    if not markup.lstrip().lower().startswith("<!doctype html>"):
        raise ValueError("Expected a complete HTML report")
    return HTML_PATTERN.findall(unescape(markup))


def scan_file(path):
    content = path.read_bytes()
    return {
        "sha256": sha256(content).hexdigest(),
        "matches": scan_html(content.decode("utf-8")),
    }


def snapshot():
    hashes = {}
    for path in sorted(FIXTURES.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(ROOT).as_posix()] = file_digest(stream, "sha256").hexdigest()
    return hashes


def run(command, timeout_seconds=30):
    start = perf_counter()
    measurement = None
    try:
        result = subprocess.run(
            command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=timeout_seconds
        )
        exit_code, stdout, stderr = result.returncode, result.stdout, result.stderr
        for line in stderr.splitlines():
            if line.startswith(MEASUREMENT):
                measurement = json.loads(line.removeprefix(MEASUREMENT))
    except subprocess.TimeoutExpired as exc:
        exit_code = None
        stdout = (exc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace")
    return {
        "command": command,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "timeout_seconds": timeout_seconds,
        "wall_ms": (perf_counter() - start) * 1000,
        "measurement": measurement,
    }


def input_error(result, message):
    return result["exit_code"] == 2 and result["stderr"].startswith("INPUT_ERROR:") and (
        message in result["stderr"]
    )


def verify_security():
    from lockfanout.pyproject_reader import MAX_TOML_BYTES

    wf15 = run([PYTHON, "-m", "lockfanout", "validate", "--project", "tests/fixtures/WF15"])
    with TemporaryDirectory(prefix="lockfanout-security-") as directory:
        base = Path(directory)
        root = base / "workspace"
        outside = base / "outside"
        root.mkdir()
        outside.mkdir()
        project = root / "pyproject.toml"
        project.write_text(
            '[project]\nname = "workspace"\n[tool.uv.workspace]\nmembers = ["members/*"]\n',
            encoding="utf-8",
        )
        (outside / "pyproject.toml").write_text('[project]\nname = "outside"\n', encoding="utf-8")
        (root / "members").mkdir()
        (root / "members/escape").symlink_to(outside, target_is_directory=True)
        symlink = run([PYTHON, "-m", "lockfanout", "validate", "--project", str(root)])

        project.write_text('[project]\nname = "workspace"\n', encoding="utf-8")
        lock = root / "uv.lock"
        with lock.open("w", encoding="utf-8") as stream:
            stream.write(
                'version = 1\nrevision = 1\n'
                'conflicts = [[{ package = "workspace", extra = "a" }, '
                '{ package = "workspace", extra = "b" }]]\n'
                '[[package]]\nname = "workspace"\nversion = "0.1.0"\n'
            )
            for index in range(40_000):
                stream.write(
                    f'\n[[package]]\nname = "synthetic-{index:05d}"\nversion = "1.0.0"\n'
                    'dependencies = [{ name = "workspace" }]\n'
                    'source = { virtual = "." }\n'
                )
        cli = [PYTHON, "-c", CLI_PROBE, "validate", "--project", str(root)]
        accepted = {"bytes": lock.stat().st_size, "synthetic_package_tables": 40_000, **run(cli)}
        with lock.open("r+b") as stream:
            stream.truncate(MAX_TOML_BYTES + 1)
        rejected = {"bytes": lock.stat().st_size, **run(cli)}

    hard = run([PYTHON, "-c", COUNT_PROBE, "tests/fixtures/WF10"])
    counter = json.loads(hard["stdout"]) if hard["exit_code"] == 0 else {}
    hard["counter"] = counter
    hard["passed"] = hard["measurement"] is not None and counter == {
        "status": "COUNT_LIMIT_REACHED", "valid": None, "states_visited": 100_000,
        "vertices": 35, "edges": 34, "components": 1,
    }

    benchmark = json.loads(BENCHMARK_JSON.read_text(encoding="utf-8"))
    generated = run([
        PYTHON, "-m", "lockfanout", "analyze", "--project", "tests/fixtures/WF01",
        "--format", "html",
    ])
    reports = {
        "docs/SAMPLE_REPORT.html": scan_file(ROOT / "docs/SAMPLE_REPORT.html"),
        "benchmark workspace (timed render)": benchmark["html_offline_scan"],
    }
    if generated["exit_code"] == 0:
        markup = generated.pop("stdout")
        reports["WF01 CLI report"] = {
            "sha256": sha256(markup.encode("utf-8")).hexdigest(),
            "matches": scan_html(markup),
        }

    return {
        "a_path_containment": {
            "passed": input_error(wf15, "WF15/..: resolves outside the workspace root")
            and input_error(symlink, "resolves outside the workspace root")
            and "members/escape" in symlink["stderr"],
            "WF15_glob": wf15,
            "member_symlink": symlink,
        },
        "b_oversized_input": {
            "passed": accepted["bytes"] >= 4 * 1024 * 1024 and accepted["exit_code"] == 0
            and input_error(rejected, f"TOML file exceeds {MAX_TOML_BYTES} bytes")
            and all(item["measurement"] is not None for item in (accepted, rejected)),
            "size_cap_bytes": MAX_TOML_BYTES,
            "under_cap": accepted,
            "over_cap": rejected,
        },
        "d_html_offline": {
            "passed": generated["exit_code"] == 0 and all(not item["matches"] for item in reports.values()),
            "scan_command": f"{PYTHON} scripts/check_t014_security.py --scan-html docs/SAMPLE_REPORT.html",
            "generated_report_check_command": f"{PYTHON} scripts/check_t014_security.py",
            "pattern": HTML_PATTERN.pattern,
            "cli_generation": generated,
            "reports": reports,
        },
        "wf10_count_budget": hard,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan-html", type=Path, nargs="+", help="Scan HTML files without running the gates.")
    args = parser.parse_args()
    if args.scan_html:
        passed = True
        for path in args.scan_html:
            result = scan_file(path)
            print(f"{path}: {len(result['matches'])} matches")
            passed &= not result["matches"]
        return int(not passed)

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    before = snapshot()
    benchmark = run(BENCHMARK)
    print(benchmark["stdout"], end="")
    print(f"Benchmark exit code {benchmark['exit_code']}")
    if benchmark["stderr"]:
        print(benchmark["stderr"], end="")
    try:
        if benchmark["exit_code"] != 0:
            return 1
        results = verify_security()
    finally:
        after = snapshot()
        changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
        hashes = {
            "passed": len(before) > 0 and not changed,
            "file_count": len(before),
            "changed": changed,
            "before": before,
            "after": after,
        }
        (EVIDENCE / "fixture-hashes.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")

    (EVIDENCE / "T014-gates.json").write_text(
        json.dumps({"benchmark_command": benchmark, **results}, indent=2) + "\n", encoding="utf-8"
    )
    for name, result in results.items():
        print(f"{'PASS' if result['passed'] else 'FAIL'} {name}")
    print(f"{'PASS' if hashes['passed'] else 'FAIL'} c_fixture_hashes ({len(before)} files)")
    return int(not hashes["passed"] or not all(result["passed"] for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
