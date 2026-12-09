import subprocess
import sys
import tomllib
import unittest
from pathlib import Path


class PackageSmokeTest(unittest.TestCase):
    def test_source_import_exposes_declared_version(self):
        root = Path(__file__).resolve().parents[1]
        with (root / "pyproject.toml").open("rb") as config:
            version = tomllib.load(config)["project"]["version"]

        result = subprocess.run(
            [sys.executable, "-B", "-c", "import lockfanout; print(lockfanout.__version__)"],
            cwd=root / "src",
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), version)
