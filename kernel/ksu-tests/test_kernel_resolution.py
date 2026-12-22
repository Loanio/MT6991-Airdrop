"""Exercise matching kernel selection before KSU packaging."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/package-plc110-ksu-a15.yml"


class KernelResolutionTest(unittest.TestCase):
    """Ensure packaging waits for the kernel inputs used by the checkout."""

    def setUp(self):
        """Create isolated GitHub and Git command stubs."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        GITHUB_REPOSITORY="test/repo", GITHUB_REF_NAME="test",
                        GITHUB_SHA="checkout", GITHUB_ENV=str(self.root / "env"),
                        FIXTURES=str(self.root), COUNT=str(self.root / "count"))
        scripts = {
            "gh": '''#!/usr/bin/env python3
import os
from pathlib import Path
p = Path(os.environ["COUNT"])
n = int(p.read_text()) if p.exists() else 0
p.write_text(str(n + 1))
print((Path(os.environ["FIXTURES"]) / ("first" if n == 0 else "next")).read_text())
''',
            "git": '''#!/usr/bin/env python3
import sys
if sys.argv[1] == "fetch":
    sys.exit(0)
if sys.argv[1] == "diff":
    sys.exit(0 if sys.argv[3] == "matching" else 1)
sys.exit(1)
''',
            "sleep": "#!/bin/sh\nexit 0\n",
        }
        for name, contents in scripts.items():
            path = self.root / name
            path.write_text(contents)
            path.chmod(0o755)

    def resolve(self, first, following):
        """Run the workflow's actual resolver against the supplied runs."""
        (self.root / "first").write_text(json.dumps(first))
        (self.root / "next").write_text(json.dumps(following))
        workflow = WORKFLOW.read_text()
        block = workflow.split("      - name: Resolve the matching A15 module build\n", 1)[1]
        script = block.split("        run: |\n", 1)[1].split("      - name:", 1)[0]
        return subprocess.run(["bash", "-c", textwrap.dedent(script)], env=self.env,
                              capture_output=True, text=True, check=False)

    def test_wait_for_matching_build(self):
        """Ignore unrelated builds and wait for the matching build to finish."""
        unrelated = dict(databaseId=1, headSha="old", status="completed", conclusion="success")
        pending = dict(databaseId=2, headSha="matching", status="in_progress", conclusion=None)
        done = dict(pending, status="completed", conclusion="success")
        result = self.resolve([unrelated, pending], [unrelated, done])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "env").read_text(), "SOURCE_RUN_ID=2\n")
        self.assertEqual((self.root / "count").read_text(), "2")

    def test_failed_matching_build_is_rejected(self):
        """Never package a different successful build after a matching failure."""
        failed = dict(databaseId=3, headSha="matching", status="completed", conclusion="failure")
        result = self.resolve([failed], [])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Matching kernel build failed", result.stdout)
        self.assertFalse((self.root / "env").exists())


if __name__ == "__main__":
    unittest.main()
