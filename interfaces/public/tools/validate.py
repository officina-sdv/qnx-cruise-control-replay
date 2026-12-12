#!/usr/bin/env python3
"""Check a file against version 1 of the recording, capture and comparison formats.

    python3 validate.py [--format input-recording|output-capture|comparison-result] FILE...

Prints one line for each file, and under it the rules the file breaks. The rules
(IR, OC, CR) are in INTERFACES.md. Ends with status 0 when every file is valid,
1 when at least one is invalid, and 2 when the command line is wrong.

Each file is checked alone. Comparing two captures is the comparator's work.
The checks run in stages. For a recording or a capture: the file, its structure,
the members, then the content. For a result: CR-1, then the other rules. A file
that fails a stage is not taken to the next one, so it may break more rules than
are shown.
"""
import datetime
import json
import math
import pathlib
import re
import sys

MAX_INTEGER = 9007199254740991
RUN_ID = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
CHECKSUM = re.compile(r"[0-9a-f]{64}\Z")
INPUT_SIGNALS = {"sim_time": "number", "vehicle_speed": "number",
                 "speed_adjustment": "number", "cruise_engaged": "boolean"}
OUTPUT_SIGNALS = {"target_speed": "number", "acceleration_request": "number", "cancel": "boolean"}
FORMATS = ("input-recording", "output-capture", "comparison-result")


# ---- Types of section 2.

def is_boolean(v):
    return type(v) is bool


def is_integer(v):
    return type(v) is int and 0 <= v <= MAX_INTEGER


def is_number(v):
    try:
        return type(v) in (int, float) and math.isfinite(v)
    except OverflowError:
        return False


def is_text(v):
    return isinstance(v, str) and v != ""


def is_string(v):
    return isinstance(v, str)


def is_run_id(v):
    return isinstance(v, str) and RUN_ID.match(v) is not None


def is_checksum(v):
    return isinstance(v, str) and CHECKSUM.match(v) is not None


def is_utc(v):
    if not isinstance(v, str) or not re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", v):
        return False
    try:
        datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def is_version_1(v):
    return type(v) is int and v == 1


def one_of(*values):
    return lambda v: isinstance(v, str) and v in values


def or_null(check):
    return lambda v: v is None or check(v)


def texts(least):
    """An object with free member names, text values and at least `least` members."""
    return lambda v: isinstance(v, dict) and len(v) >= least and all(is_text(x) for x in v.values())


def list_of(check, least=0):
    return lambda v: isinstance(v, list) and len(v) >= least and all(check(x) for x in v)


def exactly(required, optional=None):
    """An object with exactly the required members, and maybe the optional ones."""
    optional = optional or {}

    def check(v):
        if not isinstance(v, dict) or any(k not in required and k not in optional for k in v):
            return False
        return (all(k in v and c(v[k]) for k, c in required.items())
                and all(c(v[k]) for k, c in optional.items() if k in v))
    return check


def value_of(kind):
    return is_number if kind == "number" else is_boolean


TOOL = exactly({"name": is_text, "version": is_text})
BUILD = exactly({"component": is_text, "source_revision": is_text, "patches": list_of(is_checksum),
                 "toolchain": is_text,
                 "binaries": list_of(exactly({"name": is_text, "sha256": is_checksum}), least=1)})
TARGET = exactly({"os": one_of("linux", "qnx"), "os_version": is_text, "arch": one_of("x86_64", "aarch64"),
                  "kind": one_of("board", "emulator", "host"), "machine": is_text})
REPLAY = exactly({"samples_published": is_integer, "max_lateness_ns": is_integer})
NAMED_RECORDING = {"run_id": is_run_id, "sha256": is_checksum, "end_ns": is_integer,
                   "samples": is_integer, "synthetic": is_boolean}
NUMERIC_CRITERIA = exactly({"max_time_shift_ns": is_integer, "require_samples": is_boolean,
                            "max_abs_difference": lambda v: is_number(v) and v >= 0})
CRITERIA = exactly({"signals": exactly({"target_speed": NUMERIC_CRITERIA, "acceleration_request": NUMERIC_CRITERIA,
                                        "cancel": exactly({"max_time_shift_ns": is_integer,
                                                           "require_samples": is_boolean})})},
                   {"max_replay_lateness_ns": is_integer})


class Errors(list):
    def add(self, rule, message, line=None):
        where = "line %d: " % line if line else ""
        self.append("%s %s%s" % (rule, where, message))


def members(errors, rule, line, what, obj, required, optional=None):
    """Report every member of obj that is unknown, missing or of the wrong type."""
    optional = optional or {}
    for name in obj:
        if name not in required and name not in optional:
            errors.add(rule, "%s has the unknown member %r" % (what, name), line)
    for name, check in required.items():
        if name not in obj:
            errors.add(rule, "%s has no member %r" % (what, name), line)
        elif not check(obj[name]):
            errors.add(rule, "%s: the member %r has a wrong type or value" % (what, name), line)
    for name, check in optional.items():
        if name in obj and not check(obj[name]):
            errors.add(rule, "%s: the member %r has a wrong type or value" % (what, name), line)


# ---- Reading JSON by the rules of section 2.

def _unique(pairs):
    seen = {}
    for name, value in pairs:
        if name in seen:
            raise ValueError("the member name %r is used twice" % name)
        seen[name] = value
    return seen


def _no_constant(name):
    raise ValueError("%s is not JSON" % name)


def _whole_number(text):
    # An integer has no sign (rule 6 of section 2). With a sign it can still be a number.
    return float(text) if text.startswith("-") else int(text)


def parse(text):
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_no_constant, parse_int=_whole_number)


def read_lines(path, rule, errors):
    """The objects of a JSON Lines file, or None when the file breaks rules 1 to 3 of section 2."""
    data = pathlib.Path(path).read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        errors.add(rule, "the file starts with a byte order mark")
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        errors.add(rule, "the file is not UTF-8 (byte %d)" % error.start)
        return None
    if "\r" in text:
        errors.add(rule, "the file has a carriage return")
    if text and not text.endswith("\n"):
        errors.add(rule, "the last line does not end with a line feed")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()  # what follows the line feed of the last line
    objs = []
    for number, line in enumerate(lines, 1):
        if line.strip() == "":
            errors.add(rule, "the line is empty", number)
            continue
        try:
            obj = parse(line)
        except ValueError as error:
            errors.add(rule, "the line is not JSON: %s" % error, number)
            continue
        if not isinstance(obj, dict):
            errors.add(rule, "the line is not a JSON object", number)
            continue
        if not (line.startswith("{") and line.endswith("}")):
            errors.add(rule, "there is blank space before or after the object", number)
            continue
        objs.append(obj)
    return None if errors else objs


def structure(objs, fmt, header_rule, end_rule, errors):
    """Header first, end record last, samples between."""
    first = objs[0] if objs else {}
    if first.get("type") != "header" or first.get("format") != fmt or not is_version_1(first.get("version")):
        errors.add(header_rule, "the first line is not a header with format %r and version 1" % fmt, 1)
    for number, obj in enumerate(objs[1:], 2):
        if obj.get("type") == "header":
            errors.add(header_rule, "a second header", number)
    if len(objs) < 2 or objs[-1].get("type") != "end":
        errors.add(end_rule, "the last line is not an end record", len(objs))
    for number, obj in enumerate(objs[1:-1], 2):
        if obj.get("type") == "end":
            errors.add(end_rule, "an end record that is not the last line", number)
        elif obj.get("type") not in ("sample", "header"):
            errors.add(end_rule, "the line is not a sample", number)


def end_members(errors, rule, line, end, signals, more=None, optional=None):
    required = {"type": one_of("end"), "complete": is_boolean, "end_ns": is_integer,
                "counts": exactly({s: is_integer for s in signals})}
    required.update(more or {})
    if end.get("complete") is False:
        required["reason"] = is_text
    members(errors, rule, line, "the end record", end, required, optional)


def order_and_counts(errors, prefix, samples, end, signals):
    """Rules 5 to 7 of both line formats. samples: (line number, object)."""
    previous, expected = None, {s: 0 for s in signals}
    for number, sample in samples:
        if previous is not None and sample["t_ns"] < previous:
            errors.add(prefix + "-5", "t_ns %d is lower than %d on the line before" % (sample["t_ns"], previous), number)
        previous = sample["t_ns"]
        if sample["seq"] != expected[sample["signal"]]:
            errors.add(prefix + "-6", "seq of %s is %d and should be %d"
                       % (sample["signal"], sample["seq"], expected[sample["signal"]]), number)
        expected[sample["signal"]] = sample["seq"] + 1
    if previous is not None and end["end_ns"] < previous:
        errors.add(prefix + "-5", "end_ns %d is lower than the last t_ns %d" % (end["end_ns"], previous))
    found = {s: 0 for s in signals}
    for _, sample in samples:
        found[sample["signal"]] += 1
    for signal in signals:
        if end["counts"][signal] != found[signal]:
            errors.add(prefix + "-7", "the file holds %d samples of %s and counts says %d"
                       % (found[signal], signal, end["counts"][signal]))
    return found


# ---- Input recording (section 3).

def validate_input_recording(path):
    errors = Errors()
    objs = read_lines(path, "IR-1", errors)
    if objs is None:
        return errors
    structure(objs, "input-recording", "IR-2", "IR-3", errors)
    if errors:
        return errors
    header, end, samples = objs[0], objs[-1], list(enumerate(objs[1:-1], 2))

    members(errors, "IR-4", 1, "the header", header, {
        "type": one_of("header"), "format": one_of("input-recording"), "version": is_version_1,
        "run_id": is_run_id, "started_utc": is_utc, "synthetic": is_boolean, "recorder": TOOL,
        "revisions": texts(1), "settings": texts(0), "initial_cruise_engaged": is_boolean,
        "signal_loss": lambda v: isinstance(v, list)}, {"notes": is_string})
    for number, sample in samples:
        kind = INPUT_SIGNALS.get(sample.get("signal") if isinstance(sample.get("signal"), str) else None)
        members(errors, "IR-4", number, "the sample", sample, {
            "type": one_of("sample"), "t_ns": is_integer, "signal": one_of(*INPUT_SIGNALS),
            "seq": is_integer, "value": value_of(kind) if kind else lambda v: True})
    end_members(errors, "IR-4", len(objs), end, INPUT_SIGNALS)
    if errors:
        return errors

    found = order_and_counts(errors, "IR", samples, end, INPUT_SIGNALS)
    last_time = None
    for number, sample in samples:
        signal, value = sample["signal"], sample["value"]
        if signal in ("sim_time", "vehicle_speed") and value < 0:
            errors.add("IR-8", "%s is %r and must not be negative" % (signal, value), number)
        if signal == "sim_time":
            if last_time is not None and value < last_time:
                errors.add("IR-8", "sim_time %r is lower than %r before it" % (value, last_time), number)
            last_time = value
    if not end["complete"]:
        errors.add("IR-9", "the recording is not complete: %s" % end["reason"])
    if header["initial_cruise_engaged"]:
        errors.add("IR-10", "the recording starts while cruise control is engaged")
    _signal_loss(errors, header["signal_loss"], samples, end["end_ns"])
    for signal in ("sim_time", "vehicle_speed"):
        if found[signal] == 0:
            errors.add("IR-12", "there is no %s sample" % signal)
    return errors


def _signal_loss(errors, entries, samples, end_ns):
    entry_ok = exactly({"signal": one_of(*INPUT_SIGNALS), "from_ns": is_integer, "to_ns": or_null(is_integer)})
    free_from = {}
    for index, entry in enumerate(entries):
        what = "signal_loss entry %d" % (index + 1)
        if not entry_ok(entry):
            errors.add("IR-11", "%s does not have exactly its members" % what)
            continue
        start, stop = entry["from_ns"], entry["to_ns"]
        if start > end_ns or (stop is not None and not start <= stop <= end_ns):
            errors.add("IR-11", "%s does not have from_ns <= to_ns <= end_ns" % what)
            continue
        if start < free_from.get(entry["signal"], 0):
            errors.add("IR-11", "%s overlaps the entry before it or is out of order" % what)
        free_from[entry["signal"]] = math.inf if stop is None else stop
        for number, sample in samples:
            if sample["signal"] == entry["signal"] and start <= sample["t_ns"] and (stop is None or sample["t_ns"] < stop):
                errors.add("IR-11", "a %s sample lies inside %s" % (entry["signal"], what), number)
    return errors


# ---- Output capture (section 4).

CAPTURE_HEADER = {
    "type": one_of("header"), "format": one_of("output-capture"), "version": is_version_1,
    "run_id": is_run_id, "started_utc": is_utc, "synthetic": is_boolean,
    "role": one_of("reference", "candidate"), "source": one_of("live", "replay"),
    "input_recording": exactly(NAMED_RECORDING), "started_before_zero_ns": or_null(is_integer),
    "capture_tool": TOOL, "build": BUILD,
    "configuration": texts(0), "target": TARGET}


def validate_output_capture(path):
    errors = Errors()
    objs = read_lines(path, "OC-1", errors)
    if objs is None:
        return errors
    structure(objs, "output-capture", "OC-2", "OC-3", errors)
    if errors:
        return errors
    header, end, samples = objs[0], objs[-1], list(enumerate(objs[1:-1], 2))

    members(errors, "OC-4", 1, "the header", header, CAPTURE_HEADER, {"notes": is_string})
    for number, sample in samples:
        kind = OUTPUT_SIGNALS.get(sample.get("signal") if isinstance(sample.get("signal"), str) else None)
        required = {"type": one_of("sample"), "t_ns": is_integer, "signal": one_of(*OUTPUT_SIGNALS),
                    "seq": is_integer, "value": or_null(value_of(kind)) if kind else lambda v: True}
        if "value" in sample and sample["value"] is None:
            required["raw"] = is_string
        members(errors, "OC-4", number, "the sample", sample, required)
    end_members(errors, "OC-4", len(objs), end, OUTPUT_SIGNALS,
                {"before_zero": exactly({s: is_integer for s in OUTPUT_SIGNALS})}, {"replay": REPLAY})
    if errors:
        return errors

    order_and_counts(errors, "OC", samples, end, OUTPUT_SIGNALS)
    if not end["complete"]:
        errors.add("OC-8", "the capture is not complete: %s" % end["reason"])
    if end["end_ns"] < header["input_recording"]["end_ns"]:
        errors.add("OC-9", "the capture ends at %d, before the input recording ends at %d"
                   % (end["end_ns"], header["input_recording"]["end_ns"]))
    replayed = header["source"] == "replay"
    if replayed != ("replay" in end):
        errors.add("OC-10", "the end record must have the member 'replay' exactly when source is 'replay'")
    elif replayed and end["replay"]["samples_published"] != header["input_recording"]["samples"]:
        errors.add("OC-10", "the replay published %d of the %d samples of the input recording"
                   % (end["replay"]["samples_published"], header["input_recording"]["samples"]))
    same_run = header["run_id"] == header["input_recording"]["run_id"]
    if replayed and same_run:
        errors.add("OC-11", "a replay capture has the run_id of its input recording")
    if not replayed and not same_run:
        errors.add("OC-11", "a live capture does not have the run_id of its input recording")
    return errors


# ---- Comparison result (section 6).

def _capture_entry(v):
    if not isinstance(v, dict) or not is_checksum(v.get("sha256")) or not is_boolean(v.get("valid")):
        return False
    if not v["valid"]:
        return set(v) == {"sha256", "valid"}
    required = {"sha256": is_checksum, "valid": is_boolean}
    required.update({k: CAPTURE_HEADER[k] for k in ("run_id", "role", "source", "synthetic",
                                                    "started_before_zero_ns", "build", "configuration", "target")})
    required["end_ns"] = is_integer
    if v.get("source") == "replay":
        required["replay"] = REPLAY
    return exactly(required)(v)


def _named_recording(v):
    if v is None:
        return True
    required = dict(NAMED_RECORDING, verified=is_boolean)
    if isinstance(v, dict) and v.get("verified") is True:
        required["revisions"] = texts(1)
    return exactly(required)(v)


SIDES = ("reference", "candidate")
COUNTS = ("judged", "malformed", "compared", "unmatched")
CHECK = exactly(dict({"signal": one_of(*OUTPUT_SIGNALS), "first_unmatched_ns": or_null(is_integer), "met": is_boolean},
                     **{"%s_%s" % (side, count): is_integer for side in SIDES for count in COUNTS}))


def _checks(v):
    if not list_of(CHECK)(v):
        return False
    order = [list(OUTPUT_SIGNALS).index(c["signal"]) for c in v]
    return order == sorted(set(order))


def validate_comparison_result(path):
    errors = Errors()
    try:
        result = parse(pathlib.Path(path).read_bytes().decode("utf-8"))
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        errors.add("CR-1", "the file is not JSON: %s" % error)
        return errors
    if not isinstance(result, dict):
        errors.add("CR-1", "the file is not a JSON object")
        return errors
    members(errors, "CR-1", None, "the result", result, {
        "format": one_of("comparison-result"), "version": is_version_1, "result_id": is_run_id,
        "created_utc": is_utc, "comparator": TOOL, "synthetic": is_boolean,
        "input_recording": _named_recording, "reference": _capture_entry, "candidate": _capture_entry,
        "same_source": or_null(is_boolean), "same_configuration": or_null(is_boolean),
        "criteria": lambda v: True, "window_end_ns": or_null(is_integer), "checks": _checks,
        "verdict": one_of("pass", "fail", "invalid"), "reasons": list_of(is_text)})
    if errors:
        return errors

    reference, candidate, checks, verdict = result["reference"], result["candidate"], result["checks"], result["verdict"]
    both_valid = reference["valid"] and candidate["valid"]
    if verdict in ("pass", "fail"):
        rule = "CR-2" if verdict == "pass" else "CR-3"
        if not both_valid:
            errors.add(rule, "a %s needs two valid captures" % verdict)
        if result["input_recording"] is None:
            errors.add(rule, "a %s needs the input recording that both captures name" % verdict)
        if result["window_end_ns"] is None:
            errors.add(rule, "a %s needs window_end_ns" % verdict)
        if len(checks) != 3:
            errors.add(rule, "a %s needs three checks and there are %d" % (verdict, len(checks)))
        unmet = [c["signal"] for c in checks if not c["met"]]
        if verdict == "pass" and unmet:
            errors.add(rule, "the verdict is pass but these checks are not met: %s" % ", ".join(unmet))
        if verdict == "pass" and result["reasons"]:
            errors.add(rule, "a pass has no reasons")
        if verdict == "fail" and not unmet:
            errors.add(rule, "the verdict is fail but every check is met")
        if verdict == "fail" and unmet and len(result["reasons"]) != len(unmet):
            errors.add(rule, "a fail needs exactly one reason for each check that is not met")
        if not CRITERIA(result["criteria"]):
            errors.add("CR-7", "the criteria do not have the form of section 5.2")
    else:
        if checks:
            errors.add("CR-4", "an invalid comparison has no checks")
        if result["window_end_ns"] is not None:
            errors.add("CR-4", "an invalid comparison has no window_end_ns")
        if not result["reasons"]:
            errors.add("CR-4", "an invalid comparison needs a reason")
    for check in checks:
        none_unmatched = check["reference_unmatched"] == 0 and check["candidate_unmatched"] == 0
        if check["met"] != none_unmatched:
            errors.add("CR-5", "%s: met must be true exactly when nothing is unmatched" % check["signal"])
        if (check["first_unmatched_ns"] is None) != check["met"]:
            errors.add("CR-5", "%s: first_unmatched_ns must be null exactly when met is true" % check["signal"])
        for side in SIDES:
            judged, malformed, compared, unmatched = (check["%s_%s" % (side, count)] for count in COUNTS)
            if malformed > judged:
                errors.add("CR-5", "%s: more %s samples malformed than judged" % (check["signal"], side))
            if compared > judged - malformed:
                errors.add("CR-5", "%s: more %s samples compared than judged with a value" % (check["signal"], side))
            if not malformed <= unmatched <= malformed + compared:
                errors.add("CR-5", "%s: the %s unmatched count does not fit the malformed and compared counts"
                           % (check["signal"], side))
    recording = result["input_recording"]
    real = (both_valid and not reference["synthetic"] and not candidate["synthetic"]
            and recording is not None and not recording["synthetic"])
    if result["synthetic"] == real:
        errors.add("CR-6", "synthetic must be false only when both captures and the input recording are real")
    for member, key in (("same_source", "build"), ("same_configuration", "configuration")):
        if both_valid:
            a, b = reference[key], candidate[key]
            same = ((a["source_revision"], a["patches"]) == (b["source_revision"], b["patches"])
                    if key == "build" else a == b)
            if result[member] is not same:
                errors.add("CR-8", "%s must be %s" % (member, "true" if same else "false"))
        elif result[member] is not None:
            errors.add("CR-8", "%s must be null when a capture is not valid" % member)
    if not both_valid and recording is not None:
        errors.add("CR-8", "input_recording must be null when a capture is not valid")
    if verdict in ("pass", "fail") and both_valid and recording is not None and CRITERIA(result["criteria"]):
        _agrees_with_the_steps(errors, result)
    return errors


def _agrees_with_the_steps(errors, result):
    """CR-9: a pass or a fail does not contradict steps C-1, C-2, C-5, C-6 and C-8, in the points the rule lists."""
    reference, candidate, recording = result["reference"], result["candidate"], result["input_recording"]
    criteria = result["criteria"]
    if reference["role"] != "reference" or candidate["role"] != "candidate":
        errors.add("CR-9", "C-2: the entries do not have the roles reference and candidate")
    if reference["sha256"] == candidate["sha256"]:
        errors.add("CR-9", "C-2: the two captures are the same file")
    if reference["source"] == candidate["source"] == "replay" and reference["run_id"] == candidate["run_id"]:
        errors.add("CR-9", "C-2: two replay captures have the same run_id")
    for name, entry in (("reference", reference), ("candidate", candidate)):
        if entry["end_ns"] < recording["end_ns"]:
            errors.add("CR-9", "C-1: the %s capture ends before the input recording" % name)
        if entry["source"] != "replay":
            continue
        if entry["replay"]["samples_published"] != recording["samples"]:
            errors.add("CR-9", "C-1: the %s replay did not publish every sample" % name)
        limit = criteria.get("max_replay_lateness_ns")
        if limit is not None and entry["replay"]["max_lateness_ns"] > limit:
            errors.add("CR-9", "C-5: the %s replay was later than the criteria allow" % name)
    if result["window_end_ns"] is not None and result["window_end_ns"] != recording["end_ns"]:
        errors.add("CR-9", "C-6: window_end_ns is not the end of the input recording")
    compared = {c["signal"]: c["reference_compared"] for c in result["checks"]}
    for signal, wanted in criteria["signals"].items():
        if wanted["require_samples"] and compared.get(signal) == 0:
            errors.add("CR-9", "C-8 (a): %s requires samples and none of the reference was compared" % signal)
    if compared and not any(compared.values()):
        errors.add("CR-9", "C-8 (b): no sample of the reference was compared")
    for check in result["checks"]:
        with_a_value = any(check[side + "_judged"] > check[side + "_malformed"] for side in SIDES)
        if with_a_value and check["reference_compared"] == 0 and check["candidate_compared"] == 0:
            errors.add("CR-9", "C-8 (c): %s has samples with a value and none was compared" % check["signal"])


# ---- One file of any of the three formats.

CHECKERS = dict(zip(FORMATS, (validate_input_recording, validate_output_capture, validate_comparison_result)))


def detect(path):
    """The format a file says it has, or None."""
    data = pathlib.Path(path).read_bytes()
    for text in (data.split(b"\n", 1)[0], data):
        try:
            obj = parse(text.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("format") in FORMATS:
            return obj["format"]
    return "comparison-result" if str(path).endswith(".json") else None


def validate_file(path, fmt=None):
    fmt = fmt or detect(path)
    if fmt is None:
        return ["UNKNOWN the file does not say which format it has; name it with --format"]
    return CHECKERS[fmt](path)


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    fmt = None
    if len(argv) >= 2 and argv[0] == "--format":
        fmt, argv = argv[1], argv[2:]
    if not argv or (fmt is not None and fmt not in FORMATS) or any(a.startswith("--") for a in argv):
        sys.stderr.write(__doc__)
        return 2
    status = 0
    for path in argv:
        try:
            errors = validate_file(path, fmt)
        except OSError as error:
            errors = ["UNREADABLE %s" % error]
        print("%-8s %s" % ("invalid" if errors else "valid", path))
        for error in errors:
            print("         %s" % error)
        status = status or (1 if errors else 0)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
