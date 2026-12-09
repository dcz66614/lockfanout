# P042-T013 regression summary

2026-12-09 UTC · Linux · Python 3.12.3

| Acceptance command | Run | Exit code | Result | Log |
| --- | --- | ---: | --- | --- |
| `.venv/bin/python -m unittest discover -s tests -v` | 1 | 0 | `Ran 125 tests in 7.459s` · `OK` | [T013-run1.log](T013-run1.log) |
| `.venv/bin/python -m unittest discover -s tests -v` | 2 | 0 | `Ran 125 tests in 8.263s` · `OK` | [T013-run2.log](T013-run2.log) |
| `.venv/bin/python scripts/verify_fixtures.py` | 1 | 0 | `20/20 fixtures passed` | [T013-verify-fixtures.log](T013-verify-fixtures.log) |
| `.venv/bin/python scripts/independent_oracle.py --all` | 1 | 0 | 20/20 matched the manifest (`agree` for 15 reports and `error expected` for 5 diagnostics) | [T013-oracle.log](T013-oracle.log) |

Both full runs passed the same 125 tests with zero failures, errors, or skips.

The new `test_analyze_all_fixtures_matches_manifest_and_preserves_inputs` method in `tests/test_cli.py` invokes non-strict CLI `analyze` on a temporary copy of all 20 fixtures and writes reports outside the fixture tree. Exit code 0 covered 15 completed analyses, including 3 with warnings. Exit code 2 covered 4 input errors and exit code 3 covered 1 unsupported schema. The five error cases emitted the expected diagnostics and produced no report. The test reuses the fixture verifier's hashing helper to compare SHA-256 digests for all 79 fixture inputs and the manifest before and after the CLI runs.

Production bugs fixed — none.

## NOT_TESTED

- Native Windows member paths with `\` separators. Linux treats `\` as a literal filename character, so the check requires Windows filesystem semantics.
- Native macOS execution. The acceptance environment was Linux.
