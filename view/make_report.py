#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Show one triggered run as one page: where the drive came from, each target with the
verdict of each replay, and what did not run.

    python3 make_report.py PAGE.html [--summary SUMMARY.md] [--drive DRIVE_FOLDER]
                                     --target FOLDER [--target FOLDER ...]
                                     [--expected qemu,rpi5] [--recording RECORDING.jsonl ...]
                                     [--run-url URL] [--commit SHA]

A target folder is what a target stage of the run kept: NAME-output-capture.jsonl,
result-NAME.json, NAME-steps.log, pages/NAME.html, build-manifest.txt and target.json
({"target": "qemu" or "rpi5", "system": "the line the system printed"}). A folder without
target.json is taken as the target qemu. The drive folder holds drive.json
({"source": "live" or "recorded", ...}) and one folder for each drive with its
input-recording.jsonl. Without a drive folder the drive is the recordings of the
repository; --recording names each of them, so that a drive without any file is seen.

The report shows; it judges nothing. Every verdict is the one in a comparison result
file. The only thing it works out is the line for the whole run:

    PASS        every expected target ran and every result is pass
    FAIL        a result is fail
    INVALID     no result is fail, and a result is invalid
    INCOMPLETE  an expected target did not run, or a result is missing, is not valid or
                does not belong to the files beside it; never shown as a pass

Ends with status 0 for PASS, 1 for FAIL, 2 for INVALID and 3 for INCOMPLETE. Status 3
also when nothing was written (wrong command line, a folder that cannot be read). A page
or a summary is never written over.
"""
import argparse
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_view as view   # noqa: E402  the look of the result page, its helpers and its reading of files

esc = view.esc
TARGETS = {"qemu": ("QNX 8.0 in QEMU", "QEMU"), "rpi5": ("QNX 8.0 on the Raspberry Pi 5", "The Raspberry Pi 5")}
OUTPUTS = ("target_speed", "acceleration_request", "cancel")
SIGNS = {"pass": "✓", "fail": "✕", "invalid": "!", "incomplete": "…"}
STATUS = {"pass": 0, "fail": 1, "invalid": 2, "incomplete": 3}
MEANING = {
    "pass": "Every expected target ran, and every comparison result of the run is pass.",
    "fail": "At least one comparison result of the run is fail.",
    "invalid": "No comparison result is fail, but for at least one the comparator could not judge. "
               "This is not a pass and not a fail.",
    "incomplete": "Something that was expected is not there, so the run is not shown as a pass."}
MOST_REASONS = 6     # sentences under the line for the whole run
MOST_RULE = 400      # characters of a broken rule that a table cell shows

STYLE = view.STYLE + """
.status-sign.small { width: 20px; height: 20px; line-height: 20px; border-radius: 10px; font-size: 13px; margin-right: 6px; }
.verdict-box .why { margin: 8px 0 0; padding-left: 20px; overflow-wrap: anywhere; } .verdict-box .why li { margin: 2px 0; }
.drive-box { border: 1px solid var(--ring); border-left: 8px solid var(--base); border-radius: 6px; padding: 12px 20px; margin: 0 0 12px; }
.drive-box .word { text-transform: uppercase; letter-spacing: 0.02em; font-weight: 700; }
.drive-box p { margin: 4px 0; }
.results td { white-space: nowrap; } .results td.reason { white-space: normal; min-width: 180px; overflow-wrap: anywhere; }
.results { width: 100%; } .results th, .results td { padding-right: 14px; }
.results td.state { font-weight: 600; }
.absent { border: 1px dashed var(--base); border-radius: 6px; background: var(--raised); color: var(--ink-2); padding: 12px 20px; }
.absent p { margin: 4px 0; } .absent .state { font-size: 18px; font-weight: 700; }
section.did-not-run h2 { color: var(--ink-2); }
.limits { padding-left: 20px; } .limits li { margin: 6px 0; }
@media (max-width: 560px) { .drive-box, .absent { padding: 10px 14px; } .drive-box { border-left-width: 6px; }
  .members th, .members td { display: block; width: auto; min-width: 0; } .members th { border-bottom: 0; padding-bottom: 0; }
  caption { max-width: calc(100vw - 32px); } }
@media print { .drive-box, .absent { break-inside: avoid; -webkit-print-color-adjust: exact; print-color-adjust: exact; } }
"""


class NoReport(Exception):
    """Nothing can be shown: a folder or a file of the run cannot be read, or says what it must not."""


class Row:
    """One replay of one target, as its files say."""

    def __init__(self, name):
        self.name = name
        self.drive = None        # run_id of the input recording
        self.recording = None    # its checksum
        self.state = None        # pass, fail, invalid: the verdict of the result file; else why there is none
        self.said = None         # the cell of the verdict column
        self.counts = None       # outputs captured, from the end record of the capture
        self.reason = ""
        self.page = None         # relative link to the page of the replay
        self.same_source = None
        self.shift_ns = None     # largest time shift the criteria of the result allow
        self.synthetic = False   # the result or the capture is marked as made up

    @property
    def judged(self):
        return self.state in ("pass", "fail", "invalid")


def cut(text):
    return text if len(text) <= MOST_RULE else text[:MOST_RULE] + " …"


def read_drive(validator, folder, recordings):
    """What the run says about its drive: {"source", "words", "facts", "drives": [(run id, checksum)], "problems"}."""
    drive = {"source": "recorded", "facts": [], "drives": [], "problems": [], "given": folder is not None}
    files = [pathlib.Path(path) for path in recordings]
    if folder is not None:
        folder = pathlib.Path(folder)
        if not folder.is_dir():
            raise NoReport("the drive folder %s is not a folder that can be read" % folder)
        said = None
        try:
            said = json.loads((folder / "drive.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if not isinstance(said, dict) or said.get("source") not in ("live", "recorded"):
            drive["source"] = "unknown"
            drive["problems"].append("Where the drive came from is not known: the drive folder has no drive.json that says "
                                     "live or recorded.")
        else:
            drive["source"] = said["source"]
            drive["facts"] = [(member, str(said[member])) for member in ("started_utc", "simulator", "machine")
                              if isinstance(said.get(member), (str, int, float)) and str(said[member]).strip()]
        try:
            files += sorted(folder.glob("*/input-recording.jsonl"))
        except OSError as error:
            raise NoReport("the drive folder cannot be read: %s" % error)
    for path in files:
        try:
            given = view.Given(validator, path, "input-recording", "input recording %s" % path.parent.name)
        except view.NoPage as error:
            raise NoReport(str(error))
        if given.valid:
            drive["drives"].append((given.header["run_id"], given.sha256))
        else:
            drive["problems"].append("The input recording in %s is not valid: %s" % (path.parent.name, cut(given.errors[0])))
    return drive


def read_target(validator, folder, page_folder):
    """One target folder: {"target", "system", "system_from", "rows", "build", "build_from", "ran"}."""
    folder = pathlib.Path(folder)
    try:
        if not folder.is_dir():
            raise NoReport("the target folder %s is not a folder that can be read" % folder)
        names = sorted(entry.name for entry in folder.iterdir() if entry.is_file())
    except OSError as error:
        raise NoReport("the target folder %s cannot be read: %s" % (folder, error))
    target = {"target": "qemu", "system": None, "system_from": None, "rows": [], "build": None, "build_from": None}
    if "target.json" in names:
        try:
            said = json.loads((folder / "target.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise NoReport("target.json in %s cannot be read: %s" % (folder, error))
        if not isinstance(said, dict) or said.get("target") not in TARGETS or not isinstance(said.get("system"), str):
            raise NoReport('target.json in %s must be {"target": "qemu" or "rpi5", "system": "<line>"}' % folder)
        target["target"] = said["target"]
        if said["system"].strip():
            target["system"], target["system_from"] = said["system"].strip(), "target.json"
    runs = set()
    for name in names:
        for pattern in (r"result-(.+)\.json$", r"(.+)-output-capture\.jsonl$", r"(.+)-steps\.log$"):
            found = re.match(pattern, name)
            if found:
                runs.add(found.group(1))
    for name in sorted(runs):
        row = Row(name)
        capture = result = None
        try:
            if name + "-output-capture.jsonl" in names:
                capture = view.Given(validator, folder / (name + "-output-capture.jsonl"), "output-capture", "capture of " + name)
            if "result-%s.json" % name in names:
                result = view.Given(validator, folder / ("result-%s.json" % name), "comparison-result", "result of " + name)
        except view.NoPage as error:
            raise NoReport(str(error))
        if capture is not None and capture.valid:
            header = capture.header
            row.counts = capture.end["counts"]
            row.synthetic = header["synthetic"]
            row.drive, row.recording = header["input_recording"]["run_id"], header["input_recording"]["sha256"]
            if target["build"] is None:
                target["build"], target["build_from"] = header["build"], "the header of the capture %s" % name
            if target["system"] is None:
                target["system"], target["system_from"] = header["target"]["os_version"], "the header of the capture %s" % name
        if result is None:
            row.state, row.said = "no result", "no result"
            row.reason = "No result file of this replay is among the files of the target." if capture is not None else \
                "Only the log of the steps of this replay is among the files of the target."
        elif not result.valid:
            row.state, row.said = "not valid", "result file not valid"
            row.reason = cut(result.errors[0]) + (" (and %d more)" % (len(result.errors) - 1) if len(result.errors) > 1 else "")
        else:
            outcome = result.objs
            if outcome["input_recording"]:
                row.drive, row.recording = outcome["input_recording"]["run_id"], outcome["input_recording"]["sha256"]
            row.same_source = outcome["same_source"]
            row.synthetic = row.synthetic or outcome["synthetic"]
            criteria = outcome["criteria"]
            if criteria is not None and validator.CRITERIA(criteria):
                row.shift_ns = max(wanted["max_time_shift_ns"] for wanted in criteria["signals"].values())
            if capture is not None and outcome["candidate"]["sha256"] != capture.sha256:
                row.state, row.said = "mismatch", "result of another capture"
                row.reason = "The result names the candidate capture %s, and the capture beside it is %s." % (
                    outcome["candidate"]["sha256"], capture.sha256)
            else:
                row.state = row.said = outcome["verdict"]
                if outcome["verdict"] != "pass" and outcome["reasons"]:
                    row.reason = outcome["reasons"][0]
        if capture is None:
            row.counts = "no capture"
        elif not capture.valid:
            row.counts = "capture not valid"
        page = folder / "pages" / (name + ".html")
        if page.is_file():
            row.page = pathlib.PurePath(os.path.relpath(str(page.resolve()), str(page_folder))).as_posix()
        target["rows"].append(row)
    if target["build"] is None and "build-manifest.txt" in names:
        target["build"], target["build_from"] = manifest_build(folder / "build-manifest.txt"), "build-manifest.txt"
    target["ran"] = bool(target["rows"])
    return target


def manifest_build(path):
    """What build-manifest.txt says, in the form of the build of a capture header. Only what its lines hold."""
    build = {"source_revision": None, "patches": [], "binaries": []}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        words = line.split()
        if len(words) == 3 and words[0] == "source":
            build["source_revision"] = words[2]
        elif len(words) == 2 and words[0] == "patch":
            build["patches"].append(words[1])
        elif len(words) == 2 and re.fullmatch(r"[0-9a-f]{64}", words[0]):
            build["binaries"].append({"name": words[1].lstrip("*").rsplit("/", 1)[-1], "sha256": words[0]})
    return build if build["source_revision"] or build["binaries"] else None


def gather(drive_folder, target_folders, expected, recordings, page_folder):
    """Everything the page says: the drive, the targets in the order shown, the line for the whole run and why."""
    validator = view.load_validator()
    drive = read_drive(validator, drive_folder, recordings)
    targets = {}
    for folder in target_folders:
        target = read_target(validator, folder, page_folder)
        if target["target"] in targets:
            raise NoReport("two folders are of the target %s; give one folder for each target" % target["target"])
        targets[target["target"]] = target
    if expected is None:
        expected = [name for name in TARGETS if name in targets]
    shown, fails, invalids, gaps = [], [], [], list(drive["problems"])
    wanted = dict((checksum, run) for run, checksum in drive["drives"])
    for name in TARGETS:
        target = targets.get(name)
        short = TARGETS[name][1]
        if target is None or not target["ran"]:
            if name in expected or target is not None:
                why = "no files of this target were given" if target is None else \
                    "the folder of this target holds no capture, no result and no log of a replay"
                shown.append({"target": name, "ran": False, "why": why, "expected": name in expected})
                if name in expected:
                    gaps.append("%s did not run." % short)
            continue
        there = set(row.recording for row in target["rows"] if row.judged)
        for checksum, run in wanted.items():
            if checksum not in there and not any(row.recording == checksum for row in target["rows"]):
                row = Row(None)
                row.drive, row.recording, row.state, row.said, row.counts = run, checksum, "no result", "no result", "no capture"
                row.reason = "No file of a replay of this drive is among the files of the target."
                target["rows"].append(row)
        for row in target["rows"]:
            what = "%s in %s" % (row.drive or row.name, short if short == "QEMU" else "the Raspberry Pi 5")
            if row.judged and wanted and row.recording not in wanted:
                row.state, row.said = "other drive", "%s, of another drive" % row.said
                row.reason = "The result rests on the recording %s, which is not a drive of this run." % row.recording
            if row.state == "fail":
                fails.append("The result of %s is fail." % what)
            elif row.state == "invalid":
                invalids.append("The result of %s is invalid: the comparator could not judge." % what)
            elif row.state == "no result":
                gaps.append("There is no result of %s." % what)
            elif row.state == "not valid":
                gaps.append("The result file of %s is not valid." % what)
            elif row.state == "mismatch":
                gaps.append("The result of %s is about another capture than the one beside it." % what)
            elif row.state == "other drive":
                gaps.append("The result of %s rests on a recording that is not a drive of this run." % what)
        target["expected"] = name in expected
        shown.append(target)
    overall = "fail" if fails else "invalid" if invalids else "incomplete" if gaps else "pass"
    if overall == "pass" and not any(target["ran"] for target in shown):
        overall, gaps = "incomplete", ["No target ran."]
    ran = [target for target in shown if target["ran"]]
    count = sum(len(target["rows"]) for target in ran)
    why = fails + invalids + gaps or ["Every expected target ran (%s), and %s pass." % (
        view.joined([TARGETS[target["target"]][0] for target in ran]),
        "the one result is" if count == 1 else "all %d results are" % count)]
    return {"drive": drive, "targets": shown, "overall": overall, "why": why}


def source_words(drive):
    """(the word, the sentence) for where the drive came from. Never both, never neither."""
    if drive["source"] == "live":
        facts = dict(drive["facts"])
        when = " It started at %s." % facts["started_utc"] if "started_utc" in facts else " When it started is not said."
        where = " Simulator: %s." % facts["simulator"] if "simulator" in facts else " The simulator is not named."
        machine = " Machine: %s." % facts["machine"] if "machine" in facts else ""
        return "live", "The simulation ran in this run and the drive was recorded from it, before the replays.%s%s%s" % (
            when, where, machine)
    if drive["source"] == "recorded":
        return "recorded", "No simulation ran in this run. The drive is the recordings committed in the repository%s." % (
            ", as the drive folder of the run says" if drive["given"] else "")
    return "not known", "The drive folder of the run has no drive.json that says live or recorded, so this page cannot say " \
                        "whether a simulation ran in this run."


def limits(report):
    """What the run does not show. Nothing here is a finding; it is the boundary of what was done."""
    rows = [row for target in report["targets"] if target["ran"] for row in target["rows"]]
    live = report["drive"]["source"] == "live"
    said = ["Not a closed loop. %s during a replay, and the QNX component drives nothing: the recording does not "
            "react to what the component asks for." % ("The simulator ran before the replays, not"
                                                       if live else "The simulator does not run")]
    ran = [target["target"] for target in report["targets"] if target["ran"]]
    if "qemu" in ran:
        said.append("QEMU is an emulator, not a board. " + (
            "What is said about the board is in the section of the Raspberry Pi 5 only." if "rpi5" in ran
            else "In this run the component did not run on hardware."))
    shifts = [row.shift_ns for row in rows if row.shift_ns is not None]
    said.append("Not a timing proof. The limits of the comparison are tens of milliseconds%s, as wide as the Linux build "
                "differs from itself between two replays; they are listed on the page of each replay." % (
                    " (here up to %s ms between two matching values)" % view.number(max(shifts) / 1e6) if shifts else ""))
    if any(row.same_source is False for row in rows):
        said.append("Not the same build on both sides. A result that says same_source: false compared two builds that do "
                    "not have the same source revision and patches; the page of the replay names both.")
    if not live:
        said.append("Not a new drive. The recordings and the Linux reference captures were made earlier and are given.")
    said.append("Not a safety argument for the component or for QNX.")
    return said


def state_cell(row):
    sign = SIGNS.get(row.state, "?")
    kind = row.state if row.state in SIGNS else "none"
    return '<td class="state" data-state="%s"><span class="status-sign small %s" aria-hidden="true">%s</span>%s</td>' % (
        esc(row.state, quote=True), kind, sign, esc(row.said))


def target_section(target):
    name = target["target"]
    title = TARGETS[name][0]
    if not target["ran"]:
        return ('<section id="%s" class="did-not-run" data-target="%s" data-ran="false" aria-labelledby="%s-title">'
                '<h2 id="%s-title">%s</h2><div class="absent"><p class="state"><span aria-hidden="true">– </span>Did not run</p>'
                "<p>Reason: %s. %s</p></div></section>" % (
                    name, name, name, name, esc(title), esc(target["why"]),
                    "This target was expected, so the run is not complete." if target["expected"]
                    else "This target was not expected in this run."))
    out = ['<section id="%s" data-target="%s" data-ran="true" aria-labelledby="%s-title"><h2 id="%s-title">%s</h2>' % (
        name, name, name, name, esc(title))]
    build = target["build"]
    pairs = [("system", target["system"] or "not said in the files of this target")]
    if build:
        pairs += [("component_source_revision", build.get("source_revision")),
                  ("patches", ", ".join(build.get("patches") or []) or None), ("toolchain", build.get("toolchain")),
                  ("programs_as_built", dict((one["name"], one["sha256"]) for one in build.get("binaries", [])) or None)]
    origin = [text for text in (target["system_from"], target["build_from"]) if text]
    caption = "What ran, from %s" % view.joined(list(dict.fromkeys(origin))) if origin else "What ran"
    out.append(view.identity(caption, view.rows(pairs, "target")))
    if not build:
        out.append('<p class="note">The files of this target do not name the build: no valid capture and no build-manifest.txt.</p>')
    body = []
    for row in target["rows"]:
        counts = row.counts if isinstance(row.counts, dict) else None
        cells = "".join('<td class="num">%d</td>' % counts[signal] for signal in OUTPUTS) if counts else \
            '<td colspan="3">%s</td>' % esc(row.counts)
        link = '<a href="%s" aria-label="%s">open page</a>' % (
            esc(row.page, quote=True), esc("Page of the replay %s" % row.name, quote=True)) if row.page else "no page"
        body.append('<tr%s><td>%s%s</td>%s%s<td class="reason">%s</td><td>%s</td></tr>' % (
            view.attrs(data_replay=row.name or "", data_state=row.state), esc(row.drive or "not named"),
            '<br><span class="quiet">replay %s</span>' % esc(row.name) if row.name else "", state_cell(row), cells,
            view.marked(row.reason) if row.reason else "", link))
    out.append(view.tabled(
        "Replays into %s, each compared with the Linux reference" % title,
        (("Recorded drive", "the run_id of the input recording, and the name of the replay", False),
         ("Verdict", "the verdict of the comparison result file; this page computes none", False),
         ("Target speed", "values of target_speed captured, from the end record of the capture", True),
         ("Acceleration", "values of acceleration_request captured, from the end record of the capture", True),
         ("Cancel", "values of cancel captured, from the end record of the capture", True),
         ("First reason if not pass", "the first of the reasons in the result file, or why there is no verdict", False),
         ("Page", None, False)), "".join(body), "results"))
    out.append('<p class="quiet">The three number columns are the output values captured from the component during the replay: target speed, acceleration request and cancel.</p>'
               "</section>")
    return "".join(out)


def page(report, run_url=None, commit=None):
    """The page as a text."""
    overall, drive = report["overall"], report["drive"]
    word, sentence = source_words(drive)
    about = []
    if commit:
        about.append(("Commit", "<code>%s</code>" % esc(commit)))
    if run_url:
        about.append(("Run", '<a href="%s" rel="noopener">%s</a>' % (esc(run_url, quote=True), esc(run_url))))
    contents = [("overall", "The whole run"), ("drive", "Where the drive came from")] + [
        (target["target"], TARGETS[target["target"]][0]) for target in report["targets"]] + [("limits", "What this run does not show")]
    out = ["<!DOCTYPE html>\n", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<title>%s</title><style>" % esc(" · ".join(["Run report"] + ([commit[:12]] if commit else []))),
           STYLE, "</style></head>", '<body><div class="viz-root">',
           '<header class="page-head"><p class="eyebrow">Run report</p><h1>Report of one triggered run</h1>',
           '<p class="lead">This page gathers what one triggered run produced: a drive of a cruise control component is replayed '
           "into the same component built for QNX 8.0, and the outputs are compared with those of the Linux build. It repeats "
           "what the files of the run say; the only thing it works out itself is the line for the whole run.</p>",
           '<dl class="about">%s</dl>' % "".join("<div><dt>%s</dt><dd>%s</dd></div>" % pair for pair in about) if about else "",
           '<nav class="contents" aria-label="On this page"><ul>%s</ul></nav></header><main>' % "".join(
               '<li><a href="#%s">%s</a></li>' % (anchor, esc(text)) for anchor, text in contents)]
    why = report["why"][:MOST_REASONS]
    more = len(report["why"]) - len(why)
    out.append('<section id="overall" data-overall="%s" aria-labelledby="overall-title"><h2 id="overall-title">The whole run</h2>'
               '<div class="verdict-box %s"><p class="verdict"><span class="status-sign %s" aria-hidden="true">%s</span> '
               '<strong>Run: <span class="word">%s</span></strong></p><p class="meaning">%s</p><ul class="why">%s%s</ul></div>'
               '<p class="quiet">Rule: pass only when every expected target ran and every result is pass; fail when a result is '
               "fail; invalid when none is fail and one is invalid; incomplete when a target or a result is missing.</p></section>" % (
                   overall, overall, overall, SIGNS[overall], overall, esc(MEANING[overall]),
                   "".join("<li>%s</li>" % view.marked(text) for text in why),
                   "<li>And %d more, in the sections below.</li>" % more if more else ""))
    made_up = ["%s in %s" % (row.drive or row.name, TARGETS[target["target"]][0])
               for target in report["targets"] if target["ran"] for row in target["rows"] if row.synthetic]
    if made_up:
        out.append('<p class="banner synthetic">Synthetic data: made up, not a run (%s). A result marked so is not evidence about '
                   "a real run.</p>" % esc(view.joined(made_up)))
    out.append('<section id="drive" data-drive="%s" aria-labelledby="drive-title"><h2 id="drive-title">Where the drive came from</h2>'
               '<div class="drive-box"><p><span class="word">%s</span></p><p>%s</p></div>' % (
                   esc(drive["source"], quote=True), esc(word), esc(sentence)))
    if drive["drives"]:
        out.append('<p class="quiet">Drives of this run: %s.</p>' % esc(view.joined([run for run, _ in drive["drives"]])))
    for text in drive["problems"]:
        out.append('<p class="banner invalid-file">%s</p>' % view.marked(text))
    out.append("</section>")
    out += [target_section(target) for target in report["targets"]]
    out.append('<section id="limits" aria-labelledby="limits-title"><h2 id="limits-title">What this run does not show</h2>'
               '<ul class="limits">%s</ul></section>' % "".join("<li>%s</li>" % esc(text) for text in limits(report)))
    out.append('</main><footer class="page-foot"><p>One file, made by make_report.py from the files of the run. '
               "It loads nothing from outside.</p></footer></div></body></html>\n")
    return "".join(out)


def md(text):
    """A text as the cell of a Markdown table."""
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("\n", " ").replace("`", "'")


def summary(report, run_url=None, commit=None):
    """The same facts as GitHub-flavoured Markdown, for the summary of the run."""
    overall = report["overall"]
    word, sentence = source_words(report["drive"])
    out = ["## Run report: %s %s" % (SIGNS[overall], overall.upper()), ""]
    out += ["- %s" % md(text) for text in report["why"][:MOST_REASONS]]
    if len(report["why"]) > MOST_REASONS:
        out.append("- And %d more, in the table below." % (len(report["why"]) - MOST_REASONS))
    out += ["", "**Drive: %s.** %s" % (word, md(sentence)), ""]
    if any(row.synthetic for target in report["targets"] if target["ran"] for row in target["rows"]):
        out += ["**Synthetic data: made up, not a run.** A result marked so is not evidence about a real run.", ""]
    if commit or run_url:
        out += [" · ".join(([("Commit `%s`" % commit)] if commit else []) + (["[run](%s)" % run_url] if run_url else [])), ""]
    out += ["| Target | Recorded drive | Verdict | Outputs captured (target speed / acceleration request / cancel) | "
            "First reason if not pass |", "|---|---|---|---|---|"]
    for target in report["targets"]:
        title = TARGETS[target["target"]][0]
        if not target["ran"]:
            out.append("| %s | – | **did not run** | – | %s |" % (title, md(target["why"])))
            continue
        for row in target["rows"]:
            counts = " / ".join(str(row.counts[signal]) for signal in OUTPUTS) if isinstance(row.counts, dict) else row.counts
            out.append("| %s | %s | **%s** | %s | %s |" % (title, md(row.drive or row.name), md(row.said), md(counts), md(row.reason)))
    systems = ["%s: `%s`" % (TARGETS[target["target"]][1], md(target["system"]))
               for target in report["targets"] if target["ran"] and target["system"]]
    if systems:
        out += ["", "System lines. " + "; ".join(systems) + "."]
    out += ["", "What this run does not show:", ""] + ["- %s" % md(text) for text in limits(report)] + [""]
    return "\n".join(out)


class _WrongCommandLine(Exception):
    pass


class _Plain(argparse.HelpFormatter):
    """No colours. Python 3.14 asks the output streams whether they take colours, and they may be closed."""

    def _set_color(self, color, *more, **named):
        super()._set_color(False, *more, **named)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _WrongCommandLine(message)


def _write(path, data):
    """Writes a new file. Returns None, or what went wrong."""
    created = False
    try:
        with open(path, "xb") as out:
            created = True
            out.write(data)
    except OSError as error:
        left = ""
        if created:   # the file of this run only: an older one is never touched
            try:
                os.unlink(path)
            except OSError:
                left = "; a file that is not whole was left there"
        return "%s cannot be written: %s%s" % (path, error, left)
    return None


def _complain(text):
    """To the error stream, if there is one: the status says the same when the stream is closed."""
    try:
        sys.stderr.write(text)
    except Exception:
        pass


def main(argv):
    if argv and argv[0] in ("-h", "--help"):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    parser = _Parser(prog="make_report.py", add_help=False, allow_abbrev=False, formatter_class=_Plain)
    parser.add_argument("page")
    parser.add_argument("--summary")
    parser.add_argument("--drive")
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--recording", action="append", default=[])
    parser.add_argument("--expected")
    parser.add_argument("--run-url")
    parser.add_argument("--commit")
    try:
        args = parser.parse_args(argv)
        if args.page.startswith("-"):
            raise _WrongCommandLine("the first argument is the page to write")
        expected = None
        if args.expected is not None:
            expected = [name.strip() for name in args.expected.split(",") if name.strip()]
            unknown = [name for name in expected if name not in TARGETS]
            if unknown or not expected:
                raise _WrongCommandLine("--expected takes the targets %s, with commas between them" % " and ".join(TARGETS))
        if not args.target and not expected:
            raise _WrongCommandLine("give at least one --target folder, or the targets that were expected")
        if args.run_url is not None and not re.fullmatch(r"https?://[^\s<>\"'`\\]+", args.run_url):
            raise _WrongCommandLine("--run-url takes a link that starts with http:// or https://")
        if args.commit is not None and not re.fullmatch(r"[0-9a-f]{7,64}", args.commit):
            raise _WrongCommandLine("--commit takes a revision: 7 to 64 of the characters 0-9 and a-f")
    except _WrongCommandLine as error:
        _complain("%s\n%s" % (error, __doc__))
        return 3
    for path in (args.page, args.summary):
        if path is not None and os.path.lexists(path):
            _complain("nothing written: %s is there already, and a page is never written over\n" % path)
            return 3
    try:
        page_folder = pathlib.Path(args.page).resolve().parent
        report = gather(args.drive, args.target, expected, args.recording, page_folder)
        texts = [(args.page, page(report, args.run_url, args.commit))]
        if args.summary is not None:
            texts.append((args.summary, summary(report, args.run_url, args.commit)))
        # A text of a file can hold half of a character pair, which no file can hold: it becomes the replacement character.
        files = [(path, text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode("utf-8")) for path, text in texts]
    except (NoReport, view.NoPage) as error:
        _complain("nothing written: %s\n" % error)
        return 3
    except Exception as error:   # a fault of the report itself: it is said, and no page is left behind
        _complain("nothing written: the report failed on these files (%s: %s)\n" % (type(error).__name__, error))
        return 3
    done = []
    for path, data in files:
        wrong = _write(path, data)
        if wrong:
            for earlier in done:   # no half of a report is left behind
                try:
                    os.unlink(earlier)
                except OSError:
                    pass
            _complain("nothing written: %s\n" % wrong)
            return 3
        done.append(path)
    for path in done:
        print("written  %s" % path)
    print("drive    %s" % source_words(report["drive"])[0])
    for target in report["targets"]:
        print("target   %s: %s" % (target["target"], ", ".join(
            "%s %s" % (row.drive or row.name, row.said) for row in target["rows"]) if target["ran"] else "did not run"))
    print("overall  %s" % report["overall"].upper())
    for text in report["why"]:
        print("         %s" % text)
    return STATUS[report["overall"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
