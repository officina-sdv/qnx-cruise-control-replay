#!/usr/bin/env python3
"""Tests of make_view.py on the sample files of the formats and on changed copies of them."""
import contextlib
import html.parser
import importlib.util
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLES = HERE.parent / "interfaces" / "public" / "samples"
RECORDING = SAMPLES / "input-recording.valid.jsonl"
REFERENCE = SAMPLES / "output-capture.reference.valid.jsonl"
CANDIDATE = SAMPLES / "output-capture.candidate.valid.jsonl"
RESULT = SAMPLES / "comparison-result.valid.json"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


make_view = load("make_view_under_test", HERE / "make_view.py")
validate = load("validate_for_the_view_tests", HERE.parent / "interfaces" / "public" / "tools" / "validate.py")
compare = load("compare_for_the_view_tests", HERE.parent / "comparator" / "compare.py")


class Elements(html.parser.HTMLParser):
    """Every start tag of a page with its attributes, its text and its parent, and the text of the page."""

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.tags, self.text, self._skip, self._open = [], [], 0, []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        attrs["#tag"], attrs["#text"], attrs["#parent"] = tag, "", self._open[-1] if self._open else None
        self.tags.append((tag, attrs))
        self._open.append(attrs)
        self._skip += tag in ("script", "style")

    def handle_endtag(self, tag):
        self._skip -= tag in ("script", "style")
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index]["#tag"] == tag:
                del self._open[index:]
                break

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)
            for element in self._open:
                element["#text"] += data

    def panel_of(self, wanted):
        """The chart in which the first element with these attributes sits."""
        panel = None
        for name, attrs in self.tags:
            if name == "svg":
                panel = attrs.get("data-panel")
            if all(attrs.get(key) == value for key, value in wanted.items()):
                return panel
        return None

    def chart_of(self, element):
        """The name of the chart an element is drawn in, or None."""
        while element is not None and not (element["#tag"] == "svg" and element.get("class") == "chart"):
            element = element["#parent"]
        return element and element["data-panel"]

    def find(self, tag=None, **wanted):
        wanted = {name.replace("_", "-"): value for name, value in wanted.items()}
        return [attrs for name, attrs in self.tags if (tag is None or name == tag)
                and all(attrs.get(key) == value for key, value in wanted.items())]

    def children(self, parent, tag=None, **wanted):
        return [attrs for attrs in self.find(tag, **wanted) if attrs["#parent"] is parent]

    def rows(self, **wanted):
        """The texts of the cells of each table row with these attributes."""
        return [[cell["#text"].strip() for cell in self.children(row) if cell["#tag"] in ("td", "th")]
                for row in self.find("tr", **wanted)]

    def words(self):
        return " ".join(" ".join(self.text).split())


def lines_of(path):
    return [json.loads(line) for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines()]


def points(attrs):
    return [tuple(float(number) for number in pair.split(",")) for pair in attrs["points"].split()]


def malformed(sample):
    """Make a sample of a capture a malformed one: no value, and the text that came instead."""
    sample["value"], sample["raw"] = None, "?"


def mark_x(view, group):
    """Where the shape of an event or of a malformed value sits across the page."""
    return float(re.match(r"M(-?[0-9.]+) ", view.children(group, "path")[0]["d"]).group(1))


WINDOW = 4_000_000_000   # the length of the sample recording


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def page(self, **files):
        return make_view.page(**{name: str(path) for name, path in files.items()})

    def elements(self, **files):
        return Elements(self.page(**files))

    def write(self, name, objs):
        """A JSON Lines file from a list, or a JSON file from a dict."""
        path = self.dir / name
        text = json.dumps(objs) + "\n" if isinstance(objs, dict) else "".join(json.dumps(o) + "\n" for o in objs)
        path.write_text(text, encoding="utf-8")
        return path

    def changed(self, source, name, change):
        """A copy of a sample file after change(list of lines) has altered it."""
        objs = lines_of(source)
        change(objs)
        return self.write(name, objs)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = make_view.main([str(arg) for arg in argv])
        return status, out.getvalue() + err.getvalue()

    def data_of(self, **files):
        """What the page carries for the pointer."""
        page = self.page(**files)
        return json.loads(page.split('<script type="application/json" id="view-data">')[1].split("</script>")[0])

    def raw(self, name, objs):
        """A JSON Lines file whose texts are written as they are, not escaped."""
        path = self.dir / name
        path.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in objs), encoding="utf-8")
        return path

    def engaged_lost(self):
        """The sample recording with cruise engaged declared lost from 1 s to the end, 0.5 s after the engagement."""
        def change(objs):
            off = [o for o in objs if o.get("signal") == "cruise_engaged" and o["value"] is False]
            self.assertEqual(len(off), 1)
            objs.remove(off[0])
            objs[-1]["counts"]["cruise_engaged"] -= 1
            objs[0]["signal_loss"].append({"signal": "cruise_engaged", "from_ns": 1_000_000_000, "to_ns": None})
        path = self.changed(RECORDING, "engaged-lost.jsonl", change)
        self.assertEqual(list(validate.validate_file(str(path), "input-recording")), [])
        return path

    def short_recording(self, end_ns):
        """A valid recording of any length: one clock value and one speed value at time zero."""
        objs = lines_of(RECORDING)
        header, end = objs[0], objs[-1]
        header["signal_loss"] = []
        end["end_ns"], end["counts"] = end_ns, {"sim_time": 1, "vehicle_speed": 1, "speed_adjustment": 0, "cruise_engaged": 0}
        path = self.write("length-%d.jsonl" % end_ns, [header] + objs[1:3] + [end])
        self.assertEqual(list(validate.validate_file(str(path), "input-recording")), [])
        return path


class Signals(Case):
    """The inputs and the outputs of a run over time."""

    def setUp(self):
        super().setUp()
        self.view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE)

    def test_the_page_is_one_document_that_needs_nothing_from_outside(self):
        page = self.page(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE)
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertEqual(page.count("<html"), 1)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("src=", page)

    def test_every_numeric_signal_is_a_line_with_one_point_for_each_value(self):
        expected = {("recording", "sim_time"): 16, ("recording", "vehicle_speed"): 8,
                    ("reference", "target_speed"): 11, ("reference", "acceleration_request"): 11,
                    ("candidate", "target_speed"): 11, ("candidate", "acceleration_request"): 11}
        found = {(a["data-origin"], a["data-series"]): a for a in self.view.find("polyline", **{"class": "series"})}
        self.assertEqual(set(found), set(expected))
        for key, count in expected.items():
            self.assertEqual(len(points(found[key])), count, key)
            self.assertEqual(found[key]["data-count"], str(count), key)

    def test_a_value_sits_at_its_time(self):
        line = self.view.find("polyline", data_origin="reference", data_series="target_speed")[0]
        first = lines_of(REFERENCE)[1]
        self.assertEqual(first["signal"], "target_speed")
        self.assertAlmostEqual(points(line)[0][0], make_view.x_of(first["t_ns"], 4_000_000_000), places=1)
        self.assertAlmostEqual(make_view.x_of(0, 4_000_000_000), make_view.PLOT_LEFT)
        self.assertAlmostEqual(make_view.x_of(4_000_000_000, 4_000_000_000), make_view.PLOT_LEFT + make_view.PLOT_WIDTH)

    def test_a_larger_value_sits_higher(self):
        line = points(self.view.find("polyline", data_origin="recording", data_series="vehicle_speed")[0])
        values = [o["value"] for o in lines_of(RECORDING)[1:-1] if o["signal"] == "vehicle_speed"]
        for (_, y_a), (_, y_b), a, b in zip(line, line[1:], values, values[1:]):
            self.assertEqual((y_a > y_b) - (y_a < y_b), (a < b) - (a > b))

    def test_the_two_speeds_share_one_panel_and_the_acceleration_has_its_own(self):
        panels = {a["data-panel"] for a in self.view.find("svg", **{"class": "chart"})}
        self.assertEqual(panels, {"speed", "acceleration", "clock", "events"})
        home = {"vehicle_speed": "speed", "target_speed": "speed", "acceleration_request": "acceleration",
                "sim_time": "clock", "cancel": "events", "speed_adjustment": "events"}
        drawn = self.view.find("polyline", **{"class": "series"}) + self.view.find("g", **{"class": "event"})
        self.assertEqual({element["data-series"] for element in drawn}, set(home))
        for element in drawn:
            self.assertEqual(self.view.chart_of(element), home[element["data-series"]], element["data-series"])
        self.assertEqual(self.view.chart_of(self.view.find("rect", **{"class": "engaged"})[0]), "events")

    def test_the_time_axis_names_the_time_at_each_tick(self):
        for chart in self.view.find("svg", **{"class": "chart"}):
            labels = self.view.children(chart, "text", text_anchor="middle", **{"class": "axis"})
            self.assertGreaterEqual(len(labels), 4, chart["data-panel"])
            self.assertEqual(float(labels[0]["#text"]), 0.0)
            for label in labels:
                self.assertAlmostEqual(float(label["x"]), make_view.x_of(float(label["#text"]) * 1e9, WINDOW), places=1)

    def test_the_value_axis_names_the_value_at_each_line(self):
        chart = self.view.find("svg", data_panel="speed")[0]
        labels = self.view.children(chart, "text", text_anchor="end", **{"class": "axis"})
        grid = self.view.children(chart, "line", **{"class": "grid"})
        self.assertGreaterEqual(len(labels), 3)
        self.assertEqual(len(grid), len(labels))
        for label, line in zip(labels, grid):   # each name sits at its line
            self.assertAlmostEqual(float(label["y"]) - float(line["y1"]), 4.0, places=1)
        (low, y_low), (high, y_high) = [(float(labels[i]["#text"]), float(grid[i]["y1"])) for i in (0, -1)]
        self.assertLess(low, high)
        self.assertAlmostEqual(y_low, float(chart["viewbox"].split()[3]) - make_view.BOTTOM, places=1)   # the axis fills the chart
        self.assertAlmostEqual(y_high, make_view.TOP, places=1)
        line = points(self.view.find("polyline", data_origin="recording", data_series="vehicle_speed")[0])
        values = [o["value"] for o in lines_of(RECORDING)[1:-1] if o["signal"] == "vehicle_speed"]
        self.assertEqual(len(line), len(values))
        for (_, y), value in zip(line, values):
            self.assertAlmostEqual(y, y_low + (value - low) / (high - low) * (y_high - y_low), places=1)

    def test_an_event_is_drawn_at_its_time(self):
        marks = self.view.find("g", **{"class": "event"})
        self.assertEqual(len(marks), 7)   # one speed adjustment, three cancel values in each capture
        for mark in marks:
            self.assertAlmostEqual(mark_x(self.view, mark), make_view.x_of(int(mark["data-t-ns"]), WINDOW), places=1)
        span = self.view.find("rect", **{"class": "engaged"})[0]
        start, stop = int(span["data-from-ns"]), int(span["data-to-ns"])
        self.assertAlmostEqual(float(span["x"]), make_view.x_of(start, WINDOW), places=1)
        self.assertAlmostEqual(float(span["x"]) + float(span["width"]), make_view.x_of(stop, WINDOW), places=1)

    def test_the_table_gives_each_value_of_a_capture_with_its_time(self):
        for origin, path in (("reference", REFERENCE), ("candidate", CANDIDATE)):
            for signal in ("target_speed", "acceleration_request", "cancel"):
                rows = self.view.rows(data_origin=origin, data_series=signal)
                samples = [o for o in lines_of(path)[1:-1] if o["signal"] == signal]
                self.assertEqual([row[2] for row in rows], ["%.3f s" % (o["t_ns"] / 1e9) for o in samples])
                for row, sample in zip(rows, samples):
                    if signal == "cancel":
                        self.assertEqual(row[3], "true" if sample["value"] else "false")
                    else:
                        self.assertEqual(float(row[3]), sample["value"])

    def test_the_summary_of_a_line_gives_its_first_last_smallest_and_largest(self):
        samples = [o for o in lines_of(RECORDING)[1:-1] if o["signal"] == "vehicle_speed"]
        values = [o["value"] for o in samples]
        self.assertNotEqual(min(values), max(values))
        row = self.view.rows(data_summary="vehicle_speed")[0]
        self.assertEqual((int(row[1]), row[2], row[3]), (len(values), "%.3f s" % (samples[0]["t_ns"] / 1e9),
                                                         "%.3f s" % (samples[-1]["t_ns"] / 1e9)))
        self.assertEqual((float(row[4]), float(row[5])), (min(values), max(values)))

    def test_a_value_is_written_in_full(self):
        def change(objs):
            [o for o in objs if o.get("signal") == "target_speed"][2]["value"] = 60.00000123
        view = self.elements(reference=self.changed(REFERENCE, "fine.jsonl", change))
        self.assertIn("60.00000123", [row[3] for row in view.rows(data_origin="reference", data_series="target_speed")])
        self.assertEqual(view.rows(data_summary="target_speed")[0][5], "60.00000123")

    def test_cruise_engaged_is_a_span_and_the_other_events_are_marks(self):
        recording = lines_of(RECORDING)[1:-1]
        on = [o["t_ns"] for o in recording if o["signal"] == "cruise_engaged" and o["value"]]
        off = [o["t_ns"] for o in recording if o["signal"] == "cruise_engaged" and not o["value"]]
        spans = self.view.find("rect", **{"class": "engaged"})
        self.assertEqual([(s["data-from-ns"], s["data-to-ns"]) for s in spans], [(str(on[0]), str(off[0]))])
        adjustments = self.view.find(data_series="speed_adjustment", **{"class": "event"})
        self.assertEqual([(a["data-t-ns"], a["data-value"]) for a in adjustments],
                         [(str(o["t_ns"]), str(o["value"])) for o in recording if o["signal"] == "speed_adjustment"])
        for origin, path in (("reference", REFERENCE), ("candidate", CANDIDATE)):
            cancels = self.view.find(data_series="cancel", data_origin=origin, **{"class": "event"})
            self.assertEqual(sorted((c["data-t-ns"], c["data-value"]) for c in cancels),
                             sorted((str(o["t_ns"]), "true" if o["value"] else "false")
                                    for o in lines_of(path)[1:-1] if o["signal"] == "cancel"))

    def test_a_true_cancel_is_drawn_over_a_false_one(self):
        def change(objs):   # true, then false 1 ms later: the two marks lie on each other
            cancels = [o for o in objs if o.get("signal") == "cancel"]
            cancels[0]["value"], cancels[1]["value"] = True, False
            cancels[1]["t_ns"] = cancels[0]["t_ns"] + 1_000_000
            objs[1:-1] = sorted(objs[1:-1], key=lambda o: o["t_ns"])
        path = self.changed(REFERENCE, "reference.jsonl", change)
        self.assertEqual(list(validate.validate_output_capture(path)), [])
        values = [c["data-value"] for c in self.elements(reference=path).find(data_series="cancel", **{"class": "event"})]
        self.assertIn("true", values)
        self.assertIn("false", values)
        self.assertEqual(values, sorted(values))   # every false before every true: the later one is on top

    def test_the_event_rows_say_what_they_hold(self):
        words = self.view.words()
        self.assertIn("0.500 s to 3.500 s", words)
        self.assertIn("1 value", words)
        for path in (REFERENCE, CANDIDATE):
            cancels = [o["value"] for o in lines_of(path)[1:-1] if o["signal"] == "cancel"]
            self.assertIn("%d true, %d false" % (cancels.count(True), cancels.count(False)), words)
        for text in ("cancel true", "cancel false", "speed adjustment, km/h"):
            self.assertIn(text, words)

    def test_a_confirmed_false_does_not_start_an_engagement(self):
        def change(objs):   # "not engaged" said once more at 0.25 s, before the engagement at 0.5 s
            for sample in [o for o in objs if o.get("signal") == "cruise_engaged"]:
                sample["seq"] += 1
            objs.append({"type": "sample", "t_ns": 250_000_000, "signal": "cruise_engaged", "seq": 0, "value": False})
            end = objs.pop(-2)
            objs[1:] = sorted(objs[1:], key=lambda o: (o["t_ns"], o["signal"] != "sim_time"))
            objs.append(end)
            end["counts"]["cruise_engaged"] += 1
        path = self.changed(RECORDING, "recording.jsonl", change)
        self.assertEqual(list(validate.validate_input_recording(path)), [])
        spans = self.elements(recording=path).find("rect", **{"class": "engaged"})
        self.assertEqual([(s["data-from-ns"], s["data-to-ns"]) for s in spans], [("500000000", "3500000000")])

    def test_an_engagement_that_does_not_end_runs_to_the_end(self):
        def change(objs):
            gone = [o for o in objs if o.get("signal") == "cruise_engaged" and o["value"] is False]
            objs.remove(gone[0])
            objs[-1]["counts"]["cruise_engaged"] -= 1
        path = self.changed(RECORDING, "recording.jsonl", change)
        self.assertEqual(list(validate.validate_input_recording(path)), [])
        span = self.elements(recording=path).find("rect", **{"class": "engaged"})[0]
        self.assertEqual(span["data-to-ns"], "end")

    def test_a_single_value_is_a_dot(self):
        def change(objs):
            for sample in [o for o in objs if o.get("signal") == "target_speed" and o["seq"] > 0]:
                objs.remove(sample)
            objs[-1]["counts"]["target_speed"] = 1
        path = self.changed(REFERENCE, "reference.jsonl", change)
        self.assertEqual(list(validate.validate_output_capture(path)), [])
        view = self.elements(reference=path)
        self.assertEqual(len(view.find("circle", data_origin="reference", data_series="target_speed", **{"class": "dot"})), 1)
        self.assertEqual(view.find("polyline", data_origin="reference", data_series="target_speed"), [])
        self.assertEqual(view.find("circle", data_origin="reference", data_series="acceleration_request", **{"class": "dot"}), [])

    def test_the_units_are_named(self):
        words = self.view.words()
        for text in ("Speed, km/h", "Acceleration request, m/s\u00b2", "Simulation clock, s"):
            self.assertIn(text, words)

    def test_each_line_is_named_in_a_legend(self):
        words = self.view.words()
        for name in ("vehicle speed", "target speed, reference", "target speed, candidate",
                     "acceleration request, reference", "acceleration request, candidate"):
            self.assertIn(name, words)

    def test_the_values_are_in_the_page_for_the_pointer_and_as_a_table(self):
        page = self.page(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE)
        data = json.loads(page.split('<script type="application/json" id="view-data">')[1].split("</script>")[0])
        speed = [s for s in data["series"] if s["origin"] == "recording" and s["signal"] == "vehicle_speed"][0]
        self.assertEqual(speed["points"], [[o["t_ns"], o["value"]] for o in lines_of(RECORDING)[1:-1]
                                           if o["signal"] == "vehicle_speed"])
        rows = self.view.find("tr", data_origin="candidate")
        self.assertEqual(len(rows), 25)
        self.assertEqual(len(self.view.find("tr", data_origin="recording", data_series="speed_adjustment")), 1)

    def test_only_a_recording_gives_a_page_that_says_what_is_missing(self):
        view = self.elements(recording=RECORDING)
        self.assertEqual({a["data-origin"] for a in view.find("polyline", **{"class": "series"})}, {"recording"})
        self.assertIn("No reference capture was given", view.words())
        self.assertIn("No comparison result was given", view.words())

    def test_only_captures_give_a_page_too(self):
        view = self.elements(reference=REFERENCE, candidate=CANDIDATE)
        self.assertEqual({a["data-origin"] for a in view.find("polyline", **{"class": "series"})}, {"reference", "candidate"})
        self.assertIn("No input recording was given", view.words())

    def test_text_from_the_files_cannot_become_markup(self):
        def change(objs):
            objs[0]["notes"] = 'made by <img src=x onerror=alert(1)> & "friends" </script><script>alert(2)</script>'
            objs[0]["settings"] = {"<b>map</b>": "<i>town</i>"}
        path = self.changed(RECORDING, "recording.jsonl", change)
        self.assertEqual(list(validate.validate_input_recording(path)), [])
        page = make_view.page(recording=str(path))
        self.assertNotIn("<img", page)
        self.assertNotIn("<b>map", page)
        self.assertNotIn("<i>town", page)
        self.assertEqual(page.count("<script"), 2)   # the data and the pointer code, nothing from the file
        self.assertIn("made by <img src=x onerror=alert(1)>", Elements(page).words())

    def test_text_of_a_file_inside_a_message_cannot_become_markup(self):
        def change(objs):
            objs[0]["<b>bold</b>"] = 1
        bad = self.changed(CANDIDATE, "bad.jsonl", change)
        criteria = self.write("criteria.json", json.loads(RESULT.read_text(encoding="utf-8"))["criteria"])
        result = compare.compare(str(REFERENCE), str(bad), str(criteria), str(RECORDING))
        self.assertEqual(result["verdict"], "invalid")
        self.assertIn("<b>bold</b>", " ".join(result["reasons"]))
        page = make_view.page(recording=str(RECORDING), reference=str(REFERENCE), candidate=str(bad),
                              result=str(self.write("result.json", result)))
        self.assertNotIn("<b>bold", page)
        self.assertEqual(Elements(page).words().count("<b>bold</b>"), 2)   # in the warning about the file and in the reason

    def test_both_colour_schemes_are_in_the_page(self):
        page = self.page(recording=RECORDING)
        self.assertIn("prefers-color-scheme: dark", page)
        self.assertIn('[data-theme="dark"]', page)


class Fault(Case):
    """A declared interruption of a signal is marked."""

    def test_the_interruption_of_the_sample_is_a_band_in_every_panel(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE)
        bands = view.find("rect", **{"class": "loss"})
        self.assertEqual(len(bands), 4)
        for band in bands:
            self.assertEqual((band["data-signal"], band["data-from-ns"], band["data-to-ns"]),
                             ("vehicle_speed", "2000000000", "end"))
            self.assertAlmostEqual(float(band["x"]), make_view.x_of(2_000_000_000, 4_000_000_000), places=1)
            self.assertAlmostEqual(float(band["x"]) + float(band["width"]), make_view.PLOT_LEFT + make_view.PLOT_WIDTH, places=1)
        self.assertIn("no vehicle_speed, declared", view.words())
        self.assertIn("2.000 s to the end", view.words())

    def test_an_interruption_with_an_end_stops_there(self):
        def change(objs):
            objs[0]["signal_loss"] = [{"signal": "vehicle_speed", "from_ns": 2_000_000_000, "to_ns": 3_000_000_000}]
        path = self.changed(RECORDING, "recording.jsonl", change)
        self.assertEqual(list(validate.validate_input_recording(path)), [])
        view = self.elements(recording=path)
        band = view.find("rect", **{"class": "loss"})[0]
        self.assertEqual(band["data-to-ns"], "3000000000")
        self.assertAlmostEqual(float(band["width"]), make_view.PLOT_WIDTH / 4, places=1)
        self.assertIn("2.000 s to 3.000 s", view.words())

    def test_a_line_is_broken_where_its_signal_is_declared_lost(self):
        def change(objs):
            objs[0]["signal_loss"] = [{"signal": "vehicle_speed", "from_ns": 800_000_000, "to_ns": 900_000_000}]
        path = self.changed(RECORDING, "recording.jsonl", change)
        self.assertEqual(list(validate.validate_input_recording(path)), [])
        view = self.elements(recording=path)
        parts = view.find("polyline", data_origin="recording", data_series="vehicle_speed")
        self.assertEqual([len(points(part)) for part in parts], [4, 4])
        self.assertEqual([part["data-count"] for part in parts], ["4", "4"])
        self.assertLess(points(parts[0])[-1][0], make_view.x_of(800_000_000, 4_000_000_000))
        self.assertGreater(points(parts[1])[0][0], make_view.x_of(900_000_000, 4_000_000_000))
        self.assertEqual(len(view.find("polyline", data_origin="recording", data_series="sim_time")), 1)

    def test_a_recording_without_an_interruption_has_no_band(self):
        def change(objs):
            objs[0]["signal_loss"] = []
        path = self.changed(RECORDING, "recording.jsonl", change)
        view = self.elements(recording=path)
        self.assertEqual(view.find("rect", **{"class": "loss"}), [])
        self.assertNotIn("declared", view.words())

    def test_captures_without_their_recording_cannot_show_the_interruption_and_say_so(self):
        view = self.elements(reference=REFERENCE)
        self.assertEqual(view.find("rect", **{"class": "loss"}), [])
        self.assertIn("No input recording was given", view.words())

    def test_cruise_engaged_that_is_declared_lost_is_not_drawn_as_engaged_from_there(self):
        spans = self.elements(recording=self.engaged_lost()).find("rect", **{"class": "engaged"})
        self.assertEqual([(s["data-from-ns"], s["data-to-ns"]) for s in spans], [("500000000", "1000000000")])


@unittest.skipUnless(shutil.which("node"), "node is not installed: the code of the pointer was not run")
class Pointer(Case):
    """What the page says under the pointer. The code of the page is run with node."""

    def node(self, call, data, *numbers):
        """What a function of the page answers. A number may be None."""
        code = make_view.READOUT + "\nvar a = process.argv.slice(1).map(function (x) { return JSON.parse(x); });" \
            "\nconsole.log(JSON.stringify(%s(a[0], a[1], a[2])));" % call
        done = subprocess.run(["node", "-e", code, json.dumps(data)] + [json.dumps(n) for n in numbers],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def read(self, data, t_ns):
        answer = self.node("readout", data, t_ns)
        return answer["t_ns"], {row["name"]: row for row in answer["rows"]}

    def readout(self, t_ns, **files):
        self.assertIn(make_view.READOUT, self.page(**files))
        return self.read(self.data_of(**files), t_ns)

    def one_line(self, points, losses=(), origin="reference", signal="target_speed"):
        """The data of a page with one line."""
        return {"window_ns": WINDOW, "losses": [list(loss) for loss in losses], "engaged": None, "series": [
            {"origin": origin, "signal": signal, "panel": "speed", "name": make_view.label(origin, signal),
             "colour": make_view.COLOUR[origin], "step_ns": 250_000_000, "points": [list(point) for point in points]}]}

    def test_at_a_value_the_readout_gives_it(self):
        t_ns, rows = self.readout(1_000_000_000, recording=RECORDING)
        self.assertEqual(t_ns, 1_000_000_000)
        self.assertEqual((rows["vehicle speed"]["value"], rows["vehicle speed"]["at"]), ("49.8", None))

    def test_the_pointer_snaps_to_the_nearest_value(self):
        for asked in (1_004_000_000, 996_000_000):
            self.assertEqual(self.readout(asked, recording=RECORDING)[0], 1_000_000_000)

    def test_the_pointer_stays_inside_the_run(self):
        self.assertEqual(self.readout(-5_000_000_000, recording=RECORDING)[0], 0)
        last = max(o["t_ns"] for o in lines_of(RECORDING)[1:-1] if o["signal"] in ("sim_time", "vehicle_speed"))
        self.assertEqual(self.readout(9_000_000_000, recording=RECORDING)[0], last)

    def test_inside_a_declared_interruption_the_signal_is_withheld(self):
        t_ns, rows = self.readout(3_000_000_000, recording=RECORDING)
        self.assertEqual(t_ns, 3_000_000_000)
        self.assertEqual(rows["vehicle speed, declared"]["value"], "withheld")
        self.assertNotIn("vehicle speed", rows)
        self.assertEqual(rows["simulation clock"]["at"], None)
        self.assertNotIn(rows["simulation clock"]["value"], ("withheld", "no value"))

    def test_before_the_interruption_the_signal_is_not_withheld(self):
        t_ns, rows = self.readout(1_750_000_000, recording=RECORDING)
        self.assertEqual(rows["vehicle speed"]["value"], "52.1")

    def test_between_two_values_before_the_interruption_the_signal_is_not_withheld(self):
        times = [o["t_ns"] for o in lines_of(REFERENCE)[1:-1] if 1_750_000_000 < o["t_ns"] < 2_000_000_000]
        self.assertTrue(times)   # a time at which the capture has a value and the vehicle speed has none
        t_ns, rows = self.readout(times[0], recording=RECORDING, reference=REFERENCE)
        self.assertEqual(t_ns, times[0])
        self.assertEqual((rows["vehicle speed"]["value"], rows["vehicle speed"]["at"]), ("52.1", 1_750_000_000))

    def test_outside_its_values_a_line_has_no_value(self):
        first = [o for o in lines_of(REFERENCE)[1:-1] if o["signal"] == "target_speed"][0]["t_ns"]
        self.assertGreater(first, 500_000_000)
        t_ns, rows = self.readout(0, recording=RECORDING, reference=REFERENCE)
        self.assertEqual(t_ns, 0)
        self.assertEqual(rows["target speed, reference"]["value"], "no value")
        self.assertEqual(rows["vehicle speed"]["value"], "50")

    def test_just_before_its_first_value_a_line_gives_that_value_with_its_time(self):
        samples = [o for o in lines_of(REFERENCE)[1:-1] if o["signal"] == "target_speed"]
        first, step = samples[0], samples[1]["t_ns"] - samples[0]["t_ns"]
        self.assertTrue(first["t_ns"] - step <= 500_000_000 < first["t_ns"])
        t_ns, rows = self.readout(500_000_000, recording=RECORDING, reference=REFERENCE)
        self.assertEqual(t_ns, 500_000_000)
        self.assertEqual((float(rows["target speed, reference"]["value"]), rows["target speed, reference"]["at"]),
                         (first["value"], first["t_ns"]))

    def test_between_values_the_nearest_is_given_with_its_time(self):
        samples = [o for o in lines_of(REFERENCE)[1:-1] if o["signal"] == "acceleration_request"]
        near = min(samples, key=lambda o: abs(o["t_ns"] - 1_000_000_000))
        self.assertNotEqual(near["t_ns"], 1_000_000_000)
        t_ns, rows = self.readout(1_000_000_000, recording=RECORDING, reference=REFERENCE)
        self.assertEqual(t_ns, 1_000_000_000)
        row = rows["acceleration request, reference"]
        self.assertEqual(row["at"], near["t_ns"])
        self.assertEqual(float(row["value"]), round(near["value"], 4))

    def test_cruise_engaged_is_read_from_its_spans(self):
        self.assertEqual(self.readout(1_000_000_000, recording=RECORDING)[1]["cruise engaged"]["value"], "yes")
        self.assertEqual(self.readout(250_000_000, recording=RECORDING)[1]["cruise engaged"]["value"], "no")
        self.assertEqual(self.readout(3_750_000_000, recording=RECORDING)[1]["cruise engaged"]["value"], "no")
        self.assertNotIn("cruise engaged", self.readout(1_000_000_000, reference=REFERENCE)[1])

    def test_the_candidate_is_keyed_with_a_dashed_line(self):
        rows = self.readout(1_000_000_000, reference=REFERENCE, candidate=CANDIDATE)[1]
        self.assertEqual((rows["target speed, candidate"]["dashed"], rows["target speed, reference"]["dashed"]), (True, False))
        self.assertEqual((rows["target speed, candidate"]["colour"], rows["target speed, reference"]["colour"]), ("s3", "s2"))

    def test_a_malformed_value_reads_malformed(self):
        def change(objs):
            malformed([o for o in objs if o.get("signal") == "target_speed"][4])
        capture = self.changed(CANDIDATE, "malformed.jsonl", change)
        t_ns = [o for o in lines_of(capture) if o.get("signal") == "target_speed"][4]["t_ns"]
        at, rows = self.readout(t_ns, candidate=capture)
        self.assertEqual((at, rows["target speed, candidate"]["value"]), (t_ns, "malformed"))
        self.assertNotIn(rows["acceleration request, candidate"]["value"], ("malformed", "no value"))

    def test_a_value_that_the_readout_rounds_is_marked_so(self):
        data = self.one_line([(1_000_000_000, 60.00000123), (2_000_000_000, 15.5), (3_000_000_000, 1.7e308)])
        for t_ns, text in ((1_000_000_000, "\u2248 60"), (2_000_000_000, "15.5"), (3_000_000_000, "1.7e+308")):
            self.assertEqual(self.read(data, t_ns)[1]["target speed, reference"]["value"], text)

    def test_at_the_end_of_an_interruption_the_signal_is_no_longer_withheld(self):
        data = self.one_line([(0, 50.0), (900_000_000, 50.0), (3_000_000_000, 51.0)], origin="recording", signal="vehicle_speed",
                             losses=[("vehicle_speed", 1_000_000_000, 2_000_000_000)])
        data["series"].append(self.one_line([(1_500_000_000, 1.0), (2_000_000_000, 2.0)])["series"][0])
        at, rows = self.read(data, 1_500_000_000)
        self.assertEqual((at, rows["vehicle speed, declared"]["value"]), (1_500_000_000, "withheld"))
        at, rows = self.read(data, 2_000_000_000)   # the interruption covers every time before its end, not the end
        self.assertEqual(at, 2_000_000_000)
        self.assertNotIn("vehicle speed, declared", rows)
        self.assertEqual((rows["vehicle speed"]["value"], rows["vehicle speed"]["at"]), ("51", 3_000_000_000))

    def test_cruise_engaged_that_is_declared_lost_reads_withheld(self):
        lost = self.engaged_lost()
        self.assertEqual(self.readout(750_000_000, recording=lost)[1]["cruise engaged"]["value"], "yes")
        rows = self.readout(2_000_000_000, recording=lost)[1]
        self.assertEqual(rows["cruise engaged, declared"]["value"], "withheld")
        self.assertNotIn("cruise engaged", rows)

    def test_cruise_engaged_ends_at_the_time_of_its_end(self):
        data = self.one_line([(500_000_000, 1.0), (1_500_000_000, 2.0)], origin="recording", signal="vehicle_speed")
        data["engaged"] = [[500_000_000, 1_500_000_000]]
        self.assertEqual(self.read(data, 500_000_000)[1]["cruise engaged"]["value"], "yes")
        self.assertEqual(self.read(data, 1_500_000_000)[1]["cruise engaged"]["value"], "no")

    def test_an_arrow_key_moves_to_another_value_however_far_it_is(self):
        data = self.one_line([(550_000_000, 1.0), (800_000_000, 2.0), (3_050_000_000, 3.0)])
        self.assertEqual(self.node("moved", data, 800_000_000, 1), 3_050_000_000)
        self.assertEqual(self.node("moved", data, 3_050_000_000, -1), 800_000_000)
        self.assertEqual(self.node("moved", data, 800_000_000, -1), 550_000_000)
        self.assertEqual(self.node("moved", data, 3_050_000_000, 1), 3_050_000_000)   # there is nothing further
        self.assertEqual(self.node("moved", data, 550_000_000, -1), 550_000_000)

    def test_an_arrow_key_moves_on_the_page_of_the_samples(self):
        data = self.data_of(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE)
        times = sorted({point[0] for one in data["series"] for point in one["points"]})
        at = times[0]
        walked = [at]
        for _ in range(len(times) + 3):
            at = self.node("moved", data, at, 1)
            if at == walked[-1]:
                break
            walked.append(at)
        self.assertEqual(walked, times)   # every time that has a value, once, in order

    def test_an_arrow_key_moves_by_a_two_hundredth_of_the_run_where_values_are_close(self):
        data = self.one_line([(t, 1.0) for t in range(0, WINDOW + 1, 1_000_000)])
        self.assertEqual(self.node("moved", data, 1_000_000_000, 1), 1_020_000_000)
        self.assertEqual(self.node("moved", data, 1_000_000_000, -1), 980_000_000)

    def test_the_first_arrow_key_shows_the_middle_of_the_run(self):
        data = self.one_line([(550_000_000, 1.0), (800_000_000, 2.0), (3_050_000_000, 3.0)])
        for direction in (1, -1):
            self.assertEqual(self.node("moved", data, None, direction), 3_050_000_000)   # the value nearest to 2 s

    def test_the_page_moves_the_pointer_with_that_code(self):
        self.assertIn("moved(data, at, ", make_view.SCRIPT)


class Verdict(Case):
    """The verdict and the identity of the runs, from the comparison result."""

    def invalid_verdict(self):
        cut = self.changed(CANDIDATE, "cut.jsonl", lambda objs: objs.pop())
        result = compare.compare(str(REFERENCE), str(cut), str(self.criteria()), str(RECORDING))
        self.assertEqual(result["verdict"], "invalid")
        return cut, self.write("invalid-verdict.json", result)

    def criteria(self, difference=0.1):
        criteria = json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]
        criteria["signals"]["acceleration_request"]["max_abs_difference"] = difference
        return self.write("criteria-%s.json" % difference, criteria)

    def test_a_pass_is_shown_with_a_sign_and_the_word(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)
        section = view.find("section", id="verdict")[0]
        self.assertEqual(section["data-verdict"], "pass")
        self.assertEqual(len(view.find("span", **{"class": "status-sign pass"})), 1)
        self.assertIn("Verdict: pass", view.words())
        self.assertIn("example-comparison-1", view.words())

    def test_an_invalid_verdict_is_shown_with_its_reasons(self):
        cut, result = self.invalid_verdict()
        self.assertEqual(list(validate.validate_file(str(result), "comparison-result")), [])
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=cut, result=result)
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "invalid")
        self.assertEqual(len(view.find("span", **{"class": "status-sign invalid"})), 1)
        self.assertIn("Verdict: invalid", view.words())
        self.assertIn("C-1", view.words())
        self.assertNotIn("Verdict: pass", view.words())

    def test_a_fail_is_shown_with_the_signal_that_did_not_meet_the_criteria(self):
        def change(objs):
            sample = [o for o in objs if o.get("signal") == "acceleration_request"][3]
            sample["value"] += 1.0
        worse = self.changed(CANDIDATE, "worse.jsonl", change)
        result = compare.compare(str(REFERENCE), str(worse), str(self.criteria()), str(RECORDING))
        self.assertEqual(result["verdict"], "fail")
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=worse,
                             result=self.write("fail.json", result))
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "fail")
        row = view.find("tr", data_check="acceleration_request")[0]
        self.assertEqual(row["data-met"], "false")
        check = [c for c in result["checks"] if c["signal"] == "acceleration_request"][0]
        with_one = check["reference_compared"] - check["reference_unmatched"]
        self.assertNotEqual(with_one, check["reference_unmatched"])
        self.assertIn("%d of %d" % (with_one, check["reference_compared"]), view.words())
        self.assertIsNone(re.search(r"\b%d of %d\b" % (check["reference_unmatched"], check["reference_compared"]), view.words()))
        self.assertEqual(view.find("tr", data_check="target_speed")[0]["data-met"], "true")
        self.assertIn("Verdict: fail", view.words())

    def failing(self):
        def change(objs):
            sample = [o for o in objs if o.get("signal") == "acceleration_request"][3]
            sample["value"] += 1.0
        worse = self.changed(CANDIDATE, "worse.jsonl", change)
        result = compare.compare(str(REFERENCE), str(worse), str(self.criteria()), str(RECORDING))
        self.assertEqual(result["verdict"], "fail")
        return worse, result, self.write("fail.json", result)

    def test_the_first_value_without_a_counterpart_is_marked_in_the_chart_of_its_signal(self):
        worse, result, path = self.failing()
        first = {check["signal"]: check["first_unmatched_ns"] for check in result["checks"]}
        self.assertEqual([signal for signal, t_ns in first.items() if t_ns is not None], ["acceleration_request"])
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=worse, result=path)
        marks = view.find("line", **{"class": "unmatched"})
        self.assertEqual([(m["data-signal"], m["data-t-ns"]) for m in marks],
                         [("acceleration_request", str(first["acceleration_request"]))])
        self.assertEqual(view.panel_of({"class": "unmatched"}), "acceleration")
        self.assertAlmostEqual(float(marks[0]["x1"]), make_view.x_of(first["acceleration_request"], 4_000_000_000), places=1)
        self.assertIn("first value without a counterpart: acceleration request at %.3f s" % (first["acceleration_request"] / 1e9),
                      view.words())

    def test_a_pass_has_no_such_mark(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)
        self.assertEqual(view.find("line", **{"class": "unmatched"}), [])
        self.assertNotIn("first value without a counterpart", view.words())

    def test_the_mark_of_a_result_about_other_files_is_not_drawn(self):
        worse, result, path = self.failing()
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=path)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)
        self.assertEqual(view.find("line", **{"class": "unmatched"}), [])
        self.assertNotIn("first value without a counterpart:", view.words())

    def test_the_criteria_and_the_counts_of_each_check_are_shown(self):
        words = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT).words()
        for text in ("100 ms", "0.5", "0.1", "Largest replay lateness allowed: 1 ms.", "11 of 11", "3 of 3"):
            self.assertIn(text, words)

    def test_live_or_replay_and_the_identity_of_each_run_are_shown(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)
        reference = view.find("tr", data_identity="reference")
        self.assertEqual({row["data-member"]: row["data-value"] for row in reference}["source"], "live")
        candidate = {row["data-member"]: row["data-value"] for row in view.find("tr", data_identity="candidate")}
        self.assertEqual(candidate["source"], "replay")
        self.assertEqual(candidate["run_id"], "example-target-run-1")
        self.assertEqual(candidate["target"], "qnx 8.0, aarch64, board, example board")
        self.assertEqual(candidate["started_before_zero"], "2.000 s")
        self.assertEqual(candidate["replay"], "27 values published, largest lateness 0.400 ms")
        self.assertEqual(candidate["sha256"], make_view.checksum(CANDIDATE.read_bytes()))
        recording = {row["data-member"]: row["data-value"] for row in view.find("tr", data_identity="recording")}
        self.assertEqual(recording["run_id"], "example-simulation-run-1")
        self.assertEqual(recording["sha256"], make_view.checksum(RECORDING.read_bytes()))

    def test_made_up_data_is_labelled(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)
        self.assertEqual(len(view.find("p", **{"class": "banner synthetic"})), 1)
        self.assertIn("Synthetic", view.words())

    def test_a_result_that_only_marks_itself_synthetic_does_not_call_the_runs_made_up(self):
        def real(objs):
            objs[0]["synthetic"] = False
        recording = self.changed(RECORDING, "real-recording.jsonl", real)

        def of_it(objs):
            objs[0]["synthetic"] = False
            objs[0]["input_recording"].update(synthetic=False, sha256=make_view.checksum(recording.read_bytes()))
        reference = self.changed(REFERENCE, "real-reference.jsonl", of_it)
        candidate = self.changed(CANDIDATE, "real-candidate.jsonl", of_it)
        for path in (reference, candidate):
            self.assertEqual(list(validate.validate_output_capture(path)), [])
        good = compare.compare(str(reference), str(candidate), str(self.criteria()), str(recording))
        self.assertEqual((good["verdict"], good["synthetic"]), ("pass", False))
        view = self.elements(recording=recording, reference=reference, candidate=candidate, result=self.write("good.json", good))
        self.assertEqual(view.find("p", **{"class": "banner synthetic"}), [])

        cut = self.changed(candidate, "real-cut.jsonl", lambda objs: objs.pop())
        result = compare.compare(str(reference), str(cut), str(self.criteria()), str(recording))
        self.assertEqual((result["verdict"], result["synthetic"]), ("invalid", True))
        view = self.elements(recording=recording, reference=reference, candidate=cut, result=self.write("result.json", result))
        self.assertEqual(len(view.find("p", **{"class": "banner synthetic"})), 1)
        self.assertIn("The comparison result is marked synthetic", view.words())
        self.assertNotIn("made up, not a run", view.words())

    def test_data_of_a_real_run_is_not_labelled_as_made_up(self):
        def real(objs):
            objs[0]["synthetic"] = False
        path = self.changed(RECORDING, "recording.jsonl", real)
        self.assertEqual(self.elements(recording=path).find("p", **{"class": "banner synthetic"}), [])

    def test_not_the_same_source_is_said(self):
        result = json.loads(RESULT.read_text(encoding="utf-8"))
        result["same_source"] = False
        result["candidate"]["build"]["source_revision"] = "another"
        path = self.write("result.json", result)
        self.assertEqual(list(validate.validate_file(str(path), "comparison-result")), [])
        words = self.elements(result=path).words()
        self.assertIn("not the same source", words)

    def test_a_result_alone_gives_a_page_with_the_verdict_and_no_chart(self):
        view = self.elements(result=RESULT)
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "pass")
        self.assertEqual(view.find("polyline"), [])
        self.assertIn("No input recording was given", view.words())

    def test_a_result_file_that_breaks_a_rule_gives_no_verdict(self):
        view = self.elements(recording=RECORDING, result=SAMPLES / "comparison-result.invalid.json")
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "none")
        self.assertIn("No verdict", view.words())
        self.assertIn("CR-2", view.words())
        self.assertNotIn("Verdict: pass", view.words())
        self.assertEqual(view.find("span", **{"class": "status-sign pass"}), [])

    def test_without_a_result_there_is_no_verdict(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE)
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "none")
        self.assertIn("No comparison result was given", view.words())

    def test_the_sign_is_that_of_the_verdict(self):
        cut, invalid = self.invalid_verdict()
        worse, _, failed = self.failing()
        for verdict, sign, files in (("pass", "\u2713", {"candidate": CANDIDATE, "result": RESULT}),
                                     ("fail", "\u2715", {"candidate": worse, "result": failed}),
                                     ("invalid", "!", {"candidate": cut, "result": invalid})):
            with self.subTest(verdict):
                view = self.elements(recording=RECORDING, reference=REFERENCE, **files)
                signs = [span for span in view.find("span") if (span.get("class") or "").startswith("status-sign")]
                self.assertEqual([(span["class"], span["#text"]) for span in signs], [("status-sign " + verdict, sign)])

    def test_each_check_says_whether_it_was_met(self):
        worse, result, path = self.failing()
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=worse, result=path)
        self.assertEqual({check["met"] for check in result["checks"]}, {True, False})
        for check in result["checks"]:
            self.assertEqual(view.rows(data_check=check["signal"])[0][1], "yes" if check["met"] else "no")

    def test_the_reasons_of_a_fail_are_shown(self):
        worse, result, path = self.failing()
        words = self.elements(recording=RECORDING, reference=REFERENCE, candidate=worse, result=path).words()
        self.assertTrue(result["reasons"])
        for reason in result["reasons"]:
            self.assertIn(" ".join(reason.split()), words)

    def test_the_name_of_the_comparator_cannot_become_markup(self):
        result = json.loads(RESULT.read_text(encoding="utf-8"))
        result["comparator"]["name"] = '<img src="x" onerror="alert(1)">'
        path = self.write("named.json", result)
        self.assertEqual(list(validate.validate_file(str(path), "comparison-result")), [])
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=path)
        self.assertEqual(view.find("img"), [])
        self.assertIn('<img src="x" onerror="alert(1)">', view.words())

    def test_the_counts_of_a_check_leave_the_malformed_values_out(self):
        def change(objs):
            malformed([o for o in objs if o.get("signal") == "target_speed"][4])
        capture = self.changed(CANDIDATE, "malformed.jsonl", change)
        result = compare.compare(str(REFERENCE), str(capture), str(self.criteria()), str(RECORDING))
        check = [c for c in result["checks"] if c["signal"] == "target_speed"][0]
        self.assertEqual((check["candidate_compared"], check["candidate_unmatched"], check["candidate_malformed"]), (10, 1, 1))
        self.assertEqual((check["reference_compared"], check["reference_unmatched"], check["reference_malformed"]), (11, 1, 0))
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=capture, result=self.write("m.json", result))
        self.assertEqual(view.rows(data_check="target_speed")[0][1:5], ["no", "10 of 11", "10 of 10", "0 and 1"])

    def test_the_counts_of_a_check_leave_the_malformed_values_of_the_reference_out_too(self):
        def change(objs):
            malformed([o for o in objs if o.get("signal") == "target_speed"][4])
        capture = self.changed(REFERENCE, "malformed-reference.jsonl", change)
        result = compare.compare(str(capture), str(CANDIDATE), str(self.criteria()), str(RECORDING))
        check = [c for c in result["checks"] if c["signal"] == "target_speed"][0]
        self.assertEqual((check["reference_compared"], check["reference_unmatched"], check["reference_malformed"]), (10, 1, 1))
        view = self.elements(recording=RECORDING, reference=capture, candidate=CANDIDATE, result=self.write("mr.json", result))
        self.assertEqual(view.rows(data_check="target_speed")[0][1:5], ["no", "10 of 10", "10 of 11", "1 and 0"])

    def test_a_check_with_nothing_compared_counts_nothing(self):
        def none(objs):
            objs[:] = [o for o in objs if o.get("signal") != "cancel"]
            objs[-1]["counts"]["cancel"] = 0
        def one(objs):
            cancels = [o for o in objs if o.get("signal") == "cancel"]
            for sample in cancels[1:]:
                objs.remove(sample)
            malformed(cancels[0])
            objs[-1]["counts"]["cancel"] = 1
        criteria = json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]
        criteria["signals"]["cancel"]["require_samples"] = False
        reference, candidate = self.changed(REFERENCE, "none.jsonl", none), self.changed(CANDIDATE, "one.jsonl", one)
        result = compare.compare(str(reference), str(candidate), str(self.write("not-required.json", criteria)), str(RECORDING))
        check = [c for c in result["checks"] if c["signal"] == "cancel"][0]
        self.assertEqual((check["candidate_compared"], check["candidate_unmatched"], check["candidate_malformed"]), (0, 1, 1))
        view = self.elements(recording=RECORDING, reference=reference, candidate=candidate, result=self.write("n.json", result))
        self.assertEqual(view.rows(data_check="cancel")[0][1:5], ["no", "0 of 0", "0 of 0", "0 and 1"])

    def test_a_signal_whose_values_are_not_required_says_so(self):
        criteria = json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]
        criteria["signals"]["cancel"]["require_samples"] = False
        result = compare.compare(str(REFERENCE), str(CANDIDATE), str(self.write("not-required.json", criteria)), str(RECORDING))
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=self.write("q.json", result))
        self.assertEqual(view.rows(data_criterion="cancel")[0], ["cancel", "100 ms", "equal", "no"])
        self.assertEqual(view.rows(data_criterion="target_speed")[0], ["target speed", "100 ms", "0.5", "yes"])

    def facts(self, view):
        said = [p["#text"] for p in view.find("p", **{"class": "quiet"}) if p["#text"].startswith("Reference and candidate: ")]
        self.assertEqual(len(said), 1)
        return said[0][len("Reference and candidate: "):].rstrip(".").split("; ")

    def test_the_facts_about_the_comparison_are_said(self):
        result = json.loads(RESULT.read_text(encoding="utf-8"))
        self.assertEqual((result["same_source"], result["same_configuration"], result["input_recording"]["verified"]),
                         (True, True, True))
        facts = self.facts(self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT))
        self.assertEqual(facts[:2], ["the same source", "the same configuration"])
        self.assertIn("compared up to %.3f s" % (result["window_end_ns"] / 1e9), facts)
        self.assertIn("the input recording %s was checked against its file by the comparator" % result["input_recording"]["run_id"],
                      facts)

    def test_another_configuration_and_a_recording_that_was_not_checked_are_said(self):
        def change(objs):
            objs[0]["configuration"] = {"SETTING": "another"}
        other = self.changed(CANDIDATE, "configured.jsonl", change)
        result = compare.compare(str(REFERENCE), str(other), str(self.criteria()))   # the recording is not given
        self.assertEqual((result["same_configuration"], result["input_recording"]["verified"]), (False, False))
        facts = self.facts(self.elements(reference=REFERENCE, candidate=other, result=self.write("c.json", result)))
        self.assertIn("not the same configuration", facts)
        self.assertIn("the input recording %s was not checked against a file by the comparator" % result["input_recording"]["run_id"],
                      facts)

    def test_the_identity_rows_say_what_the_files_say(self):
        def change(objs):
            objs[0]["started_before_zero_ns"] = None
            objs[0]["synthetic"] = objs[0]["input_recording"]["synthetic"] = False
        other = self.changed(CANDIDATE, "other.jsonl", change)
        self.assertEqual(list(validate.validate_file(str(other), "output-capture")), [])
        view = self.elements(reference=REFERENCE, candidate=other)
        said = {side: {row[0]: row[1] for row in view.rows(data_identity=side)} for side in ("reference", "candidate")}
        self.assertEqual((said["reference"]["synthetic"], said["candidate"]["synthetic"]), ("yes, made up", "no, a run"))
        waited = lines_of(REFERENCE)[0]["started_before_zero_ns"]
        self.assertEqual((said["reference"]["started before zero"], said["candidate"]["started before zero"]),
                         ("%.3f s" % (waited / 1e9), "not known"))
        self.assertEqual(said["candidate"]["binaries"], "cruise-control 000000000000")
        self.assertEqual(said["candidate"]["sha256"], make_view.checksum(other.read_bytes()))

    def test_a_result_alone_names_the_runs_as_the_result_does(self):
        result = json.loads(RESULT.read_text(encoding="utf-8"))
        view = self.elements(result=RESULT)
        said = {name: {row[0]: row[1] for row in view.rows(data_identity=name)} for name in ("recording", "reference", "candidate")}
        self.assertEqual((said["recording"]["run id"], said["recording"]["sha256"]),
                         (result["input_recording"]["run_id"], result["input_recording"]["sha256"]))
        for side in ("reference", "candidate"):
            self.assertEqual((said[side]["run id"], said[side]["sha256"]), (result[side]["run_id"], result[side]["sha256"]))

    def test_criteria_without_a_limit_on_the_lateness_are_shown(self):
        criteria = json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]
        del criteria["max_replay_lateness_ns"]
        result = compare.compare(str(REFERENCE), str(CANDIDATE), str(self.write("no-limit.json", criteria)), str(RECORDING))
        self.assertEqual(result["verdict"], "pass")
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=self.write("r.json", result))
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "pass")
        self.assertIn("Criteria used", view.words())
        self.assertIn("No largest replay lateness was given", view.words())
        self.assertNotIn("replay lateness allowed", view.words())

    def test_criteria_of_an_invalid_verdict_are_not_called_used(self):
        cut, result = self.invalid_verdict()
        words = self.elements(recording=RECORDING, reference=REFERENCE, candidate=cut, result=result).words()
        self.assertIn("Criteria given to the comparator", words)
        self.assertNotIn("Criteria used", words)

    def test_criteria_that_were_refused_are_shown_as_given_and_not_as_used(self):
        good = json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]
        for number, given in enumerate(({"foo": 1}, [1, 2], "hello", 5, True, {"signals": 5}, dict(good, extra=1),
                                        "<b>bold</b>")):
            with self.subTest(given=given):
                path = self.dir / ("refused-%d.json" % number)
                path.write_text(json.dumps(given), encoding="utf-8")
                result = compare.compare(str(REFERENCE), str(CANDIDATE), str(path), str(RECORDING))
                self.assertEqual(result["verdict"], "invalid")
                written = self.write("refused-result-%d.json" % number, result)
                self.assertEqual(list(validate.validate_file(str(written), "comparison-result")), [])
                view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=written)
                self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "invalid")
                self.assertIn("C-4", view.words())
                self.assertNotIn("Criteria used", view.words())
                self.assertNotIn("replay lateness", view.words())
                self.assertEqual([json.loads(given_as["#text"]) for given_as in view.find("pre", **{"class": "given"})], [given])
                self.assertEqual(view.find("b"), [])


class Mismatch(Case):
    """Files that do not belong together are named; a verdict is never shown beside other data without a warning."""

    def other_recording(self):
        def change(objs):
            objs[0]["run_id"] = "another-run"
        return self.changed(RECORDING, "other-recording.jsonl", change)

    def test_files_that_belong_together_have_no_warning(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)
        self.assertEqual(view.find("p", **{"class": "banner mismatch"}), [])

    def test_a_capture_of_another_recording_is_named(self):
        view = self.elements(recording=self.other_recording(), reference=REFERENCE)
        warnings = view.find("p", **{"class": "banner mismatch"})
        self.assertEqual(len(warnings), 1)
        self.assertIn("The reference capture replays or follows another recording", view.words())

    def test_a_result_about_another_recording_is_named(self):
        view = self.elements(recording=self.other_recording(), result=RESULT)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)
        self.assertIn("The comparison result names another recording", view.words())

    def test_a_result_about_another_capture_is_named(self):
        def change(objs):
            objs[0]["notes"] = "another file"
        other = self.changed(CANDIDATE, "other-candidate.jsonl", change)
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=other, result=RESULT)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)
        self.assertIn("The comparison result names another candidate capture", view.words())

    def test_two_captures_of_different_recordings_are_named(self):
        def change(objs):
            objs[0]["input_recording"]["sha256"] = "0" * 64
        other = self.changed(CANDIDATE, "other.jsonl", change)
        self.assertEqual(list(validate.validate_output_capture(other)), [])
        view = self.elements(reference=REFERENCE, candidate=other)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)
        self.assertIn("The reference capture and the candidate capture name different recordings", view.words())
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=other)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)   # with the recording, said once
        self.assertIn("The candidate capture replays or follows another recording", view.words())

    def test_captures_in_the_wrong_places_are_named(self):
        view = self.elements(reference=CANDIDATE, candidate=REFERENCE)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 2)
        self.assertIn("The file given as reference has the role candidate", view.words())

    def test_a_result_about_other_files_is_named_also_when_the_files_given_are_not_valid(self):
        words = self.elements(recording=SAMPLES / "input-recording.invalid.jsonl", reference=REFERENCE,
                              candidate=SAMPLES / "output-capture.invalid.jsonl", result=RESULT).words()
        self.assertIn("The comparison result names another recording", words)
        self.assertIn("The comparison result names another candidate capture", words)
        self.assertNotIn("The comparison result names another reference capture", words)

    def test_a_capture_that_says_otherwise_about_the_recording_is_named(self):
        def change(objs):
            objs[0]["input_recording"]["end_ns"] -= 1
            objs[0]["input_recording"]["samples"] += 1
        capture = self.changed(REFERENCE, "says-otherwise.jsonl", change)
        self.assertEqual(list(validate.validate_file(str(capture), "output-capture")), [])
        view = self.elements(recording=RECORDING, reference=capture)
        self.assertEqual(len(view.find("p", **{"class": "banner mismatch"})), 1)
        for text in ("end_ns 3999999999", "4000000000", "samples 28", "27"):
            self.assertIn(text, view.words())


class InvalidFiles(Case):
    """A file that breaks a rule is named and not drawn."""

    def test_an_invalid_capture_is_named_and_not_drawn(self):
        view = self.elements(recording=RECORDING, reference=REFERENCE, candidate=SAMPLES / "output-capture.invalid.jsonl")
        self.assertEqual(view.find("polyline", data_origin="candidate"), [])
        self.assertEqual(len(view.find("polyline", data_origin="reference")), 2)
        self.assertEqual(len(view.find("p", **{"class": "banner invalid-file"})), 1)
        self.assertIn("The candidate capture is not valid and is not drawn", view.words())
        self.assertIn("OC-3", view.words())

    def test_an_invalid_recording_is_named_and_not_drawn(self):
        view = self.elements(recording=SAMPLES / "input-recording.invalid.jsonl", reference=REFERENCE)
        self.assertEqual(view.find("polyline", data_origin="recording"), [])
        self.assertEqual(view.find("rect", **{"class": "loss"}), [])
        self.assertIn("The input recording is not valid and is not drawn", view.words())
        self.assertIn("IR-6", view.words())

    def test_a_file_of_the_wrong_kind_is_named(self):
        view = self.elements(recording=REFERENCE)
        self.assertEqual(view.find("polyline"), [])
        self.assertIn("The input recording is not valid and is not drawn", view.words())

    def test_a_file_that_is_not_there_is_an_error(self):
        with self.assertRaises(make_view.NoPage):
            make_view.page(recording=str(self.dir / "nothing.jsonl"))

    def test_a_file_that_is_nested_too_deeply_is_named_and_not_drawn(self):
        deep = self.dir / "deep.jsonl"
        deep.write_text("[" * 200000 + "]" * 200000 + "\n", encoding="utf-8")
        view = self.elements(recording=RECORDING, candidate=deep)
        self.assertIn("The candidate capture is not valid and is not drawn", view.words())
        self.assertIn("nested too deeply", view.words())
        self.assertEqual(len(view.find("polyline", data_origin="recording")), 2)
        view = self.elements(recording=RECORDING, result=deep)
        self.assertEqual(view.find("section", id="verdict")[0]["data-verdict"], "none")
        self.assertIn("nested too deeply", view.words())

    def test_a_separator_inside_a_text_is_not_the_end_of_a_line(self):
        for number, mark in enumerate(("\u2028", "\u2029", "\x85", "\x0c", "\x1c")):
            with self.subTest(mark=repr(mark)):
                objs = lines_of(RECORDING)
                objs[0]["notes"] = "one" + mark + "two"
                path = self.raw("separator-%d.jsonl" % number, objs)
                if validate.validate_file(str(path), "input-recording"):
                    continue   # the format does not allow this character as it is
                view = self.elements(recording=path)
                self.assertEqual(len(view.find("polyline", data_origin="recording")), 2)
                self.assertEqual(view.find("p", **{"class": "banner invalid-file"}), [])


class Malformed(Case):
    """A value that a capture marks as malformed is shown as that: not as a value, and not left out."""

    def setUp(self):
        super().setUp()

        def change(objs):
            speeds = [o for o in objs if o.get("signal") == "target_speed"]
            cancels = [o for o in objs if o.get("signal") == "cancel"]
            malformed(speeds[4])
            malformed(cancels[1])
            self.speed_t, self.cancel_t = speeds[4]["t_ns"], cancels[1]["t_ns"]
        self.capture = self.changed(CANDIDATE, "malformed.jsonl", change)
        self.assertEqual(list(validate.validate_file(str(self.capture), "output-capture")), [])
        self.view = self.elements(reference=REFERENCE, candidate=self.capture)

    def test_the_line_is_broken_at_a_malformed_value(self):
        parts = self.view.find("polyline", data_origin="candidate", data_series="target_speed")
        self.assertEqual([int(part["data-count"]) for part in parts], [4, 6])
        at = make_view.x_of(self.speed_t, WINDOW)
        for part in parts:
            for x, _ in points(part):
                self.assertGreater(abs(x - at), 1.0)
        whole = self.view.find("polyline", data_origin="reference", data_series="target_speed")
        self.assertEqual([int(part["data-count"]) for part in whole], [11])

    def test_a_malformed_value_is_marked_in_the_chart_of_its_signal(self):
        marks = self.view.find("g", **{"class": "malformed"})
        self.assertEqual([(m["data-origin"], m["data-series"], m["data-t-ns"]) for m in marks],
                         [("candidate", "target_speed", str(self.speed_t))])
        self.assertEqual(self.view.chart_of(marks[0]), "speed")
        self.assertAlmostEqual(mark_x(self.view, marks[0]), make_view.x_of(self.speed_t, WINDOW), places=1)

    def test_a_malformed_cancel_is_not_drawn_as_true_or_false(self):
        marks = self.view.find("g", data_series="cancel", data_origin="candidate", data_value="malformed", **{"class": "event"})
        self.assertEqual([m["data-t-ns"] for m in marks], [str(self.cancel_t)])
        drawn = self.view.children(marks[0], "path")[0]["d"]
        x, y = (float(number) for number in re.match(r"M(-?[0-9.]+) (-?[0-9.]+) ", drawn).groups())
        self.assertAlmostEqual(x, make_view.x_of(self.cancel_t, WINDOW), places=1)
        self.assertNotIn(drawn, (make_view.diamond(x, y, True), make_view.diamond(x, y, False)))
        others = self.view.find("g", data_series="cancel", data_origin="reference", **{"class": "event"})
        self.assertEqual({o["data-value"] for o in others}, {"true", "false"})

    def test_the_row_of_the_cancel_values_counts_the_malformed_one(self):
        values = [o["value"] for o in lines_of(self.capture) if o.get("signal") == "cancel"]
        expected = "%d true, %d false, 1 malformed" % (values.count(True), values.count(False))
        chart = self.view.find("svg", data_panel="events")[0]
        self.assertIn(expected, [text["#text"] for text in self.view.children(chart, "text", **{"class": "axis"})])

    def test_the_legends_name_the_malformed_marks_only_where_there_are_some(self):
        legends = [p["#text"] for p in self.view.find("p", **{"class": "legend"})]
        self.assertEqual([("malformed" in text) for text in legends], [True, False, True])   # speed, acceleration, events
        plain = self.elements(reference=REFERENCE, candidate=CANDIDATE)
        self.assertNotIn("malformed", plain.words())

    def test_the_table_and_the_data_of_the_pointer_say_malformed(self):
        rows = self.view.rows(data_origin="candidate", data_series="target_speed")
        self.assertEqual([row[3] for row in rows].count("malformed"), 1)
        self.assertEqual(rows[4][2:], ["%.3f s" % (self.speed_t / 1e9), "malformed"])
        line = [one for one in self.data_of(reference=REFERENCE, candidate=self.capture)["series"]
                if (one["origin"], one["signal"]) == ("candidate", "target_speed")][0]
        self.assertEqual(len(line["points"]), 11)
        self.assertIn([self.speed_t, None], line["points"])

    def test_a_capture_with_malformed_values_only_gives_a_page(self):
        def change(objs):
            for sample in objs[1:-1]:
                malformed(sample)
        capture = self.changed(CANDIDATE, "all-malformed.jsonl", change)
        self.assertEqual(list(validate.validate_file(str(capture), "output-capture")), [])
        view = self.elements(candidate=capture)
        self.assertEqual(view.find("polyline"), [])
        self.assertEqual(len(view.find("g", **{"class": "malformed"})), 22)


class Axes(Case):
    """A valid file gives a page whatever its length and its values."""

    def page_of(self, *argv):
        """The page that the command writes, in a process of its own so that a run that never ends is seen."""
        page = self.dir / ("page-%d.html" % len(list(self.dir.glob("page-*.html"))))
        done = subprocess.run([sys.executable, "-B", str(HERE / "make_view.py"), str(page)] + [str(arg) for arg in argv],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return Elements(page.read_text(encoding="utf-8"))

    def test_a_run_of_any_length_gives_a_page(self):
        for end_ns in (4_000_000, 4_000_000_000, 70_000_000_000_000, 3_000_000_000_000_000):
            with self.subTest(seconds=end_ns / 1e9):
                view = self.elements(recording=self.short_recording(end_ns))
                chart = view.find("svg", data_panel="clock")[0]
                labels = view.children(chart, "text", text_anchor="middle", **{"class": "axis"})
                self.assertTrue(3 <= len(labels) <= 14, len(labels))
                self.assertEqual(len({label["#text"] for label in labels}), len(labels))
                for label in labels:
                    self.assertAlmostEqual(float(label["x"]), make_view.x_of(float(label["#text"]) * 1e9, end_ns), places=1)

    def test_values_of_any_size_give_a_page(self):
        cases = {"the largest": [1.7e308, 0.0], "both ends": [1e308, -1e308], "tiny": [1e-12, 3e-12], "the smallest": [5e-324, 0.0],
                 "equal and large": [1e300, 1e300], "equal": [7.0, 7.0], "negative": [-3.0, -1e-9]}
        for number, (name, values) in enumerate(cases.items()):
            with self.subTest(name):
                def change(objs):
                    for index, sample in enumerate(o for o in objs if o.get("signal") == "target_speed"):
                        sample["value"] = values[index % 2]
                capture = self.changed(REFERENCE, "sized-%d.jsonl" % number, change)
                self.assertEqual(list(validate.validate_file(str(capture), "output-capture")), [])
                view = self.page_of("--reference", capture)
                chart = view.find("svg", data_panel="speed")[0]
                top, bottom = make_view.TOP, float(chart["viewbox"].split()[3]) - make_view.BOTTOM
                line = points(view.find("polyline", data_origin="reference", data_series="target_speed")[0])
                self.assertEqual(len(line), 11)
                for x, y in line:
                    self.assertTrue(top - 0.01 <= y <= bottom + 0.01, y)
                if values[0] != values[1]:   # the larger value is the higher one
                    self.assertEqual(line[0][1] < line[1][1], values[0] > values[1])
                labels = view.children(chart, "text", text_anchor="end", **{"class": "axis"})
                self.assertTrue(2 <= len(labels) <= 8, len(labels))
                self.assertEqual(len({label["#text"] for label in labels}), len(labels))


class Presentation(Case):
    """What the reader is told about the page: its title, the verdict as a banner, the help, and how it is laid out."""

    ALL = dict(recording=RECORDING, reference=REFERENCE, candidate=CANDIDATE, result=RESULT)

    def results(self):
        """The files of a pass, a fail and an invalid verdict."""
        criteria = self.write("criteria.json", json.loads(RESULT.read_text(encoding="utf-8"))["criteria"])

        def change(objs):
            [o for o in objs if o.get("signal") == "acceleration_request"][3]["value"] += 1.0
        worse = self.changed(CANDIDATE, "worse.jsonl", change)
        failed = compare.compare(str(REFERENCE), str(worse), str(criteria), str(RECORDING))
        cut = self.changed(CANDIDATE, "cut.jsonl", lambda objs: objs.pop())
        invalid = compare.compare(str(REFERENCE), str(cut), str(criteria), str(RECORDING))
        self.assertEqual((failed["verdict"], invalid["verdict"]), ("fail", "invalid"))
        return {"pass": {"candidate": CANDIDATE, "result": RESULT},
                "fail": {"candidate": worse, "result": self.write("failed.json", failed)},
                "invalid": {"candidate": cut, "result": self.write("invalid.json", invalid)}}

    def test_the_title_names_the_targets_and_the_recording_of_the_files(self):
        view = self.elements(**self.ALL)
        headings = view.find("h1")
        self.assertEqual([h["#text"] for h in headings], ["Candidate on qnx (board) compared with reference on linux (host)"])
        self.assertEqual(headings[0]["#parent"]["#tag"], "header")
        self.assertEqual(view.find("title")[0]["#text"],
                         "Candidate on qnx (board) compared with reference on linux (host) · example-simulation-run-1 · Run view")
        about = {div["#text"] for div in view.find("div") if div["#parent"].get("class") == "about"}
        self.assertEqual(about, {"Input recordingexample-simulation-run-1", "Componentcruise-control",
                                 "Reference runexample-simulation-run-1", "Candidate runexample-target-run-1"})

    def test_the_title_holds_only_what_the_files_give(self):
        cut = self.changed(CANDIDATE, "cut.jsonl", lambda objs: objs.pop())
        for files, heading in (({"recording": RECORDING}, "Input recording example-simulation-run-1"),
                               ({"reference": REFERENCE}, "Reference on linux (host)"),
                               ({"candidate": CANDIDATE}, "Candidate on qnx (board)"),
                               ({"reference": REFERENCE, "candidate": cut},
                                "Candidate (capture not valid) compared with reference on linux (host)"),
                               ({"result": SAMPLES / "comparison-result.invalid.json"}, "Run view")):
            with self.subTest(heading):
                view = self.elements(**files)
                self.assertEqual([h["#text"] for h in view.find("h1")], [heading])
                self.assertTrue(view.find("title")[0]["#text"].startswith(heading))

    def test_one_sentence_says_what_the_page_shows(self):
        for files, sentence in (
                (self.ALL, "This page shows the input signals of the recording, the outputs in the reference capture and the "
                           "candidate capture and the verdict that the comparison result gives for the two captures. The charts "
                           "share one time axis. It repeats what the files say and judges nothing itself: the verdict is the one "
                           "in the comparison result file."),
                ({"reference": REFERENCE}, "This page shows the outputs in the reference capture. The charts share one time axis. "
                                           "It repeats what the files say and judges nothing itself."),
                ({"result": SAMPLES / "comparison-result.invalid.json"},
                 "This page names the files that were given. None of them could be drawn or gives a verdict.")):
            with self.subTest(sentence):
                self.assertEqual([p["#text"] for p in self.elements(**files).find("p", **{"class": "lead"})], [sentence])

    def test_each_verdict_is_a_banner_with_its_sign_its_word_and_its_meaning(self):
        meaning = {"pass": "Every output value that needed a counterpart in the other capture has one, within the limits shown below.",
                   "fail": "At least one output value has no counterpart in the other capture within the limits shown below.",
                   "invalid": "The comparator could not judge these files, for example because data is missing, cut or late. "
                              "This is not a pass and not a fail."}
        for verdict, files in self.results().items():
            with self.subTest(verdict):
                result = json.loads(pathlib.Path(files["result"]).read_text(encoding="utf-8"))
                view = self.elements(recording=RECORDING, reference=REFERENCE, **files)
                boxes = [div for div in view.find("div") if (div.get("class") or "").startswith("verdict-box")]
                self.assertEqual([box["class"] for box in boxes], ["verdict-box " + verdict])
                self.assertEqual(boxes[0]["#parent"].get("id"), "verdict")
                inside = lambda tag, **wanted: [e for e in view.find(tag, **wanted) if e["#parent"] is boxes[0]]
                said = inside("p", **{"class": "verdict"})
                self.assertEqual(len(said), 1)
                self.assertEqual(" ".join(said[0]["#text"].split()), "%s Verdict: %s" % (make_view.SIGNS[verdict], verdict))
                self.assertEqual([p["#text"] for p in inside("p", **{"class": "meaning"})], [meaning[verdict]])
                self.assertEqual([word["#text"] for word in view.find("span", **{"class": "word"})], [verdict])
                reasons = [item["#text"] for item in view.find("li") if item["#parent"].get("class") == "reasons"]
                self.assertEqual(reasons, result["reasons"])
                for other in set(meaning) - {verdict}:
                    self.assertNotIn(meaning[other], view.words())

    def test_no_verdict_is_a_banner_that_is_none_of_the_three(self):
        for files, why in (({"recording": RECORDING}, "No comparison result was given."),
                           ({"result": SAMPLES / "comparison-result.invalid.json"},
                            "The comparison result file breaks a rule of its format and is not used: ")):
            with self.subTest(why):
                view = self.elements(**files)
                boxes = [div for div in view.find("div") if (div.get("class") or "").startswith("verdict-box")]
                self.assertEqual([box["class"] for box in boxes], ["verdict-box none"])
                self.assertEqual([(s["class"], s["#text"]) for s in view.find("span") if "status-sign" in (s.get("class") or "")],
                                 [("status-sign none", "?")])
                self.assertEqual(view.find("p", **{"class": "verdict"})[0]["#text"].split(None, 1)[1], "No verdict.")
                self.assertTrue(view.find("p", **{"class": "meaning"})[0]["#text"].startswith(why))
                for text in make_view.MEANING.values():
                    self.assertNotIn(text, view.words())

    def test_the_page_claims_no_more_than_the_files_say(self):
        for verdict, files in self.results().items():
            words = self.elements(recording=RECORDING, reference=REFERENCE, **files).words().lower()
            for word in ("safe", "real-time", "real time", "certified", "identical", "guarantee", "proven", "correct"):
                with self.subTest(verdict=verdict, word=word):
                    self.assertIsNone(re.search(r"\b%s" % word, words))

    def test_the_help_explains_what_the_page_holds_and_nothing_else(self):
        def terms(view):
            self.assertEqual(len(view.find("section", id="help")), 1)
            details = [d for d in view.find("details") if d["#parent"].get("id") == "help"]
            self.assertEqual(len(details), 1)
            self.assertNotIn("open", details[0])
            self.assertEqual(len([s for s in view.find("summary") if s["#parent"] is details[0]]), 1)
            return [dt["#text"] for dt in view.find("dt") if dt["#parent"]["#parent"].get("class") == "terms"]
        full = self.elements(**self.ALL)
        self.assertEqual([h["#text"] for h in full.find("h2") if h["#parent"].get("id") == "help"], ["How to read this page"])
        self.assertEqual(terms(full), ["Reference and candidate", "Verdict", "Counterpart", "Checks", "Charts", "Grey band",
                                       "Events", "Units", "sha256"])
        self.assertEqual(terms(self.elements(reference=REFERENCE)), ["Reference and candidate", "Charts", "Events", "Units", "sha256"])
        self.assertEqual(terms(self.elements(result=SAMPLES / "comparison-result.invalid.json")),
                         ["Reference and candidate", "Verdict", "sha256"])
        failing = self.results()["fail"]
        self.assertIn("Line with ▼", terms(self.elements(recording=RECORDING, reference=REFERENCE, **failing)))

        def change(objs):
            malformed([o for o in objs if o.get("signal") == "target_speed"][4])
        self.assertIn("Cross", terms(self.elements(reference=REFERENCE, candidate=self.changed(CANDIDATE, "m.jsonl", change))))

    def test_the_page_refers_to_nothing_outside_itself(self):
        for verdict, files in self.results().items():
            page = self.page(recording=RECORDING, reference=REFERENCE, **files)
            view = Elements(page)
            with self.subTest(verdict):
                for text in ("http:", "https:", "src=", "url(", "@import", "@font-face", "srcset", "<link", "<img",
                             "<iframe", "<object", "<embed", "<form", "<base", "<audio", "<video", "<source"):
                    self.assertNotIn(text, page.replace("</", "<\\"), text)   # an end tag is no reference
                self.assertEqual({a["href"][0] for a in view.find("a")}, {"#"})   # links lead into the page only
                ids = {e["id"] for e in view.find() if "id" in e}
                self.assertEqual({a["href"][1:] for a in view.find("a")} - ids, set())
                self.assertEqual([s.get("type") for s in view.find("script")], ["application/json", None])
                self.assertEqual(len(view.find("style")), 1)

    def test_the_document_has_its_language_its_landmarks_and_headings_in_order(self):
        page = self.page(**self.ALL)
        view = Elements(page)
        self.assertEqual([h.get("lang") for h in view.find("html")], ["en"])
        self.assertEqual([len(view.find(tag)) for tag in ("header", "nav", "main", "footer", "h1")], [1, 1, 1, 1, 1])
        self.assertTrue(view.find("nav")[0].get("aria-label"))
        sections = view.find("section")
        self.assertEqual([s["id"] for s in sections], ["verdict", "signals", "identity", "values", "help"])
        self.assertEqual({a["href"] for a in view.find("a")}, {"#" + s["id"] for s in sections})
        for section in sections:
            self.assertIs(section["#parent"], view.find("main")[0])
            titles = [h for h in view.find("h2") if h["#parent"] is section]
            self.assertEqual([h.get("id") for h in titles], [section["aria-labelledby"]])
        levels = [int(tag[1]) for tag, _ in view.tags if re.fullmatch("h[1-6]", tag)]
        self.assertEqual(levels[0], 1)
        self.assertTrue(all(after <= before + 1 for before, after in zip(levels, levels[1:])), levels)

    def test_the_schemes_the_motion_the_focus_and_the_print_are_in_the_stylesheet(self):
        page = self.page(**self.ALL)
        style = page[page.index("<style>"):page.index("</style>")]
        for text in ("@media (prefers-color-scheme: dark)", ':root[data-theme="dark"] .viz-root', "color-scheme: dark",
                     "@media (prefers-reduced-motion: reduce)", ":focus-visible { outline:", "@media print", "@media (max-width:",
                     ".table-wrap { overflow-x: auto;", ".chart-wrap { overflow-x: auto;", "overflow-wrap: anywhere",
                     ".num { text-align: right;", "max-width: 78ch"):
            self.assertIn(text, style, text)
        for name in ("--surface", "--raised", "--ink", "--ink-2", "--link", "--pass-tint", "--fail-tint", "--invalid-tint",
                     "--none-tint"):
            self.assertEqual(style.count(name + ":"), 3, name)   # light, dark by the system, dark by the attribute

    def contrast(self, one, other):
        def light(colour):
            parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            parts = [part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
        high, low = sorted((light(one), light(other)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    def test_the_text_colours_have_the_contrast_of_wcag_aa(self):
        style = make_view.STYLE
        light, dark = style[:style.index("@media")], style[style.index(':root[data-theme="dark"] .viz-root'):]
        dark = dark[:dark.index("}")]
        for name, scheme in (("light", light), ("dark", dark)):
            colours = dict(re.findall(r"(--[a-z0-9-]+): (#[0-9a-f]{6})", scheme))
            for text in ("--ink", "--ink-2", "--link"):
                for ground in ("--surface", "--raised"):
                    with self.subTest(scheme=name, text=text, ground=ground):
                        self.assertGreaterEqual(self.contrast(colours[text], colours[ground]), 4.5)
            for ground in ("--pass-tint", "--fail-tint", "--invalid-tint", "--none-tint"):
                for text in ("--ink", "--ink-2"):
                    with self.subTest(scheme=name, text=text, ground=ground):
                        self.assertGreaterEqual(self.contrast(colours[text], colours[ground]), 4.5)
        colours = dict(re.findall(r"(--[a-z0-9-]+): (#[0-9a-f]{6})", light))   # the signs are the same in both schemes
        for ground, text in (("--good", "#ffffff"), ("--critical", "#ffffff"), ("--neutral", "#ffffff"), ("--warning", "#0b0b0b")):
            with self.subTest(sign=ground):
                self.assertGreaterEqual(self.contrast(colours[ground], text), 4.5)

    def test_each_chart_has_a_name_and_a_description(self):
        view = self.elements(**self.ALL)
        charts = view.find("svg", **{"class": "chart"})
        self.assertEqual(len(charts), 4)
        for chart in charts:
            self.assertEqual((chart["role"], chart["tabindex"]), ("img", "0"))
            self.assertTrue(chart["aria-label"])
            described = [d for d in view.find("desc", id=chart["aria-describedby"]) if d["#parent"] is chart]
            self.assertEqual(len(described), 1)
            self.assertTrue(described[0]["#text"].startswith("%s over time, from 0 to 4.000 s." % chart["aria-label"]))
            self.assertIn("Grey band: no vehicle_speed, declared, from 2.000 s to the end.", described[0]["#text"])
            self.assertEqual(chart["#parent"].get("class"), "chart-wrap")
        speed = view.find("desc", id="about-speed")[0]["#text"]
        self.assertIn("Lines: vehicle speed; target speed, reference; target speed, candidate.", speed)
        self.assertIn("Rows: cruise engaged, 0.500 s to 3.500 s;", view.find("desc", id="about-events")[0]["#text"])

    def test_each_table_scrolls_in_its_own_container_and_names_its_columns(self):
        view = self.elements(**self.ALL)
        tables = view.find("table")
        self.assertEqual(len(tables), 7)   # criteria, checks, three of the runs, lines, values
        for table in tables:
            wrap = table["#parent"]
            self.assertEqual((wrap.get("class"), wrap.get("role"), wrap.get("tabindex")), ("table-wrap", "region", "0"))
            caption = [c["#text"] for c in view.find("caption") if c["#parent"] is table]
            self.assertEqual(caption, [wrap["aria-label"]])
        for th in view.find("th"):
            self.assertIn(th.get("scope"), ("col", "row"))
        heads = [th["#text"] for th in view.find("th", scope="col")]
        self.assertEqual(heads[:10], ["Signal", "Time shift allowed", "Difference allowed", "Values required", "Signal", "Met",
                                      "Reference", "Candidate", "Malformed, reference and candidate", "First without a counterpart"])
        precise = {th["#text"]: th.get("title", "") for th in view.find("th", scope="col")}
        for head, term in (("Time shift allowed", "max_time_shift_ns"), ("Difference allowed", "max_abs_difference"),
                           ("Values required", "require_samples"), ("First without a counterpart", "first_unmatched_ns")):
            self.assertTrue(precise[head].startswith(term + ": "), head)
        row = view.find("tr", data_check="target_speed")[0]
        self.assertEqual([cell.get("class") for cell in view.children(row)], [None, "met", "num", "num", "num", "num"])

    def test_a_checksum_is_in_a_code_element_and_its_row_says_it_in_full(self):
        view = self.elements(**self.ALL)
        for name, path in (("recording", RECORDING), ("reference", REFERENCE), ("candidate", CANDIDATE)):
            sha256 = make_view.checksum(path.read_bytes())
            row = view.find("tr", data_identity=name, data_member="sha256")[0]
            self.assertEqual(row["data-value"], sha256)
            cell = view.children(row, "td")[0]
            self.assertEqual([code["#text"] for code in view.children(cell, "code")], [sha256])
        self.assertEqual(make_view.marked("at 10919758281 ns, <b> 012345678901 feedfacecafe1"),
                         "at 10919758281 ns, &lt;b&gt; 012345678901 <code>feedfacecafe1</code>")

    def test_named_values_are_a_list_and_the_row_keeps_them_as_one_text(self):
        view = self.elements(**self.ALL)
        counts = lines_of(CANDIDATE)[-1]["counts"]
        row = view.find("tr", data_identity="candidate", data_member="values")[0]
        self.assertEqual(row["data-value"], "; ".join("%s: %s" % item for item in counts.items()))
        items = [li["#text"] for li in view.find("li") if li["#parent"]["#parent"]["#parent"] is row]
        self.assertEqual(items, ["%s: %s" % item for item in counts.items()])

    def test_the_differences_and_the_times_have_their_units(self):
        words = self.elements(**self.ALL).words()
        self.assertIn("A difference is in the unit of its signal: km/h for the target speed, m/s² for the acceleration request.",
                      words)
        self.assertIn("Largest replay lateness allowed: 1 ms.", words)


class CommandLine(Case):
    def test_a_page_is_written_and_the_status_is_0(self):
        page = self.dir / "view.html"
        status, said = self.run_main(page, "--recording", RECORDING, "--reference", REFERENCE,
                                     "--candidate", CANDIDATE, "--result", RESULT)
        self.assertEqual(status, 0, said)
        self.assertEqual(page.read_text(encoding="utf-8"),
                         make_view.page(recording=str(RECORDING), reference=str(REFERENCE), candidate=str(CANDIDATE),
                                        result=str(RESULT)))
        self.assertIn("pass", said)

    def test_a_page_with_an_invalid_file_or_a_mismatch_is_written_and_the_status_is_1(self):
        for name, files in (("invalid", ["--candidate", SAMPLES / "output-capture.invalid.jsonl"]),
                            ("mismatch", ["--reference", CANDIDATE]),
                            ("no verdict", ["--result", SAMPLES / "comparison-result.invalid.json"])):
            with self.subTest(name):
                page = self.dir / (name.replace(" ", "-") + ".html")
                status, said = self.run_main(page, "--recording", RECORDING, *files)
                self.assertEqual(status, 1, said)
                self.assertTrue(page.exists())

    def test_a_page_is_never_written_over(self):
        page = self.dir / "view.html"
        page.write_text("mine", encoding="utf-8")
        status, said = self.run_main(page, "--recording", RECORDING)
        self.assertEqual(status, 2)
        self.assertEqual(page.read_text(encoding="utf-8"), "mine")

    def test_without_a_file_to_show_nothing_is_written(self):
        status, said = self.run_main(self.dir / "view.html")
        self.assertEqual(status, 2)
        self.assertFalse((self.dir / "view.html").exists())

    def test_a_file_that_cannot_be_read_writes_nothing(self):
        status, said = self.run_main(self.dir / "view.html", "--recording", self.dir / "nothing.jsonl")
        self.assertEqual(status, 2)
        self.assertFalse((self.dir / "view.html").exists())

    def test_a_wrong_command_line_writes_nothing(self):
        for argv in (["--recording", RECORDING], [self.dir / "view.html", "--unknown", "x"],
                     [self.dir / "view.html", "--rec", RECORDING]):
            with self.subTest(argv=[str(a) for a in argv]):
                status, said = self.run_main(*argv)
                self.assertEqual(status, 2)
                self.assertFalse((self.dir / "view.html").exists())

    def test_the_samples_are_left_as_they_were(self):
        before = {path.name: path.read_bytes() for path in SAMPLES.iterdir()}
        self.run_main(self.dir / "view.html", "--recording", RECORDING, "--reference", REFERENCE,
                      "--candidate", CANDIDATE, "--result", RESULT)
        self.assertEqual({path.name: path.read_bytes() for path in SAMPLES.iterdir()}, before)

    def test_half_of_a_character_pair_is_replaced_and_the_page_is_written(self):
        objs = lines_of(RECORDING)
        objs[0]["notes"] = "half \ud800 pair"
        recording = self.write("half.jsonl", objs)   # written escaped, which the format allows
        self.assertEqual(list(validate.validate_file(str(recording), "input-recording")), [])
        page = self.dir / "view.html"
        status, said = self.run_main(page, "--recording", recording)
        self.assertEqual(status, 0, said)
        self.assertIn("half \ufffd pair", page.read_bytes().decode("utf-8"))

    def test_an_error_inside_the_view_writes_nothing_and_ends_with_2(self):
        def broken(**files):
            raise RuntimeError("broken on purpose")
        self.addCleanup(setattr, make_view, "build", make_view.build)
        make_view.build = broken
        page = self.dir / "view.html"
        status, said = self.run_main(page, "--recording", RECORDING)
        self.assertEqual(status, 2, said)
        self.assertFalse(page.exists())
        self.assertIn("nothing written", said)
        self.assertIn("broken on purpose", said)


if __name__ == "__main__":
    unittest.main()
