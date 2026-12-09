# LockFanout input format

LockFanout reads the root `pyproject.toml`, each discovered workspace member's
`pyproject.toml`, and the root `uv.lock` as local TOML files. The default
limit is 32 MiB (33,554,432 bytes) per file. The workspace has a hard limit of
200 members. Exceeding either limit is an input error.

## Workspace and selectors

The root's `[tool.uv.workspace]` table defines member discovery through the
`members` and `exclude` glob lists. Resolved member paths are sorted and must
remain within the workspace root after symlinks are resolved. Reports use
workspace-relative paths by default.

Each member declares its name in `[project].name`. Names use PEP 503
normalization (lowercase and replace each run of `-`, `_`, or `.` with one
hyphen). Duplicate normalized names are input errors.

The root and members can declare `[tool.uv].conflicts` as an array of groups
of selector tables. Within a group, every pair of distinct selectors is
mutually exclusive. A table can designate a package, an extra, or a
dependency group. Specifying both `extra` and `group` is an input error.
When `package` is omitted, it defaults to the project declaring the group.
An explicit package name must resolve to the workspace root or a member.

```toml
[tool.uv]
conflicts = [
    [{ extra = "cpu" }, { extra = "cuda" }],
]
```

## Lockfile

LockFanout accepts `uv.lock` schemas with an implemented and tested version
adapter. An unsupported version yields `UNSUPPORTED_LOCK_SCHEMA` (exit 3).
The version and required fields determine which inputs the adapter can
read. For duplicate metadata measurements, the adapter reads the top-level
`conflicts` array. Raw bytes measure the original UTF-8 group span.
Canonical bytes measure the normalized group structure. When the raw span
cannot be located reliably, the result carries `RAW_SPAN_UNAVAILABLE` and
an unavailable raw byte total is represented as `null`.

## Report contract

The report schema is `lockfanout.report/1`. The report identifies the
inputs by SHA-256 and records the lock schema version. Arbitrary-size
integers are decimal strings in JSON. `raw_candidate_subsets` is always
a decimal string. `valid_activation_sets` is a decimal string with
`EXACT` and is `null` with `COUNT_LIMIT_REACHED`.

The compatible activation-set count is the number of independent sets in the
declared conflict graph. The candidate subset count is the upper bound before
conflicts are applied. Neither count measures uv resolver internal search nodes.

This example illustrates the report shape with synthetic values.

```json
{
  "schema": "lockfanout.report/1",
  "tool_version": "1.0.0",
  "inputs": {
    "pyproject_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "uv_lock_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
    "lock_schema_version": 1
  },
  "workspace": {"member_count": 0, "members": []},
  "conflicts": {
    "group_count": 2,
    "selector_count": 4,
    "unique_edge_count": 2,
    "raw_candidate_subsets": "16",
    "valid_activation_sets": "9",
    "count_status": "EXACT"
  },
  "lockfile": {
    "raw_bytes": 1024,
    "repeated_group_bytes_raw": 0,
    "repeated_group_bytes_canonical": 0
  },
  "attribution": {"members": [], "unattributed_bytes": 0},
  "warnings": []
}
```

| Exit code | Condition |
| --- | --- |
| 0 | Completed analysis, including nonblocking warnings |
| 2 | Missing or invalid input, workspace inconsistency, or an input limit exceeded |
| 3 | Unsupported lock schema |
| 4 | Count budget exhausted or raw span unavailable in strict mode |
| 5 | Output write failure |

## Supported uv.lock schema

The MVP accepts only the integer `version = 1`. A missing version or any
other value yields `UNSUPPORTED_LOCK_SCHEMA` (exit 3). The adapter records the
optional integer `revision`. The Day 1 gate verified uv 0.13.9 output with
`version = 1` and `revision = 5`.

An absent top-level `conflicts` array means zero conflict groups. An omitted
selector package uses the group's sole explicitly named package when one
exists. Otherwise the selector has no owner. A reference to a package
missing from the lockfile package map produces a warning.
