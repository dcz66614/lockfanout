"""Verify the fixed fixture manifest against production analysis and input bytes."""

import json
import sys
from hashlib import sha256
from pathlib import Path

from lockfanout.analysis import analyze_project
from lockfanout.pyproject_reader import InputError


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
FIXTURE_IDS = tuple(f"WF{number:02d}" for number in range(1, 21))


def input_hashes(fixture):
    hashes = {}
    for path in sorted(fixture.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"unexpected symlink: {path.relative_to(fixture)}")
        if not path.is_dir():
            if not path.is_file():
                raise ValueError(f"unexpected non-file: {path.relative_to(fixture)}")
            hashes[path.relative_to(fixture).as_posix()] = sha256(path.read_bytes()).hexdigest()
    return hashes


def differences(expected, actual, label=""):
    for key in sorted(expected.keys() - actual.keys()):
        yield f"{label}{key}: missing (expected {expected[key]!r})"
    for key in sorted(actual.keys() - expected.keys()):
        yield f"{label}{key}: unexpected {actual[key]!r}"
    for key in sorted(expected.keys() & actual.keys()):
        if expected[key] != actual[key]:
            yield f"{label}{key}: expected {expected[key]!r}, got {actual[key]!r}"


def report_values(report):
    members = report.attribution["members"]
    unattributed = report.attribution["unattributed_bytes"]
    return {
        "outcome": report.warnings[0] if report.warnings else "ok",
        "error_contains": None,
        "warnings": list(report.warnings),
        "member_count": report.workspace["member_count"],
        **report.conflicts,
        "lock_schema_version": report.inputs["lock_schema_version"],
        "lockfile_raw_bytes": report.lockfile["raw_bytes"],
        "repeated_group_bytes_raw": report.lockfile["repeated_group_bytes_raw"],
        "repeated_group_bytes_canonical": report.lockfile["repeated_group_bytes_canonical"],
        "attribution_total": sum(member["bytes"] for member in members) + unattributed,
        "member_attribution": members,
        "unattributed_bytes": unattributed,
    }


def verify_fixture(fixture, entry):
    hashes = entry["input_sha256"]
    issues = list(differences(hashes, input_hashes(fixture), "input SHA-256 "))
    if issues:
        return issues

    expected = entry["expected"]
    actual = None
    try:
        report = analyze_project(fixture)
    except InputError as error:
        # Failed validation yields a diagnostic and no report metrics.
        actual = dict.fromkeys(expected)
        actual["outcome"] = str(error.code)
        message = str(error).replace("\\", "/")
        expected_location = expected["error_contains"]
        if expected_location and expected_location in message:
            actual["error_contains"] = expected_location
        else:
            actual["error_contains"] = message
    except Exception as error:
        issues.append(f"unexpected exception: {type(error).__name__}: {error}")
    else:
        actual = report_values(report)
        if actual["repeated_group_bytes_raw"] is not None:
            if actual["attribution_total"] != actual["repeated_group_bytes_raw"]:
                issues.append("attribution does not sum to the repeated raw byte total")
        for path, digest in (
            ("pyproject.toml", report.inputs["pyproject_sha256"]),
            ("uv.lock", report.inputs["uv_lock_sha256"]),
        ):
            if digest != hashes.get(path):
                issues.append(f"reported SHA-256 {path}: expected {hashes.get(path)!r}, got {digest!r}")

    if actual is not None:
        issues.extend(differences(expected, actual))
    issues.extend(differences(hashes, input_hashes(fixture), "post-analysis SHA-256 "))
    return issues


def main():
    try:
        entries = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
        ids = tuple(entry["id"] for entry in entries)
        directories = tuple(sorted(path.name for path in FIXTURES.iterdir() if path.is_dir()))
        if ids != FIXTURE_IDS or directories != FIXTURE_IDS:
            raise ValueError(f"expected WF01–WF20 in the manifest and on disk; got {ids!r} and {directories!r}")
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"FAIL manifest: {error}", file=sys.stderr)
        return 1

    passed = 0
    for entry in entries:
        fixture_id = entry["id"]
        try:
            issues = verify_fixture(FIXTURES / fixture_id, entry)
        except (OSError, ValueError, TypeError, KeyError) as error:
            issues = [str(error)]
        if issues:
            print(f"FAIL {fixture_id}")
            for issue in issues:
                print(f"  {issue}")
        else:
            print(f"PASS {fixture_id}")
            passed += 1

    print(f"{passed}/{len(FIXTURE_IDS)} fixtures passed")
    return 0 if passed == len(FIXTURE_IDS) else 1


if __name__ == "__main__":
    sys.exit(main())
