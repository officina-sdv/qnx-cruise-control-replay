#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""How regularly did the component publish its outputs? The period of each output in a capture.

    python3 output_period.py CAPTURE.jsonl [CAPTURE.jsonl ...]

For each output-capture file (interfaces, version 1) and each output signal with at least ten samples:
the number of samples, and the median, the smallest and the largest time between two samples in
milliseconds, with the standard deviation. Only "cancel" is left out: it is an event, not a periodic value.

The times are those of the capture point (the adapter on the laptop, behind the router and the bridge),
not of the component's own clock: the spread includes the path. The median says how often the component
publishes. Status 0; 2 when a file cannot be read or holds no periodic output.
"""
import json
import statistics
import sys

EVENTS = ("cancel",)


def periods(path):
    """{signal: [milliseconds between consecutive samples]} of one capture."""
    times = {}
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("type") == "sample" and row.get("signal") not in EVENTS and isinstance(row.get("t_ns"), int):
                times.setdefault(row["signal"], []).append(row["t_ns"])
    return {signal: [(b - a) / 1e6 for a, b in zip(t, t[1:])] for signal, t in sorted(times.items()) if len(t) >= 10}


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if not argv:
        sys.stderr.write(__doc__)
        return 2
    status = 0
    print("%-58s %-22s %7s %9s %8s %8s %7s" % ("capture", "output", "samples", "median ms", "min ms", "max ms", "sd ms"))
    for path in argv:
        try:
            found = periods(path)
        except (OSError, ValueError) as error:
            sys.stderr.write("cannot read %s: %s\n" % (path, error))
            status = 2
            continue
        if not found:
            sys.stderr.write("no periodic output in %s\n" % path)
            status = 2
        for signal, gaps in found.items():
            print("%-58s %-22s %7d %9.2f %8.2f %8.2f %7.3f" % (
                path[-58:], signal, len(gaps) + 1, statistics.median(gaps), min(gaps), max(gaps), statistics.pstdev(gaps)))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
