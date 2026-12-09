# Third-party notices

## Runtime dependencies: NONE

LockFanout 1.0.0 has **no runtime dependencies**. It is implemented against
the Python 3.11+ standard library only (`tomllib`, `argparse`, `pathlib`,
`json`, `hashlib`, `html`, `dataclasses`, and other standard-library
modules). Nothing is downloaded, installed, or loaded at runtime beyond
the Python standard library.

## Build-time tools actually used

The following tools were used to build the release package. They are not
shipped inside the wheel or the source distribution, and none of them is
needed to run LockFanout.

| Tool | Version | Role | License |
| --- | --- | --- | --- |
| setuptools | 68.1.2 | Build backend (`setuptools.build_meta`), declared in `pyproject.toml` | MIT |
| wheel | 0.42.0 | Wheel format support, declared in `pyproject.toml` | MIT |
| build | 1.6.1 | PEP 517 build frontend (`python -m build`), installed into the build venv for this release | MIT |
| packaging | 26.4 | Dependency of `build` (version handling) | Apache-2.0 / BSD-2-Clause |
| pyproject_hooks | 1.3.3 | Dependency of `build` (PEP 517 hook caller) | MIT |
| pip | 24.0 | Installer used to install `build` into the build venv | MIT |

The build environment was Python 3.12.3 on Ubuntu 24.04.5 LTS. The exact
installed versions above are the versions that produced this release's
wheel and source distribution; they are recorded here from the build
environment, not assumed.

## License of this project

LockFanout itself is released under the MIT License — see `LICENSE`.

## No other third-party components

No other third-party code, data, fonts, images, or vendored libraries are
included in this release. The HTML report is self-contained and loads no
remote scripts, fonts, or images. No component has been invented or listed
here speculatively: if a component is not named above, it is not in the
release.
