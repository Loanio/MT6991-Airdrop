"""Run the provider group rollback test on the host."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class BindGroupTests(unittest.TestCase):
    """Exercise the same group logic used during preinit."""

    def test_binding_and_rollback(self):
        """Check successful binds and rollback after each failure."""
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "bind-group-test"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(ROOT / "kernel/ksu-tests/bind-group-test.c"),
                            "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
