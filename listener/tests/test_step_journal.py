"""step-journal/test: real Git and real processes on local folders, no network and no Agent."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node") and shutil.which("git"), "needs node and git")
class StepJournal(unittest.TestCase):
    def test_the_journal(self):
        folder = Path(__file__).resolve().parents[1] / "step-journal" / "test"
        result = subprocess.run([shutil.which("node"), "--test", *map(str, sorted(folder.glob("*.test.mjs")))],
                                capture_output=True, encoding="utf-8", timeout=170)
        self.assertEqual(result.returncode, 0, result.stdout[-6000:])


if __name__ == "__main__":
    unittest.main()
