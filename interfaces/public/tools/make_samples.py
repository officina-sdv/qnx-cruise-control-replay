#!/usr/bin/env python3
"""Write the sample files of the recording, capture and comparison formats.

The samples are hand-made examples. They are not results of a real run, and
their criteria are not proposed values. Run this script after changing it.

Usage: python3 tools/make_samples.py [-h | --help]

It rewrites every file in samples/ except README.md. With -h or --help it
prints this text and writes nothing.
"""
import hashlib
import json
import pathlib
import sys

if any(a in ("-h", "--help") for a in sys.argv[1:]):
    print(__doc__.strip())
    sys.exit(0)

SAMPLES = pathlib.Path(__file__).resolve().parent.parent / "samples"
MS = 1_000_000  # nanoseconds in a millisecond


def line(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"


def write(name, text):
    path = SAMPLES / name
    path.write_bytes(text.encode("utf-8"))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def samples(events):
    """events: (time in ms, signal, value). Returns sample lines and counts."""
    seq, out = {}, []
    for t_ms, signal, value in events:
        n = seq.get(signal, 0)
        seq[signal] = n + 1
        sample = {"type": "sample", "t_ns": t_ms * MS, "signal": signal, "seq": n, "value": value}
        if value is None:
            sample["raw"] = "nan"
        out.append(sample)
    return out, seq


# ---- Input recording: engage at 500 ms, +5 km/h at 1000 ms, speed lost from 2000 ms.
END_MS = 4000
input_events = []
for i, t in enumerate(range(0, END_MS, 250)):
    input_events.append((t, "sim_time", 100.0 + t / 1000))
    if t < 2000:
        speed = [50.0, 50.0, 50.0, 49.9, 49.8, 50.3, 51.0, 52.1][i]
        input_events.append((t, "vehicle_speed", speed))
    if t == 500:
        input_events.append((t, "cruise_engaged", True))
    if t == 1000:
        input_events.append((t, "speed_adjustment", 5.0))
    if t == 3500:
        input_events.append((t, "cruise_engaged", False))

input_header = {
    "type": "header", "format": "input-recording", "version": 1,
    "run_id": "example-simulation-run-1", "started_utc": "2026-12-05T00:00:00Z",
    "synthetic": True,
    "recorder": {"name": "make_samples.py", "version": "1"},
    "revisions": {"simulation": "example"},
    "settings": {},
    "initial_cruise_engaged": False,
    "signal_loss": [{"signal": "vehicle_speed", "from_ns": 2000 * MS, "to_ns": None}],
    "notes": "Hand-made example. Not a recording of a real run.",
}
input_samples, input_counts = samples(input_events)
input_counts = {s: input_counts.get(s, 0) for s in ("sim_time", "vehicle_speed", "speed_adjustment", "cruise_engaged")}
input_end = {"type": "end", "complete": True, "end_ns": END_MS * MS, "counts": input_counts}

input_sha = write("input-recording.valid.jsonl",
                  "".join(line(o) for o in [input_header, *input_samples, input_end]))

# Invalid: one vehicle_speed sample (seq 3) was removed from the file.
broken = [s for s in input_samples if not (s["signal"] == "vehicle_speed" and s["seq"] == 3)]
write("input-recording.invalid.jsonl",
      "".join(line(o) for o in [input_header, *broken, input_end]))

# ---- Output captures: outputs every 250 ms while engaged, cancel after the speed is lost.
ZERO = "0" * 64
# What a capture and a result say about the input recording they rest on.
NAMED = {"run_id": input_header["run_id"], "sha256": input_sha, "end_ns": END_MS * MS,
         "samples": len(input_samples), "synthetic": True}


def capture(role, source, run_id, target, shift_ms, accel_offset, started_before_zero_ms):
    events = []
    for t in range(550, 3100, 250):
        events.append((t + shift_ms, "target_speed", 50.0 if t < 1050 else 55.0))
        accel = {550: 0.0, 800: 0.02, 1050: 1.3, 1300: 1.2, 1550: 1.0}.get(t, 0.7)
        events.append((t + shift_ms, "acceleration_request", round(accel + accel_offset, 3)))
    events += [(3100 + shift_ms, "cancel", True), (3350 + shift_ms, "cancel", True),
               (3600 + shift_ms, "cancel", False)]
    body, counts = samples(events)
    header = {
        "type": "header", "format": "output-capture", "version": 1,
        "run_id": run_id, "started_utc": "2026-12-05T00:00:00Z", "synthetic": True,
        "role": role, "source": source,
        "input_recording": dict(NAMED),
        "started_before_zero_ns": started_before_zero_ms * MS,
        "capture_tool": {"name": "make_samples.py", "version": "1"},
        "build": {"component": "cruise-control", "source_revision": "example", "patches": [],
                  "toolchain": "example", "binaries": [{"name": "cruise-control", "sha256": ZERO}]},
        "configuration": {},
        "target": target,
        "notes": "Hand-made example. Not a capture of a real run.",
    }
    outputs = ("target_speed", "acceleration_request", "cancel")
    end = {"type": "end", "complete": True, "end_ns": END_MS * MS,
           "counts": {s: counts.get(s, 0) for s in outputs}, "before_zero": {s: 0 for s in outputs}}
    if source == "replay":
        end["replay"] = {"samples_published": len(input_samples), "max_lateness_ns": 400_000}
    return header, body, end


LINUX = {"os": "linux", "os_version": "example", "arch": "x86_64", "kind": "host", "machine": "example computer"}
QNX = {"os": "qnx", "os_version": "8.0", "arch": "aarch64", "kind": "board", "machine": "example board"}

ref = capture("reference", "live", input_header["run_id"], LINUX, 0, 0.0, 30_000)
cand = capture("candidate", "replay", "example-target-run-1", QNX, 20, 0.03, 2_000)
ref_sha = write("output-capture.reference.valid.jsonl", "".join(line(o) for o in [ref[0], *ref[1], ref[2]]))
cand_sha = write("output-capture.candidate.valid.jsonl", "".join(line(o) for o in [cand[0], *cand[1], cand[2]]))

# Invalid: the file was cut after the tenth sample, so it has no end record.
write("output-capture.invalid.jsonl", "".join(line(o) for o in [cand[0], *cand[1][:10]]))

# ---- Comparison results.
criteria = {
    "signals": {
        "target_speed": {"max_time_shift_ns": 100 * MS, "max_abs_difference": 0.5, "require_samples": True},
        "acceleration_request": {"max_time_shift_ns": 100 * MS, "max_abs_difference": 0.1, "require_samples": True},
        "cancel": {"max_time_shift_ns": 100 * MS, "require_samples": True},
    },
    "max_replay_lateness_ns": 1 * MS,
}


def in_result(sha, header, end):
    entry = {"sha256": sha, "valid": True}
    for key in ("run_id", "role", "source", "synthetic", "started_before_zero_ns", "build", "configuration", "target"):
        entry[key] = header[key]
    entry["end_ns"] = end["end_ns"]
    if "replay" in end:
        entry["replay"] = end["replay"]
    return entry


def check(signal):
    # With these criteria every sample lies between S and W - S, so every sample needs a counterpart.
    # No sample is after W and none is malformed, so judged and compared equal the counts of the captures.
    n_ref, n_cand = ref[2]["counts"][signal], cand[2]["counts"][signal]
    return {"signal": signal, "reference_judged": n_ref, "candidate_judged": n_cand,
            "reference_malformed": 0, "candidate_malformed": 0,
            "reference_compared": n_ref, "candidate_compared": n_cand,
            "reference_unmatched": 0, "candidate_unmatched": 0, "first_unmatched_ns": None, "met": True}


result = {
    "format": "comparison-result", "version": 1,
    "result_id": "example-comparison-1", "created_utc": "2026-12-05T00:00:00Z",
    "comparator": {"name": "make_samples.py", "version": "1"},
    "synthetic": True,
    "input_recording": dict(NAMED, verified=True, revisions=input_header["revisions"]),
    "reference": in_result(ref_sha, ref[0], ref[2]),
    "candidate": in_result(cand_sha, cand[0], cand[2]),
    "same_source": True,
    "same_configuration": True,
    "criteria": criteria,
    "window_end_ns": END_MS * MS,
    "checks": [check("target_speed"), check("acceleration_request"), check("cancel")],
    "verdict": "pass",
    "reasons": [],
}
write("comparison-result.valid.json", json.dumps(result, indent=2, ensure_ascii=False) + "\n")

# Invalid: the verdict says pass although the cancel check is not met.
bad = json.loads(json.dumps(result))
bad["result_id"] = "example-comparison-2"
bad["checks"][2].update({"reference_unmatched": 1, "first_unmatched_ns": 3100 * MS, "met": False})
write("comparison-result.invalid.json", json.dumps(bad, indent=2, ensure_ascii=False) + "\n")

print("wrote", ", ".join(sorted(p.name for p in SAMPLES.iterdir() if p.name != "README.md")))
