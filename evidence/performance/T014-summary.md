# P042-T014 gate results

**PASS.** The frozen 80-member benchmark met the strict p95 target of 100 ms. The four security gates passed, WF10 reached the production count limit, and all 125 unit tests passed.

| Command | Exit | Observed output |
| --- | ---: | --- |
| `.venv/bin/python scripts/benchmark_core.py --members 80 --runs 30` | 0 | 30 samples, core p50 18.521 ms and p95 20.753 ms. Separate HTML render 20.333 ms. |
| `.venv/bin/python scripts/check_t014_security.py` | 0 | Benchmark, path containment, lockfile size, fixture hashes, offline HTML, and WF10 passed. |
| `.venv/bin/python scripts/check_t014_security.py --scan-html docs/SAMPLE_REPORT.html` | 0 | 0 matches. |
| `.venv/bin/python -m unittest discover -s tests -v` | 0 | Ran 125 tests in 7.534s. OK. |

The generated workspace has 80 projects under the report's member-count convention (the root plus 79 member directories), 160 selectors, 320 unique edges, and eight connected components. Each component has ten members, 20 selectors, and 40 edges. Day 1 seed 2004 leaves vertex 7 isolated. The generator replaces component-local edge (2, 6) with (6, 7), keeping vertices 2 and 6 connected through vertex 15 and satisfying the documented frozen component shape. The other seven seeds retain their original edges.

Core samples cover production graph construction, exact compatible activation set counting, raw TOML span scanning, and duplicate-byte measurement and attribution. Input generation, reads, parsing, process startup, report assembly, and the single HTML render are outside the core timer. The p50 is the median and the p95 uses nearest rank. The [benchmark JSON](benchmark-80x30.json) records all 30 samples and the environment. The run used Python 3.12.3 on Ubuntu 24.04.5 LTS, Linux 7.0.0-56-generic x86_64, with four CPUs and 8,386,400,256 bytes of visible RAM.

| Gate | Result | Evidence |
| --- | --- | --- |
| (a) Path containment | PASS | WF15's escaping glob and an independently generated escaping member symlink both exited 2 with `INPUT_ERROR` and an outside-root diagnostic. |
| (b) Oversized inputs | PASS | A 4,920,169-byte lockfile with 40,000 synthetic package tables exited 0 in 1,827 ms wall time at 80.34 MiB peak process RSS. A 33,554,433-byte lockfile exceeded the implemented 32 MiB cap and exited 2 with `INPUT_ERROR` in 151 ms wall time at 51.63 MiB peak RSS. Both completed inside the 30-second watchdog. |
| (c) Input hash invariance | PASS | All 80 files under the fixture tree, including its manifest, had identical before and after SHA-256 values. The 79 inputs also matched their declared manifest digests. |
| (d) Offline HTML | PASS | The committed sample, the timed benchmark report, and the WF01 report from the CLI each had zero matches for the offline scan. |
| WF10 count limit | PASS | The production counter returned `COUNT_LIMIT_REACHED` with `valid=null` after 100,000 states in one connected 35-vertex, 34-edge graph. The counter ran in 214 ms with 30.18 MiB peak process RSS. The probe exited 0. |

The [security results](../security/T014-gates.json) contain the commands, exit codes, diagnostics, measurements, and HTML scan records. See the [fixture hashes](../security/fixture-hashes.json) and [full unit log](../security/T014-unittest.log).

Production fixes: none. Git metadata was unavailable in the workspace.

**NOT_TESTED** — Windows, macOS, and Python versions other than 3.12.3. Dedicated TOML nesting stress and browser network tracing were outside the executed gates.
