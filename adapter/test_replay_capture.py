#!/usr/bin/env python3
"""Tests of replay_capture.py, with a fake bus and a virtual clock. No Zenoh needed.

    python3 -m unittest discover -s adapter
"""
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLES = HERE.parent / "interfaces" / "public" / "samples"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "interfaces" / "public" / "tools"))

import replay_capture as rc  # noqa: E402
import validate  # noqa: E402

VALID = SAMPLES / "input-recording.valid.jsonl"
INVALID = SAMPLES / "input-recording.invalid.jsonl"
MS = 1_000_000
S = 1_000_000_000

RUN_INFO = {
    "run_id": "test-replay-1",
    "role": "candidate",
    "synthetic": True,
    "build": {"component": "cruise-control", "source_revision": "test", "patches": [],
              "toolchain": "test", "binaries": [{"name": "cruise_control_main", "sha256": "0" * 64}]},
    "configuration": {"CRUISE_SIGNAL_BUDGET_MS": "1000", "CRUISE_DEBOUNCE_FAILED_MS": "100"},
    "target": {"os": "linux", "os_version": "test", "arch": "x86_64", "kind": "host", "machine": "test"},
}


class FakeClock:
    """Virtual monotonic clock. Sleeping delivers the bus messages that fall due."""

    def __init__(self, bus, start_ns=10 * S, step_ns=0):
        self.now = start_ns
        self.bus = bus
        self.step_ns = step_ns  # extra time each publish costs, to make lateness visible

    def monotonic_ns(self):
        return self.now

    def sleep_until(self, t_ns):
        self.bus.deliver_until(max(t_ns, self.now), self)
        self.now = max(t_ns, self.now)


class FakeBus:
    def __init__(self):
        self.published = []  # (time, key, text)
        self.subscribed = []
        self.callbacks = {}
        self.scheduled = []  # (time, key, payload bytes)
        self.fail_after = None
        self.clock = None
        self.collecting = []  # was the garbage collector on at each publish

    def publish(self, key, text):
        if self.fail_after is not None and len(self.published) >= self.fail_after:
            raise OSError("bus refused the message")
        self.published.append((self.clock.now, key, text))
        self.collecting.append(__import__("gc").isenabled())
        self.clock.now += self.clock.step_ns

    def subscribe(self, key, callback):
        self.subscribed.append(key)
        self.callbacks[key] = callback

    def schedule(self, t_ns, key, payload):
        self.scheduled.append((t_ns, key, payload))
        self.scheduled.sort(key=lambda item: item[0])

    def deliver_until(self, t_ns, clock):
        while self.scheduled and self.scheduled[0][0] <= t_ns:
            when, key, payload = self.scheduled.pop(0)
            clock.now = max(clock.now, when)
            self.callbacks[key](payload)

    def close(self):
        pass


def run(recording=VALID, outputs=(), step_ns=0, fail_after=None, ready_wait_ns=2 * S, tail_ns=500 * MS):
    bus = FakeBus()
    clock = FakeClock(bus, step_ns=step_ns)
    bus.clock = clock
    bus.fail_after = fail_after
    start = clock.now
    for offset, key, payload in outputs:
        bus.schedule(start + offset, key, payload)
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "capture.jsonl"
        result = rc.replay_and_capture(recording, out, bus, RUN_INFO, ready_wait_ns=ready_wait_ns,
                                       tail_ns=tail_ns, clock=clock.monotonic_ns,
                                       sleep_until=clock.sleep_until, component_started_at_launch=True)
        text = out.read_text(encoding="utf-8") if out.exists() else None
        errors = validate.validate_file(str(out), "output-capture") if out.exists() else None
    return result, bus, text, errors


def recording_samples(path):
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return lines[0], lines[1:-1], lines[-1]


class InputSide(unittest.TestCase):
    def test_valid_recording_is_accepted_and_every_sample_published_in_order(self):
        result, bus, text, errors = run()
        self.assertTrue(result.accepted, result.reason)
        _, samples, _ = recording_samples(VALID)
        self.assertEqual(len(bus.published), len(samples))
        for (when, key, text_value), sample in zip(bus.published, samples):
            self.assertEqual(key, rc.INPUT_KEYS[sample["signal"]])
            self.assertEqual(json.loads(text_value), sample["value"])

    def test_each_sample_is_published_at_time_zero_plus_t_ns_never_early(self):
        result, bus, _, _ = run()
        zero = result.time_zero_ns
        _, samples, _ = recording_samples(VALID)
        for (when, _, _), sample in zip(bus.published, samples):
            self.assertGreaterEqual(when - zero, sample["t_ns"])

    def test_numbers_are_written_with_a_decimal_point_or_an_exponent(self):
        for value, text in ((50, "50.0"), (50.0, "50.0"), (-0.5, "-0.5"), (1e-05, "1e-05"), (100.25, "100.25")):
            self.assertEqual(rc.bus_text(value), text)
        self.assertEqual(rc.bus_text(True), "true")
        self.assertEqual(rc.bus_text(False), "false")

    def test_invalid_recording_is_refused_with_the_rule_and_nothing_is_published(self):
        result, bus, text, _ = run(recording=INVALID)
        self.assertFalse(result.accepted)
        self.assertRegex(result.reason, r"IR-\d+")
        self.assertEqual(bus.published, [])
        self.assertIsNone(text, "a refused replay writes no output capture")

    def test_nothing_is_published_before_time_zero(self):
        result, bus, _, _ = run()
        self.assertTrue(all(when >= result.time_zero_ns for when, _, _ in bus.published))
        self.assertEqual(result.time_zero_ns - result.launch_ns, 2 * S)


class OutputSide(unittest.TestCase):
    def outputs(self):
        # Offsets from launch; time zero is at 2 s.
        return [
            (1 * S, "adas/cruise_control/target_speed", b"0.0"),            # before zero
            (2 * S + 600 * MS, "adas/cruise_control/target_speed", b"50.0"),
            (2 * S + 600 * MS, "adas/cruise_control/thruttle_req", b" 0.03\n"),
            (2 * S + 700 * MS, "adas/cruise_control/thruttle_req", b"nan"),
            (2 * S + 800 * MS, "adas/cruise_control/cancel_req", b"false"),
            (2 * S + 900 * MS, "adas/cruise_control/cancel_req", b"True"),
            (60 * S, "adas/cruise_control/target_speed", b"51.0"),           # after the stop
        ]

    def test_capture_of_a_replay_is_valid_by_the_interfaces_validator(self):
        result, _, text, errors = run(outputs=self.outputs())
        self.assertTrue(result.accepted, result.reason)
        self.assertEqual(errors, [], text)

    def test_header_carries_build_target_and_input_recording(self):
        _, _, text, _ = run(outputs=self.outputs())
        header = json.loads(text.splitlines()[0])
        rec_header, samples, rec_end = recording_samples(VALID)
        self.assertEqual(header["source"], "replay")
        self.assertEqual(header["build"], RUN_INFO["build"])
        self.assertEqual(header["target"], RUN_INFO["target"])
        self.assertEqual(header["configuration"], RUN_INFO["configuration"])
        self.assertEqual(header["input_recording"], {
            "run_id": rec_header["run_id"], "sha256": hashlib.sha256(VALID.read_bytes()).hexdigest(),
            "end_ns": rec_end["end_ns"], "samples": len(samples), "synthetic": rec_header["synthetic"]})
        self.assertEqual(header["started_before_zero_ns"], 2 * S)

    def test_values_before_time_zero_are_counted_not_written(self):
        _, _, text, _ = run(outputs=self.outputs())
        lines = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(lines[-1]["before_zero"], {"target_speed": 1, "acceleration_request": 0, "cancel": 0})
        self.assertTrue(all(line["t_ns"] >= 0 for line in lines[1:-1]))

    def test_malformed_values_are_written_as_null_with_raw(self):
        _, _, text, _ = run(outputs=self.outputs())
        samples = [json.loads(line) for line in text.splitlines()[1:-1]]
        by_raw = {s.get("raw"): s for s in samples if s["value"] is None}
        self.assertEqual(set(by_raw), {"nan", "True"})
        accel = [s for s in samples if s["signal"] == "acceleration_request"]
        self.assertEqual(accel[0]["value"], 0.03)

    def test_capture_stops_at_or_after_the_end_of_the_recording(self):
        _, _, text, _ = run(outputs=self.outputs())
        end = json.loads(text.splitlines()[-1])
        _, _, rec_end = recording_samples(VALID)
        self.assertGreaterEqual(end["end_ns"], rec_end["end_ns"])
        self.assertNotIn(51.0, [json.loads(line).get("value") for line in text.splitlines()[1:-1]])

    def test_replay_report_counts_samples_and_largest_lateness(self):
        _, _, text, _ = run(outputs=self.outputs(), step_ns=1 * MS)
        end = json.loads(text.splitlines()[-1])
        _, samples, _ = recording_samples(VALID)
        self.assertEqual(end["replay"]["samples_published"], len(samples))
        self.assertGreater(end["replay"]["max_lateness_ns"], 0)

    def test_a_publish_failure_ends_the_capture_not_complete(self):
        result, bus, text, errors = run(outputs=self.outputs(), fail_after=3)
        end = json.loads(text.splitlines()[-1])
        self.assertFalse(end["complete"])
        self.assertIn("bus refused", end["reason"])
        self.assertEqual(len(bus.published), 3)
        self.assertTrue(any(e.startswith("OC-8") for e in errors))


class NoRouteToVehicleControl(unittest.TestCase):
    def test_publishes_only_input_keys_and_subscribes_only_output_keys(self):
        _, bus, _, _ = run()
        self.assertEqual({key for _, key, _ in bus.published} - set(rc.INPUT_KEYS.values()), set())
        self.assertEqual(sorted(bus.subscribed), sorted(rc.OUTPUT_KEYS.values()))
        self.assertEqual(set(rc.INPUT_KEYS.values()) & set(rc.OUTPUT_KEYS.values()), set())


class WellFormedText(unittest.TestCase):
    def test_parse_follows_section_4_3(self):
        cases = [
            (b" 50.0\n", "number", 50.0), (b"-3", "number", -3), (b"1e-05", "number", 1e-05),
            (b"nan", "number", None), (b"inf", "number", None), (b"1e999", "number", None),
            (b"", "number", None), (b"+1", "number", None), (b"0x10", "number", None),
            (b"true", "boolean", True), (b" false\r\n", "boolean", False),
            (b"True", "boolean", None), (b"1", "boolean", None),
        ]
        for payload, kind, expected in cases:
            value, raw = rc.parse_bus_text(payload, kind)
            self.assertEqual(value, expected, payload)
            self.assertEqual(type(value), type(expected), payload)
            self.assertEqual(raw, payload.decode("utf-8"))

    def test_raw_replaces_bytes_that_are_not_utf8(self):
        value, raw = rc.parse_bus_text(b"\xff1.0", "number")
        self.assertIsNone(value)
        self.assertEqual(raw, "�1.0")



class TickClock:
    """A clock that moves only when the wait sleeps, or by a fixed step each time it is read."""

    def __init__(self, read_step_ns=1000, oversleep_ns=0):
        self.now = 5 * S
        self.read_step_ns = read_step_ns
        self.oversleep_ns = oversleep_ns
        self.sleeps = []  # (time the sleep began, seconds asked for)

    def monotonic_ns(self):
        self.now += self.read_step_ns
        return self.now

    def sleep(self, seconds):
        self.sleeps.append((self.now, seconds))
        self.now += int(round(seconds * 1e9)) + self.oversleep_ns


class AwakeWait(unittest.TestCase):
    """The wait used with real-time scheduling: sleep to a guard before the time, then stay awake."""

    def test_it_never_returns_early(self):
        for oversleep in (0, 400_000, 3 * MS):
            clock = TickClock(oversleep_ns=oversleep)
            wait = rc.awake_wait(clock.monotonic_ns, clock.sleep, guard_ns=1500_000, awake_budget_ns=20 * MS)
            due = clock.now + 37 * MS
            wait(due)
            self.assertGreaterEqual(clock.now, due)

    def test_it_sleeps_only_to_the_guard_and_is_awake_for_the_rest(self):
        clock = TickClock()
        wait = rc.awake_wait(clock.monotonic_ns, clock.sleep, guard_ns=1500_000, awake_budget_ns=20 * MS)
        due = clock.now + 10 * MS
        wait(due)
        self.assertEqual(len(clock.sleeps), 1)
        began, seconds = clock.sleeps[0]
        self.assertLessEqual(began + int(round(seconds * 1e9)), due - 1500_000 + 2000)  # the sleep ends at the guard
        self.assertLess(clock.now - due, 5000)  # awake: it returns within a few clock readings of the time

    def test_a_time_inside_the_guard_is_waited_for_awake_without_a_sleep(self):
        clock = TickClock()
        wait = rc.awake_wait(clock.monotonic_ns, clock.sleep, guard_ns=1500_000, awake_budget_ns=20 * MS)
        wait(clock.now + 1 * MS)
        self.assertEqual(clock.sleeps, [])

    def test_a_time_already_past_returns_at_once(self):
        clock = TickClock()
        wait = rc.awake_wait(clock.monotonic_ns, clock.sleep, guard_ns=1500_000, awake_budget_ns=20 * MS)
        wait(clock.now - 1 * MS)
        self.assertEqual(clock.sleeps, [])

    def test_it_is_never_awake_longer_than_the_budget_without_a_sleep(self):
        # Many times closer together than the guard: without the budget the program would never sleep,
        # and a real-time thread that never sleeps is stopped by the system.
        clock = TickClock()
        wait = rc.awake_wait(clock.monotonic_ns, clock.sleep, guard_ns=1500_000, awake_budget_ns=20 * MS)
        start = clock.now
        for i in range(1, 101):
            wait(start + i * MS)  # 100 ms of times 1 ms apart
            self.assertGreaterEqual(clock.now, start + i * MS)
        self.assertGreaterEqual(len(clock.sleeps), 4)
        last = start
        for began, _ in clock.sleeps:
            self.assertLessEqual(began - last, 21 * MS)
            last = began


class RealTime(unittest.TestCase):
    """Real-time scheduling is asked for, never assumed; what was granted is said."""

    def machine(self, own_right, rtkit, threads=(11, 12, 13)):
        calls = {"own": [], "rtkit": [], "limit": 0}

        def set_policy(tid):
            calls["own"].append(tid)
            if not own_right:
                raise PermissionError("not permitted")

        def ask_rtkit(tid):
            calls["rtkit"].append(tid)
            return None if rtkit else "RealtimeKit refused"

        def set_limit():
            calls["limit"] += 1

        return calls, dict(thread_ids=lambda: list(threads), set_policy=set_policy, ask_rtkit=ask_rtkit, set_limit=set_limit)

    def test_with_its_own_right_every_thread_is_made_real_time_without_realtimekit(self):
        calls, machine = self.machine(own_right=True, rtkit=False)
        granted, said = rc.make_realtime(**machine)
        self.assertTrue(granted)
        self.assertEqual(calls["own"], [11, 12, 13])
        self.assertEqual(calls["rtkit"], [])
        self.assertIn("3 of 3", said)

    def test_without_the_right_realtimekit_is_asked_for_every_thread(self):
        calls, machine = self.machine(own_right=False, rtkit=True)
        granted, said = rc.make_realtime(**machine)
        self.assertTrue(granted)
        self.assertEqual(calls["rtkit"], [11, 12, 13])
        self.assertEqual(calls["limit"], 1)  # RealtimeKit refuses a process without the running-time limit
        self.assertIn("RealtimeKit", said)

    def test_refused_everywhere_it_says_so_and_does_not_fail(self):
        calls, machine = self.machine(own_right=False, rtkit=False)
        granted, said = rc.make_realtime(**machine)
        self.assertFalse(granted)
        self.assertIn("RealtimeKit refused", said)

    def test_granted_means_every_thread_not_some(self):
        # A thread left at normal priority can hold the interpreter lock while a busy machine keeps it
        # off the processor: the publishing thread then waits for it, real time or not.
        calls, machine = self.machine(own_right=False, rtkit=True)
        machine["ask_rtkit"] = lambda tid: None if tid != 12 else "limit of real-time threads reached"
        granted, said = rc.make_realtime(**machine)
        self.assertFalse(granted)
        self.assertIn("2 of 3", said)

    def test_an_unexpected_error_is_a_refusal_not_a_crash(self):
        calls, machine = self.machine(own_right=False, rtkit=True)

        def broken():
            raise OSError("no /proc")
        machine["thread_ids"] = broken
        granted, said = rc.make_realtime(**machine)
        self.assertFalse(granted)
        self.assertIn("no /proc", said)


class ReplayPreparation(unittest.TestCase):
    def test_prepare_runs_after_the_subscriptions_and_before_the_wait(self):
        seen = {}
        bus = FakeBus()
        clock = FakeClock(bus)
        bus.clock = clock

        def prepare():
            seen["subscribed"] = list(bus.subscribed)
            seen["published"] = len(bus.published)
            seen["at"] = clock.now

        with tempfile.TemporaryDirectory() as tmp:
            result = rc.replay_and_capture(VALID, pathlib.Path(tmp) / "c.jsonl", bus, RUN_INFO, ready_wait_ns=2 * S,
                                           tail_ns=500 * MS, clock=clock.monotonic_ns, sleep_until=clock.sleep_until,
                                           prepare=prepare)
        self.assertEqual(sorted(seen["subscribed"]), sorted(rc.OUTPUT_KEYS.values()))
        self.assertEqual(seen["published"], 0)
        self.assertEqual(seen["at"], result.launch_ns)  # the wait for the component starts after it

    def test_the_collector_is_on_again_after_a_replay(self):
        import gc
        self.assertTrue(gc.isenabled())
        _, bus, _, _ = run()
        self.assertTrue(bus.collecting and not any(bus.collecting))  # off while the samples go out
        self.assertTrue(gc.isenabled())
        run(fail_after=3)
        self.assertTrue(gc.isenabled())

    def test_the_wait_follows_what_was_granted(self):
        scheduling = rc.Scheduling()
        clock = TickClock()
        scheduling.realtime = False
        self.assertEqual(scheduling.sleep_until(clock.monotonic_ns).__qualname__.split(".")[0], "plain_wait")
        scheduling.realtime = True
        self.assertEqual(scheduling.sleep_until(clock.monotonic_ns).__qualname__.split(".")[0], "awake_wait")

    def test_a_thread_that_ended_is_not_a_refusal(self):
        def set_policy(tid):
            if tid == 12:
                raise ProcessLookupError()
        granted, said = rc.make_realtime(thread_ids=lambda: [11, 12, 13], set_policy=set_policy,
                                         ask_rtkit=lambda tid: "must not be asked", set_limit=lambda: None)
        self.assertTrue(granted)
        self.assertIn("2 of 2", said)


if __name__ == "__main__":
    unittest.main()
