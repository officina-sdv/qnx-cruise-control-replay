#!/usr/bin/env python3
"""Tests of validate.py: the samples, and one changed copy of a valid sample for each rule."""
import copy
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import validate  # noqa: E402

SAMPLES = pathlib.Path(__file__).resolve().parent.parent / "samples"
MS = 1_000_000
INPUT_SIGNALS = ("sim_time", "vehicle_speed", "speed_adjustment", "cruise_engaged")


def rules(errors):
    """The rule identifiers named by a list of errors, each once."""
    return sorted({e.split()[0] for e in errors})


def load(name):
    return [json.loads(l) for l in (SAMPLES / name).read_text(encoding="utf-8").splitlines()]


def dump(objs):
    return "".join(json.dumps(o, separators=(",", ":")) + "\n" for o in objs).encode("utf-8")


def sha256(name):
    return hashlib.sha256((SAMPLES / name).read_bytes()).hexdigest()


def renumber(objs, signals):
    """Give the samples new seq values and the end record new counts."""
    seq = {}
    for o in objs[1:-1]:
        o["seq"] = seq.get(o["signal"], 0)
        seq[o["signal"]] = o["seq"] + 1
    objs[-1]["counts"] = {s: seq.get(s, 0) for s in signals}
    return objs


class Case(unittest.TestCase):
    check = None     # the validate function under test
    base = None      # name of the valid sample the changes start from
    suffix = ".jsonl"

    def run_change(self, change, expected):
        objs = load(self.base) if self.suffix == ".jsonl" else json.loads((SAMPLES / self.base).read_text("utf-8"))
        data = change(objs)
        if data is None:
            data = objs
        if not isinstance(data, bytes):
            data = dump(data) if self.suffix == ".jsonl" else json.dumps(data).encode("utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / ("changed" + self.suffix)
            path.write_bytes(data)
            self.assertEqual(rules(type(self).check(path)), sorted(expected))

    def run_table(self, table):
        for name, change, expected in table:
            with self.subTest(name):
                self.run_change(change, expected)


def text(old, new, count=1):
    """A change that replaces text in the file."""
    def change(objs):
        data = dump(objs)
        assert old.encode() in data, old
        return data.replace(old.encode(), new.encode(), count)
    return change


def at(index, **members):
    """A change that sets members of the object on one line. A value of ... removes the member."""
    def change(objs):
        for key, value in members.items():
            if value is ...:
                del objs[index][key]
            else:
                objs[index][key] = value
    return change


class Samples(unittest.TestCase):
    def test_valid_samples_are_valid(self):
        for name in ("input-recording.valid.jsonl", "output-capture.reference.valid.jsonl",
                     "output-capture.candidate.valid.jsonl", "comparison-result.valid.json"):
            with self.subTest(name):
                self.assertEqual(validate.validate_file(SAMPLES / name), [])

    def test_invalid_samples_name_their_rule(self):
        for name, expected in (("input-recording.invalid.jsonl", ["IR-6", "IR-7"]),
                               ("output-capture.invalid.jsonl", ["OC-3"]),
                               ("comparison-result.invalid.json", ["CR-2"])):
            with self.subTest(name):
                self.assertEqual(rules(validate.validate_file(SAMPLES / name)), expected)

    def test_samples_name_each_other_by_checksum(self):
        recording = sha256("input-recording.valid.jsonl")
        for name in ("output-capture.reference.valid.jsonl", "output-capture.candidate.valid.jsonl"):
            self.assertEqual(load(name)[0]["input_recording"]["sha256"], recording)
        result = json.loads((SAMPLES / "comparison-result.valid.json").read_text("utf-8"))
        self.assertEqual(result["input_recording"]["sha256"], recording)
        self.assertEqual(result["reference"]["sha256"], sha256("output-capture.reference.valid.jsonl"))
        self.assertEqual(result["candidate"]["sha256"], sha256("output-capture.candidate.valid.jsonl"))

    def test_a_file_of_no_known_format_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "other.jsonl"
            path.write_bytes(b'{"type":"header","format":"something-else","version":1}\n')
            self.assertEqual(rules(validate.validate_file(path)), ["UNKNOWN"])


class InputRecording(Case):
    check = staticmethod(validate.validate_input_recording)
    base = "input-recording.valid.jsonl"

    def test_file_rules(self):
        self.run_table([
            ("carriage returns", lambda o: dump(o).replace(b"\n", b"\r\n"), ["IR-1"]),
            ("byte order mark", lambda o: b"\xef\xbb\xbf" + dump(o), ["IR-1"]),
            ("no final line feed", lambda o: dump(o)[:-1], ["IR-1"]),
            ("empty line", lambda o: dump(o).replace(b"\n", b"\n\n", 1), ["IR-1"]),
            ("not UTF-8", lambda o: dump(o).replace(b"Hand-made", b"Hand\xff-made", 1), ["IR-1"]),
            ("member name twice", text('{"type":"sample",', '{"type":"sample","type":"sample",'), ["IR-1"]),
            ("NaN is not JSON", text('"value":100.0}', '"value":NaN}'), ["IR-1"]),
            ("line is not an object", text('{"type":"sample","t_ns":0,"signal":"sim_time","seq":0,"value":100.0}',
                                           '[1]'), ["IR-1"]),
            ("blank space before the object", text('{"type":"sample","t_ns":0,"signal":"sim_time"',
                                                   ' {"type":"sample","t_ns":0,"signal":"sim_time"'), ["IR-1"]),
            ("empty file", lambda o: b"", ["IR-2", "IR-3"]),
        ])

    def test_structure_rules(self):
        def second_header(o):
            o.insert(3, copy.deepcopy(o[0]))

        def sample_after_end(o):
            o[-1], o[-2] = o[-2], o[-1]
        self.run_table([
            ("version 2", at(0, version=2), ["IR-2"]),
            ("other format", at(0, format="output-capture"), ["IR-2"]),
            ("second header", second_header, ["IR-2"]),
            ("no end record", lambda o: o[:-1], ["IR-3"]),
            ("sample after the end record", sample_after_end, ["IR-3"]),
            ("unknown record type", at(1, type="note"), ["IR-3"]),
        ])

    def test_member_rules(self):
        self.run_table([
            ("unknown member", at(1, extra=1), ["IR-4"]),
            ("missing member", at(1, seq=...), ["IR-4"]),
            ("t_ns with a fraction", text('"t_ns":0,', '"t_ns":0.0,'), ["IR-4"]),
            ("negative t_ns", text('"t_ns":0,', '"t_ns":-1,'), ["IR-4"]),
            ("t_ns written with a sign", text('"t_ns":0,', '"t_ns":-0,'), ["IR-4"]),
            ("negative number without a fraction", text('"signal":"speed_adjustment","seq":0,"value":5.0',
                                                        '"signal":"speed_adjustment","seq":0,"value":-5'), []),
            ("date that does not exist", at(0, started_utc="2026-02-30T00:00:00Z"), ["IR-4"]),
            ("number that is not finite", text('"value":100.0}', '"value":1e999}'), ["IR-4"]),
            ("boolean as a speed", at(2, value=True), ["IR-4"]),
            ("number as an engagement", text('"signal":"cruise_engaged","seq":0,"value":true',
                                             '"signal":"cruise_engaged","seq":0,"value":1'), ["IR-4"]),
            ("unknown signal", at(1, signal="steering"), ["IR-4"]),
            ("run identifier with a space", at(0, run_id="run 1"), ["IR-4"]),
            ("time that is not UTC text", at(0, started_utc="2026-12-05 00:00"), ["IR-4"]),
            ("no revisions", at(0, revisions={}), ["IR-4"]),
            ("revision that is not a text", at(0, revisions={"simulation": 7}), ["IR-4"]),
            ("recorder without version", at(0, recorder={"name": "x"}), ["IR-4"]),
            ("counts without a signal", lambda o: o[-1]["counts"].pop("cruise_engaged") and None, ["IR-4"]),
            ("count that is not an integer", lambda o: o[-1]["counts"].update(sim_time="16"), ["IR-4"]),
            ("reason on a complete recording", at(-1, reason="none"), ["IR-4"]),
            ("without notes", at(0, notes=...), []),
        ])

    def test_order_and_count_rules(self):
        last = 3750 * MS
        self.run_table([
            ("t_ns goes back", at(4, t_ns=100 * MS), ["IR-5"]),
            ("end before the last sample", at(-1, end_ns=last - 1), ["IR-5"]),
            ("seq starts at 1", at(1, seq=1), ["IR-6"]),
            ("seq repeated", at(3, seq=0), ["IR-6"]),
            ("wrong count", lambda o: o[-1]["counts"].update(sim_time=17), ["IR-7"]),
        ])

    def test_value_and_state_rules(self):
        def no_speed(o):
            return renumber([x for x in o if x.get("signal") != "vehicle_speed"], INPUT_SIGNALS)

        def loss(*entries):
            return at(0, signal_loss=list(entries))

        def speed_at_the_end(o):
            o.insert(-1, {"type": "sample", "t_ns": 4000 * MS, "signal": "vehicle_speed", "seq": 0, "value": 50.0})
            return renumber(o, INPUT_SIGNALS)
        speed_from_2s = {"signal": "vehicle_speed", "from_ns": 2000 * MS, "to_ns": None}
        self.run_table([
            ("negative speed", at(2, value=-1.0), ["IR-8"]),
            ("negative simulation time", at(1, value=-0.5), ["IR-8"]),
            ("simulation time goes back", at(3, value=99.0), ["IR-8"]),
            ("not complete", at(-1, complete=False, reason="the recorder was stopped"), ["IR-9"]),
            ("not complete and no reason", at(-1, complete=False), ["IR-4"]),
            ("starts engaged", at(0, initial_cruise_engaged=True), ["IR-10"]),
            ("sample inside a declared loss", loss({"signal": "sim_time", "from_ns": 0, "to_ns": 1}), ["IR-11"]),
            ("loss ends before it starts", loss({"signal": "vehicle_speed", "from_ns": 3000 * MS, "to_ns": 2500 * MS}),
             ["IR-11"]),
            ("loss ends after the recording", loss({"signal": "vehicle_speed", "from_ns": 2000 * MS, "to_ns": 5000 * MS}),
             ["IR-11"]),
            ("losses of one signal overlap", loss({"signal": "vehicle_speed", "from_ns": 2000 * MS, "to_ns": 3000 * MS},
                                                 {"signal": "vehicle_speed", "from_ns": 2500 * MS, "to_ns": None}),
             ["IR-11"]),
            ("loss of an unknown signal", loss({"signal": "steering", "from_ns": 0, "to_ns": None}), ["IR-11"]),
            ("loss after a loss without end", loss(speed_from_2s, {"signal": "vehicle_speed", "from_ns": 3500 * MS,
                                                                  "to_ns": None}), ["IR-11"]),
            ("loss that starts after the recording", loss({"signal": "speed_adjustment", "from_ns": 5000 * MS,
                                                          "to_ns": None}), ["IR-11"]),
            ("loss entry with an unknown member", loss(dict(speed_from_2s, why="test")), ["IR-11"]),
            ("sample at the very end inside a loss without end", speed_at_the_end, ["IR-11"]),
            ("two losses in order", loss({"signal": "vehicle_speed", "from_ns": 2000 * MS, "to_ns": 3000 * MS},
                                         {"signal": "vehicle_speed", "from_ns": 3000 * MS, "to_ns": None}), []),
            ("no declared loss", loss(), []),
            ("declared loss kept", loss(speed_from_2s), []),
            ("no speed sample at all", no_speed, ["IR-12"]),
        ])


class OutputCapture(Case):
    check = staticmethod(validate.validate_output_capture)
    base = "output-capture.candidate.valid.jsonl"

    def test_file_and_structure_rules(self):
        self.run_table([
            ("carriage returns", lambda o: dump(o).replace(b"\n", b"\r\n"), ["OC-1"]),
            ("member name twice", text('{"type":"sample",', '{"type":"sample","type":"sample",'), ["OC-1"]),
            ("other format", at(0, format="input-recording"), ["OC-2"]),
            ("version 2", at(0, version=2), ["OC-2"]),
            ("no end record", lambda o: o[:-1], ["OC-3"]),
        ])

    def test_member_rules(self):
        def no_binaries(o):
            o[0]["build"]["binaries"] = []

        def bad_checksum(o):
            o[0]["input_recording"]["sha256"] = o[0]["input_recording"]["sha256"].upper()

        def other_os(o):
            o[0]["target"]["os"] = "windows"

        def bad_patch(o):
            o[0]["build"]["patches"] = ["abc"]
        self.run_table([
            ("null without raw", at(1, value=None), ["OC-4"]),
            ("raw with a value", at(1, raw="55.0"), ["OC-4"]),
            ("malformed value with raw", at(1, value=None, raw="nan"), []),
            ("number as a cancel", at(-2, value=0), ["OC-4"]),
            ("boolean as a target speed", at(1, value=True), ["OC-4"]),
            ("unknown role", at(0, role="judge"), ["OC-4"]),
            ("unknown source", at(0, source="recorded"), ["OC-4"]),
            ("checksum in capitals", bad_checksum, ["OC-4"]),
            ("no binaries", no_binaries, ["OC-4"]),
            ("patch that is not a checksum", bad_patch, ["OC-4"]),
            ("unknown operating system", other_os, ["OC-4"]),
            ("configuration value that is not a text", at(0, configuration={"budget_ms": 1000}), ["OC-4"]),
            ("configuration with values", at(0, configuration={"budget_ms": "1000"}), []),
            ("input signal in a capture", at(1, signal="vehicle_speed"), ["OC-4"]),
            ("end record without before_zero", lambda o: o[-1].pop("before_zero") and None, ["OC-4"]),
            ("recording named without its sample count", lambda o: o[0]["input_recording"].pop("samples") and None,
             ["OC-4"]),
            ("replay report with an unknown member", lambda o: o[-1]["replay"].update(samples_total=27), ["OC-4"]),
            ("wait before time zero not known", at(0, started_before_zero_ns=None), []),
            ("wait before time zero missing", at(0, started_before_zero_ns=...), ["OC-4"]),
        ])

    def test_order_count_and_run_rules(self):
        def fewer_published(o):
            o[-1]["replay"]["samples_published"] -= 1

        def no_replay(o):
            del o[-1]["replay"]

        def same_run(o):
            o[0]["run_id"] = o[0]["input_recording"]["run_id"]
        self.run_table([
            ("t_ns goes back", at(3, t_ns=0), ["OC-5"]),
            ("seq starts at 1", at(1, seq=1), ["OC-6"]),
            ("wrong count", lambda o: o[-1]["counts"].update(cancel=4), ["OC-7"]),
            ("not complete", at(-1, complete=False, reason="the target stopped answering"), ["OC-8"]),
            ("ends before the input recording", at(-1, end_ns=4000 * MS - 1), ["OC-9"]),
            ("replay without its report", no_replay, ["OC-10"]),
            ("replay that did not publish everything", fewer_published, ["OC-10"]),
            ("replay with the run identifier of the recording", same_run, ["OC-11"]),
        ])

    def test_live_capture_rules(self):
        self.base = "output-capture.reference.valid.jsonl"
        self.run_table([
            ("live with a replay report", at(-1, replay={"samples_published": 27, "max_lateness_ns": 0}), ["OC-10"]),
            ("live with another run identifier", at(0, run_id="another-run"), ["OC-11"]),
        ])


class ComparisonResult(Case):
    check = staticmethod(validate.validate_comparison_result)
    base = "comparison-result.valid.json"
    suffix = ".json"

    @staticmethod
    def unmet(r):
        r["checks"][2].update(reference_unmatched=1, first_unmatched_ns=3100 * MS, met=False)

    def test_member_rules(self):
        def swap_checks(r):
            r["checks"][0], r["checks"][1] = r["checks"][1], r["checks"][0]

        def invalid_capture_with_identity(r):
            r["reference"]["valid"] = False
            r.update(input_recording=None, same_source=None, same_configuration=None,
                     window_end_ns=None, checks=[], verdict="invalid", reasons=["C-1: the reference capture is invalid"])

        def valid_capture_without_build(r):
            del r["candidate"]["build"]

        def replay_without_report(r):
            del r["candidate"]["replay"]

        def verified_without_revisions(r):
            del r["input_recording"]["revisions"]

        def revisions_but_not_verified(r):
            r["input_recording"]["verified"] = False
        self.run_table([
            ("not JSON", lambda r: b"{", ["CR-1"]),
            ("byte order mark", lambda r: b"\xef\xbb\xbf" + json.dumps(r).encode("utf-8"), ["CR-1"]),
            ("member name twice", lambda r: b'{"format":"comparison-result","format":"comparison-result"}', ["CR-1"]),
            ("on one line", lambda r: json.dumps(r, separators=(",", ":")).encode("utf-8"), []),
            ("check without a compared count", lambda r: r["checks"][0].pop("reference_compared") and None, ["CR-1"]),
            ("valid capture without its end", lambda r: r["candidate"].pop("end_ns") and None, ["CR-1"]),
            ("not an object", lambda r: b"[]", ["CR-1"]),
            ("missing member", lambda r: r.pop("comparator") and None, ["CR-1"]),
            ("unknown member", lambda r: r.update(score=1), ["CR-1"]),
            ("unknown verdict", lambda r: r.update(verdict="green"), ["CR-1"]),
            ("checks in another order", swap_checks, ["CR-1"]),
            ("capture that is not valid but has an identity", invalid_capture_with_identity, ["CR-1"]),
            ("valid capture without its build", valid_capture_without_build, ["CR-1"]),
            ("replay capture without its report", replay_without_report, ["CR-1"]),
            ("verified recording without revisions", verified_without_revisions, ["CR-1"]),
            ("revisions of a recording that was not verified", revisions_but_not_verified, ["CR-1"]),
        ])

    def test_verdict_rules(self):
        def fail(r):
            self.unmet(r)
            r.update(verdict="fail", reasons=["cancel: 1 reference sample has no counterpart"])

        def fail_all_met(r):
            r.update(verdict="fail", reasons=["something"])

        def invalid(r):
            r["reference"] = {"sha256": r["reference"]["sha256"], "valid": False}
            r.update(input_recording=None, same_source=None, same_configuration=None,
                     window_end_ns=None, checks=[], verdict="invalid",
                     reasons=["C-1: the reference capture is invalid: OC-3 the last line is not an end record"])

        def invalid_without_criteria(r):
            r.update(criteria=None, window_end_ns=None, checks=[], verdict="invalid",
                     reasons=["C-4: no criteria were given"])

        def invalid_with_checks(r):
            r.update(verdict="invalid", reasons=["C-5: the replay was late"])

        def invalid_with_window(r):
            r.update(verdict="invalid", reasons=["C-5: the replay was late"], checks=[])

        def two_checks(r):
            del r["checks"][2]

        def fail_on_one_malformed_value(r):
            # The reference is silent on cancel and the candidate sent one value that was not a boolean.
            r["criteria"]["signals"]["cancel"]["require_samples"] = False
            r["checks"][2].update(reference_judged=0, reference_compared=0, candidate_judged=1, candidate_malformed=1,
                                  candidate_compared=0, candidate_unmatched=1, first_unmatched_ns=3130 * MS, met=False)
            r.update(verdict="fail", reasons=["cancel: 1 candidate sample is malformed"])

        def two_unmet_one_reason(r):
            fail(r)
            r["checks"][0].update(candidate_unmatched=1, first_unmatched_ns=570 * MS, met=False)

        def recording_named_with_an_invalid_capture(r):
            invalid(r)
            r["input_recording"] = {"run_id": "a", "sha256": "0" * 64, "end_ns": 1, "samples": 1,
                                    "synthetic": True, "verified": False}
        self.run_table([
            ("a fail", fail, []),
            ("a fail on one malformed value", fail_on_one_malformed_value, []),
            ("an invalid comparison", invalid, []),
            ("an invalid comparison for lack of criteria", invalid_without_criteria, []),
            ("pass with a reason", lambda r: r.update(reasons=["fine"]), ["CR-2"]),
            ("pass with two checks", two_checks, ["CR-2"]),
            ("pass without the input recording", lambda r: r.update(input_recording=None), ["CR-2"]),
            ("pass with a capture that is not valid",
             lambda r: r.update(reference={"sha256": r["reference"]["sha256"], "valid": False}), ["CR-2", "CR-8"]),
            ("fail with every check met", fail_all_met, ["CR-3"]),
            ("fail without a reason", lambda r: (self.unmet(r), r.update(verdict="fail")) and None, ["CR-3"]),
            ("fail with two checks not met and one reason", two_unmet_one_reason, ["CR-3"]),
            ("recording named although a capture is not valid", recording_named_with_an_invalid_capture, ["CR-8"]),
            ("invalid with checks", invalid_with_checks, ["CR-4"]),
            ("invalid with a window", invalid_with_window, ["CR-4"]),
            ("invalid without a reason", lambda r: r.update(verdict="invalid", checks=[], window_end_ns=None), ["CR-4"]),
        ])

    def test_consistency_rules(self):
        def met_with_unmatched(r):
            r["checks"][0]["candidate_unmatched"] = 2

        def met_with_first_unmatched(r):
            r["checks"][0]["first_unmatched_ns"] = 5

        def no_cancel_criteria(r):
            del r["criteria"]["signals"]["cancel"]

        def difference_for_cancel(r):
            r["criteria"]["signals"]["cancel"]["max_abs_difference"] = 0.0

        def negative_difference(r):
            r["criteria"]["signals"]["target_speed"]["max_abs_difference"] = -0.1

        def no_lateness_limit(r):
            del r["criteria"]["max_replay_lateness_ns"]

        def other_revision(r):
            r["candidate"]["build"]["source_revision"] = "another"

        def real(r, recording=False, result=False):
            r["reference"]["synthetic"] = r["candidate"]["synthetic"] = False
            r["input_recording"]["synthetic"] = recording
            r["synthetic"] = result

        def other_revision_reported(r):
            other_revision(r)
            r["same_source"] = False
        self.run_table([
            ("met with unmatched samples", met_with_unmatched, ["CR-5"]),
            ("met with a first unmatched time", met_with_first_unmatched, ["CR-5"]),
            ("not synthetic although the captures are", lambda r: r.update(synthetic=False), ["CR-6"]),
            ("criteria without cancel", no_cancel_criteria, ["CR-7"]),
            ("criteria with a difference for cancel", difference_for_cancel, ["CR-7"]),
            ("criteria with a negative difference", negative_difference, ["CR-7"]),
            ("criteria without a lateness limit", no_lateness_limit, []),
            ("another revision not reported", other_revision, ["CR-8"]),
            ("another revision reported", other_revision_reported, []),
            ("another configuration not reported", lambda r: r["candidate"].update(configuration={"a": "b"}), ["CR-8"]),
            ("other patches not reported", lambda r: r["candidate"]["build"].update(patches=["1" * 64]), ["CR-8"]),
            ("more compared than judged", lambda r: r["checks"][0].update(reference_compared=99), ["CR-5"]),
            ("more malformed than judged", lambda r: r["checks"][0].update(candidate_malformed=99), ["CR-5"]),
            ("malformed sample not counted as unmatched",
             lambda r: r["checks"][0].update(reference_malformed=1, reference_compared=10), ["CR-5"]),
            ("more unmatched than malformed and compared together",
             lambda r: r["checks"][2].update(reference_unmatched=4, first_unmatched_ns=1, met=False) or
             r.update(verdict="fail", reasons=["cancel"]), ["CR-5"]),
            ("real captures of a real recording", real, []),
            ("real captures of a hand-made recording", lambda r: real(r, recording=True), ["CR-6"]),
            ("real captures marked as hand-made", lambda r: real(r, result=True), ["CR-6"]),
        ])

    def test_agreement_with_the_comparison_steps(self):
        def less_published(r):
            r["candidate"]["replay"]["samples_published"] -= 1

        def late(r):
            r["candidate"]["replay"]["max_lateness_ns"] = 2 * MS

        def nothing_compared(r):
            for check in r["checks"]:
                check["reference_compared"] = 0
            for criteria in r["criteria"]["signals"].values():
                criteria["require_samples"] = False
        def cancel_not_compared(r):
            r["criteria"]["signals"]["cancel"]["require_samples"] = False
            r["checks"][2].update(reference_compared=0, candidate_compared=0)

        def two_replays_of_one_run(r):
            r["reference"].update(source="replay", run_id=r["candidate"]["run_id"],
                                  replay={"samples_published": 27, "max_lateness_ns": 0})
        self.run_table([
            ("signal with samples and nothing compared", cancel_not_compared, ["CR-9"]),
            ("two replay captures with one run identifier", two_replays_of_one_run, ["CR-9"]),
            ("reference entry with the role of a candidate", lambda r: r["reference"].update(role="candidate"), ["CR-9"]),
            ("one file compared with itself", lambda r: r["candidate"].update(sha256=r["reference"]["sha256"]), ["CR-9"]),
            ("window that is not the end of the recording", lambda r: r.update(window_end_ns=4000 * MS - 1), ["CR-9"]),
            ("capture that ends before the recording", lambda r: r["candidate"].update(end_ns=4000 * MS - 1), ["CR-9"]),
            ("replay that did not publish everything", less_published, ["CR-9"]),
            ("replay later than the criteria allow", late, ["CR-9"]),
            ("required signal with nothing compared", lambda r: r["checks"][2].update(reference_compared=0), ["CR-9"]),
            ("nothing of the reference compared", nothing_compared, ["CR-9"]),
        ])


if __name__ == "__main__":
    unittest.main()
