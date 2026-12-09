# LockFanout

LockFanout is a read-only diagnostic for `uv` workspace conflict declarations.
It reads a Python monorepo's `pyproject.toml` files and `uv.lock`, turns the
`[tool.uv].conflicts` declarations into a browsable conflict graph, counts the
compatible selector activation sets exactly, and measures how many lockfile
bytes the repeated conflict structures account for — attributed per workspace
member.

It is a diagnostic tool, not a dependency resolver. It never runs `uv`, never
edits `pyproject.toml` or `uv.lock`, never downloads anything, and never
suggests deleting a conflict declaration. It only reports what the files say.

## What it answers

- Which workspace members declare conflicts?
- Which declarations are the same conflict pattern repeated across members?
- How many selectors, conflict edges, and connected components does the
  conflict graph have?
- How many selector activation sets are compatible with the declarations?
- Which members contribute the most repeated conflict metadata bytes?
- Are these numbers measured from the files, exactly counted, or a structural
  proxy? (The report says so explicitly, every time.)

## Count wording — please read this first

> The compatible activation-set count is the number of independent sets in
> the declared conflict graph. The candidate subset count is the upper bound
> before conflicts are applied. Neither count measures uv resolver internal
> search nodes.

The count is a diagnostic count of valid activation sets in the conflict
graph. It is **never** a uv resolver internal search-node count: the
resolver's internal search state cannot be reconstructed from two TOML
files. Every report LockFanout produces carries this wording.

## Requirements

- Python 3.11 or later (uses the standard-library `tomllib` parser).
- No runtime dependencies — Python standard library only.
- Linux, Windows, or macOS. (This release was tested on Linux with
  Python 3.12.3; Windows, macOS, and Python 3.11 are NOT_TESTED — see
  "Platforms" below.)

## Install

From the release wheel or source distribution:

```bash
pip install lockfanout-1.0.0-py3-none-any.whl
# or
pip install lockfanout-1.0.0.tar.gz
```

From a source checkout:

```bash
pip install .
```

No extra packages are installed at runtime: there are no runtime
dependencies.

## Quick start

The repository ships 20 deterministic synthetic workspaces under
`tests/fixtures/` (WF01–WF20). WF01 is the smallest: a root plus one member
with a single two-selector conflict group.

Validate the inputs:

```bash
lockfanout validate --project tests/fixtures/WF01
```

Generate a report (JSON, Markdown, or a self-contained offline HTML file):

```bash
lockfanout analyze --project tests/fixtures/WF01 --format json --output report.json
lockfanout analyze --project tests/fixtures/WF01 --format md --output report.md
lockfanout analyze --project tests/fixtures/WF01 --format html --output report.html
```

WF01 produces:

| Metric | Value |
| --- | --- |
| Workspace members | 2 |
| Conflict groups | 1 |
| Selectors | 2 |
| Unique conflict edges | 1 |
| Candidate subsets (`2^V`) | 4 |
| Compatible activation sets | 3 |
| Count status | EXACT |
| Repeated group bytes (raw) | 0 |

(The two selectors are mutually exclusive, so of the 4 candidate subsets —
empty, A only, B only, A and B — 3 are compatible.)

See `docs/SAMPLE_REPORT.md` (and `docs/SAMPLE_REPORT.html`) for the full
WF01 report, and `docs/INPUT_FORMAT.md` for the input format in detail.

## Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Analysis completed. Non-blocking warnings do not change this. |
| 2 | Input missing, TOML invalid, or workspace inconsistent (`INPUT_ERROR`). |
| 3 | Unsupported `uv.lock` schema (`UNSUPPORTED_LOCK_SCHEMA`). Unknown schemas are rejected, never guessed. |
| 4 | Analysis budget exhausted (`COUNT_LIMIT_REACHED`) or raw byte spans unavailable (`RAW_SPAN_UNAVAILABLE`) **and** `--strict` was given. Without `--strict` these conditions still exit 0 and are reported in the output. |
| 5 | Output could not be written (`OUTPUT_WRITE_FAILURE`). |

## Options

- `--strict` (analyze only): fail with exit code 4 when the exact count
  could not be computed or a raw byte span could not be located.
- `--include-absolute-paths` (analyze only): include the absolute workspace
  path in the report. Reports use workspace-relative paths by default, so
  private absolute paths are not recorded unless you ask for them.
- `--version`: print the tool version.

## Scope limits

- One TOML input file: 32 MiB maximum.
- Workspace members: 200 maximum (the frozen fixtures cover 20–80).
- `uv.lock` schema: only the versioned schema implemented and tested by
  the shipped adapter is accepted. An unknown `version` is rejected with
  exit code 3.
- Exact counting has a deterministic budget of **100,000 states per
  connected component** (plus a 10-second time limit). If a component
  exceeds the budget, the report returns `COUNT_LIMIT_REACHED` with
  `valid_activation_sets: null` instead of a guessed number.
- Raw duplicate-byte spans are measured by a TOML span scanner that tracks
  table context. If a span cannot be located reliably, the report returns
  `RAW_SPAN_UNAVAILABLE` for that group rather than substituting the
  normalized (canonical) byte count.
- The tool does not run `uv`, does not resolve versions, does not download
  PyPI metadata, does not scan virtual environments, and does not analyse
  pip/Poetry/PDM/Conda projects.

## How it works

See `docs/ALGORITHM.md` for the algorithm in spec terms: selector
normalization, conflict-graph construction, connected-component
decomposition, exact independent-set counting with the state budget,
canonical signatures and raw byte spans, and member attribution with the
conservation invariant.

## Performance (frozen benchmark)

On the frozen 80-member benchmark shape (80 members, 160 selectors,
320 unique edges, 8 connected components of 20 selectors / 40 edges each),
30 runs of the core analysis (graph build, exact count, raw spans,
duplicate-byte measurement, attribution — excluding process startup, file
reads, and report rendering) measured **p50 19.34 ms, p95 21.90 ms** against
a 100 ms p95 limit, on Python 3.12.3 / Ubuntu 24.04.5 LTS. Full numbers are
in `evidence/performance/benchmark-80x30.json`.

## Platforms

Tested on Linux (Ubuntu 24.04.5 LTS, Python 3.12.3): 125 unit tests pass.
NOT_TESTED: Windows, macOS, and Python 3.11 (the minimum supported
version). The tool is written against the Python 3.11 standard library
only, but those platforms have not been run for this release.

## License

MIT — see `LICENSE`. Third-party notices (build-time tools only; there are
no runtime dependencies) are in `THIRD_PARTY_NOTICES.md`.
