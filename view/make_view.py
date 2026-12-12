#!/usr/bin/env python3
"""Show a run as one page: the inputs and the outputs over time, a declared interruption
of a signal, the verdict of the comparison, and who ran what.

    python3 make_view.py PAGE.html [--recording RECORDING.jsonl] [--reference CAPTURE.jsonl]
                                   [--candidate CAPTURE.jsonl] [--result RESULT.json]

At least one file is given. The files are version 1 of the formats of INTERFACES.md: an
input recording (section 3), output captures (section 4) and a comparison result
(section 6). The page is one HTML file that needs nothing from outside.

The view shows; it judges nothing. The verdict is the one in the comparison result.
A file that breaks a rule of its format is named with the rule and is not drawn; a
result file that breaks a rule gives "No verdict". Files that do not belong together
(a capture of another recording, a result about another file, a capture given in the
wrong place) are named on the page.

Ends with status 0 when the page was written from valid files that belong together,
1 when the page was written and names an invalid file, a mismatch or a result without
a verdict, and 2 when nothing was written, also when the view itself fails. A page is
never written over.
"""
import argparse
import hashlib
import html
import importlib.util
import json
import math
import os
import pathlib
import re
import statistics
import sys

HERE = pathlib.Path(__file__).resolve().parent
WIDTH = 960.0
PLOT_LEFT = 64.0
PLOT_WIDTH = 716.0
LABEL_X = PLOT_LEFT + PLOT_WIDTH + 12.0
TOP, BOTTOM = 10.0, 22.0
ROW = 34.0
ORIGINS = ("recording", "reference", "candidate")
COLOUR = {"recording": "s1", "reference": "s2", "candidate": "s3"}
NAMES = {"vehicle_speed": "vehicle speed", "sim_time": "simulation clock", "target_speed": "target speed",
         "acceleration_request": "acceleration request", "cancel": "cancel", "speed_adjustment": "speed adjustment",
         "cruise_engaged": "cruise engaged"}
SIGNS = {"pass": "✓", "fail": "✕", "invalid": "!"}
MEANING = {   # what a verdict means, in one sentence; the rules are in section 5.3 of INTERFACES.md
    "pass": "Every output value that needed a counterpart in the other capture has one, within the limits shown below.",
    "fail": "At least one output value has no counterpart in the other capture within the limits shown below.",
    "invalid": "The comparator could not judge these files, for example because data is missing, cut or late. "
               "This is not a pass and not a fail."}
HASH = re.compile(r"\b(?=[0-9]*[a-f])[0-9a-f]{12,64}\b")   # a checksum or a revision, whole or shortened
esc = html.escape


class NoPage(Exception):
    """Nothing can be shown: a file cannot be read, or the validator of the formats is not there."""


def load_validator():
    """The validator of the formats, by its path: beside this file or in the tools folder of the formats."""
    for folder in (HERE, HERE.parent / "interfaces" / "public" / "tools"):
        path = folder / "validate.py"
        if path.is_file():
            try:
                spec = importlib.util.spec_from_file_location("view_validator", str(path))
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception as error:  # a file with that name that is not the validator
                raise NoPage("the validator %s cannot be loaded: %r" % (path, error))
            if not all(hasattr(module, name) for name in ("validate_file", "parse", "FORMATS", "CRITERIA")):
                raise NoPage("%s is not the validator of the formats" % path)
            return module
    raise NoPage("the validator of the formats (validate.py) is not beside this file or in the tools folder")


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def x_of(t_ns, window_ns):
    """Where a time sits across the page. Every panel uses it."""
    return PLOT_LEFT + (t_ns / window_ns if window_ns else 0.0) * PLOT_WIDTH


class Given:
    """One file that was given: its bytes, its checksum, whether it keeps the rules, and its content if it does."""

    def __init__(self, validator, path, fmt, what):
        self.what = what
        try:
            self.data = pathlib.Path(path).read_bytes()
            try:
                self.errors = list(validator.validate_file(str(path), fmt))
            except RecursionError:
                self.errors = ["the file is nested too deeply to be read"]
            again = pathlib.Path(path).read_bytes()
        except OSError as error:
            raise NoPage("the %s cannot be read: %s" % (what, error))
        if again != self.data:
            raise NoPage("the %s changed while it was read" % what)
        self.sha256 = checksum(self.data)
        self.valid = not self.errors
        self.objs = None
        if self.valid:
            text = self.data.decode("utf-8")
            self.objs = validator.parse(text) if fmt == "comparison-result" else \
                [validator.parse(line) for line in text.split("\n")[:-1]]   # a line ends at a line feed and nowhere else

    @property
    def header(self):
        return self.objs[0]

    @property
    def end(self):
        return self.objs[-1]

    def samples(self, signal):
        return [o for o in self.objs[1:-1] if o["signal"] == signal]


def seconds(t_ns):
    return "%.3f s" % (t_ns / 1e9)


def number(value):
    """A number in full: the shortest text that gives the same number back."""
    if isinstance(value, float):
        text = repr(value)
        return text[:-2] if text.endswith(".0") else text
    return str(value)


def step_for(rough):
    """The smallest of 1, 2, 5 or 10 times a power of ten that is not below rough. rough is above 0."""
    power = 10.0 ** math.floor(math.log10(rough))
    for times in (1.0, 2.0, 5.0):
        if times * power >= rough:
            return times * power
    return 10.0 * power


def tick_names(marks, step):
    """The marks of an axis as short texts that differ from each other."""
    if step >= 1e-6 and max(abs(mark) for mark in marks) < 1e15:
        decimals = max(0, int(math.ceil(-math.log10(step) - 1e-9)))
        names = ["%.*f" % (decimals, mark + 0.0) for mark in marks]
        return [name.rstrip("0").rstrip(".") if "." in name else name for name in names]
    return ["%.10g" % mark for mark in marks]


def ticks(low, high, most=5):
    """(values, their names) for the lines of a value axis that covers low..high: round values, at most most + 3.
    Numbers of any size give an answer. Where no round values exist, the two ends are the answer."""
    low, high = float(low), float(high)
    if not low < high:
        margin = abs(low) * 1e-3 or 1.0
        if math.isfinite(low + margin):
            high = low + margin
        else:
            low = high - margin
    marks, step = [], None
    try:
        step = step_for(high / most - low / most)   # divided first: the difference of two large numbers may not exist
        first, last = math.floor(low / step), math.ceil(high / step)
        if last - first <= most + 2:
            marks = [float("%.12g" % (index * step)) for index in range(first, last + 1)]
    except (ArithmeticError, ValueError):   # the range is too small or too large for a step
        marks = []
    marks = [mark for mark in marks if math.isfinite(mark)]
    if len(marks) < 2 or any(after <= before for before, after in zip(marks, marks[1:])):
        return [low, high], ["%.10g" % low, "%.10g" % high]
    return marks, tick_names(marks, step)


def attrs(**values):
    return "".join(' %s="%s"' % (name.rstrip("_").replace("_", "-"), esc(str(value), quote=True))
                   for name, value in values.items() if value is not None)


class Panel:
    """One chart: a row of the page with the common time axis and its own value axis."""

    def __init__(self, name, title, unit, height, window, losses):
        self.name, self.title, self.unit, self.height, self.window = name, title, unit, height, window
        self.losses = losses
        self.lines = []   # (origin, signal, [(t, value)]); the value of a malformed sample is None
        self.rows = []    # for the events panel: (name, what the row holds, [svg text])
        self.marks = []   # (signal, time) of the first value without a counterpart
        self.low, self.high = None, None

    def line(self, origin, signal, pairs):
        if pairs:
            self.lines.append((origin, signal, pairs))

    def y_of(self, value):
        plot = self.height - TOP - BOTTOM
        span = self.high - self.low
        part = (value - self.low) / span if math.isfinite(span) else (value / 2 - self.low / 2) / (self.high / 2 - self.low / 2)
        return TOP + plot - part * plot

    def malformed(self):
        return any(value is None for _, _, pairs in self.lines for _, value in pairs)

    def frame(self, body, with_label):
        out = ['<div class="chart-wrap"><svg class="chart" data-panel="%s" viewBox="0 0 %d %d" role="img" tabindex="0" '
               'aria-label="%s" aria-describedby="about-%s"><desc id="about-%s">%s</desc>'
               % (self.name, WIDTH, self.height, esc(self.title, quote=True), self.name, self.name, esc(self.about()))]
        bottom = self.height - BOTTOM
        for index, (signal, start, stop) in enumerate(self.losses):
            x = x_of(start, self.window)
            width = x_of(self.window if stop is None else stop, self.window) - x
            out.append('<rect class="loss"%s/>' % attrs(x="%.2f" % x, y="%.2f" % TOP, width="%.2f" % width,
                                                        height="%.2f" % (bottom - TOP), data_signal=signal,
                                                        data_from_ns=start, data_to_ns="end" if stop is None else stop))
            out.append('<line class="loss-edge" x1="%.2f" x2="%.2f" y1="%.2f" y2="%.2f"/>' % (x, x, TOP, bottom))
            if with_label:
                out.append('<text class="loss-label" x="%.2f" y="%.2f">no %s, declared</text>'
                           % (x + 6, TOP + 13 + 14 * index, esc(signal)))
        out.append(body)
        for signal, t_ns in self.marks:
            x = x_of(t_ns, self.window)
            out.append('<line class="unmatched"%s/>' % attrs(data_signal=signal, data_t_ns=t_ns, x1="%.2f" % x, x2="%.2f" % x,
                                                             y1="%.2f" % TOP, y2="%.2f" % bottom))
            out.append('<path class="unmatched-head" d="M%.2f %.2f l-5 -7 l10 0 z"><title>first value without a counterpart: '
                       '%s at %s</title></path>' % (x, TOP, esc(NAMES[signal]), seconds(t_ns)))
        step = step_for(self.window / 1e9 / 12)
        times = [float("%.12g" % (index * step)) for index in range(int(self.window / 1e9 / step + 1e-9) + 1)]
        for t, name in zip(times, tick_names(times, step)):
            x = x_of(t * 1e9, self.window)
            out.append('<line class="tick" x1="%.2f" x2="%.2f" y1="%.2f" y2="%.2f"/>' % (x, x, bottom, bottom + 4))
            out.append('<text class="axis" text-anchor="middle" x="%.2f" y="%.2f">%s</text>' % (x, bottom + 16, name))
        out.append('<text class="axis" x="%.2f" y="%.2f">s</text>' % (PLOT_LEFT + PLOT_WIDTH + 12, bottom + 16))
        out.append('<line class="base" x1="%.2f" x2="%.2f" y1="%.2f" y2="%.2f"/>' % (PLOT_LEFT, PLOT_LEFT + PLOT_WIDTH, bottom, bottom))
        out.append('<line class="cross" y1="%.2f" y2="%.2f" x1="0" x2="0" visibility="hidden"/>' % (TOP, bottom))
        out.append("</svg></div>")
        return "".join(out)

    def about(self):
        """What the chart holds, in words, for a reader who cannot see it."""
        said = ["%s over time, from 0 to %s." % (self.title, seconds(self.window))]
        if self.rows:
            said.append("Rows: %s." % "; ".join("%s, %s" % (text, detail) for text, detail, _ in self.rows))
        if self.lines:
            said.append("Lines: %s." % "; ".join(label(origin, signal) for origin, signal, _ in self.lines))
        said += ["Grey band: no %s, declared, from %s %s." % (signal, seconds(start), "to the end" if stop is None
                                                               else "to " + seconds(stop)) for signal, start, stop in self.losses]
        said += ["Mark: first value without a counterpart, %s at %s." % (NAMES[signal], seconds(t_ns)) for signal, t_ns in self.marks]
        return " ".join(said + ["The values are in the tables further down the page."])

    def chart(self, with_label):
        values = [value for _, _, pairs in self.lines for _, value in pairs if value is not None]
        low, high = (min(values), max(values)) if self.name == "clock" else (min(values + [0.0]), max(values + [0.0]))
        marks, names = ticks(low, high, 3 if self.name == "clock" else 5)
        self.low, self.high = min(marks[0], low), max(marks[-1], high)
        body = []
        for mark, name in zip(marks, names):
            y = self.y_of(mark)
            body.append('<line class="grid" x1="%.2f" x2="%.2f" y1="%.2f" y2="%.2f"/>' % (PLOT_LEFT, PLOT_LEFT + PLOT_WIDTH, y, y))
            body.append('<text class="axis" text-anchor="end" x="%.2f" y="%.2f">%s</text>' % (PLOT_LEFT - 8, y + 4, name))
        ends = []
        for origin, signal, every in self.lines:
            pairs = [(t, value) for t, value in every if value is not None]
            gaps = [(start, stop) for name, start, stop in self.losses if origin == "recording" and name == signal]
            gaps += [(t, t) for t, value in every if value is None]   # no line through a malformed value
            for t, value in every:
                if value is None:
                    body.append('<g class="malformed"%s><title>malformed value: %s at %s</title><path d="%s"/></g>' % (
                        attrs(data_origin=origin, data_series=signal, data_t_ns=t), esc(label(origin, signal)), seconds(t),
                        cross(x_of(t, self.window), TOP + 9)))
            if not pairs:
                continue
            for part in parts_of(pairs, gaps):
                where = attrs(data_origin=origin, data_series=signal)
                if len(part) == 1:   # a line of one point draws nothing
                    body.append('<circle class="dot"%s cx="%.2f" cy="%.2f" r="4"/>' % (
                        where, x_of(part[0][0], self.window), self.y_of(part[0][1])))
                else:
                    body.append('<polyline class="series"%s/>' % (where + attrs(data_count=len(part), points=" ".join(
                        "%.2f,%.2f" % (x_of(t, self.window), self.y_of(value)) for t, value in part))))
            ends.append((self.y_of(pairs[-1][1]), x_of(pairs[-1][0], self.window), origin, signal))
        placed = []   # each name beside the end of its line, pushed down where two names would meet
        for y, x, origin, signal in sorted(ends):
            label_y = y
            for other_x, other_y in placed:
                if abs(other_x - x) < 150 and abs(label_y - other_y) < 14:
                    label_y = other_y + 14
            placed.append((x, label_y))
            body.append('<circle class="end" data-origin="%s" cx="%.2f" cy="%.2f" r="3"/>' % (origin, x, y))
            body.append('<text class="name" x="%.2f" y="%.2f">%s</text>' % (x + 9, label_y + 4, esc(label(origin, signal, short=True))))
        return self.frame("".join(body), with_label)

    def next_row(self):
        """The height at which the next row of the events panel sits."""
        return TOP + 18 + len(self.rows) * ROW

    def events(self, with_label):
        self.height = int(TOP + 18 + len(self.rows) * ROW + BOTTOM - 6)
        body = []
        for index, (text, detail, marks) in enumerate(self.rows):
            y = TOP + 18 + index * ROW
            body.append('<line class="grid" x1="%.2f" x2="%.2f" y1="%.2f" y2="%.2f"/>' % (PLOT_LEFT, PLOT_LEFT + PLOT_WIDTH, y, y))
            body.append('<text class="name" x="%.2f" y="%.2f">%s</text>' % (LABEL_X, y - 1, esc(text)))
            body.append('<text class="axis" x="%.2f" y="%.2f">%s</text>' % (LABEL_X, y + 12, esc(detail)))
            body.extend(marks)
        return self.frame("".join(body), with_label)


def label(origin, signal, short=False):
    name = NAMES[signal]
    if origin == "recording":
        return name
    return origin if short and signal != "cancel" else "%s, %s" % (name, origin)


def parts_of(pairs, gaps):
    """The points of a line, cut where a declared interruption lies between two of them."""
    parts = [[pairs[0]]]
    for before, after in zip(pairs, pairs[1:]):
        if any(stop is not None and before[0] <= start and stop <= after[0] for start, stop in gaps):
            parts.append([])
        parts[-1].append(after)
    return parts


def spans_of(samples, gaps=()):
    """(from, to or None) for each stretch in which a true/false signal is true. A valid recording starts with false.
    A stretch ends where a declared interruption of the signal starts: what the signal was is not known from there."""
    spans, start = [], None
    moments = [(sample["t_ns"], 1, sample["value"]) for sample in samples] + [(lost, 0, None) for lost, _ in gaps]
    for t_ns, is_sample, value in sorted(moments, key=lambda moment: moment[:2]):
        if value and start is None:
            start = t_ns
        elif not value and start is not None:
            spans.append((start, t_ns))
            start = None
    if start is not None:
        spans.append((start, None))
    return spans


def diamond(x, y, filled=True):
    """A diamond around a point. A filled one loses its rim to the ring around it, so it is drawn larger."""
    size = 6.75 if filled else 5.0
    return "M%.2f %.2f m0 -%.1f l%.1f %.1f l-%.1f %.1f l-%.1f -%.1f z" % (x, y, size, size, size, size, size, size, size)


def cross(x, y):
    """A cross around a point: the mark of a malformed value."""
    return "M%.2f %.2f m-4 -4 l8 8 m-8 0 l8 -8" % (x, y)


def shown(value):
    """A value as the page writes it."""
    if value is None:
        return "malformed"
    if value is True or value is False:
        return "true" if value else "false"
    return number(value)


def marked(text):
    """A text of a file as markup: escaped, and each checksum or revision in a code element, where it may break."""
    return HASH.sub(lambda found: "<code>%s</code>" % found.group(0), esc(str(text)))


def cell(value):
    """A value of an identity row as markup: a list for named values, else the text."""
    if not isinstance(value, dict):
        return marked(value)
    return '<ul class="pairs">%s</ul>' % "".join("<li>%s: %s</li>" % (esc(str(name)), marked(one))
                                                 for name, one in value.items()) if value else "none"


def rows(pairs, identity):
    return "".join('<tr%s><th scope="row">%s</th><td>%s</td></tr>' % (
        attrs(data_identity=identity, data_member=member, data_value=texts(value) if isinstance(value, dict) else value),
        esc(member.replace("_", " ")), cell(value))
        for member, value in pairs if value is not None)


def tabled(caption, head, body, name=None):
    """A table in a container of its own, which scrolls sideways where the screen is narrower than the table.
    head is (text, the precise term or None, whether the column holds numbers) for each column."""
    heads = "".join('<th scope="col"%s>%s</th>' % (attrs(class_="num" if numbers else None, title=term), esc(text))
                    for text, term, numbers in head)
    return '<div class="table-wrap" role="region" tabindex="0"%s><table%s><caption>%s</caption>%s%s</table></div>' % (
        attrs(aria_label=caption), attrs(class_=name), esc(caption), "<thead><tr>%s</tr></thead>" % heads if head else "",
        "<tbody>%s</tbody>" % body)


def identity(caption, body):
    """A table of who ran what: one row for each member."""
    return tabled(caption, (), body, "members")


def joined(parts):
    """The parts of a list as words: a, b and c."""
    return parts[0] if len(parts) == 1 else "%s and %s" % (", ".join(parts[:-1]), parts[-1])


def texts(mapping):
    return "; ".join("%s: %s" % item for item in mapping.items()) or "none"


def capture_identity(entry, sha256, counts=None):
    """The identity rows of one capture, from its header or from its entry in a comparison result."""
    pairs = [("run_id", entry.get("run_id")), ("role", entry.get("role")), ("source", entry.get("source")),
             ("synthetic", None if "synthetic" not in entry else ("yes, made up" if entry["synthetic"] else "no, a run")),
             ("started_utc", entry.get("started_utc"))]
    if "started_before_zero_ns" in entry:
        waited = entry["started_before_zero_ns"]
        pairs.append(("started_before_zero", "not known" if waited is None else seconds(waited)))
    build, target = entry.get("build"), entry.get("target")
    if build:
        pairs.append(("build", "%s, source %s, patches %s, toolchain %s" % (
            build["component"], build["source_revision"], ", ".join(p[:12] for p in build["patches"]) or "none", build["toolchain"])))
        pairs.append(("binaries", ", ".join("%s %s" % (b["name"], b["sha256"][:12]) for b in build["binaries"]) or "none"))
    if "configuration" in entry:
        pairs.append(("configuration", entry["configuration"]))
    if target:
        pairs.append(("target", "%s %s, %s, %s, %s" % (target["os"], target["os_version"], target["arch"], target["kind"], target["machine"])))
    if entry.get("replay"):
        pairs.append(("replay", "%d values published, largest lateness %.3f ms" % (
            entry["replay"]["samples_published"], entry["replay"]["max_lateness_ns"] / 1e6)))
    if counts:
        pairs.append(("values", counts))
    if entry.get("input_recording"):
        pairs.append(("input_recording", "%s, %s" % (entry["input_recording"]["run_id"], entry["input_recording"]["sha256"])))
    pairs.append(("notes", entry.get("notes")))
    pairs.append(("sha256", sha256))
    return pairs


def build(recording=None, reference=None, candidate=None, result=None):
    """(the page, the problems it names). Each argument is a path or None."""
    validator = load_validator()
    files = {"recording": recording and Given(validator, recording, "input-recording", "input recording"),
             "reference": reference and Given(validator, reference, "output-capture", "reference capture"),
             "candidate": candidate and Given(validator, candidate, "output-capture", "candidate capture"),
             "result": result and Given(validator, result, "comparison-result", "comparison result")}
    problems, banners, notes = [], [], []
    for name in ("recording", "reference", "candidate"):
        given = files[name]
        if given is None:
            notes.append("No %s was given." % ("input recording" if name == "recording" else name + " capture"))
        elif not given.valid:
            problems.append("%s not valid" % given.what)
            banners.append(("invalid-file", "The %s is not valid and is not drawn: %s" % (given.what, "; ".join(given.errors))))
    usable = {name: given for name, given in files.items() if given is not None and given.valid}
    outcome = usable.get("result") and usable["result"].objs
    if files["result"] is None:
        notes.append("No comparison result was given.")
    elif outcome is None:
        problems.append("no verdict")

    # Files that do not belong together.
    for side in ("reference", "candidate"):
        capture = usable.get(side)
        if capture and capture.header["role"] != side:
            banners.append(("mismatch", "The file given as %s has the role %s." % (side, capture.header["role"])))
        if capture and "recording" in usable and capture.header["input_recording"]["sha256"] != usable["recording"].sha256:
            banners.append(("mismatch", "The %s capture replays or follows another recording: it names %s, and the recording "
                            "given here is %s." % (side, capture.header["input_recording"]["sha256"], usable["recording"].sha256)))
        elif capture and "recording" in usable:
            given, named = usable["recording"], capture.header["input_recording"]
            facts = (("run_id", given.header["run_id"]), ("end_ns", given.end["end_ns"]), ("samples", len(given.objs) - 2),
                     ("synthetic", given.header["synthetic"]))
            other = ["%s %s where the recording has %s" % (member, json.dumps(named[member]), json.dumps(value))
                     for member, value in facts if named[member] != value]
            if other:
                banners.append(("mismatch", "The %s capture names the recording given here by its checksum, but says "
                                "otherwise about it: %s." % (side, "; ".join(other))))
        if outcome and files[side] is not None and outcome[side]["sha256"] != files[side].sha256:
            banners.append(("mismatch", "The comparison result names another %s capture: %s, and the file given here is %s."
                            % (side, outcome[side]["sha256"], files[side].sha256)))
    if "recording" not in usable and "reference" in usable and "candidate" in usable and \
            usable["reference"].header["input_recording"]["sha256"] != usable["candidate"].header["input_recording"]["sha256"]:
        banners.append(("mismatch", "The reference capture and the candidate capture name different recordings: %s and %s." % (
            usable["reference"].header["input_recording"]["sha256"], usable["candidate"].header["input_recording"]["sha256"])))
    if outcome and outcome["input_recording"] and files["recording"] is not None \
            and outcome["input_recording"]["sha256"] != files["recording"].sha256:
        banners.append(("mismatch", "The comparison result names another recording: %s, and the file given here is %s."
                        % (outcome["input_recording"]["sha256"], files["recording"].sha256)))
    problems += ["mismatch"] * sum(1 for kind, _ in banners if kind == "mismatch")
    made_up = [usable[name].what for name in ORIGINS if name in usable and usable[name].header["synthetic"]]
    said = ["Synthetic data: made up, not a run (%s)." % ", ".join(made_up)] if made_up else []
    if outcome and outcome["synthetic"]:   # also true when a file it compared is not valid: it then vouches for no run
        said.append("The comparison result is marked synthetic: it is not evidence about a real run. A result is marked so "
                    "when a file it compared is made up or is not valid.")
    if said:
        banners.insert(0, ("synthetic", " ".join(said)))

    # What to draw.
    drawn = [usable[name] for name in ORIGINS if name in usable]
    window = max((given.end["end_ns"] for given in drawn), default=0)
    record = usable.get("recording")
    losses = [(entry["signal"], entry["from_ns"], entry["to_ns"]) for entry in record.header["signal_loss"]] if record else []
    panels, series, table = [], [], []
    if drawn and window:
        speed = Panel("speed", "Speed, km/h", "km/h", 230, window, losses)
        acceleration = Panel("acceleration", "Acceleration request, m/s\u00b2", "m/s\u00b2", 170, window, losses)
        clock = Panel("clock", "Simulation clock, s", "s", 100, window, losses)
        events = Panel("events", "Events", "", 0, window, losses)
        if record:
            engaged = spans_of(record.samples("cruise_engaged"),
                               [(start, stop) for signal, start, stop in losses if signal == "cruise_engaged"])
            speed.line("recording", "vehicle_speed", [(s["t_ns"], s["value"]) for s in record.samples("vehicle_speed")])
            clock.line("recording", "sim_time", [(s["t_ns"], s["value"]) for s in record.samples("sim_time")])
            y = events.next_row()
            marks = ['<rect class="engaged" data-origin="recording" rx="4" height="12"%s><title>cruise engaged from %s %s</title></rect>' % (
                attrs(x="%.2f" % x_of(start, window), y="%.2f" % (y - 6),
                      width="%.2f" % (x_of(window if stop is None else stop, window) - x_of(start, window)),
                      data_from_ns=start, data_to_ns="end" if stop is None else stop),
                seconds(start), "to the end" if stop is None else "to " + seconds(stop))
                for start, stop in engaged]
            held = ["%s to %s" % (seconds(start), "the end" if stop is None else seconds(stop)) for start, stop in engaged]
            events.rows.append(("cruise engaged", "never" if not held else held[0] if len(held) == 1 else "%d times" % len(held), marks))
            y = events.next_row()
            marks = ['<g class="event"%s><title>speed adjustment %s at %s</title><path d="%s"/><text class="value" '
                     'text-anchor="middle" x="%.2f" y="%.2f">%s</text></g>' % (
                         attrs(data_series="speed_adjustment", data_origin="recording", data_t_ns=s["t_ns"], data_value=s["value"]),
                         esc(number(s["value"])), seconds(s["t_ns"]), diamond(x_of(s["t_ns"], window), y),
                         x_of(s["t_ns"], window), y - 9, esc("%+g" % s["value"]))
                     for s in record.samples("speed_adjustment")]
            events.rows.append(("speed adjustment", "none" if not marks else "1 value" if len(marks) == 1 else "%d values" % len(marks), marks))
            table += [("recording", s["signal"], s["t_ns"], s["value"]) for s in record.objs[1:-1]
                      if s["signal"] in ("speed_adjustment", "cruise_engaged")]
        for side in ("reference", "candidate"):
            capture = usable.get(side)
            if not capture:
                continue
            for panel, signal in ((speed, "target_speed"), (acceleration, "acceleration_request")):
                panel.line(side, signal, [(s["t_ns"], s["value"]) for s in capture.samples(signal)])
            y = events.next_row()
            cancels = capture.samples("cancel")
            marks = ['<g class="event"%s><title>cancel %s at %s, %s</title><path d="%s"/></g>' % (
                attrs(data_series="cancel", data_origin=side, data_t_ns=s["t_ns"], data_value=shown(s["value"])),
                shown(s["value"]), seconds(s["t_ns"]), side,
                cross(x_of(s["t_ns"], window), y) if s["value"] is None else diamond(x_of(s["t_ns"], window), y, s["value"]))
                for s in sorted(cancels, key=lambda s: shown(s["value"]))]   # a true one is drawn last, over a false one
            counts = [(sum(1 for s in cancels if shown(s["value"]) == word), word) for word in ("true", "false", "malformed")]
            events.rows.append(("cancel, " + side, ", ".join("%d %s" % count for count in counts if count[0] or count[1] != "malformed")
                                if cancels else "none", marks))
            table += [(side, s["signal"], s["t_ns"], s["value"]) for s in capture.objs[1:-1]]
        events.height = int(TOP + 18 + len(events.rows) * ROW + BOTTOM - 6)
        if outcome and not any(kind == "mismatch" for kind, _ in banners):
            home = {"target_speed": speed, "acceleration_request": acceleration, "cancel": events}
            for check in outcome["checks"]:
                if check["first_unmatched_ns"] is not None and check["first_unmatched_ns"] <= window:
                    home[check["signal"]].marks.append((check["signal"], check["first_unmatched_ns"]))
        panels = [panel for panel in (speed, acceleration, clock) if panel.lines] + ([events] if events.rows else [])
        for panel in panels:
            for origin, signal, pairs in panel.lines:
                steps = [after[0] - before[0] for before, after in zip(pairs, pairs[1:])]
                series.append({"origin": origin, "signal": signal, "panel": panel.name, "name": label(origin, signal),
                               "colour": COLOUR[origin], "step_ns": int(statistics.median(steps)) if steps else window,
                               "points": [[t, value] for t, value in pairs]})

    # What the page is about, from the files alone.
    entries = {}
    for side in ("reference", "candidate"):
        entries[side] = usable[side].header if side in usable else outcome[side] if outcome and outcome[side].get("valid") else None
    run = record.header["run_id"] if record else outcome["input_recording"]["run_id"] if outcome and outcome["input_recording"] \
        else next((given.header["input_recording"]["run_id"] for name, given in usable.items() if name in entries), None)
    places = []
    for side in ("candidate", "reference"):
        entry = entries[side]
        if entry:   # a valid header and a valid entry of a result name the target
            places.append("%s on %s (%s)" % (side, entry["target"]["os"], entry["target"]["kind"]))
        elif files[side] is not None:
            places.append("%s (capture not valid)" % side)
    heading = " compared with ".join(places) if places else "input recording %s" % run if run \
        else "comparison result %s" % outcome["result_id"] if outcome else "run view"
    heading = heading[0].upper() + heading[1:]
    shows = ["the input signals of the recording"] if record else []
    captures = ["the %s capture" % side for side in ("reference", "candidate") if side in usable]
    if captures:
        shows.append("the outputs in %s" % joined(captures))
    if outcome:
        shows.append("the verdict that the comparison result gives for the two captures")
    lead = "This page shows %s. %sIt repeats what the files say and judges nothing itself%s." % (
        joined(shows), "The charts share one time axis. " if panels else "",
        ": the verdict is the one in the comparison result file" if outcome else "") if shows \
        else "This page names the files that were given. None of them could be drawn or gives a verdict."
    components = []
    for entry in entries.values():
        if entry and entry["build"]["component"] not in components:
            components.append(entry["build"]["component"])
    about = [("Input recording", run), ("Component", ", ".join(components) or None)] + [
        ("%s run" % side.capitalize(), entries[side] and entries[side]["run_id"]) for side in ("reference", "candidate")]
    contents = [("verdict", "Verdict"), ("signals", "Signals over time"), ("identity", "Runs")] + (
        [("values", "The values as tables")] if table or series else [])

    out = ["<!DOCTYPE html>\n", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<title>%s</title><style>" % esc(" · ".join([heading] + ([run] if run and run not in heading else []) + ["Run view"])),
           STYLE, "</style></head>", '<body><div class="viz-root">',
           '<header class="page-head"><p class="eyebrow">Run view</p><h1>%s</h1><p class="lead">%s</p>' % (esc(heading), esc(lead)),
           '<dl class="about">%s</dl>' % "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (name, esc(value))
                                                 for name, value in about if value),
           '<nav class="contents" aria-label="On this page"><ul>%s</ul></nav></header><main>' % "".join(
               '<li><a href="#%s">%s</a></li>' % link for link in contents + [("help", "How to read this page")])]
    for kind, text in banners:
        out.append('<p class="banner %s">%s</p>' % (kind, marked(text)))

    # The verdict.
    verdict = outcome["verdict"] if outcome else "none"
    out.append('<section id="verdict" data-verdict="%s" aria-labelledby="verdict-title"><h2 id="verdict-title">Verdict</h2>'
               '<div class="verdict-box %s">' % (verdict, verdict))
    if outcome:
        out.append('<p class="verdict"><span class="status-sign %s" aria-hidden="true">%s</span> <strong>Verdict: '
                   '<span class="word">%s</span></strong></p><p class="meaning">%s</p>'
                   '<p class="quiet origin">From the comparison result %s, made %s by %s %s.</p>' % (
                       verdict, SIGNS[verdict], verdict, MEANING[verdict], esc(outcome["result_id"]), esc(outcome["created_utc"]),
                       esc(outcome["comparator"]["name"]), esc(outcome["comparator"]["version"])))
        if outcome["reasons"]:
            out.append('<h3>Reasons given in the comparison result</h3><ul class="reasons">%s</ul>'
                       % "".join("<li>%s</li>" % marked(reason) for reason in outcome["reasons"]))
        out.append("</div>")
        facts = []
        for member, words in (("same_source", "source"), ("same_configuration", "configuration")):
            facts.append("whether they have the same %s is not known" % words if outcome[member] is None
                         else ("the same %s" if outcome[member] else "not the same %s") % words)
        named = outcome["input_recording"]
        if named:
            facts.append("the input recording %s was %s" % (named["run_id"], "checked against its file by the comparator"
                         if named["verified"] else "not checked against a file by the comparator"))
        if outcome["window_end_ns"] is not None:
            facts.append("compared up to " + seconds(outcome["window_end_ns"]))
        out.append('<p class="quiet">Reference and candidate: %s.</p>' % esc("; ".join(facts)))
        criteria = outcome["criteria"]
        if criteria is not None and validator.CRITERIA(criteria):
            out.append(tabled(
                "Criteria used" if verdict in ("pass", "fail") else "Criteria given to the comparator",
                (("Signal", None, False),
                 ("Time shift allowed", "max_time_shift_ns: how far apart in time two matching values may be", True),
                 ("Difference allowed", "max_abs_difference: how far apart in value two matching values may be; "
                                        "equal: the two values must be the same", True),
                 ("Values required", "require_samples: yes when the comparison is only valid if the reference has values "
                                     "of this signal to compare", False)),
                "".join('<tr%s><td>%s</td><td class="num">%s ms</td><td class="num">%s</td><td>%s</td></tr>' % (
                    attrs(data_criterion=signal), esc(NAMES.get(signal, signal)), number(wanted["max_time_shift_ns"] / 1e6),
                    esc(number(wanted["max_abs_difference"])) if "max_abs_difference" in wanted else "equal",
                    "yes" if wanted["require_samples"] else "no") for signal, wanted in criteria["signals"].items()), "limits"))
            out.append('<p class="quiet">A difference is in the unit of its signal: km/h for the target speed, m/s² for the '
                       "acceleration request. %s</p>" % (
                           "Largest replay lateness allowed: %s ms." % number(criteria["max_replay_lateness_ns"] / 1e6)
                           if "max_replay_lateness_ns" in criteria else "No largest replay lateness was given."))
        elif criteria is not None:   # the comparator copies what it was given, also when it refused it
            given = json.dumps(criteria, ensure_ascii=False, indent=1)
            if len(given) > MOST_GIVEN:
                given = "%s\n... and %d more characters" % (given[:MOST_GIVEN], len(given) - MOST_GIVEN)
            out.append('<p class="quiet">Criteria as given to the comparator. They do not have the form of the format, so they '
                       'are shown as text:</p><pre class="given">%s</pre>' % esc(given))
        if outcome["checks"]:
            out.append(tabled(
                "Checks: how many of the compared values have a counterpart in the other capture",
                (("Signal", None, False),
                 ("Met", "met: yes when no value of this signal is left without a counterpart, in the reference and in the candidate",
                  False),
                 ("Reference", "values of the reference that have a counterpart, of those that needed one", True),
                 ("Candidate", "values of the candidate that have a counterpart, of those that needed one", True),
                 ("Malformed, reference and candidate", "values whose text was not well formed when it arrived; they are never "
                                                        "compared and count as without a counterpart", True),
                 ("First without a counterpart", "first_unmatched_ns: the time of the earliest value without a counterpart, "
                                                 "in either capture", True)),
                "".join('<tr%s><td>%s</td><td class="met">%s</td><td class="num">%d of %d</td><td class="num">%d of %d</td>'
                        '<td class="num">%d and %d</td><td class="num">%s</td></tr>' % (
                            attrs(data_check=check["signal"], data_met="true" if check["met"] else "false"),
                            esc(NAMES.get(check["signal"], check["signal"])), "yes" if check["met"] else "no",
                            # the unmatched count holds the malformed values, which were never among the compared ones
                            check["reference_compared"] - (check["reference_unmatched"] - check["reference_malformed"]),
                            check["reference_compared"],
                            check["candidate_compared"] - (check["candidate_unmatched"] - check["candidate_malformed"]),
                            check["candidate_compared"],
                            check["reference_malformed"], check["candidate_malformed"],
                            "none" if check["first_unmatched_ns"] is None else seconds(check["first_unmatched_ns"]))
                        for check in outcome["checks"]), "checks"))
    elif files["result"] is not None:
        out.append('<p class="verdict"><span class="status-sign none" aria-hidden="true">?</span> <strong>No verdict.</strong></p>'
                   '<p class="meaning">The comparison result file breaks a rule of its format and is '
                   "not used: %s</p></div>" % marked("; ".join(files["result"].errors)))
    else:
        out.append('<p class="verdict"><span class="status-sign none" aria-hidden="true">?</span> <strong>No verdict.</strong></p>'
                   '<p class="meaning">No comparison result was given.</p></div>')
    out.append("</section>")

    # The signals.
    out.append('<section id="signals" aria-labelledby="signals-title"><h2 id="signals-title">Signals over time</h2>')
    for text in notes:
        out.append('<p class="note">%s</p>' % esc(text))
    if panels:
        out.append('<p class="quiet">Time zero is the start of the input recording. Move the pointer over a chart, or focus it and '
                   "use the arrow keys, to read the values.</p>")
        if losses:
            out.append('<p class="note">%s</p>' % esc(" ".join(
                "Declared interruption: no %s, declared, from %s %s." % (signal, seconds(start), "to the end" if stop is None
                                                                        else "to " + seconds(stop)) for signal, start, stop in losses)))
        for index, panel in enumerate(panels):
            keys = "".join('<span class="key-item"><span class="key %s%s"></span>%s</span>' % (
                COLOUR[origin], " dashed" if origin == "candidate" else "", esc(label(origin, signal)))
                for origin, signal, _ in panel.lines)
            if panel.name == "events":
                keys = EVENT_KEYS + (MALFORMED_KEY % "cancel malformed" if any(value is None for _, _, _, value in table) else "")
            elif panel.malformed():
                keys += MALFORMED_KEY % "malformed value"
            keys += "".join('<span class="key-item"><span class="key-sign">▼</span>first value without a counterpart: %s at %s</span>'
                            % (esc(NAMES[signal]), seconds(t_ns)) for signal, t_ns in panel.marks)
            out.append('<h3>%s</h3><p class="legend">%s</p>' % (esc(panel.title), keys))
            out.append(panel.events(index == 0) if panel.name == "events" else panel.chart(index == 0))
        out.append('<div id="tip" hidden></div>')
    out.append("</section>")

    # Who ran what.
    out.append('<section id="identity" aria-labelledby="identity-title"><h2 id="identity-title">Runs</h2>')
    if record:
        header, end = record.header, record.end
        out.append(identity("Input recording, from its file", rows([
            ("run_id", header["run_id"]), ("synthetic", "yes, made up" if header["synthetic"] else "no, a run"),
            ("started_utc", header["started_utc"]), ("recorder", "%s %s" % (header["recorder"]["name"], header["recorder"]["version"])),
            ("revisions", header.get("revisions", {})), ("settings", header.get("settings", {})),
            ("length", seconds(end["end_ns"])), ("values", end["counts"]),
            ("signal_loss", "; ".join("no %s from %s %s" % (signal, seconds(start), "to the end" if stop is None
                                                 else "to " + seconds(stop)) for signal, start, stop in losses) or "none"),
            ("notes", header.get("notes")), ("sha256", record.sha256)], "recording")))
    elif outcome and outcome["input_recording"]:
        named = outcome["input_recording"]
        out.append(identity("Input recording, as the comparison result names it", rows([
            ("run_id", named["run_id"]), ("synthetic", "yes, made up" if named["synthetic"] else "no, a run"),
            ("length", seconds(named["end_ns"])), ("values", named["samples"]), ("sha256", named["sha256"])], "recording")))
    for side in ("reference", "candidate"):
        capture = usable.get(side)
        if capture:
            entry = dict(capture.header)
            if "replay" in capture.end:
                entry["replay"] = capture.end["replay"]
            out.append(identity("%s capture, from its file" % side.capitalize(),
                                rows(capture_identity(entry, capture.sha256, capture.end["counts"]), side)))
        elif outcome and outcome[side].get("valid"):
            out.append(identity("%s capture, as the comparison result names it" % side.capitalize(),
                                rows(capture_identity(outcome[side], outcome[side]["sha256"]), side)))
    out.append("</section>")

    # The values as tables.
    if table or series:
        out.append('<section id="values" aria-labelledby="values-title"><h2 id="values-title">The values as tables</h2>'
                   '<details id="table-view"><summary>Show the summary of each line and %d values</summary>' % len(table))
        if series:
            body = []
            for one in series:
                values = [value for _, value in one["points"] if value is not None]   # a malformed value is not a value
                body.append('<tr%s><td>%s</td><td class="num">%d</td><td class="num">%s</td><td class="num">%s</td>'
                            '<td class="num">%s</td><td class="num">%s</td></tr>' % (
                                attrs(data_summary=one["signal"], data_summary_origin=one["origin"]), esc(one["name"]), len(values),
                                seconds(one["points"][0][0]), seconds(one["points"][-1][0]),
                                esc(number(min(values))) if values else "none", esc(number(max(values))) if values else "none"))
            out.append(tabled("Lines", (("Line", None, False), ("Values", "how many values the line has", True),
                                       ("First", "the time of the first value", True), ("Last", "the time of the last value", True),
                                       ("Smallest", None, True), ("Largest", None, True)), "".join(body)))
            if record:
                out.append('<p class="quiet">Every value of the vehicle speed and of the simulation clock is in the input recording file.</p>')
        out.append(tabled("Events of the recording and every value of the captures",
                         (("From", "the file the value is in", False), ("Signal", None, False), ("Time", None, True),
                          ("Value", None, True)),
                         "".join('<tr%s><td>%s</td><td>%s</td><td class="num">%s</td><td class="num">%s</td></tr>' % (
                             attrs(data_origin=origin, data_series=signal), origin, esc(NAMES[signal]), seconds(t_ns), esc(shown(value)))
                             for origin, signal, t_ns, value in table)))
        out.append("</details></section>")

    # How to read the page: only what this page holds is explained.
    terms = [("Reference and candidate", "Two captures of the outputs of the component. The candidate is the one under check, "
              "and the reference is the one it is compared with. Where each ran is in its table under Runs.")]
    if files["result"] is not None:
        terms.append(("Verdict", "Copied from the comparison result file; this page computes nothing. Pass: every value that "
                      "needed a counterpart has one, in both captures. Fail: at least one has none. Invalid: the comparator could "
                      "not judge, for example because a file is missing, cut or not valid, a replay was too late, the criteria "
                      "could not be used or there was nothing to compare; it is neither a pass nor a fail. No verdict: the result "
                      "file itself is not valid."))
    if outcome:
        terms.append(("Counterpart", "A value of the same signal in the other capture that is near enough: not further away in "
                      "time than the time shift allowed, and not further away in value than the difference allowed. Values in "
                      "the first and the last stretch of the run, as long as the time shift allowed, do not need one."))
    if outcome and outcome["checks"]:
        terms.append(("Checks", "For each signal, how many of the values that needed a counterpart have one, in each capture. "
                      "A check is met when none is left without. A malformed value is one whose text was not a number or "
                      "true or false when it arrived; it is never compared and it prevents a pass."))
    if panels:
        terms.append(("Charts", "Time runs from left to right in seconds, and zero is the start of the input recording. Blue is "
                      "the recording, orange the reference, and green with dashes the candidate. Where reference and candidate "
                      "agree, their lines lie on each other. The name of each line is at its end."))
    if panels and losses:
        terms.append(("Grey band", "A stretch in which the recording declares that one of its signals stopped on purpose. "
                      "It is part of the scenario, not missing data. The line of that signal is broken there."))
    if any(panel.marks for panel in panels):
        terms.append(("Line with ▼", "The time of the first value without a counterpart of the signal in that chart, as the "
                      "comparison result gives it."))
    if any(panel.name == "events" for panel in panels):
        terms.append(("Events", "The bar is the time in which the recording says cruise was engaged. A filled diamond is a speed "
                      "adjustment or a cancel that is true; a hollow diamond is a cancel that is false."))
    if any(panel.malformed() for panel in panels) or any(value is None for _, _, _, value in table):
        terms.append(("Cross", "A malformed value: the text that arrived was not a number or true or false. A line is broken there."))
    if panels or outcome:
        terms.append(("Units", "Speeds in km/h, acceleration requests in m/s², times in seconds (s), and the time limits of "
                      "the criteria in milliseconds (ms)."))
    terms.append(("sha256", "The SHA-256 checksum of the bytes of a file. It names the exact file that was read. In the rows "
                  "build and binaries a checksum is cut to its first 12 characters."))
    out.append('<section id="help" aria-labelledby="help-title"><h2 id="help-title">How to read this page</h2>'
               '<details><summary>Show the explanation of the terms and the marks</summary><dl class="terms">%s</dl></details></section>'
               % "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (esc(term), esc(text)) for term, text in terms))
    out.append('</main><footer class="page-foot"><p>One file, made by make_view.py from the files named under Runs. '
               "It loads nothing from outside.</p></footer>")

    data = {"window_ns": window, "left": PLOT_LEFT, "width": PLOT_WIDTH, "view": WIDTH, "series": series,
            "engaged": [[start, stop] for start, stop in engaged] if record and panels else None,
            "losses": [[signal, start, stop] for signal, start, stop in losses]}
    safe = json.dumps(data, allow_nan=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    out += ['<script type="application/json" id="view-data">', safe, "</script>", "<script>", READOUT, SCRIPT, "</script>",
            "</div></body></html>\n"]
    return "".join(out), problems, verdict


def page(recording=None, reference=None, candidate=None, result=None):
    """The page as a text."""
    return build(recording, reference, candidate, result)[0]


EVENT_KEYS = (   # the shapes of the events panel; a key is not a mark of the data and has its own class
    '<span class="key-item"><span class="key bar s1"></span>cruise engaged</span>'
    '<span class="key-item"><svg class="key-svg" viewBox="0 0 14 14" data-origin="recording">'
    '<path class="key-shape filled" d="M7 1 l6 6 l-6 6 l-6 -6 z"/></svg>speed adjustment, km/h</span>'
    '<span class="key-item"><svg class="key-svg" viewBox="0 0 14 14">'
    '<path class="key-shape filled" d="M7 1 l6 6 l-6 6 l-6 -6 z"/></svg>cancel true</span>'
    '<span class="key-item"><svg class="key-svg" viewBox="0 0 14 14">'
    '<path class="key-shape hollow" d="M7 2.5 l4.5 4.5 l-4.5 4.5 l-4.5 -4.5 z"/></svg>cancel false</span>')

MALFORMED_KEY = ('<span class="key-item"><svg class="key-svg" viewBox="0 0 14 14">'
                 '<path class="key-shape cross" d="M3 3 l8 8 m-8 0 l8 -8"/></svg>%s</span>')
MOST_GIVEN = 4000   # characters of refused criteria that the page shows

STYLE = """
.viz-root { color-scheme: light; --surface: #ffffff; --raised: #f5f6f7; --ink: #191919; --ink-2: #5c5c5c; --grid: #e7e7e7;
  --base: #8f8f8f; --s1: #257de0; --s2: #f47230; --s3: #00b894; --band: rgba(11,11,11,0.07); --ring: rgba(11,11,11,0.14);
  --link: #1557b0; --good: #1a7f37; --warning: #fbb315; --critical: #c62828; --neutral: #5c5c5c;
  --pass-tint: #eaf6ec; --fail-tint: #fdeeee; --invalid-tint: #fff5d9; --none-tint: #f1f1f1; }
@media (prefers-color-scheme: dark) { :root:where(:not([data-theme="light"])) .viz-root { color-scheme: dark;
  --surface: #191919; --raised: #222222; --ink: #efefef; --ink-2: #a8a8a8; --grid: #303030; --base: #5a5a5a;
  --s1: #338ced; --s2: #e76624; --s3: #00a888; --band: rgba(255,255,255,0.10); --ring: rgba(255,255,255,0.14);
  --link: #8ab8f5; --pass-tint: #12301b; --fail-tint: #3b1717; --invalid-tint: #3a2c08; --none-tint: #262626; } }
:root[data-theme="dark"] .viz-root { color-scheme: dark;
  --surface: #191919; --raised: #222222; --ink: #efefef; --ink-2: #a8a8a8; --grid: #303030; --base: #5a5a5a;
  --s1: #338ced; --s2: #e76624; --s3: #00a888; --band: rgba(255,255,255,0.10); --ring: rgba(255,255,255,0.14);
  --link: #8ab8f5; --pass-tint: #12301b; --fail-tint: #3b1717; --invalid-tint: #3a2c08; --none-tint: #262626; }
html { background: #ffffff; } @media (prefers-color-scheme: dark) { html:not([data-theme="light"]) { background: #191919; } }
html[data-theme="dark"] { background: #191919; }
@media (prefers-reduced-motion: no-preference) { html { scroll-behavior: smooth; } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; scroll-behavior: auto !important; } }
body { margin: 0; }
.viz-root { background: var(--surface); color: var(--ink); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
  max-width: 1000px; margin: 0 auto; padding: 24px 24px 56px; }
h1 { font-size: 26px; line-height: 1.25; margin: 0 0 8px; overflow-wrap: anywhere; }
h2 { font-size: 20px; line-height: 1.3; margin: 40px 0 12px; padding-top: 20px; border-top: 1px solid var(--grid); }
h3 { font-size: 15px; margin: 24px 0 4px; }
p, li, dd { max-width: 78ch; } p { margin: 8px 0; }
a { color: var(--link); text-underline-offset: 2px; }
:focus-visible { outline: 2px solid var(--link); outline-offset: 2px; border-radius: 2px; }
code { font: 0.92em ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; overflow-wrap: anywhere; }
.eyebrow { margin: 0 0 4px; font-size: 13px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--ink-2); }
.lead { font-size: 16px; margin: 0 0 12px; }
.about { display: flex; flex-wrap: wrap; gap: 4px 28px; margin: 0 0 12px; font-size: 14px; }
.about div { display: flex; gap: 6px; min-width: 0; } .about dt { color: var(--ink-2); white-space: nowrap; }
.about dt::after { content: ":"; } .about dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
.contents ul { display: flex; flex-wrap: wrap; gap: 4px 20px; list-style: none; margin: 0; padding: 0; font-size: 14px; }
.quiet, .note, .legend, caption, .page-foot { color: var(--ink-2); } .note { margin: 4px 0; }
.quiet, .note, .legend, caption, .page-foot { font-size: 14px; }
.banner { border: 1px solid var(--ring); border-left: 4px solid var(--base); border-radius: 4px; padding: 8px 12px; margin: 12px 0;
  max-width: none; overflow-wrap: anywhere; }
.banner.synthetic::before { content: "\\25B3  "; } .banner.mismatch, .banner.invalid-file { border-left-color: var(--critical); }
.banner.mismatch::before, .banner.invalid-file::before { content: "\\2715  "; }
.verdict-box { --tone: var(--neutral); --tint: var(--none-tint); border: 1px solid var(--ring); border-left: 8px solid var(--tone);
  border-radius: 6px; background: var(--tint); padding: 16px 20px; margin: 0 0 16px; }
.verdict-box.pass { --tone: var(--good); --tint: var(--pass-tint); } .verdict-box.fail { --tone: var(--critical); --tint: var(--fail-tint); }
.verdict-box.invalid { --tone: var(--warning); --tint: var(--invalid-tint); }
.verdict { display: flex; align-items: center; gap: 12px; font-size: 26px; line-height: 1.2; margin: 0; }
.verdict .word { text-transform: uppercase; letter-spacing: 0.02em; }
.meaning { font-size: 16px; margin: 10px 0 4px; overflow-wrap: anywhere; } .origin { margin: 0; overflow-wrap: anywhere; }
.verdict-box h3 { margin: 14px 0 2px; } .reasons { margin: 4px 0 0; padding-left: 20px; overflow-wrap: anywhere; }
.reasons li { margin: 2px 0; }
.status-sign { flex: none; display: inline-block; width: 36px; height: 36px; line-height: 36px; border-radius: 18px; text-align: center;
  font-size: 22px; font-weight: 700; color: #ffffff; background: var(--neutral); }
.status-sign.pass { background: var(--good); } .status-sign.fail { background: var(--critical); }
.status-sign.invalid { background: var(--warning); color: #0b0b0b; }
.table-wrap { overflow-x: auto; margin: 12px 0 16px; }
table { border-collapse: collapse; font-size: 14px; font-variant-numeric: tabular-nums; }
caption { text-align: left; padding-bottom: 6px; font-weight: 600; } th, td { text-align: left; vertical-align: top; padding: 5px 20px 5px 8px;
  border-bottom: 1px solid var(--grid); } th { font-weight: 600; color: var(--ink-2); }
thead th { border-bottom: 1px solid var(--base); vertical-align: bottom; } th[title] { cursor: help; }
tbody tr:nth-child(even) { background: var(--raised); }
.num { text-align: right; white-space: nowrap; }
.checks tr[data-met="false"] .met { font-weight: 700; } .checks .met::before { content: "\\2713\\00A0"; }
.checks tr[data-met="false"] .met::before { content: "\\2715\\00A0"; }
.members { width: 100%; } .members th { white-space: nowrap; width: 1%; } .members th::first-letter { text-transform: uppercase; }
.members td { overflow-wrap: anywhere; min-width: 200px; padding-right: 8px; }
.pairs { list-style: none; margin: 0; padding: 0; } .pairs li { max-width: none; }
.chart-wrap { overflow-x: auto; }
svg.chart { display: block; width: 100%; min-width: 640px; height: auto; touch-action: pan-y; }
svg.chart:focus-visible { outline: 2px solid var(--link); outline-offset: -2px; }
.grid { stroke: var(--grid); stroke-width: 1; } .base, .tick { stroke: var(--base); stroke-width: 1; }
.axis { fill: var(--ink-2); font-size: 11px; } .name, .value { fill: var(--ink); font-size: 12px; } .value { font-size: 11px; }
.name { paint-order: stroke; stroke: var(--surface); stroke-width: 3px; stroke-linejoin: round; }
.dot { fill: var(--c); stroke: var(--surface); stroke-width: 2; }
svg { --c: var(--ink-2); } svg [data-origin="recording"], svg[data-origin="recording"] { --c: var(--s1); } svg [data-origin="reference"] { --c: var(--s2); }
svg [data-origin="candidate"] { --c: var(--s3); }
.series { fill: none; stroke: var(--c); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.series[data-origin="candidate"] { stroke-dasharray: 7 4; }
.end { fill: var(--c); stroke: var(--surface); stroke-width: 2; }
.loss { fill: var(--band); } .loss-edge { stroke: var(--base); stroke-width: 1; } .loss-label { fill: var(--ink-2); font-size: 12px; }
.engaged { fill: var(--c); }
.event path { stroke-width: 2; fill: var(--surface); stroke: var(--c); }
.event[data-value="true"] path, .event[data-series="speed_adjustment"] path { fill: var(--c); stroke: var(--surface); stroke-width: 1.5; }
.malformed path, .event[data-value="malformed"] path { fill: none; stroke: var(--c); stroke-width: 2; stroke-linecap: round; }
.key-shape.cross { fill: none; stroke: var(--c); stroke-linecap: round; }
pre.given { margin: 4px 0 12px; padding: 8px 12px; border: 1px solid var(--ring); white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }
.cross { stroke: var(--ink-2); stroke-width: 1; }
.unmatched { stroke: var(--ink); stroke-width: 1; } .unmatched-head { fill: var(--ink); }
.key-svg { width: 14px; height: 14px; vertical-align: -2px; margin-right: 5px; } .key-sign { margin-right: 6px; color: var(--ink); }
.key.bar { height: 8px; border: 0; border-radius: 4px; background: var(--s1); }
.key-shape { stroke-width: 2; } .key-shape.filled { fill: var(--c); stroke: none; }
.key-shape.hollow { fill: var(--surface); stroke: var(--c); }
.legend { margin: 0 0 4px; max-width: none; } .key-item { display: inline-block; margin-right: 18px; }
.key { display: inline-block; width: 18px; height: 0; border-top: 2px solid; vertical-align: middle; margin-right: 6px; }
.key.s1 { border-color: var(--s1); } .key.s2 { border-color: var(--s2); } .key.s3 { border-color: var(--s3); } .key.dashed { border-top-style: dashed; }
#tip { position: fixed; z-index: 2; pointer-events: none; background: var(--surface); color: var(--ink); border: 1px solid var(--base);
  border-radius: 6px; padding: 8px 10px; font-size: 12px; box-shadow: 0 2px 10px rgba(0,0,0,0.18); width: max-content; }
#tip .when { color: var(--ink-2); margin-bottom: 4px; } #tip .row { white-space: nowrap; } #tip strong { margin-right: 6px; }
#tip .what { color: var(--ink-2); }
summary { cursor: pointer; color: var(--link); width: max-content; max-width: 100%; padding: 2px 0; }
.terms { margin: 12px 0 0; } .terms div { margin: 0 0 10px; } .terms dt { font-weight: 600; } .terms dd { margin: 0; }
.page-foot { margin-top: 40px; padding-top: 12px; border-top: 1px solid var(--grid); }
@media (max-width: 560px) { .viz-root { padding: 16px 16px 40px; } h1 { font-size: 21px; } h2 { font-size: 18px; margin-top: 32px; }
  .verdict { font-size: 22px; } .verdict-box { padding: 14px; border-left-width: 6px; } th, td { padding-right: 12px; } }
@media print { .viz-root { max-width: none; padding: 0; font-size: 10.5pt; } .contents, #tip { display: none; }
  .table-wrap, .chart-wrap { overflow: visible; } svg.chart { min-width: 0; } a { color: inherit; text-decoration: none; }
  h2, h3, caption, .legend { break-after: avoid; } tr, svg.chart, .verdict-box, .banner { break-inside: avoid; }
  .verdict-box, .status-sign, tbody tr { -webkit-print-color-adjust: exact; print-color-adjust: exact; } }
"""

READOUT = """
function nearest(points, t) {
  var low = 0, high = points.length - 1;
  while (high - low > 1) { var mid = (low + high) >> 1; if (points[mid][0] < t) { low = mid; } else { high = mid; } }
  return Math.abs(points[low][0] - t) <= Math.abs(points[high][0] - t) ? points[low] : points[high];
}
function written(value) {
  // A value as the readout writes it: "malformed" for none, else four decimals, with a sign where that is not the value.
  if (value === null) { return 'malformed'; }
  var rounded = Math.round(value * 10000) / 10000;
  if (!isFinite(rounded)) { return String(value); }
  return (rounded === value ? '' : '\\u2248 ') + String(rounded);
}
function withheld(data, signal, t) {
  // Whether a declared interruption of the signal covers the time: every time from its start and before its end.
  return data.losses.some(function (loss) { return loss[0] === signal && t >= loss[1] && (loss[2] === null || t < loss[2]); });
}
function readout(data, t) {
  // The time the pointer snaps to, and one row for each line: its value there, the nearest value with its
  // time, "withheld" inside a declared interruption of its signal, or "no value" outside its values.
  t = Math.max(0, Math.min(data.window_ns, t));
  var snapped = null;
  data.series.forEach(function (one) {
    var p = nearest(one.points, t);
    if (snapped === null || Math.abs(p[0] - t) < Math.abs(snapped - t)) { snapped = p[0]; }
  });
  if (snapped !== null) { t = snapped; }
  var rows = data.series.map(function (one) {
    var p = nearest(one.points, t);
    var row = { name: one.name, colour: one.colour, dashed: one.origin === 'candidate', at: null };
    if (p[0] === t) { row.value = written(p[1]); }
    else if (one.origin === 'recording' && withheld(data, one.signal, t)) { row.value = 'withheld'; row.name = one.name + ', declared'; }
    else if (t < one.points[0][0] - one.step_ns || t > one.points[one.points.length - 1][0] + one.step_ns) { row.value = 'no value'; }
    else { row.value = written(p[1]); row.at = p[0]; }
    return row;
  });
  if (data.engaged && withheld(data, 'cruise_engaged', t)) {
    rows.push({ name: 'cruise engaged, declared', colour: null, dashed: false, at: null, value: 'withheld' });
  } else if (data.engaged) {
    var engaged = data.engaged.some(function (span) { return t >= span[0] && (span[1] === null || t < span[1]); });
    rows.push({ name: 'cruise engaged', colour: null, dashed: false, at: null, value: engaged ? 'yes' : 'no' });
  }
  return { t_ns: t, rows: rows };
}
function moved(data, at, direction) {
  // Where an arrow key takes the pointer from the time it is at: a two-hundredth of the run further, and at
  // least to the next time that has a value. The first key shows the middle of the run.
  if (at === null) { return readout(data, data.window_ns / 2).t_ns; }
  var t = readout(data, at + direction * data.window_ns / 200).t_ns;
  if ((t - at) * direction > 0) { return t; }
  var next = null;
  data.series.forEach(function (one) {
    var points = one.points, low = 0, high = points.length;
    while (low < high) {   // how many values lie before the time (to the left), or not after it (to the right)
      var mid = (low + high) >> 1;
      if (direction > 0 ? points[mid][0] <= at : points[mid][0] < at) { low = mid + 1; } else { high = mid; }
    }
    var p = direction > 0 ? points[low] : points[low - 1];
    if (p && (next === null || (p[0] - next) * direction < 0)) { next = p[0]; }
  });
  return next === null ? at : next;
}
"""

SCRIPT = """
(function () {
  var data = JSON.parse(document.getElementById('view-data').textContent);
  var tip = document.getElementById('tip');
  var charts = Array.prototype.slice.call(document.querySelectorAll('svg.chart'));
  if (!tip || !charts.length || !data.window_ns) { return; }
  var at = null;
  function hide() {
    at = null; tip.hidden = true;
    charts.forEach(function (svg) { svg.querySelector('.cross').setAttribute('visibility', 'hidden'); });
  }
  function show(t, clientX, clientY) {
    var read = readout(data, t);
    at = read.t_ns;
    var x = data.left + at / data.window_ns * data.width;
    charts.forEach(function (svg) {
      var cross = svg.querySelector('.cross');
      cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('visibility', 'visible');
    });
    while (tip.firstChild) { tip.removeChild(tip.firstChild); }
    var when = document.createElement('div'); when.className = 'when'; when.textContent = (at / 1e9).toFixed(3) + ' s';
    tip.appendChild(when);
    read.rows.forEach(function (row) {
      var line = document.createElement('div'); line.className = 'row';
      if (row.colour) {
        var key = document.createElement('span'); key.className = 'key ' + row.colour + (row.dashed ? ' dashed' : '');
        line.appendChild(key);
      }
      var value = document.createElement('strong'); value.textContent = row.value; line.appendChild(value);
      var what = document.createElement('span'); what.className = 'what';
      var theirs = row.at === null ? null : (row.at / 1e9).toFixed(3);   // said only when it reads differently
      what.textContent = row.name + (theirs === null || theirs === (at / 1e9).toFixed(3) ? '' : ' (at ' + theirs + ' s)');
      line.appendChild(what);
      tip.appendChild(line);
    });
    tip.hidden = false;
    var box = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(window.innerWidth - box.width - 8, clientX + 14)) + 'px';
    tip.style.top = Math.max(8, Math.min(window.innerHeight - box.height - 8, clientY + 14)) + 'px';
  }
  charts.forEach(function (svg) {
    svg.addEventListener('pointermove', function (event) {
      var box = svg.getBoundingClientRect();
      var x = (event.clientX - box.left) * data.view / box.width;
      if (x < data.left - 4 || x > data.left + data.width + 4) { hide(); return; }
      show((x - data.left) / data.width * data.window_ns, event.clientX, event.clientY);
    });
    svg.addEventListener('pointerleave', hide);
    svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', function (event) {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') { return; }
      event.preventDefault();
      var box = svg.getBoundingClientRect();
      var t = moved(data, at, event.key === 'ArrowLeft' ? -1 : 1);
      show(t, box.left + (data.left + t / data.window_ns * data.width) * box.width / data.view, box.top + 24);
    });
  });
})();
"""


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
    parser = _Parser(prog="make_view.py", add_help=False, allow_abbrev=False, formatter_class=_Plain)
    parser.add_argument("page")
    for name in ("recording", "reference", "candidate", "result"):
        parser.add_argument("--" + name)
    try:
        args = parser.parse_args(argv)
        given = {name: getattr(args, name) for name in ("recording", "reference", "candidate", "result")}
        if not any(given.values()):
            raise _WrongCommandLine("give at least one file to show")
        if args.page.startswith("-"):
            raise _WrongCommandLine("the first argument is the page to write")
    except _WrongCommandLine as error:
        sys.stderr.write("%s\n%s" % (error, __doc__))
        return 2
    if os.path.lexists(args.page):
        sys.stderr.write("nothing written: %s is there already, and a page is never written over\n" % args.page)
        return 2
    try:
        text, problems, verdict = build(**given)
        # A text of a file can hold half of a character pair, which no file can hold: it becomes the replacement character.
        data = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode("utf-8")
    except NoPage as error:
        sys.stderr.write("nothing written: %s\n" % error)
        return 2
    except Exception as error:   # a fault of the view itself: it is said, and no page is left behind
        sys.stderr.write("nothing written: the view failed on these files (%s: %s)\n" % (type(error).__name__, error))
        return 2
    created = False
    try:
        with open(args.page, "xb") as out:
            created = True
            out.write(data)
    except OSError as error:
        left = ""
        if created:   # the page of this run only: an older page is never touched
            try:
                os.unlink(args.page)
            except OSError:
                left = "; a page that is not whole was left there"
        sys.stderr.write("nothing written: the page cannot be written: %s%s\n" % (error, left))
        return 2
    print("written  %s" % args.page)
    print("         verdict shown: %s%s" % (verdict, "".join("; " + problem for problem in problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
