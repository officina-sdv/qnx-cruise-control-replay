#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Count every value seen on the Zenoh bus, by key, until told to stop.

It subscribes to "**" and publishes nothing. On SIGTERM or SIGINT it writes one JSON object:
each key seen with the number of values and the first and last time, by this machine's clock.

    python3 observe_bus.py OUT.json [--zenoh-config FILE]
"""
import json
import signal
import sys
import threading
import time

if sys.argv[1:2] in (["-h"], ["--help"]):     # asked for the usage: print it without needing Zenoh
    print(__doc__.strip())
    sys.exit(0)

import zenoh


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    out = argv[0]
    config = zenoh.Config.from_file(argv[2]) if len(argv) == 3 and argv[1] == "--zenoh-config" else zenoh.Config()
    deadline = time.time() + 60
    while True:
        try:
            session = zenoh.open(config)
            break
        except Exception as error:  # the router is not up yet
            if time.time() > deadline:
                print("no bus: %s" % error, file=sys.stderr)
                return 1
            time.sleep(0.5)
    seen, lock, stop = {}, threading.Lock(), threading.Event()

    def receive(sample):
        now = time.time()
        with lock:
            entry = seen.setdefault(str(sample.key_expr), {"values": 0, "first_unix_s": now})
            entry["values"] += 1
            entry["last_unix_s"] = now

    subscriber = session.declare_subscriber("**", receive)
    started = time.time()
    print("observing", flush=True)
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    stop.wait()
    subscriber.undeclare()
    session.close()
    with lock, open(out, "w", encoding="utf-8") as handle:
        json.dump({"observed_from_unix_s": started, "observed_to_unix_s": time.time(),
                   "subscription": "**", "keys": dict(sorted(seen.items()))}, handle, indent=1)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
