# LockFanout review index

Tool version: 1.0.0 (SPEC 1.0.0 FROZEN).

Coverage: **19 of 19 first-party files (100%)** — every `.py` file under
`src/lockfanout/` plus `pyproject.toml`. No file is omitted and no file
is listed twice. `__pycache__` directories and `.venv` are excluded from
all packs and from the source ZIP.

Total first-party source: 83193 bytes in 19 files, across 4 review packs.

## Coverage table

| File | Size (bytes) | SHA-256 | Pack |
| --- | ---: | --- | --- |
| `pyproject.toml` | 397 | `2a3a9b0685cc5d52efa9ac4b7472c6d8f3df5929f234d2e873d64c30096f3537` | REVIEW_PACK_01.md |
| `src/lockfanout/__init__.py` | 943 | `b3a52036d0bf7fdb10b9e472a4d82e4431b2c62e5ac8a8ac3a0b19204a0bc4b1` | REVIEW_PACK_01.md |
| `src/lockfanout/__main__.py` | 122 | `e1e7405b2b4c67cc35863e3c6c76c932227c3655a499cc366e2198cb7e1d5289` | REVIEW_PACK_01.md |
| `src/lockfanout/analysis.py` | 6263 | `f6f74a81f6955b3e2aa5f1ca9c11c3be1eeb4de8154d4790fab27244c0a20f53` | REVIEW_PACK_04.md |
| `src/lockfanout/attribution.py` | 2662 | `cb682eba3e3bb7d83da91ea4edf26bbdf95bd889ab0ebb2def0abbce3a5d57f2` | REVIEW_PACK_03.md |
| `src/lockfanout/cli.py` | 5708 | `9e85574f3ae58cf984b6182c6407946fabe0a78faf4dc2560fbe79cccfd866ca` | REVIEW_PACK_04.md |
| `src/lockfanout/conflict_graph.py` | 3862 | `6efd2e96d53ca4bf62513dd9b5d403024dcc5f6a80ce9ea7ccab36683dae4494` | REVIEW_PACK_03.md |
| `src/lockfanout/discovery.py` | 6912 | `3177a80b8ea22afdf0a205e885225314fe5e8e70f4473560d6ad4131bafe3322` | REVIEW_PACK_02.md |
| `src/lockfanout/duplication.py` | 2892 | `45e6fd2a211ca03ae39fa9e5ac921d2b876d2f401c5466b5121cca62dbd04b55` | REVIEW_PACK_03.md |
| `src/lockfanout/errors.py` | 942 | `b3e23762b48d530c8c1045fea8cb1760d6e39af279ed1f5b686448620d44bd35` | REVIEW_PACK_01.md |
| `src/lockfanout/lockfile_reader.py` | 5848 | `97e68ed9f46dd3d41c9e1bfb7a4c508e3f18f96736038a122b58a232710c424e` | REVIEW_PACK_02.md |
| `src/lockfanout/pyproject_reader.py` | 4991 | `31cbac29661afb98b8217c7ff7b1083170963b6b1527f5dbadf576dd93264067` | REVIEW_PACK_02.md |
| `src/lockfanout/render_html.py` | 21745 | `1b7a75a0f672161cb130949943edba9b55847bc22f89b78c51cad7183f84490f` | REVIEW_PACK_04.md |
| `src/lockfanout/render_json.py` | 1005 | `2175efedbd06d17c56645cc6304c87e829a192b33250fe5dbbdbc48e37b9b154` | REVIEW_PACK_04.md |
| `src/lockfanout/render_markdown.py` | 4187 | `ed9cb9a0d0a01da8c341b903503281434750909160b376694ffc235ae40250be` | REVIEW_PACK_04.md |
| `src/lockfanout/report_model.py` | 4447 | `71270a4ed663dfe6fdd850d1ae3a00aad44da00355afca7456f63a1fbcebda2e` | REVIEW_PACK_01.md |
| `src/lockfanout/scenario_count.py` | 4277 | `dc2f0b68c056965a2d997a09320e12d9987ad0a1330ef703942fc9a46d44d0b8` | REVIEW_PACK_03.md |
| `src/lockfanout/selectors.py` | 1297 | `3fc6a40a2144e5d6163e294424450fd071e636058ca9479431d716b6edc9a38c` | REVIEW_PACK_01.md |
| `src/lockfanout/toml_spans.py` | 4693 | `8cc5814b2fdb517f4d66f4df404f1317c709417b288a8a9ac3b0cffb59536842` | REVIEW_PACK_03.md |

## Pack contents

| Pack | Scope | Files |
| --- | --- | ---: |
| REVIEW_PACK_01.md | Package metadata, contracts, and selector identity | 6 |
| REVIEW_PACK_02.md | Workspace discovery and input readers | 3 |
| REVIEW_PACK_03.md | Conflict graph, counting, byte spans, duplication, attribution | 5 |
| REVIEW_PACK_04.md | Analysis orchestration, CLI, and renderers | 5 |

## Verification

Recompute each file's SHA-256 from the product tree and compare it
with the table above and with the `SHA-256:` line inside its pack:

```bash
sha256sum src/lockfanout/*.py pyproject.toml
```

## Notes

- This task (P042-T015) produced the packs from the frozen source tree;
  no production file was modified while generating them.
- Test files (`tests/`), fixtures, scripts, and evidence are not
  first-party product source and are not in the packs; they are covered
  by the test and evidence logs under `evidence/`.
