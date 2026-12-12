#!/usr/bin/env python3
"""How far apart are captures of the same recording? Figures for the pass criteria.

For each pair of captures and each time shift, the smallest value difference at which every
sample of both captures has a counterpart in the other, the way the comparator looks for one
(interfaces, version 1, steps C-6 and C-7): a sample at t needs a value within the difference
at a time within t - shift .. t + shift; samples in the first and the last shift of the window
need none. "none" means that some sample has no counterpart at all inside the shift.

This measures; it proposes nothing. The comparator stays the judge. With --confirm every figure
is put to the comparator: with exactly that difference the signal must have no sample without a
counterpart, with the next smaller number it must have one, and where the figure is "none" it
must have one whatever the difference. The status is 1 when the comparator says otherwise.
Only a pair of a reference and a candidate can be put to it: it refuses any other pair of roles.

Usage: replay_margins.py [--confirm] RECORDING.jsonl CAPTURE.jsonl CAPTURE.jsonl [CAPTURE.jsonl ...]
"""
import bisect
import importlib.util
import itertools
import json
import math
import os
import sys
import tempfile

SHIFTS_MS = (2, 5, 10, 20, 50, 100)
SIGNALS = ("target_speed", "acceleration_request")


def load(path):
    objs = [json.loads(line) for line in open(path, encoding="utf-8")]
    by = {name: [] for name in SIGNALS + ("cancel",)}
    for sample in objs[1:-1]:
        if sample["value"] is not None:
            by[sample["signal"]].append((sample["t_ns"], sample["value"]))
    return objs[0], objs[-1], by


def needed(samples, others, shift, window):
    """The largest of the smallest differences, or None when a sample has nothing inside the shift."""
    times = [t for t, _ in others]
    worst = 0.0
    for t, value in samples:
        if not shift <= t <= window - shift:
            continue
        near = others[bisect.bisect_left(times, t - shift):bisect.bisect_right(times, t + shift)]
        if not near:
            return None
        worst = max(worst, min(abs(float(value) - float(other)) for _, other in near))
    return worst


class Judge:
    """Asks the comparator, which sits in the folder beside this one."""

    def __init__(self, recording):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "comparator", "compare.py")
        spec = importlib.util.spec_from_file_location("margins_comparator", path)
        self.comparator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.comparator)
        self.recording = recording
        self.folder = tempfile.mkdtemp()
        self.asked = 0

    def unmatched(self, a, b, signal, shift_ms, difference):
        """How many samples of the signal have no counterpart, or None when there is no such check."""
        criteria = {"signals": {name: {"max_time_shift_ns": shift_ms * 1_000_000, "require_samples": False}
                                for name in SIGNALS + ("cancel",)}, "max_replay_lateness_ns": 10 ** 12}
        for name in SIGNALS:
            criteria["signals"][name]["max_abs_difference"] = difference if name == signal else 1e12
        path = os.path.join(self.folder, "criteria-%d.json" % self.asked)
        self.asked += 1
        with open(path, "w", encoding="utf-8") as out:
            json.dump(criteria, out)
        result = self.comparator.compare(a, b, path, self.recording)
        for check in result.get("checks", ()):
            if check["signal"] == signal:
                return check["reference_unmatched"] + check["candidate_unmatched"]
        return None

    def agrees(self, a, b, signal, shift_ms, figure):
        """A list of what the comparator says otherwise; empty when it agrees."""
        wrong = []
        if figure is None:
            if self.unmatched(a, b, signal, shift_ms, 1e12) in (0, None):
                wrong.append("none, but the comparator finds a counterpart for every sample")
            return wrong
        if self.unmatched(a, b, signal, shift_ms, figure) != 0:
            wrong.append("%r is not enough for the comparator" % figure)
        if figure > 0 and self.unmatched(a, b, signal, shift_ms, math.nextafter(figure, 0.0)) in (0, None):
            wrong.append("less than %r is enough for the comparator" % figure)
        return wrong


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    confirm = "--confirm" in argv
    argv = [arg for arg in argv if arg != "--confirm"]
    if len(argv) < 3:
        sys.stderr.write(__doc__)
        return 2
    judge = Judge(argv[0]) if confirm else None
    paths = dict((path.rsplit("/", 1)[-1], path) for path in argv[1:])
    disagreements, not_asked = [], 0
    window = json.loads(open(argv[0], encoding="utf-8").read().split("\n")[-2])["end_ns"]
    captures = [(path.rsplit("/", 1)[-1],) + load(path) for path in argv[1:]]
    for name, header, end, by in captures:
        print("%-34s %-9s wait %.3f s, counts %s, before zero %s, lateness %.3f ms" % (
            name, header["role"], (header["started_before_zero_ns"] or 0) / 1e9, end["counts"], sum(end["before_zero"].values()),
            end.get("replay", {}).get("max_lateness_ns", 0) / 1e6))
    print()
    print("%-21s %s" % ("difference needed at", "  ".join("%6d ms" % s for s in SHIFTS_MS)))
    worst = {signal: {s: 0.0 for s in SHIFTS_MS} for signal in SIGNALS}
    for (name_a, head_a, _, a), (name_b, head_b, _, b) in itertools.combinations(captures, 2):
        print("%s  against  %s" % (name_a, name_b))
        asked = judge and (head_a["role"], head_b["role"]) == ("reference", "candidate")
        not_asked += 1 if judge and not asked else 0
        for signal in SIGNALS:
            cells = []
            for shift_ms in SHIFTS_MS:
                shift = shift_ms * 1_000_000
                one, other = needed(a[signal], b[signal], shift, window), needed(b[signal], a[signal], shift, window)
                value = None if one is None or other is None else max(one, other)
                cells.append("     none" if value is None else "%9.4f" % value)
                if worst[signal][shift_ms] is not None:
                    worst[signal][shift_ms] = None if value is None else max(worst[signal][shift_ms], value)
                if asked:
                    disagreements += ["%s against %s, %s at %d ms: %s" % (name_a, name_b, signal, shift_ms, what)
                                      for what in judge.agrees(paths[name_a], paths[name_b], signal, shift_ms, value)]
            print("  %-19s %s" % (signal, "  ".join(cells)))
        if len(a["cancel"]) != len(b["cancel"]) or [v for _, v in a["cancel"]] != [v for _, v in b["cancel"]]:
            print("  cancel: %d and %d values, not the same" % (len(a["cancel"]), len(b["cancel"])))
    print()
    print("largest over all %d pairs" % (len(captures) * (len(captures) - 1) // 2))
    for signal in SIGNALS:
        print("  %-19s %s" % (signal, "  ".join("     none" if worst[signal][s] is None else "%9.4f" % worst[signal][s]
                                                 for s in SHIFTS_MS)))
    if judge:
        print()
        print("put to the comparator: %d comparisons, %d figure(s) it does not confirm; %d pair(s) not put to it (roles)"
              % (judge.asked, len(disagreements), not_asked))
        for line in disagreements:
            print("  " + line)
        return 1 if disagreements else 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
