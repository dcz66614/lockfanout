# LockFanout algorithm

This document describes the algorithm in the terms of the frozen
specification (P042 LockFanout, SPEC 1.0.0, project book §7). It describes
what the shipped implementation does; where the implementation adds a
concrete bound the specification leaves open, the bound is stated here.

## Count wording — please read this first

> The compatible activation-set count is the number of independent sets in
> the declared conflict graph. The candidate subset count is the upper bound
> before conflicts are applied. Neither count measures uv resolver internal
> search nodes.

The count is a diagnostic count of valid activation sets in the conflict
graph. It is **never** a uv resolver internal search-node count.

## 1. Inputs

The tool reads, read-only:

- the workspace root `pyproject.toml` (authority for
  `[tool.uv.workspace].members` / `exclude`);
- each discovered member `pyproject.toml`;
- `uv.lock` (a versioned schema; only the schema version implemented and
  tested by the shipped adapter is accepted — an unknown `version` is
  rejected with `UNSUPPORTED_LOCK_SCHEMA`, exit code 3).

Limits: one TOML input file is at most 32 MiB; a workspace has at most
200 members. Paths are resolved and checked to stay inside the workspace
root; a symlink or glob that escapes the root is rejected.

## 2. Selector normalization

A selector is the triple

```
Selector = (package_name_normalized, kind, value)
```

with `kind ∈ {package, extra, group}`. Package names are normalized
PEP 503-style (case-folded, runs of `-`, `_`, `.` collapsed to `-`). If a
declaration omits `package`, the selector belongs to the project that
declares it; an explicit `package` must map to a known workspace member
or the root package. `group` and `extra` cannot appear in the same
selector. A duplicate project name or an illegal selector shape is a hard
input error.

## 3. Conflict graph

Each `conflicts` group declares its selectors pairwise mutually exclusive.
The tool builds an undirected simple graph `G = (V, E)`:

- one vertex per unique normalized selector;
- for every distinct selector pair `(u, v)` inside one conflict group, one
  undirected edge;
- a repeated edge is kept once, but every source declaration that produced
  it is retained as edge provenance (source file, member, group index,
  `pyproject` vs `lockfile`).

`V` is the selector count, `E` the unique-edge count. Vertices follow
first appearance order; edges follow index order; provenance follows
declaration order. If the conflict groups declared in `pyproject.toml`
differ from those in `uv.lock`, the report carries a warning naming how
many groups are pyproject-only and how many are lockfile-only.

## 4. Candidate subsets and compatible activation sets

The candidate-subset upper bound, before any conflict edge is applied, is

```
C_raw = 2^|V|
```

The compatible activation-set count is the number of independent sets of
the graph:

```
C_valid = |{ S ⊆ V : for every (u,v) ∈ E, {u,v} ⊄ S }|
```

The empty set counts. Example: two selectors with one conflict edge give
`C_raw = 4` and `C_valid = 3` (empty set, A only, B only).

Both counts are emitted as decimal strings in JSON so large integers
survive cross-language transport exactly.

## 5. Exact counting: components, bitmask recurrence, budget

Counting is exact, per connected component, by memoized bitmask recursion.
For a vertex `v`, with `N[v]` the closed neighbourhood (v plus its
neighbours):

```
I(G) = I(G − v) + I(G − N[v])
```

The first term counts independent sets that exclude `v`; the second counts
those that include `v` (and therefore exclude all of its neighbours).
Components are counted independently and their counts multiplied. The
implementation evaluates this recurrence iteratively over integer bitmasks
(one bit per vertex of the component), memoizing each visited mask, so
each distinct state is evaluated once per component.

### Deterministic budget

Exact counting is bounded, per component:

- **100,000 states per component** (`_MAX_STATES_PER_COMPONENT`).
- **10 seconds wall-clock total** for the whole count.

If either limit is hit, counting stops and the report returns

```
count_status = COUNT_LIMIT_REACHED
valid_activation_sets = null
```

together with the still-valid `raw_candidate_subsets` upper bound and the
number of states visited. The tool never presents the upper bound, or any
other number, as an exact count. With `--strict`, this condition exits 4;
without it, it exits 0 and is reported in the output.

Measured behaviour (T014): a single connected 35-vertex / 34-edge graph
(WF10) hit the 100,000-state budget in 214 ms and returned
`COUNT_LIMIT_REACHED` cleanly, with no memory growth beyond 30.18 MiB
peak process RSS.

## 6. Canonical signatures and raw byte spans

### Canonical signature

For each conflict group in `uv.lock`, the tool builds a canonical
signature so that the same conflict pattern repeated across members is
recognised as the same structure:

- selectors are sorted in a stable order;
- package names are replaced by the placeholder `$MEMBER`;
- the `extra` / `group` / `package` kind and value are kept;
- the result is serialized as fixed UTF-8 JSON
  (`sort_keys=True`, separators `(",", ":")`, `ensure_ascii=False`).

The first group with a given signature is the baseline; each later group
with the same signature is a repeat. Its raw byte length is added to
`repeated_group_bytes_raw` and its canonical byte length to
`repeated_group_bytes_canonical`.

The two measures must not be confused, and neither may be called
"wasted bytes" that could simply be deleted: different package names can
carry necessary meaning.

### Raw byte spans (table-context-aware scanner)

The raw byte length of each top-level `conflicts` group is measured from
the original `uv.lock` bytes by a dedicated TOML span scanner
(`toml_spans.py`), not by re-serializing the parsed value. The scanner
tracks:

- string state (single/double quotes, multiline strings, escapes) so a
  `conflicts` key inside a string is ignored;
- comments, so a `conflicts` key inside a comment is ignored;
- **table context**: only a `conflicts` key in the root table is matched.
  A `conflicts` key under a `[[package]]` (or any other) table header is
  not a top-level conflict group and is ignored.

If the scanner cannot locate the groups reliably — for example, if the
number of spans it finds does not match the number of groups the parser
found — the report returns `RAW_SPAN_UNAVAILABLE` for the affected groups
and reports zero repeated raw bytes, rather than substituting the
canonical byte count. With `--strict`, this condition exits 4.

## 7. Member attribution and the conservation invariant

Each repeated group's raw byte length is allocated to the workspace
members its selectors belong to:

- one member: the whole length goes to that member;
- several members: the length is split per selector (each member's share
  is `raw_bytes × selector_count / total_selectors`, floored); the
  remainder bytes go one each to the first members in normalized-name
  order;
- selectors that cannot be mapped to a workspace member contribute their
  share to `unattributed_bytes` — never dropped, never double-counted.

The ranking is sorted by attributed bytes descending, then by normalized
member name ascending (stable on ties).

**Conservation invariant** (checked by the implementation, which raises
if it fails):

```
sum(member_bytes) + unattributed_bytes == repeated_group_bytes_raw
```

## 8. Frozen benchmark (80 members, 30 runs)

The frozen benchmark shape is a member-clustered graph — the shape a real
workspace has — not a single connected random graph:

| Parameter | Value |
| --- | --- |
| Workspace members | 80 (root + 79 member directories) |
| Selectors | 160 (2 per member) |
| Unique edges | 320 |
| Connected components | 8 |
| Per component | 10 members, 20 selectors, 40 edges |
| Component seeds | 2000–2007 |
| Runs | 30 |

Measured on Python 3.12.3 / Ubuntu 24.04.5 LTS, Linux
7.0.0-56-generic x86_64, 4 CPUs, 8,386,400,256 bytes of visible RAM
(`evidence/performance/benchmark-80x30.json`, all 30 raw samples recorded
there):

| Metric | Value |
| --- | --- |
| Core p50 | 19.3437355 ms |
| Core p95 | 21.904337 ms |
| p95 limit | 100 ms |
| Result | PASS |
| Valid activation sets | 155239923944087236748279318400 |
| Count status | EXACT |
| States visited | 1313 |
| Repeated group bytes (raw) | 29164 |
| HTML generation (separate) | 22.598217 ms |

p50 is the median; p95 uses nearest rank (`ceil(0.95 × runs)`). The core
timer covers production graph build, exact independent-set counting, raw
span scanning, duplicate-byte measurement, and attribution. Workspace
creation, file reads, TOML parsing, process startup, report assembly, and
HTML generation are outside the core timer; HTML generation is reported
separately and is not mixed into the core time.

A single connected large graph is **not** the benchmark shape: on such a
graph the exact counter is expected to hit the 100,000-state budget and
return `COUNT_LIMIT_REACHED` honestly (see §5). The benchmark measures
the realistic clustered shape; the adversarial shape is covered by the
budget path, not by the benchmark.
