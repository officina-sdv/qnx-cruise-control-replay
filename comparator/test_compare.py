#!/usr/bin/env python3
"""Tests of compare.py: the samples, and changed copies of them for each step of the comparison.

The sample captures hold the same outputs 20 ms apart: target speed and acceleration
request every 250 ms from 0.55 s, then three cancel values from 3.1 s. The input
recording ends at 4 s. The sample criteria allow 100 ms, 0.5 km/h and 0.1 m/s2.
"""
import copy
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
PUBLIC = HERE.parent / "interfaces" / "public"
SAMPLES = PUBLIC / "samples"
sys.path.insert(0, str(PUBLIC / "tools"))
sys.path.insert(0, str(HERE))
import compare  # noqa: E402
import validate  # noqa: E402

MS = 1_000_000
SIGNALS = ("target_speed", "acceleration_request", "cancel")
REFERENCE = SAMPLES / "output-capture.reference.valid.jsonl"
CANDIDATE = SAMPLES / "output-capture.candidate.valid.jsonl"
RECORDING = SAMPLES / "input-recording.valid.jsonl"
GIVEN = object()  # "use what the test case holds"


def load(path):
    return [json.loads(line) for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines()]


def dump(objs):
    return "".join(json.dumps(o, separators=(",", ":")) + "\n" for o in objs).encode("utf-8")


def renumber(objs):
    """Give the samples new seq values and the end record new counts, so that the file stays valid."""
    seq = {signal: 0 for signal in SIGNALS}
    for o in objs[1:-1]:
        o["seq"] = seq[o["signal"]]
        seq[o["signal"]] += 1
    objs[-1]["counts"] = seq
    return objs


def find(objs, signal, seq):
    return next(o for o in objs[1:-1] if o["signal"] == signal and o["seq"] == seq)


def remove(objs, signal, seq=None):
    """Take one sample of a signal out, or all of them, and renumber."""
    objs[1:-1] = [o for o in objs[1:-1] if not (o["signal"] == signal and seq in (None, o["seq"]))]
    return renumber(objs)


def insert(objs, t_ms, signal, value, **more):
    """Add a sample at its place in time and renumber."""
    sample = dict({"type": "sample", "t_ns": t_ms * MS, "signal": signal, "seq": 0, "value": value}, **more)
    place = 1 + sum(1 for o in objs[1:-1] if o["t_ns"] <= sample["t_ns"])
    objs.insert(place, sample)
    return renumber(objs)


def check(result, signal):
    return next(c for c in result["checks"] if c["signal"] == signal)


class Case(unittest.TestCase):
    """Holds a copy of the two sample captures and the sample criteria; compare() writes and compares them."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.reference = load(REFERENCE)
        self.candidate = load(CANDIDATE)
        self.criteria = json.loads((SAMPLES / "comparison-result.valid.json").read_text(encoding="utf-8"))["criteria"]
        self.results = 0

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def files(self, reference=GIVEN, candidate=GIVEN, criteria=GIVEN, recording=GIVEN):
        """The four paths. A value other than GIVEN is used as the path; None means 'not given'."""
        if reference is GIVEN:
            reference = self.write("reference.jsonl", dump(self.reference))
        if candidate is GIVEN:
            candidate = self.write("candidate.jsonl", dump(self.candidate))
        if criteria is GIVEN:
            criteria = self.write("criteria.json", json.dumps(self.criteria))
        if recording is GIVEN:
            recording = RECORDING
        return reference, candidate, criteria, recording

    def compare(self, result_id="test-comparison-1", **paths):
        reference, candidate, criteria, recording = self.files(**paths)
        result = compare.compare(reference=reference, candidate=candidate, criteria=criteria,
                                 recording=recording, result_id=result_id)
        self.results += 1
        path = self.write("returned-%d.json" % self.results, json.dumps(result))
        self.assertEqual(list(validate.validate_comparison_result(path)), [], "the result breaks the result format")
        return result

    def assert_invalid(self, result, step):
        self.assertEqual(result["verdict"], "invalid")
        self.assertEqual(result["checks"], [])
        self.assertIsNone(result["window_end_ns"])
        self.assertTrue(any(reason.startswith(step) for reason in result["reasons"]),
                        "no reason names %s: %s" % (step, result["reasons"]))

    def assert_only(self, result, step):
        """The comparison ended at this step and names no other."""
        self.assert_invalid(result, step)
        self.assertTrue(all(reason.startswith(step) for reason in result["reasons"]), result["reasons"])

    def make_a_replay(self, capture, run_id, lateness=0):
        capture[0].update(source="replay", run_id=run_id, started_before_zero_ns=2000 * MS)
        capture[-1]["replay"] = {"samples_published": capture[0]["input_recording"]["samples"],
                                 "max_lateness_ns": lateness}

    def assert_fail(self, result, *signals):
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual([c["signal"] for c in result["checks"] if not c["met"]], list(signals))
        self.assertEqual(len(result["reasons"]), len(signals))


class Samples(Case):
    def test_the_two_sample_captures_pass(self):
        result = self.compare(reference=REFERENCE, candidate=CANDIDATE)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["reasons"], [])
        self.assertTrue(all(c["met"] for c in result["checks"]))

    def test_the_result_is_the_sample_result(self):
        """Everything except the identity of this comparison equals the valid sample result."""
        result = self.compare(reference=REFERENCE, candidate=CANDIDATE)
        sample = json.loads((SAMPLES / "comparison-result.valid.json").read_text(encoding="utf-8"))
        for own in ("result_id", "created_utc", "comparator"):
            result.pop(own)
            sample.pop(own)
        self.assertEqual(result, sample)

    def test_the_copies_of_the_samples_pass(self):
        self.assertEqual(self.compare()["verdict"], "pass")


class Fail(Case):
    def test_a_value_too_far_off(self):
        find(self.candidate, "acceleration_request", 4)["value"] += 0.5
        result = self.compare()
        self.assert_fail(result, "acceleration_request")
        c = check(result, "acceleration_request")
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (1, 1))
        self.assertEqual((c["reference_compared"], c["candidate_compared"]), (11, 11))
        self.assertEqual(c["first_unmatched_ns"], 1550 * MS)
        self.assertTrue(check(result, "target_speed")["met"])

    def test_an_output_that_comes_too_late(self):
        find(self.candidate, "cancel", 0)["t_ns"] = 3250 * MS
        result = self.compare()
        self.assert_fail(result, "cancel")
        c = check(result, "cancel")
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (1, 0))
        self.assertEqual(c["first_unmatched_ns"], 3100 * MS)

    def test_an_output_the_candidate_never_sent(self):
        remove(self.candidate, "target_speed", 5)
        result = self.compare()
        self.assert_fail(result, "target_speed")
        c = check(result, "target_speed")
        self.assertEqual((c["reference_judged"], c["candidate_judged"]), (11, 10))
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (1, 0))
        self.assertEqual(c["first_unmatched_ns"], 1800 * MS)

    def test_an_output_only_the_candidate_sent(self):
        insert(self.candidate, 1700, "target_speed", 99.0)
        result = self.compare()
        self.assert_fail(result, "target_speed")
        c = check(result, "target_speed")
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (0, 1))
        self.assertEqual(c["first_unmatched_ns"], 1700 * MS)

    def test_another_cancel_value(self):
        find(self.candidate, "cancel", 2)["value"] = True
        result = self.compare()
        self.assert_fail(result, "cancel")
        c = check(result, "cancel")
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (1, 1))

    def test_two_checks_not_met_give_two_reasons(self):
        find(self.candidate, "target_speed", 2)["value"] = 90.0
        find(self.candidate, "cancel", 2)["value"] = True
        self.assert_fail(self.compare(), "target_speed", "cancel")

    def test_a_malformed_value_inside_the_window(self):
        sample = find(self.candidate, "acceleration_request", 3)
        sample["value"], sample["raw"] = None, "abc"
        result = self.compare()
        self.assert_fail(result, "acceleration_request")
        c = check(result, "acceleration_request")
        self.assertEqual((c["candidate_judged"], c["candidate_malformed"], c["candidate_compared"]), (11, 1, 10))
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (1, 1))
        self.assertEqual(c["first_unmatched_ns"], 1300 * MS)


class Window(Case):
    def test_a_sample_after_the_window_is_not_judged(self):
        self.candidate[-1]["end_ns"] = 4500 * MS
        insert(self.candidate, 4200, "target_speed", 999.0)
        insert(self.candidate, 4300, "acceleration_request", None, raw="abc")
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["window_end_ns"], 4000 * MS)
        self.assertEqual(check(result, "target_speed")["candidate_judged"], 11)
        self.assertEqual(check(result, "acceleration_request")["candidate_malformed"], 0)

    def test_a_sample_at_the_window_end_is_judged(self):
        self.candidate[-1]["end_ns"] = 4500 * MS
        insert(self.candidate, 4000, "acceleration_request", None, raw="abc")
        result = self.compare()
        self.assert_fail(result, "acceleration_request")
        self.assertEqual(check(result, "acceleration_request")["candidate_malformed"], 1)

    def test_a_sample_in_the_first_time_shift_needs_no_counterpart(self):
        remove(self.candidate, "target_speed", 0)  # the counterpart of the reference sample at 550 ms
        self.assert_fail(self.compare(), "target_speed")
        self.criteria["signals"]["target_speed"]["max_time_shift_ns"] = 600 * MS
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        c = check(result, "target_speed")
        self.assertEqual((c["reference_judged"], c["reference_compared"]), (11, 10))

    def test_a_sample_exactly_one_time_shift_after_zero_needs_a_counterpart(self):
        find(self.reference, "target_speed", 0)["value"] = 70.0  # at 550 ms; no candidate value is near
        self.criteria["signals"]["target_speed"]["max_time_shift_ns"] = 550 * MS
        self.assert_fail(self.compare(), "target_speed")
        self.criteria["signals"]["target_speed"]["max_time_shift_ns"] = 550 * MS + 1
        self.assertEqual(self.compare()["verdict"], "pass")

    def test_a_sample_exactly_one_time_shift_before_the_end_needs_a_counterpart(self):
        find(self.candidate, "cancel", 2)["value"] = True  # the reference says false at 3600 ms
        self.criteria["signals"]["cancel"]["max_time_shift_ns"] = 400 * MS
        self.assert_fail(self.compare(), "cancel")
        self.criteria["signals"]["cancel"]["max_time_shift_ns"] = 400 * MS + 1
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(check(result, "cancel")["reference_compared"], 2)

    def test_a_time_shift_of_exactly_the_limit_is_inside(self):
        self.criteria["signals"]["acceleration_request"]["max_time_shift_ns"] = 20 * MS
        self.assertEqual(self.compare()["verdict"], "pass")
        self.criteria["signals"]["acceleration_request"]["max_time_shift_ns"] = 20 * MS - 1
        result = self.compare()
        self.assert_fail(result, "acceleration_request")
        c = check(result, "acceleration_request")
        self.assertEqual((c["reference_unmatched"], c["candidate_unmatched"]), (11, 11))

    def test_a_difference_of_exactly_the_limit_is_inside_and_nothing_is_rounded(self):
        for o in self.candidate[1:-1]:
            if o["signal"] == "target_speed":
                o["value"] += 0.5
        self.assertEqual(self.compare()["verdict"], "pass")
        self.criteria["signals"]["target_speed"]["max_abs_difference"] = 0.49999999999
        self.assert_fail(self.compare(), "target_speed")

    def test_one_sample_may_be_the_counterpart_of_several(self):
        insert(self.candidate, 1060, "target_speed", 55.0)
        insert(self.candidate, 1080, "target_speed", 55.0)
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        c = check(result, "target_speed")
        self.assertEqual((c["reference_compared"], c["candidate_compared"]), (11, 13))


class Invalid(Case):
    def test_c1_a_capture_that_breaks_its_rules(self):
        result = self.compare(candidate=SAMPLES / "output-capture.invalid.jsonl")
        self.assert_invalid(result, "C-1")
        self.assertTrue(any("OC-3" in reason for reason in result["reasons"]))
        self.assertEqual(sorted(result["candidate"]), ["sha256", "valid"])
        self.assertFalse(result["candidate"]["valid"])
        self.assertTrue(result["reference"]["valid"])
        self.assertEqual(result["reference"]["role"], "reference")
        self.assertIsNone(result["input_recording"])
        self.assertIsNone(result["same_source"])
        self.assertIsNone(result["same_configuration"])
        self.assertTrue(result["synthetic"])

    def test_c1_both_captures_invalid_gives_a_reason_for_each(self):
        cut = SAMPLES / "output-capture.invalid.jsonl"
        result = self.compare(reference=cut, candidate=self.write("other.jsonl", cut.read_bytes()[:-40]))
        self.assert_invalid(result, "C-1")
        self.assertGreaterEqual(len(result["reasons"]), 2)

    def test_c1_a_capture_that_is_not_there_gives_no_result(self):
        with self.assertRaises(compare.NoResult):
            self.compare(candidate=self.dir / "not-there.jsonl")

    def test_c1_a_folder_instead_of_a_capture_gives_no_result(self):
        with self.assertRaises(compare.NoResult):
            self.compare(reference=self.dir)

    def test_c2_the_roles_the_other_way_round(self):
        reference, candidate, _, _ = self.files()
        result = self.compare(reference=candidate, candidate=reference)
        self.assert_invalid(result, "C-2")
        self.assertTrue(result["reference"]["valid"] and result["candidate"]["valid"])
        self.assertIsNotNone(result["input_recording"])
        self.assertFalse(result["input_recording"]["verified"])
        self.assertIs(result["same_source"], True)

    def test_c2_a_capture_compared_with_itself(self):
        reference, _, _, _ = self.files()
        self.assert_invalid(self.compare(reference=reference, candidate=reference), "C-2")

    def make_the_reference_a_replay(self, run_id):
        self.reference[0].update(source="replay", run_id=run_id, started_before_zero_ns=2000 * MS)
        self.reference[-1]["replay"] = {"samples_published": 27, "max_lateness_ns": 0}

    def test_c2_two_replays_with_one_run_identifier(self):
        self.make_the_reference_a_replay(self.candidate[0]["run_id"])
        self.assert_invalid(self.compare(), "C-2")

    def test_two_replays_with_their_own_run_identifiers_pass(self):
        self.make_the_reference_a_replay("example-reference-run-1")
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["reference"]["replay"], {"samples_published": 27, "max_lateness_ns": 0})

    def test_c3_the_captures_name_different_recordings(self):
        for member, value in (("sha256", "0" * 64), ("run_id", "another-run"), ("synthetic", False)):
            with self.subTest(member=member):
                self.candidate = load(CANDIDATE)
                self.candidate[0]["input_recording"][member] = value
                result = self.compare(recording=None)
                self.assert_invalid(result, "C-3")
                self.assertIsNone(result["input_recording"])
                self.assertTrue(result["synthetic"])

    def test_c3_the_recording_given_breaks_its_rules(self):
        result = self.compare(recording=SAMPLES / "input-recording.invalid.jsonl")
        self.assert_invalid(result, "C-3")
        self.assertFalse(result["input_recording"]["verified"])
        self.assertNotIn("revisions", result["input_recording"])

    def test_c3_the_recording_given_is_another_file(self):
        recording = load(RECORDING)
        recording[0]["notes"] = "Another recording."
        self.assert_invalid(self.compare(recording=self.write("recording.jsonl", dump(recording))), "C-3")

    def test_c3_the_recording_given_is_not_there(self):
        result = self.compare(recording=self.dir / "not-there.jsonl")
        self.assert_invalid(result, "C-3")
        self.assertFalse(result["input_recording"]["verified"])

    def test_c4_no_criteria(self):
        result = self.compare(criteria=None)
        self.assert_invalid(result, "C-4")
        self.assertIsNone(result["criteria"])

    def test_c4_a_criteria_file_that_is_not_there(self):
        result = self.compare(criteria=self.dir / "not-there.json")
        self.assert_invalid(result, "C-4")
        self.assertIsNone(result["criteria"])

    def test_c4_criteria_that_are_not_json(self):
        for text in ("{not json", "", '{"signals": NaN}', '{"a": 1, "a": 2}'):
            with self.subTest(text=text):
                result = self.compare(criteria=self.write("criteria.json", text))
                self.assert_invalid(result, "C-4")
                self.assertIsNone(result["criteria"])

    def test_c4_criteria_with_a_number_that_no_64_bit_float_holds(self):
        """Such a number cannot be written into the result as it was given, so the criteria count as not given."""
        text = json.dumps(self.criteria).replace("0.5", "1e999")
        result = self.compare(criteria=self.write("criteria.json", text))
        self.assert_invalid(result, "C-4")
        self.assertIsNone(result["criteria"])

    def test_c4_criteria_of_another_form(self):
        def without_cancel(c):
            del c["signals"]["cancel"]

        def with_another_member(c):
            c["signals"]["target_speed"]["min_samples"] = 3

        def cancel_with_a_difference(c):
            c["signals"]["cancel"]["max_abs_difference"] = 0.0

        def negative_difference(c):
            c["signals"]["target_speed"]["max_abs_difference"] = -0.1

        def time_shift_with_a_fraction(c):
            c["signals"]["cancel"]["max_time_shift_ns"] = 1.5

        def without_require_samples(c):
            del c["signals"]["acceleration_request"]["require_samples"]

        for change in (without_cancel, with_another_member, cancel_with_a_difference, negative_difference,
                       time_shift_with_a_fraction, without_require_samples):
            with self.subTest(change=change.__name__):
                criteria = copy.deepcopy(self.criteria)
                change(criteria)
                result = self.compare(criteria=self.write("criteria.json", json.dumps(criteria)))
                self.assert_invalid(result, "C-4")
                self.assertEqual(result["criteria"], criteria)
        for other in ([], 5, "text", None):
            with self.subTest(criteria=other):
                result = self.compare(criteria=self.write("criteria.json", json.dumps(other)))
                self.assert_invalid(result, "C-4")
                self.assertEqual(result["criteria"], other)

    def test_c5_a_replay_that_was_too_late(self):
        self.criteria["max_replay_lateness_ns"] = 400000  # what the candidate reports
        self.assertEqual(self.compare()["verdict"], "pass")
        self.criteria["max_replay_lateness_ns"] = 399999
        self.assert_invalid(self.compare(), "C-5")

    def test_no_limit_on_the_lateness_is_allowed(self):
        del self.criteria["max_replay_lateness_ns"]
        self.assertEqual(self.compare()["verdict"], "pass")

    def test_c8a_a_required_signal_the_reference_does_not_have(self):
        remove(self.reference, "cancel")
        remove(self.candidate, "cancel")
        self.assert_invalid(self.compare(), "C-8")
        self.criteria["signals"]["cancel"]["require_samples"] = False
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        c = check(result, "cancel")
        self.assertEqual((c["reference_judged"], c["candidate_judged"], c["met"]), (0, 0, True))

    def test_c8a_only_the_candidate_has_the_required_signal(self):
        remove(self.reference, "cancel")
        self.assert_invalid(self.compare(), "C-8")
        self.criteria["signals"]["cancel"]["require_samples"] = False
        result = self.compare()  # not required, and the candidate has three values nobody matches
        self.assert_fail(result, "cancel")
        self.assertEqual(check(result, "cancel")["candidate_unmatched"], 3)

    def test_c8b_a_reference_with_nothing_to_compare(self):
        for signal in SIGNALS:
            remove(self.reference, signal)
            self.criteria["signals"][signal]["require_samples"] = False
        self.assert_invalid(self.compare(), "C-8")

    def test_c8c_a_time_shift_that_leaves_nothing_to_compare(self):
        self.criteria["signals"]["cancel"]["require_samples"] = False
        self.criteria["signals"]["cancel"]["max_time_shift_ns"] = 2100 * MS  # more than half the window
        self.assert_invalid(self.compare(), "C-8")


class MissingData(Case):
    """Data that is missing in a file never ends in a pass: the verdict is invalid."""

    def assert_missing(self, **paths):
        result = self.compare(**paths)
        self.assertEqual(result["verdict"], "invalid")
        self.assertEqual(result["checks"], [])
        return result

    def test_a_capture_that_was_cut(self):
        self.assert_missing(candidate=self.write("cut.jsonl", dump(self.candidate[:10])))
        self.assert_missing(reference=self.write("cut.jsonl", dump(self.reference)[:-30]))

    def test_a_sample_taken_out_of_a_capture(self):
        for capture in ("reference", "candidate"):
            with self.subTest(capture=capture):
                objs = load(REFERENCE if capture == "reference" else CANDIDATE)
                del objs[7]
                result = self.assert_missing(**{capture: self.write("gap.jsonl", dump(objs))})
                self.assertTrue(any("OC-6" in reason for reason in result["reasons"]))

    def test_a_capture_that_says_it_is_not_complete(self):
        self.candidate[-1].update(complete=False, reason="the capture tool was stopped")
        result = self.assert_missing()
        self.assertTrue(any("OC-8" in reason for reason in result["reasons"]))

    def test_a_capture_that_ends_before_the_recording(self):
        self.candidate[-1]["end_ns"] = 3900 * MS
        result = self.assert_missing()
        self.assertTrue(any("OC-9" in reason for reason in result["reasons"]))

    def test_a_replay_that_did_not_publish_every_sample(self):
        self.candidate[-1]["replay"]["samples_published"] = 26
        result = self.assert_missing()
        self.assertTrue(any("OC-10" in reason for reason in result["reasons"]))

    def test_a_sample_taken_out_of_the_recording(self):
        self.assert_missing(recording=SAMPLES / "input-recording.invalid.jsonl")

    def test_a_reference_that_is_silent(self):
        for signal in SIGNALS:
            remove(self.reference, signal)
        self.assert_missing()

    def test_no_criteria(self):
        self.assert_missing(criteria=None)


class Content(Case):
    def test_another_source_is_reported_and_does_not_change_the_verdict(self):
        self.candidate[0]["build"]["source_revision"] = "another"
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertIs(result["same_source"], False)
        self.assertIs(result["same_configuration"], True)

    def test_the_patches_count_in_their_order(self):
        self.reference[0]["build"]["patches"] = ["a" * 64, "b" * 64]
        self.candidate[0]["build"]["patches"] = ["b" * 64, "a" * 64]
        self.assertIs(self.compare()["same_source"], False)
        self.candidate[0]["build"]["patches"] = ["a" * 64, "b" * 64]
        self.assertIs(self.compare()["same_source"], True)

    def test_another_configuration_is_reported(self):
        self.candidate[0]["configuration"] = {"EXAMPLE_SETTING": "1000"}
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertIs(result["same_configuration"], False)
        self.assertIs(result["same_source"], True)

    def test_without_the_recording_the_result_says_not_verified(self):
        result = self.compare(recording=None)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["input_recording"], dict(self.candidate[0]["input_recording"], verified=False))

    def test_with_the_recording_the_result_has_its_revisions(self):
        result = self.compare()
        self.assertIs(result["input_recording"]["verified"], True)
        self.assertEqual(result["input_recording"]["revisions"], load(RECORDING)[0]["revisions"])

    def real_files(self):
        """The three samples, said to be real: the recording changes, so the captures name its new checksum."""
        recording = load(RECORDING)
        recording[0]["synthetic"] = False
        data = dump(recording)
        for capture in (self.reference, self.candidate):
            capture[0]["synthetic"] = False
            capture[0]["input_recording"].update(synthetic=False, sha256=hashlib.sha256(data).hexdigest())
        return self.write("recording.jsonl", data)

    def test_synthetic_is_false_only_when_all_three_files_are_real(self):
        recording = self.real_files()
        self.assertIs(self.compare(recording=recording)["synthetic"], False)
        self.assertIs(self.compare(recording=None)["synthetic"], False)
        self.candidate[0]["synthetic"] = True
        self.assertIs(self.compare(recording=recording)["synthetic"], True)

    def test_the_result_identifier(self):
        self.assertEqual(self.compare(result_id="my-comparison.7")["result_id"], "my-comparison.7")
        first, second = self.compare(result_id=None), self.compare(result_id=None)
        self.assertNotEqual(first["result_id"], second["result_id"])

    def test_an_identifier_that_is_not_a_run_identifier_gives_no_result(self):
        with self.assertRaises(compare.NoResult):
            self.compare(result_id="has a blank")

    def test_the_criteria_are_in_the_result_as_given(self):
        self.assertEqual(self.compare()["criteria"], self.criteria)

    def test_the_entries_carry_the_checksums_of_the_files(self):
        reference, candidate, _, _ = self.files()
        result = self.compare(reference=reference, candidate=candidate)
        self.assertEqual(result["reference"]["sha256"], hashlib.sha256(reference.read_bytes()).hexdigest())
        self.assertEqual(result["candidate"]["sha256"], hashlib.sha256(candidate.read_bytes()).hexdigest())


class StepOrder(Case):
    """A step that answers invalid ends the comparison: only the earliest broken step is named."""

    def test_c2_comes_before_c3_and_c4(self):
        self.candidate[0]["input_recording"]["sha256"] = "0" * 64
        reference, candidate, _, _ = self.files()
        self.assert_only(self.compare(reference=candidate, candidate=reference, criteria=None), "C-2")

    def test_c3_comes_before_c4(self):
        self.candidate[0]["input_recording"]["sha256"] = "0" * 64
        self.assert_only(self.compare(criteria=None), "C-3")

    def test_c4_comes_before_c5(self):
        self.criteria["max_replay_lateness_ns"] = 1
        del self.criteria["signals"]["cancel"]
        self.assert_only(self.compare(), "C-4")

    def test_c5_comes_before_c8(self):
        self.criteria["max_replay_lateness_ns"] = 1
        for signal in SIGNALS:
            remove(self.reference, signal)
        self.assert_only(self.compare(), "C-5")

    def test_the_criteria_are_in_the_result_whatever_step_ends_the_comparison(self):
        reference, candidate, _, _ = self.files()
        self.assertEqual(self.compare(candidate=SAMPLES / "output-capture.invalid.jsonl")["criteria"], self.criteria)
        self.assertEqual(self.compare(reference=candidate, candidate=reference)["criteria"], self.criteria)
        self.candidate[0]["input_recording"]["sha256"] = "0" * 64
        self.assertEqual(self.compare()["criteria"], self.criteria)

    def test_a_verified_recording_stays_verified_when_a_later_step_ends_the_comparison(self):
        result = self.compare(criteria=None)
        self.assert_only(result, "C-4")
        self.assertIs(result["input_recording"]["verified"], True)
        self.assertEqual(result["input_recording"]["revisions"], load(RECORDING)[0]["revisions"])


class MoreSteps(Case):
    def test_c2_two_live_captures_of_one_run_are_allowed(self):
        self.candidate[0].update(source="live", run_id=self.reference[0]["run_id"])
        del self.candidate[-1]["replay"]
        self.assertEqual(self.compare()["verdict"], "pass")

    def test_c3_the_captures_name_another_end_or_another_number_of_samples(self):
        self.candidate[0]["input_recording"]["end_ns"] = 3900 * MS
        self.assert_only(self.compare(recording=None), "C-3")
        self.candidate = load(CANDIDATE)
        self.candidate[0]["input_recording"]["samples"] = 26
        self.candidate[-1]["replay"]["samples_published"] = 26
        result = self.compare(recording=None)
        self.assert_only(result, "C-3")
        self.assertIsNone(result["input_recording"])

    def test_c3_the_recording_given_is_named_wrongly_by_both_captures(self):
        """The checksum is right; one other member of what the captures name is not."""
        def another_run(capture):
            if capture[0]["source"] == "live":
                capture[0]["run_id"] = "another-run"
            capture[0]["input_recording"]["run_id"] = "another-run"

        def another_end(capture):
            capture[0]["input_recording"]["end_ns"] = 3900 * MS

        def not_synthetic(capture):
            capture[0]["input_recording"]["synthetic"] = False

        def fewer_samples(capture):
            capture[0]["input_recording"]["samples"] = 26
            if "replay" in capture[-1]:
                capture[-1]["replay"]["samples_published"] = 26

        for change in (another_run, another_end, not_synthetic, fewer_samples):
            with self.subTest(change=change.__name__):
                self.reference, self.candidate = load(REFERENCE), load(CANDIDATE)
                change(self.reference)
                change(self.candidate)
                result = self.compare()
                self.assert_only(result, "C-3")
                self.assertIs(result["input_recording"]["verified"], False)
                self.assertEqual(self.compare(recording=None)["verdict"], "pass")  # nothing checks it without the file

    def test_c5_a_reference_replay_that_was_too_late(self):
        self.make_a_replay(self.reference, "example-reference-run-1", lateness=1000001)
        result = self.compare()
        self.assert_only(result, "C-5")
        self.assertIn("reference", result["reasons"][0])

    def test_c8a_a_required_signal_of_which_the_reference_has_only_malformed_values(self):
        for sample in self.reference[1:-1]:
            if sample["signal"] == "cancel":
                sample["value"], sample["raw"] = None, "maybe"
        self.assert_only(self.compare(), "C-8")

    def test_c8a_a_required_signal_of_which_the_reference_has_samples_only_at_the_edges(self):
        remove(self.reference, "cancel")
        remove(self.candidate, "cancel")
        insert(self.reference, 50, "cancel", False)   # inside the first time shift
        insert(self.candidate, 60, "cancel", False)
        result = self.compare()
        self.assert_only(result, "C-8")

    def test_a_signal_with_only_malformed_values_is_a_fail_when_it_is_not_required(self):
        self.criteria["signals"]["cancel"]["require_samples"] = False
        for capture in (self.reference, self.candidate):
            for sample in capture[1:-1]:
                if sample["signal"] == "cancel":
                    sample["value"], sample["raw"] = None, "maybe"
        result = self.compare()
        self.assert_fail(result, "cancel")
        c = check(result, "cancel")
        self.assertEqual((c["reference_malformed"], c["candidate_malformed"], c["reference_compared"]), (3, 3, 0))

    def test_a_whole_number_and_the_same_number_with_a_fraction_are_equal(self):
        find(self.reference, "target_speed", 0)["value"] = 50
        self.criteria["signals"]["target_speed"]["max_abs_difference"] = 0
        self.assertEqual(self.compare()["verdict"], "pass")

    def test_synthetic_is_true_when_only_the_recording_is_synthetic(self):
        for capture in (self.reference, self.candidate):
            capture[0]["synthetic"] = False
        result = self.compare()
        self.assertEqual(result["verdict"], "pass")
        self.assertIs(result["synthetic"], True)


class Robust(Case):
    """Inputs and surroundings that must not end in a verdict without a result, nor in a crash."""

    def deep(self):
        return "[" * 100000 + "]" * 100000

    def test_a_capture_nested_too_deeply_to_read_is_invalid(self):
        lines = dump(self.candidate).decode("utf-8").split("\n")
        lines.insert(-2, '{"type":"sample","t_ns":3700000000,"signal":"cancel","seq":3,"value":%s}' % self.deep())
        result = self.compare(candidate=self.write("deep.jsonl", "\n".join(lines)))
        self.assert_only(result, "C-1")
        self.assertFalse(result["candidate"]["valid"])

    def test_a_recording_nested_too_deeply_to_read_is_invalid(self):
        lines = RECORDING.read_text(encoding="utf-8").split("\n")
        lines.insert(-2, '{"type":"sample","t_ns":3900000000,"signal":"sim_time","seq":16,"value":%s}' % self.deep())
        result = self.compare(recording=self.write("deep-recording.jsonl", "\n".join(lines)))
        self.assert_only(result, "C-3")
        self.assertIs(result["input_recording"]["verified"], False)

    def test_criteria_that_are_read_but_nested_too_deeply_to_walk_count_as_not_given(self):
        # A newer Python parses a nesting that the walk over the value cannot follow.
        deep = []
        for _ in range(100000):
            deep = [deep]
        path = self.write("criteria.json", "[]")
        with mock.patch.object(compare.validate, "parse", return_value=deep):
            value, why = compare.read_criteria(path)
        self.assertIs(value, compare.NOT_GIVEN)
        self.assertIn("nested too deeply", why)

    def test_criteria_nested_too_deeply_to_read_count_as_not_given(self):
        result = self.compare(criteria=self.write("criteria.json", self.deep()))
        self.assert_only(result, "C-4")
        self.assertIsNone(result["criteria"])

    def test_criteria_with_a_whole_number_that_no_64_bit_float_holds(self):
        text = json.dumps(self.criteria).replace("100000000", "1" + "0" * 400, 1)
        result = self.compare(criteria=self.write("criteria.json", text))
        self.assert_only(result, "C-4")
        self.assertIsNone(result["criteria"])

    def test_a_capture_with_hundreds_of_faults_gives_a_short_reason(self):
        for sample in self.candidate[1:-1]:
            sample["seq"] = 99
        objs = self.candidate[:1] + self.candidate[1:-1] * 40 + self.candidate[-1:]
        result = self.compare(candidate=self.write("faults.jsonl", dump(objs)))
        self.assert_only(result, "C-1")
        self.assertEqual(len(result["reasons"]), 1)
        self.assertLess(len(result["reasons"][0]), 2500)
        self.assertIn("more", result["reasons"][0])

    def test_a_recording_that_changes_while_it_is_checked_gives_no_result(self):
        recording = self.dir / "recording.jsonl"  # a copy: the test changes the file
        shutil.copy(RECORDING, recording)
        real = compare.validate.validate_input_recording

        def check_and_change(path):
            errors = real(path)
            with open(path, "ab") as out:
                out.write(b"\n")
            return errors

        with mock.patch.object(compare.validate, "validate_input_recording", side_effect=check_and_change):
            with self.assertRaises(compare.NoResult):
                self.compare(recording=recording)

    def test_the_search_finds_what_trying_every_pair_finds(self):
        """The quick search for a counterpart against the plain one, on made-up samples."""
        import random
        rng = random.Random(20261210)

        def plain(samples, others, shift, window, same):
            unmatched = []
            for s in samples:
                if s["t_ns"] > window:
                    continue
                if s["value"] is None:
                    unmatched.append(s["t_ns"])
                elif shift <= s["t_ns"] <= window - shift and not any(
                        o["value"] is not None and abs(o["t_ns"] - s["t_ns"]) <= shift and same(s["value"], o["value"])
                        for o in others):
                    unmatched.append(s["t_ns"])
            return sorted(unmatched)

        def made(n, values):
            times = sorted(rng.randrange(0, 60) for _ in range(n))
            return [{"t_ns": t, "value": rng.choice(values)} for t in times]

        numbers = [None, 0, 1, 2, 2.5, 3, 7, 7.25, -1.5, 10]
        for round_ in range(3000):
            cancel = round_ % 3 == 0
            values = [None, True, False] if cancel else numbers
            if cancel and round_ % 2:
                values = [None, True]
            limit = rng.choice([0, 0.25, 0.5, 1, 3])
            key = bool if cancel else float
            same = (lambda a, b: a == b) if cancel else (lambda a, b: abs(float(a) - float(b)) <= limit)
            samples, others = made(rng.randrange(0, 25), values), made(rng.randrange(0, 25), values)
            shift, window = rng.randrange(0, 30), rng.randrange(0, 70)
            counts, unmatched = compare.one_side(samples, others, shift, window, same, key)
            expected = plain(samples, others, shift, window, same)
            self.assertEqual(sorted(unmatched), expected, (samples, others, shift, window, limit))
            self.assertEqual(counts["unmatched"], len(expected))

    def test_a_capture_that_changes_while_it_is_compared_gives_no_result(self):
        with mock.patch.object(compare.Capture, "unchanged", return_value=False):
            with self.assertRaises(compare.NoResult):
                self.compare()

    def main(self, *more, result="result.json"):
        reference, candidate, criteria, recording = self.files()
        return compare.main(["--reference", str(reference), "--candidate", str(candidate), "--criteria", str(criteria),
                             "--recording", str(recording), "--result", str(self.dir / result)] + list(more))

    def test_an_error_of_the_program_ends_with_status_3_and_no_result(self):
        with mock.patch.object(compare, "compare", side_effect=RuntimeError("a fault of the program")):
            self.assertEqual(self.main(), 3)
        self.assertFalse((self.dir / "result.json").exists())

    def test_a_result_that_would_break_its_format_is_not_written(self):
        with mock.patch.object(compare.validate, "validate_comparison_result", return_value=["CR-1 broken"]):
            self.assertEqual(self.main(), 3)
        self.assertFalse((self.dir / "result.json").exists())

    def test_a_result_folder_that_is_not_there_ends_with_status_3(self):
        self.assertEqual(self.main(result="no-folder/result.json"), 3)

    def test_a_shortened_option_is_refused(self):
        reference, candidate, criteria, _ = self.files()
        self.assertEqual(compare.main(["--ref", str(reference), "--cand", str(candidate), "--crit", str(criteria),
                                       "--result", str(self.dir / "result.json")]), 3)
        self.assertFalse((self.dir / "result.json").exists())

    def test_closed_outputs_do_not_change_the_status(self):
        closed = open(self.dir / "closed.txt", "w")
        closed.close()
        reference, _, criteria, _ = self.files()
        with mock.patch.object(sys, "stderr", closed):
            self.assertEqual(compare.main(["--reference", str(reference), "--candidate", str(self.dir / "not-there"),
                                           "--result", str(self.dir / "none.json")]), 3)
        with mock.patch.object(sys, "stdout", closed):
            self.assertEqual(self.main(), 0)
        self.assertTrue((self.dir / "result.json").exists())

    def test_the_validator_is_the_one_of_the_formats(self):
        self.assertEqual(pathlib.Path(compare.validate.__file__).resolve(), (PUBLIC / "tools" / "validate.py").resolve())

    def test_without_the_validator_beside_it_the_program_ends_with_status_3(self):
        alone = self.dir / "alone"
        alone.mkdir()
        shutil.copy(HERE / "compare.py", alone / "compare.py")
        reference, candidate, criteria, _ = self.files()
        done = subprocess.run([sys.executable, "-B", str(alone / "compare.py"), "--reference", str(reference),
                               "--candidate", str(candidate), "--criteria", str(criteria),
                               "--result", str(self.dir / "result.json")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertFalse((self.dir / "result.json").exists())

    def test_as_a_program_a_missing_capture_with_closed_error_output_ends_with_status_3(self):
        reference, _, criteria, _ = self.files()
        done = subprocess.run("%s -B %s --reference %s --candidate %s --criteria %s --result %s 2>&-" % (
            sys.executable, HERE / "compare.py", reference, self.dir / "not-there", criteria, self.dir / "result.json"),
            shell=True, capture_output=False)
        self.assertEqual(done.returncode, 3)


class CommandLine(Case):
    def main(self, result="result.json", **paths):
        reference, candidate, criteria, recording = self.files(**paths)
        argv = ["--reference", str(reference), "--candidate", str(candidate), "--result", str(self.dir / result)]
        argv += ["--criteria", str(criteria)] if criteria else []
        argv += ["--recording", str(recording)] if recording else []
        return compare.main(argv)

    def written(self, name="result.json"):
        path = self.dir / name
        self.assertEqual(list(validate.validate_comparison_result(path)), [])
        return json.loads(path.read_text(encoding="utf-8"))

    def test_a_pass_ends_with_status_0(self):
        self.assertEqual(self.main(), 0)
        self.assertEqual(self.written()["verdict"], "pass")

    def test_a_fail_ends_with_status_1(self):
        find(self.candidate, "target_speed", 2)["value"] = 90.0
        self.assertEqual(self.main(), 1)
        self.assertEqual(self.written()["verdict"], "fail")

    def test_missing_data_ends_with_status_2_and_an_invalid_result(self):
        self.assertEqual(self.main(candidate=SAMPLES / "output-capture.invalid.jsonl"), 2)
        self.assertEqual(self.written()["verdict"], "invalid")

    def test_no_criteria_ends_with_status_2(self):
        self.assertEqual(self.main(criteria=None), 2)
        self.assertEqual(self.written()["verdict"], "invalid")

    def test_a_capture_that_is_not_there_ends_with_status_3_and_no_result(self):
        self.assertEqual(self.main(candidate=self.dir / "not-there.jsonl"), 3)
        self.assertFalse((self.dir / "result.json").exists())

    def test_a_result_is_never_written_over(self):
        self.write("result.json", "kept")
        self.assertEqual(self.main(), 3)
        self.assertEqual((self.dir / "result.json").read_text(encoding="utf-8"), "kept")

    def test_a_wrong_command_line_ends_with_status_3(self):
        self.assertEqual(compare.main([]), 3)
        self.assertEqual(compare.main(["--reference", "a"]), 3)

    def test_the_identifier_can_be_given(self):
        reference, candidate, criteria, recording = self.files()
        status = compare.main(["--reference", str(reference), "--candidate", str(candidate),
                               "--criteria", str(criteria), "--recording", str(recording),
                               "--result", str(self.dir / "result.json"), "--result-id", "given-1"])
        self.assertEqual(status, 0)
        self.assertEqual(self.written()["result_id"], "given-1")


if __name__ == "__main__":
    unittest.main()
