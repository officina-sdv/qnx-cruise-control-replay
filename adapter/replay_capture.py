#!/usr/bin/env python3
"""Replay an input recording on Zenoh and capture the component's outputs (interfaces version 1).

    python3 replay_capture.py RECORDING.jsonl CAPTURE.jsonl --run-info RUN.json
        [--ready-wait-s 5] [--tail-s 1] [--component-started-at-launch] [--zenoh-config FILE]

One program is the replayer and the capture tool (rule CP-1), with one monotonic clock.
It publishes only on the four input keys and only reads the three output keys (CP-5).

RUN.json gives what the tool cannot measure: run_id, role, synthetic, build,
configuration and target (section 4.5). The tool adds the rest.

Exit status: 0 when the capture is complete and valid, 1 when the recording was refused
or the capture is not complete or not valid, 2 when the command line is wrong.
"""
import argparse
import datetime
import hashlib
import json
import math
import pathlib
import re
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "interfaces" / "public" / "tools"))
import validate  # noqa: E402

TOOL = {"name": "replay_capture.py", "version": "1"}

# The proposed binding (interfaces TRACE.md, section 6).
INPUT_KEYS = {
    "sim_time": "vehicle/status/clock_status",
    "vehicle_speed": "vehicle/status/velocity_status",
    "speed_adjustment": "vehicle/control/delta_speed",
    "cruise_engaged": "vcu/control/cc_engage_sts",
}
OUTPUT_KEYS = {
    "target_speed": "adas/cruise_control/target_speed",
    "acceleration_request": "adas/cruise_control/thruttle_req",
    "cancel": "adas/cruise_control/cancel_req",
}
OUTPUT_KINDS = {"target_speed": "number", "acceleration_request": "number", "cancel": "boolean"}
RUN_INFO_MEMBERS = ("run_id", "role", "synthetic", "build", "configuration", "target")

# A JSON number (RFC 8259): optional minus, int, optional fraction, optional exponent.
JSON_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z")


def bus_text(value):
    """Text a replayer writes on the bus (section 8)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return repr(float(value))  # shortest text that reads back as the same float; always has '.' or 'e'


def parse_bus_text(payload, kind):
    """Value of a text read from the bus (section 4.3). Returns (value or None, raw)."""
    raw = payload.decode("utf-8", errors="replace")
    text = raw.strip(" \t\r\n")
    if kind == "boolean":
        return {"true": True, "false": False}.get(text), raw
    if not JSON_NUMBER.match(text):
        return None, raw
    value = int(text) if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", text) else float(text)
    if not math.isfinite(value):
        return None, raw
    if isinstance(value, int) and abs(value) > validate.MAX_INTEGER:
        value = float(value)
        if not math.isfinite(value):
            return None, raw
    return value, raw


class Result:
    def __init__(self):
        self.accepted = False
        self.reason = None
        self.launch_ns = None
        self.time_zero_ns = None
        self.complete = False
        self.capture_errors = None


class _Capture:
    """Receives output values from the bus thread and keeps them in arrival order."""

    def __init__(self, clock):
        self.clock = clock
        self.lock = threading.Lock()
        self.zero = None
        self.stopped = False
        self.samples = []
        self.before_zero = {name: 0 for name in OUTPUT_KEYS}

    def callback(self, signal):
        def receive(payload):
            with self.lock:
                if self.stopped:
                    return
                now = self.clock()
                if self.zero is None or now < self.zero:
                    self.before_zero[signal] += 1
                    return
                self.samples.append((now - self.zero, signal, payload))
        return receive

    def start(self, zero):
        with self.lock:
            self.zero = zero

    def stop(self):
        with self.lock:
            self.stopped = True
            return list(self.samples)


def _read_recording(path):
    errors = validate.validate_file(str(path), "input-recording")
    if errors:
        return None, "input recording refused (RP-1): " + "; ".join(errors)
    data = pathlib.Path(path).read_bytes()
    lines = [json.loads(line) for line in data.decode("utf-8").splitlines()]
    return (lines[0], lines[1:-1], lines[-1], hashlib.sha256(data).hexdigest()), None


def _line(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def replay_and_capture(recording_path, capture_path, bus, run_info, ready_wait_ns, tail_ns,
                       clock=time.monotonic_ns, sleep_until=None, component_started_at_launch=False):
    """Replay the recording on the bus and write the output capture. Returns a Result."""
    if sleep_until is None:
        def sleep_until(t_ns):
            while True:
                left = t_ns - clock()
                if left <= 0:
                    return
                time.sleep(min(left, 50_000_000) / 1e9 if left > 2_000_000 else 0)

    result = Result()
    missing = [name for name in RUN_INFO_MEMBERS if name not in run_info]
    if missing:
        result.reason = "run information lacks " + ", ".join(missing)
        return result
    recording, reason = _read_recording(recording_path)
    if recording is None:
        result.reason = reason
        return result  # RP-1: nothing published, no capture written
    header, samples, end, checksum = recording
    result.accepted = True

    started_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    capture = _Capture(clock)
    for signal, key in OUTPUT_KEYS.items():
        bus.subscribe(key, capture.callback(signal))

    # RP-2: the component was started and its inputs are connected; wait, then take time zero.
    result.launch_ns = clock()
    sleep_until(result.launch_ns + ready_wait_ns)
    zero = clock()
    result.time_zero_ns = zero
    capture.start(zero)

    published, max_lateness, failure = 0, 0, None
    for sample in samples:  # RP-3, RP-4: each sample once, at zero + t_ns, never early
        due = zero + sample["t_ns"]
        sleep_until(due)
        lateness = clock() - due
        try:
            bus.publish(INPUT_KEYS[sample["signal"]], bus_text(sample["value"]))
        except Exception as error:  # RP-6: stop publishing, the capture is not complete
            failure = "publishing sample %d (%s) failed: %s" % (published, sample["signal"], error)
            break
        published += 1
        max_lateness = max(max_lateness, lateness)

    # CP-4: stop at or after the end of the recording.
    if failure is None:
        sleep_until(zero + end["end_ns"] + tail_ns)
    stop_ns = clock() - zero
    received = capture.stop()

    lines, counts, seq = [], {name: 0 for name in OUTPUT_KEYS}, {name: 0 for name in OUTPUT_KEYS}
    for t_ns, signal, payload in received:
        value, raw = parse_bus_text(payload, OUTPUT_KINDS[signal])
        sample = {"type": "sample", "t_ns": t_ns, "signal": signal, "seq": seq[signal], "value": value}
        if value is None:
            sample["raw"] = raw
        lines.append(sample)
        seq[signal] += 1
        counts[signal] += 1
    last_t = lines[-1]["t_ns"] if lines else 0

    capture_header = {
        "type": "header", "format": "output-capture", "version": 1,
        "run_id": run_info["run_id"], "started_utc": started_utc, "synthetic": run_info["synthetic"],
        "role": run_info["role"], "source": "replay",
        "input_recording": {"run_id": header["run_id"], "sha256": checksum, "end_ns": end["end_ns"],
                            "samples": len(samples), "synthetic": header["synthetic"]},
        "started_before_zero_ns": (zero - result.launch_ns) if component_started_at_launch else None,
        "capture_tool": TOOL, "build": run_info["build"], "configuration": run_info["configuration"],
        "target": run_info["target"],
    }
    if "notes" in run_info:
        capture_header["notes"] = run_info["notes"]
    end_record = {"type": "end", "complete": failure is None}
    if failure is not None:
        end_record["reason"] = failure
    end_record.update({"end_ns": max(stop_ns, last_t), "counts": counts, "before_zero": capture.before_zero,
                       "replay": {"samples_published": published, "max_lateness_ns": max_lateness}})

    text = "".join(_line(obj) + "\n" for obj in [capture_header] + lines + [end_record])
    pathlib.Path(capture_path).write_text(text, encoding="utf-8")
    result.complete = failure is None
    result.reason = failure
    result.capture_errors = validate.validate_file(str(capture_path), "output-capture")
    return result


class ZenohBus:
    """The bus side of the binding: Zenoh, values as UTF-8 text."""

    def __init__(self, config_path=None):
        import zenoh  # imported here so that the tests run without it
        config = zenoh.Config.from_file(config_path) if config_path else zenoh.Config()
        self.session = zenoh.open(config)
        self.publishers = {key: self.session.declare_publisher(key) for key in INPUT_KEYS.values()}
        self.subscribers = []

    def publish(self, key, text):
        self.publishers[key].put(text.encode("utf-8"))

    def subscribe(self, key, callback):
        self.subscribers.append(
            self.session.declare_subscriber(key, lambda sample: callback(bytes(sample.payload.to_bytes()))))

    def close(self):
        for subscriber in self.subscribers:
            subscriber.undeclare()
        for publisher in self.publishers.values():
            publisher.undeclare()
        self.session.close()


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recording")
    parser.add_argument("capture")
    parser.add_argument("--run-info", required=True, help="JSON file: run_id, role, synthetic, build, configuration, target")
    parser.add_argument("--ready-wait-s", type=float, default=5.0)
    parser.add_argument("--tail-s", type=float, default=1.0)
    parser.add_argument("--component-started-at-launch", action="store_true",
                        help="the component was started right before this program; record the wait as started_before_zero_ns")
    parser.add_argument("--zenoh-config")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return 2 if exit_.code else 0
    run_info = json.loads(pathlib.Path(args.run_info).read_text(encoding="utf-8"))
    if pathlib.Path(args.capture).exists():
        print("refusing to overwrite %s" % args.capture, file=sys.stderr)
        return 2
    bus = ZenohBus(args.zenoh_config)
    try:
        result = replay_and_capture(args.recording, args.capture, bus, run_info,
                                    ready_wait_ns=int(args.ready_wait_s * 1e9), tail_ns=int(args.tail_s * 1e9),
                                    component_started_at_launch=args.component_started_at_launch)
    finally:
        bus.close()
    if not result.accepted:
        print(result.reason, file=sys.stderr)
        return 1
    print("capture written: %s (%s)" % (args.capture, "complete" if result.complete else "NOT complete: " + result.reason))
    for error in result.capture_errors:
        print("  " + error)
    return 0 if result.complete and not result.capture_errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
