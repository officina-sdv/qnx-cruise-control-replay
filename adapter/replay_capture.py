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

Timing. A sample must leave within a small part of a millisecond of its time, also when the machine is
busy. A normal program cannot promise that: the system wakes it when it finds time. So the program asks
for real-time scheduling for all its threads, with its own right when the machine gives one (a limit of
real-time priority, or the capability), otherwise from RealtimeKit, the system service that desktop
Linux uses for audio. It locks its memory and stops the garbage collector while it replays. It prints
what it was granted on the line "scheduling:". When real time is refused the replay still runs; the
largest lateness is measured and reported in every case (RP-6), so a late replay is never hidden.
"""
import argparse
import ctypes
import datetime
import gc
import hashlib
import json
import math
import os
import pathlib
import re
import resource
import signal
import subprocess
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

# Real-time scheduling (see "Timing" above).
RT_PRIORITY = 20              # the highest priority RealtimeKit gives by default; above every normal program
RT_RUNNING_LIMIT_US = 200_000  # RLIMIT_RTTIME: RealtimeKit refuses a process without it, and allows at most this
RT_RUNNING_WARN_US = 100_000   # the soft limit: the system warns here (SIGXCPU) and the program gives real time back;
                               # at the hard limit it would be killed without a word
SWITCH_INTERVAL_S = 0.0001    # how long a thread keeps the interpreter lock when another waits: the thread that stamps
                              # an output must not wait for the publishing thread to finish staying awake
GUARD_NS = 1_500_000          # awake for the last 1.5 ms before a sample: waking from a deep sleep state of the
                              # processor took up to 1 ms on the lab machine (measured 2026-12-14)
AWAKE_BUDGET_NS = 20_000_000  # longest time awake without a sleep; far below RT_RUNNING_LIMIT_US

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


def plain_wait(clock):
    """Wait for a monotonic time with the system's sleep. For a program without real-time scheduling."""
    def sleep_until(t_ns):
        while True:
            left = t_ns - clock()
            if left <= 0:
                return
            time.sleep(min(left, 50_000_000) / 1e9 if left > 2_000_000 else 0)
    return sleep_until


def awake_wait(clock, sleep, guard_ns=GUARD_NS, awake_budget_ns=AWAKE_BUDGET_NS):
    """Wait for a monotonic time: sleep until guard_ns before it, then stay awake. Never returns early.

    Only for a thread with real-time scheduling. Staying awake takes the wake-up of the processor and of
    the scheduler out of the lateness; a normal thread that stays awake is put aside by a busy system for
    longer than it would have been late (measured: worse than plain_wait with 16 busy processes).
    A real-time thread that never sleeps is stopped by the system (RLIMIT_RTTIME), so after awake_budget_ns
    without a sleep it sleeps for a moment, also when a sample is then late: the lateness is reported.
    """
    state = {"slept_at": clock()}

    def sleep_until(t_ns):
        while True:
            now = clock()
            left = t_ns - now
            if left <= 0:
                return
            if left > guard_ns:
                sleep((left - guard_ns) / 1e9)
                state["slept_at"] = clock()
            elif now - state["slept_at"] >= awake_budget_ns:
                sleep(50e-6)
                state["slept_at"] = clock()
    return sleep_until


def _thread_ids():
    return sorted(int(name) for name in os.listdir("/proc/self/task"))


def _set_policy(tid):
    os.sched_setscheduler(tid, os.SCHED_FIFO, os.sched_param(RT_PRIORITY))


def _set_limit():
    resource.setrlimit(resource.RLIMIT_RTTIME, (RT_RUNNING_WARN_US, RT_RUNNING_LIMIT_US))


def _ask_rtkit(tid):
    """Ask RealtimeKit to make one thread of this process real time. Returns None, or why not."""
    try:
        done = subprocess.run(
            ["busctl", "--system", "call", "org.freedesktop.RealtimeKit1", "/org/freedesktop/RealtimeKit1",
             "org.freedesktop.RealtimeKit1", "MakeThreadRealtimeWithPID", "ttu", str(os.getpid()), str(tid),
             str(RT_PRIORITY)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        return "RealtimeKit could not be asked: %s" % error
    return None if done.returncode == 0 else "RealtimeKit: %s" % (done.stderr.strip() or "status %d" % done.returncode)


def make_realtime(thread_ids=_thread_ids, set_policy=_set_policy, ask_rtkit=_ask_rtkit, set_limit=_set_limit):
    """Give every thread of this process real-time scheduling. Returns (granted, what to say).

    Every thread, not only the one that publishes: a thread left at normal priority can hold the
    interpreter lock while a busy machine keeps it off the processor, and the publishing thread then
    waits for it (priority inversion). Call it when all threads exist: after the bus is open and the
    subscriptions are made. Granted means every thread. It never raises.
    """
    try:
        threads = thread_ids()
        own, asked, refused, limit_set, ended = 0, 0, None, False, 0
        for tid in threads:
            try:
                set_policy(tid)
                own += 1
                continue
            except ProcessLookupError:
                ended += 1  # the thread ended since the list was read: nothing to make real time
                continue
            except OSError:
                pass  # no right of its own
            if not limit_set:
                set_limit()
                limit_set = True
            reason = ask_rtkit(tid)
            if reason is None:
                asked += 1
            else:
                refused = reason
        how = " and ".join(text for count, text in ((own, "its own right, first in first out"),
                                                    (asked, "RealtimeKit, round robin")) if count)
        threads = threads[ended:]  # only the number is used from here on
        said = "real time for %d of %d threads" % (own + asked, len(threads))
        if how:
            said += " (%s, priority %d)" % (how, RT_PRIORITY)
        if refused:
            said += "; refused: %s" % refused
        return own + asked == len(threads) and bool(threads), said
    except Exception as error:  # what the machine cannot give is said, never fatal
        return False, "real time not available: %s" % error


def _back_to_normal(*_):
    """The system warns a real-time thread that ran too long without a sleep: give real time back, go on."""
    for tid in _thread_ids():
        try:
            os.sched_setscheduler(tid, os.SCHED_OTHER, os.sched_param(0))
        except OSError:
            pass
    print("scheduling: real time given back, a thread ran %d ms without a sleep" % (RT_RUNNING_WARN_US // 1000),
          file=sys.stderr)


def lock_memory():
    """Keep the program's memory in RAM, so that no page has to be read back in the middle of a replay."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.mlockall(3) != 0:  # MCL_CURRENT | MCL_FUTURE
            return "memory not locked (%s)" % os.strerror(ctypes.get_errno())
        return "memory locked"
    except Exception as error:
        return "memory not locked (%s)" % error


class Scheduling:
    """What the command-line program asks of the machine before a replay, and what it was given."""

    def __init__(self):
        self.realtime = False
        self.said = "not asked for"

    def prepare(self):
        signal.signal(signal.SIGXCPU, _back_to_normal)
        self.realtime, said = make_realtime()
        self.said = "%s, %s" % (said, lock_memory())
        if self.realtime:
            sys.setswitchinterval(SWITCH_INTERVAL_S)
        else:
            self.said += "; NOT real time: on a busy machine a sample can leave late"
        print("scheduling: " + self.said, flush=True)

    def at_the_end(self):
        """Say it when a thread was not real time at the end: one made later, or real time given back."""
        if not self.realtime:
            return
        normal = 0
        for tid in _thread_ids():
            try:
                normal += os.sched_getscheduler(tid) & ~getattr(os, "SCHED_RESET_ON_FORK", 0) not in (os.SCHED_FIFO, os.SCHED_RR)
            except OSError:
                pass
        if normal:
            print("scheduling: at the end %d thread(s) were not real time" % normal, flush=True)

    def sleep_until(self, clock):
        return awake_wait(clock, time.sleep) if self.realtime else plain_wait(clock)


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
                       clock=time.monotonic_ns, sleep_until=None, component_started_at_launch=False, prepare=None):
    """Replay the recording on the bus and write the output capture. Returns a Result.

    prepare, when given, is called once after the subscriptions are made and before the wait for the
    component starts: every thread of the bus exists then.
    """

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

    # The text of every sample is made before the wait, and the garbage collector rests while the samples
    # go out: nothing but the wait and the call of the bus stands between a sample and its time.
    texts = [(INPUT_KEYS[sample["signal"]], bus_text(sample["value"])) for sample in samples]
    if prepare is not None:
        prepare()
    if sleep_until is None:
        sleep_until = plain_wait(clock)

    # RP-2: the component was started and its inputs are connected; wait, then take time zero.
    result.launch_ns = clock()
    sleep_until(result.launch_ns + ready_wait_ns)
    zero = clock()
    result.time_zero_ns = zero
    capture.start(zero)

    published, max_lateness, failure = 0, 0, None
    collecting = gc.isenabled()
    gc.disable()
    try:
        for sample, (key, text) in zip(samples, texts):  # RP-3, RP-4: each sample once, at zero + t_ns, never early
            due = zero + sample["t_ns"]
            sleep_until(due)
            lateness = clock() - due
            try:
                bus.publish(key, text)
            except Exception as error:  # RP-6: stop publishing, the capture is not complete
                failure = "publishing sample %d (%s) failed: %s" % (published, sample["signal"], error)
                break
            published += 1
            max_lateness = max(max_lateness, lateness)

        # CP-4: stop at or after the end of the recording.
        if failure is None:
            sleep_until(zero + end["end_ns"] + tail_ns)
    finally:
        if collecting:
            gc.enable()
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
    scheduling = Scheduling()
    waits = {}

    def sleep_until(t_ns):  # chosen at the first wait: after prepare, when it is known what was granted
        if "wait" not in waits:
            waits["wait"] = scheduling.sleep_until(time.monotonic_ns)
        waits["wait"](t_ns)

    try:
        result = replay_and_capture(args.recording, args.capture, bus, run_info,
                                    ready_wait_ns=int(args.ready_wait_s * 1e9), tail_ns=int(args.tail_s * 1e9),
                                    component_started_at_launch=args.component_started_at_launch,
                                    sleep_until=sleep_until, prepare=scheduling.prepare)
        scheduling.at_the_end()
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
