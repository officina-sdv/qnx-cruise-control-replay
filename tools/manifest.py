#!/usr/bin/env python3
"""Write and check the manifest of a set of recording and capture files.

    python3 manifest.py make MANIFEST.json FILE...
    python3 manifest.py check MANIFEST.json

make lists each file with its SHA-256 checksum and its size. For an input recording or an
output capture of the interfaces, version 1, it adds whether the file is valid, the run,
live or replay, the revisions and settings or the build and target, and whether the
recording a capture rests on is in the same manifest. A file named .jsonl that is neither
of the two is listed as invalid: a cut or empty recording must not pass as some other file.
The files must be in the folder of the manifest; a manifest is never written over.
Status 0, or 1 when a file is invalid.

check reads the files beside the manifest again. It compares checksum and size, describes
each file again and compares everything else the manifest states about it, and names the
files beside the manifest that it does not list. Status 0 when every file is "ok" and none
is unlisted, 1 otherwise.

Status 2: nothing was written or checked (wrong command line, a file that is not there,
a manifest that cannot be read or lists nothing).
"""
import hashlib
import importlib.util
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


class Refused(Exception):
    pass


def load_validator():
    for folder in (HERE, HERE.parent / "interfaces" / "public" / "tools"):
        path = folder / "validate.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("validate", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise Refused("validate.py is neither beside this program nor in the tools folder of the formats")


def first_object(data):
    """The first line of the file as a JSON object, or None."""
    try:
        value = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def describe(path, data, validate):
    entry = {"name": path.name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    header = first_object(data)
    kind = header.get("format") if header else None
    if kind not in ("input-recording", "output-capture"):
        if path.suffix == ".jsonl":  # the name of a recording or a capture
            entry.update(valid=False, faults=["the first line is not the header of an input recording or an output capture"])
        return entry
    check = validate.validate_input_recording if kind == "input-recording" else validate.validate_output_capture
    try:
        faults = list(check(path))
    except RecursionError:
        faults = ["the file is nested too deeply to be read"]
    entry.update(format=kind, valid=not faults)
    if faults:
        entry["faults"] = faults[:10] + (["and %d more" % (len(faults) - 10)] if len(faults) > 10 else [])
        return entry
    end = json.loads(data.decode("utf-8").split("\n")[-2])
    for member in ("run_id", "started_utc", "synthetic"):
        entry[member] = header[member]
    if kind == "input-recording":
        for member in ("revisions", "settings", "signal_loss"):
            entry[member] = header[member]
    else:
        for member in ("role", "source", "started_before_zero_ns", "build", "configuration", "target"):
            entry[member] = header[member]
        entry["input_recording_sha256"] = header["input_recording"]["sha256"]
        if "replay" in end:
            entry["replay"] = end["replay"]
    entry.update(end_ns=end["end_ns"], counts=end["counts"])
    return entry


def make(out, files):
    out = pathlib.Path(out)
    if not files:
        raise Refused("no file was named")
    if out.exists():
        raise Refused("%s is there already, and a manifest is never written over" % out)
    validate = load_validator()
    entries = []
    for name in files:
        path = pathlib.Path(name)
        if path.resolve().parent != out.resolve().parent:
            raise Refused("%s is not in the folder of the manifest" % path)
        try:
            data = path.read_bytes()
        except OSError as error:
            raise Refused("%s cannot be read: %s" % (path, error))
        entries.append(describe(path, data, validate))
    recordings = {e["sha256"] for e in entries if e.get("format") == "input-recording"}
    for entry in entries:
        if "input_recording_sha256" in entry:
            entry["input_recording_in_this_manifest"] = entry["input_recording_sha256"] in recordings
    text = json.dumps({"manifest": 1, "files": entries}, indent=1) + "\n"
    try:
        with open(out, "x", encoding="utf-8") as stream:
            stream.write(text)
    except OSError as error:
        raise Refused("the manifest cannot be written: %s" % error)
    for entry in entries:
        print("%s  %10d  %-9s %s" % (entry["sha256"], entry["bytes"],
                                     {True: "valid", False: "INVALID", None: "other"}[entry.get("valid")], entry["name"]))
    return 1 if any(entry.get("valid") is False for entry in entries) else 0


def check(manifest):
    manifest = pathlib.Path(manifest)
    try:
        listed = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        names = [stated["name"] for stated in listed]
        if not all(isinstance(stated, dict) and "sha256" in stated and "bytes" in stated for stated in listed):
            raise KeyError("sha256 or bytes")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        raise Refused("%s cannot be read as a manifest: %r" % (manifest, error))
    if not names:
        raise Refused("the manifest lists no file")
    if any(not isinstance(name, str) or pathlib.PurePath(name).name != name or name in ("", ".", "..") for name in names):
        raise Refused("the manifest names a file that is not beside it")
    if len(set(names)) != len(names):
        raise Refused("the manifest lists a file twice")
    validate = load_validator()
    found = []
    for name in names:
        path = manifest.parent / name
        try:
            found.append(describe(path, path.read_bytes(), validate))
        except OSError:
            found.append(None)
    recordings = {entry["sha256"] for entry in found if entry and entry.get("format") == "input-recording"}
    different = 0
    for stated, entry in zip(listed, found):
        members = []
        if entry is None:
            verdict = "MISSING"
        elif (entry["sha256"], entry["bytes"]) != (stated["sha256"], stated["bytes"]):
            verdict = "DIFFERENT"
        else:
            if "input_recording_sha256" in entry:
                entry["input_recording_in_this_manifest"] = entry["input_recording_sha256"] in recordings
            members = sorted(m for m in set(stated) | set(entry) if m not in stated or m not in entry or stated[m] != entry[m])
            verdict = "STATED OTHERWISE" if members else "ok"
        different += verdict != "ok"
        print("%-9s %s%s" % (verdict, stated["name"], ": " + ", ".join(members) if members else ""))
    unlisted = sorted(path.name for path in manifest.parent.iterdir()
                      if path.is_file() and path.name not in names and path.name != manifest.name)
    for name in unlisted:
        print("NOT LISTED %s" % name)
    return 1 if different or unlisted else 0


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    try:
        if len(argv) >= 2 and argv[0] == "make":
            return make(argv[1], argv[2:])
        if len(argv) == 2 and argv[0] == "check":
            return check(argv[1])
        sys.stderr.write(__doc__)
    except Refused as error:
        sys.stderr.write("refused: %s\n" % error)
    except Exception as error:  # an error of this program is not a result
        sys.stderr.write("refused: unexpected error: %r\n" % (error,))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
