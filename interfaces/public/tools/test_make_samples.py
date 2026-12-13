#!/usr/bin/env python3
"""Tests of make_samples.py: --help prints the usage and writes nothing."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "make_samples.py"


class Help(unittest.TestCase):
    def run_copy(self, *args):
        """Run a copy of the script whose samples/ folder is empty and temporary."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tools").mkdir()
            (root / "samples").mkdir()
            shutil.copy(SCRIPT, root / "tools" / SCRIPT.name)
            done = subprocess.run([sys.executable, "-I", str(root / "tools" / SCRIPT.name), *args],
                                  capture_output=True, text=True, timeout=60)
            return done, sorted(p.name for p in (root / "samples").iterdir())

    def test_help_prints_usage_and_writes_nothing(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                done, written = self.run_copy(flag)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("usage", done.stdout.lower())
                self.assertIn("make_samples.py", done.stdout)
                self.assertEqual(written, [])

    def test_without_arguments_writes_the_samples(self):
        done, written = self.run_copy()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("input-recording.valid.jsonl", written)


if __name__ == "__main__":
    unittest.main()
