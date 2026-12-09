# LockFanout report

LockFanout 1.0.0 · `lockfanout.report/1`

- Root `pyproject.toml` SHA-256 — `b336ecb9c3d567e9d84eee603df45b45cb4f2f65d2717f37be2f2e8c94a58a93`
- `uv.lock` SHA-256 — `7833808fbc4fb3595eede3df12a306eb35f37328c5387ccb24bcd8625a01fec3`

## Metrics

| Metric | Value |
| --- | --- |
| Workspace members | 2 |
| Conflict groups | 1 |
| Selectors | 2 |
| Unique conflict edges | 1 |
| Candidate subsets | 4 |
| Compatible activation sets | 3 |
| Count status | EXACT |
| Lock schema version | 1 |
| Lockfile bytes | 399 |
| Repeated group bytes (raw) | 0 |
| Repeated group bytes (canonical) | 0 |
| Unattributed bytes | 0 |

## Conflict groups

Group indices are zero-based within each source file.

| Source | Group index | Selectors | Canonical signature | Raw bytes | Repeat ordinal |
| --- | --- | --- | --- | --- | --- |
| packages/member/pyproject.toml | 0 | wf01-member extra cpu, wf01-member extra cuda | null | null | null |
| uv.lock | 0 | wf01-member extra cpu, wf01-member extra cuda | &#91;{"kind":"extra","package":"$MEMBER","value":"cpu"},{"kind":"extra","package":"$MEMBER","value":"cuda"}] | 100 | 0 |

## Member contribution ranking

| Member | Attributed raw bytes |
| --- | --- |

No member contributions recorded.

## Warnings

None.

The compatible activation-set count is the number of independent sets in the declared conflict graph. The candidate subset count is the upper bound before conflicts are applied. Neither count measures uv resolver internal search nodes.
