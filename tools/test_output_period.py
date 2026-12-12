# SPDX-License-Identifier: Apache-2.0
"""Tests of output_period.py."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import output_period


def capture(folder, name, step_ns, count=12, extra=()):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as out:
        out.write(json.dumps({"type": "header", "format": "output-capture", "version": 1}) + "\n")
        for i in range(count):
            out.write(json.dumps({"type": "sample", "t_ns": 1000 + i * step_ns, "signal": "target_speed", "seq": i, "value": 15.0}) + "\n")
        for row in extra:
            out.write(json.dumps(row) + "\n")
    return path


class OutputPeriod(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = output_period.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_a_steady_capture_gives_its_period(self):
        path = capture(self.folder.name, "steady.jsonl", 50_000_000)
        self.assertEqual(output_period.periods(path), {"target_speed": [50.0] * 11})
        status, out, _ = self.run_main([path])
        self.assertEqual(status, 0)
        self.assertIn("50.00", out)

    def test_cancel_is_an_event_and_is_left_out(self):
        extra = [{"type": "sample", "t_ns": 5 + i, "signal": "cancel", "seq": i, "value": True} for i in range(12)]
        path = capture(self.folder.name, "cancel.jsonl", 50_000_000, extra=extra)
        self.assertEqual(list(output_period.periods(path)), ["target_speed"])

    def test_fewer_than_ten_samples_is_no_periodic_output(self):
        path = capture(self.folder.name, "short.jsonl", 50_000_000, count=9)
        status, _, err = self.run_main([path])
        self.assertEqual(status, 2)
        self.assertIn("no periodic output", err)

    def test_a_file_that_is_not_there_is_status_two(self):
        status, _, err = self.run_main([os.path.join(self.folder.name, "none.jsonl")])
        self.assertEqual(status, 2)
        self.assertIn("cannot read", err)

    def test_help_and_no_argument(self):
        self.assertEqual(self.run_main(["--help"])[0], 0)
        self.assertEqual(self.run_main([])[0], 2)


if __name__ == "__main__":
    unittest.main()
