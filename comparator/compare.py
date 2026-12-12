#!/usr/bin/env python3
"""Compare a reference capture and a candidate capture, and write the comparison result.

    python3 compare.py --reference REFERENCE.jsonl --candidate CANDIDATE.jsonl --result RESULT.json
                       [--criteria CRITERIA.json] [--recording RECORDING.jsonl] [--result-id ID]

Works through steps C-1 to C-9 of INTERFACES.md, version 1, and writes the result of
its section 6. The criteria are an input: this program has no built-in value.

Ends with status 0 for pass, 1 for fail, 2 for invalid, and 3 when it stopped with an
error and wrote no result. No result is never a pass. A result file is never written over.
"""
import argparse
import bisect
import datetime
import hashlib
import importlib.util
import json
import math
import os
import pathlib
import secrets
import sys
import tempfile
import traceback

HERE = pathlib.Path(__file__).resolve().parent
NAME, VERSION = "compare.py", "1"
NAMED = ("run_id", "sha256", "end_ns", "samples", "synthetic")
STATUS = {"pass": 0, "fail": 1, "invalid": 2}
NO_RESULT = 3
NOT_GIVEN = object()
MOST_FAULTS, LONGEST_FAULT = 10, 300  # how much of a validator's findings one reason repeats
NEEDED = ("validate_output_capture", "validate_input_recording", "validate_comparison_result", "parse",
          "CRITERIA", "OUTPUT_SIGNALS", "is_run_id")


def tell(stream, text):
    """Say something to the person at the terminal. What cannot be said changes neither result nor status."""
    try:
        stream.write(text)
        stream.flush()
    except Exception:
        try:  # what is left in the buffer must not fail a second time when the program ends
            target = stream.fileno()
            nowhere = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nowhere, target)
            os.close(nowhere)
            stream.flush()
        except Exception:
            pass


def load_validator():
    """The validator of the formats, by its path: beside this file, or in the tools folder of the formats.

    Never by its name alone: another module called validate may be installed on the machine.
    """
    for folder in (HERE, HERE.parent / "interfaces" / "public" / "tools"):
        path = folder / "validate.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("validate", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            missing = [name for name in NEEDED if not hasattr(module, name)]
            if missing:
                raise ImportError("%s is not the validator of the formats: it has no %s" % (path, ", ".join(missing)))
            return module
    raise ImportError("validate.py is neither beside %s nor in the tools folder of the formats" % NAME)


try:
    validate = load_validator()
except Exception as error:
    if __name__ != "__main__":
        raise
    tell(sys.stderr, "no result: the validator of the formats cannot be loaded: %s\n" % error)
    sys.exit(NO_RESULT)
SIGNALS = tuple(validate.OUTPUT_SIGNALS)  # in the order of the checks: target_speed, acceleration_request, cancel
TOO_DEEP = "nested too deeply to be read"


class NoResult(Exception):
    """The comparison stopped with an error. There is no result and no verdict."""


def read_bytes(path, what):
    try:
        return pathlib.Path(path).read_bytes()
    except OSError as error:
        raise NoResult("the %s cannot be read: %s" % (what, error))


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def faults(errors):
    """The findings of a validator as one text of bounded length."""
    shown = [e if len(e) <= LONGEST_FAULT else e[:LONGEST_FAULT] + "..." for e in errors[:MOST_FAULTS]]
    if len(errors) > MOST_FAULTS:
        shown.append("and %d more" % (len(errors) - MOST_FAULTS))
    return "; ".join(shown)


def lines_of(data):
    """The objects of a JSON Lines file that the validator has found valid."""
    return [validate.parse(line) for line in data.decode("utf-8").split("\n")[:-1]]


class Capture:
    def __init__(self, path, what):
        self.path, self.what = path, what
        data = read_bytes(path, "%s capture" % what)
        self.sha256 = checksum(data)
        try:
            self.errors = list(validate.validate_output_capture(path))
        except OSError as error:
            raise NoResult("the %s capture cannot be read: %s" % (what, error))
        except RecursionError:
            self.errors = ["the file is " + TOO_DEEP]
        self.valid = not self.errors
        if self.valid:
            objs = lines_of(data)
            self.header, self.end = objs[0], objs[-1]
            self.samples = {signal: [o for o in objs[1:-1] if o["signal"] == signal] for signal in SIGNALS}
            self.replayed = self.header["source"] == "replay"

    def entry(self):
        """The capture as the result shows it (section 6.2)."""
        entry = {"sha256": self.sha256, "valid": self.valid}
        if self.valid:
            for member in ("run_id", "role", "source", "synthetic", "started_before_zero_ns",
                           "build", "configuration", "target"):
                entry[member] = self.header[member]
            entry["end_ns"] = self.end["end_ns"]
            if self.replayed:
                entry["replay"] = self.end["replay"]
        return entry

    def unchanged(self):
        return checksum(read_bytes(self.path, "%s capture" % self.what)) == self.sha256


def all_finite(value):
    """Every number in the value is finite as a 64-bit float."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, int):
        try:
            float(value)
        except OverflowError:
            return False
    if isinstance(value, dict):
        return all(all_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(all_finite(v) for v in value)
    return True


def read_criteria(path):
    """(the criteria as given, None) or (NOT_GIVEN, why they count as not given)."""
    if path is None:
        return NOT_GIVEN, "no criteria were given"
    try:
        data = pathlib.Path(path).read_bytes()
    except OSError as error:
        return NOT_GIVEN, "the criteria file cannot be read: %s" % error
    try:
        value = validate.parse(data.decode("utf-8"))
        finite = all_finite(value)  # a newer Python reads a nesting that this walk cannot follow
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        return NOT_GIVEN, "the criteria are not JSON: %s" % error
    except RecursionError:
        return NOT_GIVEN, "the criteria are " + TOO_DEEP
    if not finite:
        return NOT_GIVEN, "the criteria hold a number that is not finite as a 64-bit float"
    return value, None


def check_recording(path, named):
    """Step C-3 for the input recording that was given: (its revisions, None) or (None, why it fails)."""
    try:
        data = pathlib.Path(path).read_bytes()
        errors = list(validate.validate_input_recording(path))
        again = pathlib.Path(path).read_bytes()
    except OSError as error:
        return None, "the input recording given cannot be read: %s" % error
    except RecursionError:
        return None, "the input recording given is invalid: the file is " + TOO_DEEP
    if again != data:
        raise NoResult("the input recording given changed while it was checked")
    if errors:
        return None, "the input recording given is invalid: %s" % faults(errors)
    objs = lines_of(data)
    found = {"run_id": objs[0]["run_id"], "sha256": checksum(data), "end_ns": objs[-1]["end_ns"],
             "samples": len(objs) - 2, "synthetic": objs[0]["synthetic"]}
    different = [member for member in NAMED if found[member] != named[member]]
    if different:
        return None, ("the input recording given is not the one the captures name; different: %s"
                      % ", ".join(different))
    return objs[0]["revisions"], None


def one_side(samples, others, shift, window, same, key):
    """Steps C-6 and C-7 for the samples of one signal in one capture, against the other capture.

    same(a, b) says whether two values count as the same; key(value) puts values in the order
    in which "same" is judged. Returns the counts of section 6.3 and the times of the unmatched samples.
    """
    with_value = [o for o in others if o["value"] is not None]
    times = [o["t_ns"] for o in with_value]  # in file order, so never decreasing
    judged = [s for s in samples if s["t_ns"] <= window]
    malformed = [s for s in judged if s["value"] is None]
    compared = [s for s in judged if s["value"] is not None and shift <= s["t_ns"] <= window - shift]
    unmatched = [s["t_ns"] for s in malformed]
    # The other side's values that are within the time shift of the sample, kept in order of value.
    # Samples come in order of time, so both ends of that stretch only move forward. The value
    # nearest to the sample's is one of its two neighbours in that order, and no other value can
    # be the same when the nearest is not.
    near, low, high = [], 0, 0
    for sample in compared:
        first = bisect.bisect_left(times, sample["t_ns"] - shift)
        last = bisect.bisect_right(times, sample["t_ns"] + shift)
        while high < last:
            bisect.insort(near, key(with_value[high]["value"]))
            high += 1
        while low < first:
            del near[bisect.bisect_left(near, key(with_value[low]["value"]))]
            low += 1
        place = bisect.bisect_left(near, key(sample["value"]))
        if not any(same(sample["value"], other) for other in near[max(place - 1, 0):place + 1]):
            unmatched.append(sample["t_ns"])
    counts = {"judged": len(judged), "malformed": len(malformed), "compared": len(compared),
              "unmatched": len(unmatched), "with_value": len(judged) - len(malformed)}
    return counts, unmatched


def check_signal(signal, criteria, reference, candidate, window):
    wanted = criteria["signals"][signal]
    shift = wanted["max_time_shift_ns"]
    if signal == "cancel":
        key = bool

        def same(a, b):
            return a == b
    else:
        key = float
        limit = float(wanted["max_abs_difference"])

        def same(a, b):
            return abs(float(a) - float(b)) <= limit
    r, r_unmatched = one_side(reference.samples[signal], candidate.samples[signal], shift, window, same, key)
    c, c_unmatched = one_side(candidate.samples[signal], reference.samples[signal], shift, window, same, key)
    unmatched = r_unmatched + c_unmatched
    check = {"signal": signal}
    for count in ("judged", "malformed", "compared", "unmatched"):
        check["reference_" + count], check["candidate_" + count] = r[count], c[count]
    check["first_unmatched_ns"] = min(unmatched) if unmatched else None
    check["met"] = not unmatched
    has_values = r["with_value"] > 0 or c["with_value"] > 0
    return check, has_values


def nothing_to_compare(criteria, checks, has_values):
    """Step C-8: the reasons why the comparison is invalid, or an empty list."""
    reasons = []
    for check in checks:
        if criteria["signals"][check["signal"]]["require_samples"] and check["reference_compared"] == 0:
            reasons.append("C-8 (a): %s requires samples and the reference has none to compare" % check["signal"])
    if not any(check["reference_compared"] for check in checks):
        reasons.append("C-8 (b): the reference has no sample to compare in any signal")
    for check in checks:
        if (has_values[check["signal"]] and check["reference_compared"] == 0
                and check["candidate_compared"] == 0):
            reasons.append("C-8 (c): the time shift of %s leaves none of its samples to compare" % check["signal"])
    return reasons


def why_not_met(check):
    text = "%s: %d reference and %d candidate sample(s) are unmatched" % (
        check["signal"], check["reference_unmatched"], check["candidate_unmatched"])
    malformed = check["reference_malformed"] + check["candidate_malformed"]
    if malformed:
        text += ", %d of them malformed" % malformed
    return text + "; the first at %d ns" % check["first_unmatched_ns"]


def new_result_id():
    return "comparison-%s-%s" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
                                 secrets.token_hex(4))


def compare(reference, candidate, criteria=None, recording=None, result_id=None):
    """Compare two capture files and return the comparison result as a dict.

    reference, candidate: paths of the two captures. criteria: path of the criteria, or None.
    recording: path of the input recording, or None. Raises NoResult when a capture cannot be read.
    """
    if result_id is None:
        result_id = new_result_id()
    elif not validate.is_run_id(result_id):
        raise NoResult("the result identifier %r is not a run identifier" % (result_id,))
    captures = Capture(reference, "reference"), Capture(candidate, "candidate")
    ref, cand = captures
    given, criteria_problem = read_criteria(criteria)
    both_valid = ref.valid and cand.valid

    named = None  # the input recording, when both captures are valid and name the same one
    if both_valid and ref.header["input_recording"] == cand.header["input_recording"]:
        named = dict(ref.header["input_recording"], verified=False)

    def result(verdict, reasons, window=None, checks=()):
        for capture in captures:
            if not capture.unchanged():
                raise NoResult("the %s capture changed while it was compared" % capture.what)
        real = (both_valid and not ref.header["synthetic"] and not cand.header["synthetic"]
                and named is not None and not named["synthetic"])
        return {
            "format": "comparison-result", "version": 1, "result_id": result_id,
            "created_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "comparator": {"name": NAME, "version": VERSION},
            "synthetic": not real,
            "input_recording": named,
            "reference": ref.entry(), "candidate": cand.entry(),
            "same_source": (None if not both_valid else
                            (ref.header["build"]["source_revision"], ref.header["build"]["patches"])
                            == (cand.header["build"]["source_revision"], cand.header["build"]["patches"])),
            "same_configuration": (None if not both_valid else
                                   ref.header["configuration"] == cand.header["configuration"]),
            "criteria": None if given is NOT_GIVEN else given,
            "window_end_ns": window, "checks": list(checks), "verdict": verdict, "reasons": list(reasons)}

    # C-1: both captures are valid on their own.
    if not both_valid:
        return result("invalid", ["C-1: the %s capture is invalid: %s" % (capture.what, faults(capture.errors))
                                  for capture in captures if not capture.valid])

    # C-2: one reference and one candidate, two files, two component runs.
    reasons = ["C-2: the capture given as %s has the role %r" % (capture.what, capture.header["role"])
               for capture in captures if capture.header["role"] != capture.what]
    if ref.sha256 == cand.sha256:
        reasons.append("C-2: the two captures are the same file")
    if ref.replayed and cand.replayed and ref.header["run_id"] == cand.header["run_id"]:
        reasons.append("C-2: the two replay captures have the same run_id")
    if reasons:
        return result("invalid", reasons)

    # C-3: both rest on the same input recording, and the recording given is that one.
    if named is None:
        different = [m for m in NAMED if ref.header["input_recording"][m] != cand.header["input_recording"][m]]
        return result("invalid", ["C-3: the captures do not name the same input recording; different: %s"
                                  % ", ".join(different)])
    if recording is not None:
        revisions, problem = check_recording(recording, named)
        if problem:
            return result("invalid", ["C-3: " + problem])
        named.update(verified=True, revisions=revisions)

    # C-4: the criteria have the form of section 5.2.
    if given is NOT_GIVEN:
        return result("invalid", ["C-4: " + criteria_problem])
    if not validate.CRITERIA(given):
        return result("invalid", ["C-4: the criteria do not have the form of section 5.2"])

    # C-5: a replay received its inputs on time.
    limit = given.get("max_replay_lateness_ns")
    if limit is not None:
        reasons = ["C-5: the %s replay reports a lateness of %d ns, and the criteria allow %d ns"
                   % (capture.what, capture.end["replay"]["max_lateness_ns"], limit)
                   for capture in captures if capture.replayed and capture.end["replay"]["max_lateness_ns"] > limit]
        if reasons:
            return result("invalid", reasons)

    # C-6 and C-7: the window, and a counterpart for every sample that needs one.
    window = named["end_ns"]
    checks, has_values = [], {}
    for signal in SIGNALS:
        check, has_values[signal] = check_signal(signal, given, ref, cand, window)
        checks.append(check)

    # C-8: there is something to compare.
    reasons = nothing_to_compare(given, checks, has_values)
    if reasons:
        return result("invalid", reasons)

    # C-9: the verdict.
    unmet = [check for check in checks if not check["met"]]
    return result("fail" if unmet else "pass", [why_not_met(check) for check in unmet], window, checks)


class _WrongCommandLine(Exception):
    pass


class _Plain(argparse.HelpFormatter):
    """No colours. Python 3.14 asks the output streams whether they take colours, and they may be closed."""

    def _set_color(self, color, *more, **named):
        super()._set_color(False, *more, **named)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _WrongCommandLine(message)


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    parser = _Parser(prog=NAME, add_help=False, allow_abbrev=False, formatter_class=_Plain)
    for name in ("--reference", "--candidate", "--result"):
        parser.add_argument(name, required=True)
    for name in ("--criteria", "--recording", "--result-id"):
        parser.add_argument(name)
    try:
        args = parser.parse_args(argv)
    except _WrongCommandLine as error:
        tell(sys.stderr, "%s\n%s" % (error, __doc__))
        return NO_RESULT
    try:
        return _run(args)
    except NoResult as error:
        tell(sys.stderr, "no result: %s\n" % error)
    except Exception:  # an error of this program must not look like a verdict
        tell(sys.stderr, "no result: unexpected error\n%s" % traceback.format_exc())
    return NO_RESULT


def _run(args):
    destination = pathlib.Path(args.result)
    if destination.exists():
        raise NoResult("%s is there already, and a result is never written over" % destination)
    result = compare(args.reference, args.candidate, args.criteria, args.recording, args.result_id)
    text = json.dumps(result, indent=2, allow_nan=False) + "\n"
    with tempfile.TemporaryDirectory() as folder:  # the result must hold against its own format before it is kept
        draft = pathlib.Path(folder) / "result.json"
        draft.write_text(text, encoding="utf-8")
        errors = list(validate.validate_comparison_result(draft))
    if errors:
        raise NoResult("the result would break its own format: %s" % "; ".join(errors))
    try:
        with open(destination, "x", encoding="utf-8") as out:
            out.write(text)
    except OSError as error:
        raise NoResult("the result cannot be written: %s" % error)
    said = ["%-8s %s" % (result["verdict"], destination)]
    said += ["         %s" % reason for reason in result["reasons"]]
    said += ["         %-21s %s  compared %d and %d, unmatched %d and %d" % (
        check["signal"], "met    " if check["met"] else "not met", check["reference_compared"],
        check["candidate_compared"], check["reference_unmatched"], check["candidate_unmatched"])
        for check in result["checks"]]
    tell(sys.stdout, "\n".join(said) + "\n")  # the result is written: the status is the verdict, heard or not
    return STATUS[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
