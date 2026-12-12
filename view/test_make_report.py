#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests of make_report.py on folders built from the sample files of the formats. No network."""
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
RUN_URL = "https://example.org/owner/repository/actions/runs/1"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


make_report = load("make_report_under_test", HERE / "make_report.py")
compare = load("compare_for_the_report_tests", HERE.parent / "comparator" / "compare.py")
DRIVE = json.loads(RECORDING.read_text(encoding="utf-8").splitlines()[0])["run_id"]


class Elements(html.parser.HTMLParser):
    """Every start tag of a page with its attributes and its text, and the text of the page."""

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.tags, self.text, self._skip, self._open = [], [], 0, []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        attrs["#tag"], attrs["#text"] = tag, ""
        self.tags.append((tag, attrs))
        if tag not in ("meta", "br"):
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
            for attrs in self._open:
                attrs["#text"] += data

    def find(self, tag, **wanted):
        return [attrs for name, attrs in self.tags if name == tag
                and all(attrs.get(key.rstrip("_").replace("_", "-")) == value for key, value in wanted.items())]

    def words(self):
        return " ".join(" ".join(self.text).split())


def words_of(attrs):
    return " ".join(attrs["#text"].split())


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.count = 0

    def criteria(self):
        path = self.dir / "criteria.json"
        path.write_text(json.dumps(json.loads(RESULT.read_text(encoding="utf-8"))["criteria"]), encoding="utf-8")
        return path

    def capture(self, change=None):
        """A copy of the sample candidate capture after change(list of lines) has altered it."""
        self.count += 1
        objs = [json.loads(line) for line in CANDIDATE.read_text(encoding="utf-8").splitlines()]
        if change:
            change(objs)
        path = self.dir / ("capture-%d.jsonl" % self.count)
        path.write_text("".join(json.dumps(o) + "\n" for o in objs), encoding="utf-8")
        return path

    def target(self, folder="qnx-run-1", verdicts=("pass",), target=None, pages=True):
        """A target folder with one replay for each verdict: pass, fail, invalid, missing (no result), broken (not valid)."""
        folder = self.dir / folder
        (folder / "pages").mkdir(parents=True)
        (folder / "build-manifest.txt").write_text("source cc 5ef65debedc8a2c4f32a057573ee50d97712d275\n", encoding="utf-8")
        if target:
            (folder / "target.json").write_text(json.dumps({"target": target, "system": "QNX of " + target}), encoding="utf-8")
        for index, verdict in enumerate(verdicts):
            name = "replay-%d" % index
            capture = CANDIDATE
            if verdict == "fail":
                def worse(objs):
                    [o for o in objs if o.get("signal") == "acceleration_request"][3]["value"] += 1.0
                capture = self.capture(worse)
            elif verdict == "invalid":
                capture = self.capture(lambda objs: objs.pop())
            shutil.copy(str(capture), str(folder / (name + "-output-capture.jsonl")))
            (folder / (name + "-steps.log")).write_text("steps\n", encoding="utf-8")
            result = folder / ("result-%s.json" % name)
            if verdict == "pass":
                shutil.copy(str(RESULT), str(result))
            elif verdict in ("fail", "invalid"):
                made = compare.compare(str(REFERENCE), str(capture), str(self.criteria()), str(RECORDING))
                self.assertEqual(made["verdict"], verdict)
                result.write_text(json.dumps(made), encoding="utf-8")
            elif verdict == "broken":
                broken = json.loads(RESULT.read_text(encoding="utf-8"))
                del broken["verdict"]
                result.write_text(json.dumps(broken), encoding="utf-8")
            if pages and verdict != "missing":
                (folder / "pages" / (name + ".html")).write_text("<!DOCTYPE html><title>page</title>", encoding="utf-8")
        return folder

    def drive(self, source="live", recording=RECORDING, **more):
        folder = self.dir / "drive"
        (folder / "one").mkdir(parents=True)
        if recording:
            shutil.copy(str(recording), str(folder / "one" / "input-recording.jsonl"))
        if source is not None:
            said = {"source": source, "started_utc": "2026-12-13T10:02:11Z", "simulator": "the simulator 1.2", "machine": "a laptop"}
            said.update(more)
            (folder / "drive.json").write_text(json.dumps(said), encoding="utf-8")
        return folder

    def run_main(self, *argv, page="report.html"):
        out, err = io.StringIO(), io.StringIO()
        self.page = self.dir / page
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = make_report.main([str(self.page)] + [str(arg) for arg in argv])
        return status, out.getvalue() + err.getvalue()

    def report(self, *argv, status=None, page="report.html"):
        """The page that the command line gives, as elements."""
        got, said = self.run_main(*argv, page=page)
        if status is not None:
            self.assertEqual(got, status, said)
        self.assertTrue(self.page.is_file(), said)
        return Elements(self.page.read_text(encoding="utf-8"))

    def overall(self, view):
        return view.find("section", id="overall")[0]["data-overall"]


class Aggregation(Case):
    """The line for the whole run, and the status the command ends with."""

    def test_pass_when_every_expected_target_ran_and_every_result_is_pass(self):
        view = self.report("--target", self.target(verdicts=("pass", "pass")), "--expected", "qemu", status=0)
        self.assertEqual(self.overall(view), "pass")
        box = view.find("div", class_="verdict-box pass")[0]
        self.assertIn("Run: pass", words_of(box))
        self.assertEqual([(sign["class"], sign["#text"]) for sign in view.find("span", class_="status-sign pass")],
                         [("status-sign pass", "✓")])
        self.assertIn("all 2 results are pass", words_of(box))

    def test_pass_with_two_targets(self):
        view = self.report("--target", self.target("a", target="qemu"), "--target", self.target("b", target="rpi5"),
                           "--expected", "qemu,rpi5", status=0)
        self.assertEqual(self.overall(view), "pass")
        self.assertEqual([section["data-ran"] for section in view.find("section") if "data-target" in section], ["true", "true"])

    def test_fail_when_a_result_is_fail(self):
        view = self.report("--target", self.target(verdicts=("pass", "fail")), "--expected", "qemu", status=1)
        self.assertEqual(self.overall(view), "fail")
        box = view.find("div", class_="verdict-box fail")[0]
        self.assertIn("Run: fail", words_of(box))
        self.assertIn("The result of %s in QEMU is fail." % DRIVE, words_of(box))
        self.assertEqual(view.find("span", class_="status-sign fail")[0]["#text"], "✕")
        row = view.find("tr", data_replay="replay-1")[0]
        self.assertEqual(row["data-state"], "fail")
        self.assertIn("acceleration_request", words_of(row))   # the first reason of the result file

    def test_fail_wins_over_invalid_and_over_a_missing_target(self):
        view = self.report("--target", self.target(verdicts=("invalid", "fail")), "--expected", "qemu,rpi5", status=1)
        self.assertEqual(self.overall(view), "fail")
        box = words_of(view.find("div", class_="verdict-box fail")[0])
        self.assertIn("is invalid", box)
        self.assertIn("The Raspberry Pi 5 did not run.", box)

    def test_invalid_when_none_failed_and_a_result_is_invalid(self):
        view = self.report("--target", self.target(verdicts=("pass", "invalid")), "--expected", "qemu", status=2)
        self.assertEqual(self.overall(view), "invalid")
        box = view.find("div", class_="verdict-box invalid")[0]
        self.assertIn("Run: invalid", words_of(box))
        self.assertIn("not a pass and not a fail", words_of(box))
        self.assertEqual(view.find("span", class_="status-sign invalid")[0]["#text"], "!")
        self.assertIn("capture not valid", words_of(view.find("tr", data_replay="replay-1")[0]))

    def test_incomplete_when_a_result_is_missing(self):
        view = self.report("--target", self.target(verdicts=("pass", "missing")), "--expected", "qemu", status=3)
        self.assertEqual(self.overall(view), "incomplete")
        box = view.find("div", class_="verdict-box incomplete")[0]
        self.assertIn("Run: incomplete", words_of(box))
        self.assertIn("There is no result of %s in QEMU." % DRIVE, words_of(box))
        self.assertEqual(view.find("tr", data_replay="replay-1")[0]["data-state"], "no result")
        self.assertEqual(view.find("div", class_="verdict-box pass"), [])

    def test_incomplete_when_a_drive_of_the_run_has_no_file_at_all(self):
        other = self.dir / "other.jsonl"
        other.write_text(RECORDING.read_text(encoding="utf-8").replace(DRIVE, "another-drive-1"), encoding="utf-8")
        view = self.report("--target", self.target(), "--recording", RECORDING, "--recording", other, status=3)
        self.assertIn("There is no result of another-drive-1 in QEMU.", view.words())

    def test_pass_when_every_named_recording_has_its_result(self):
        self.report("--target", self.target(), "--recording", RECORDING, status=0)

    def test_a_result_of_another_drive_is_not_a_pass(self):
        other = self.dir / "other.jsonl"
        other.write_text(RECORDING.read_text(encoding="utf-8").replace(DRIVE, "another-drive-1"), encoding="utf-8")
        view = self.report("--target", self.target(), "--recording", other, status=3)
        self.assertIn("not a drive of this run", view.words())

    def test_a_result_about_another_capture_is_not_a_pass(self):
        folder = self.target()
        shutil.copy(str(self.capture(lambda objs: objs[0].update(notes="another file"))), str(folder / "replay-0-output-capture.jsonl"))
        view = self.report("--target", folder, status=3)
        self.assertEqual(view.find("tr", data_replay="replay-0")[0]["data-state"], "mismatch")
        self.assertIn("result of another capture", view.words())

    def test_a_result_file_that_is_not_valid_is_named_with_the_rule_and_is_not_a_pass(self):
        view = self.report("--target", self.target(verdicts=("pass", "broken")), status=3)
        self.assertEqual(self.overall(view), "incomplete")
        row = view.find("tr", data_replay="replay-1")[0]
        self.assertEqual(row["data-state"], "not valid")
        self.assertIn("result file not valid", words_of(row))
        self.assertRegex(words_of(row), r"CR-\d+")
        self.assertIn("verdict", words_of(row))
        self.assertIn("The result file of %s in QEMU is not valid." % DRIVE, view.words())

    def test_every_verdict_shown_is_the_one_of_its_result_file(self):
        folder = self.target(verdicts=("pass", "fail", "invalid"))
        view = self.report("--target", folder)
        for index in range(3):
            said = json.loads((folder / ("result-replay-%d.json" % index)).read_text(encoding="utf-8"))["verdict"]
            self.assertEqual(view.find("tr", data_replay="replay-%d" % index)[0]["data-state"], said)

    def test_the_outputs_captured_come_from_the_end_record_of_the_capture(self):
        counts = json.loads(CANDIDATE.read_text(encoding="utf-8").splitlines()[-1])["counts"]
        view = self.report("--target", self.target())
        cells = [words_of(cell) for cell in view.find("td", class_="num")]
        self.assertEqual(cells, [str(counts[signal]) for signal in ("target_speed", "acceleration_request", "cancel")])


class Targets(Case):
    def test_a_missing_expected_target_is_shown_as_did_not_run_and_the_run_is_incomplete(self):
        view = self.report("--target", self.target(), "--expected", "qemu,rpi5", status=3)
        self.assertEqual(self.overall(view), "incomplete")
        section = view.find("section", id="rpi5")[0]
        self.assertEqual((section["data-ran"], section["class"]), ("false", "did-not-run"))
        self.assertIn("Did not run", words_of(section))
        self.assertIn("no files of this target were given", words_of(section))
        self.assertIn("QNX 8.0 on the Raspberry Pi 5", words_of(section))
        self.assertIn("The Raspberry Pi 5 did not run.", words_of(view.find("div", class_="verdict-box incomplete")[0]))
        self.assertEqual(view.find("div", class_="verdict-box pass"), [])
        self.assertEqual([cell for cell in view.find("td", class_="state") if "#rpi5" in str(cell)], [])

    def test_no_target_folder_at_all_shows_the_expected_target_as_did_not_run(self):
        view = self.report("--expected", "qemu", status=3)
        self.assertEqual(view.find("section", id="qemu")[0]["data-ran"], "false")

    def test_an_empty_folder_is_a_target_that_did_not_run(self):
        (self.dir / "empty").mkdir()
        view = self.report("--target", self.dir / "empty", "--expected", "qemu", status=3)
        section = view.find("section", id="qemu")[0]
        self.assertEqual(section["data-ran"], "false")
        self.assertIn("holds no capture, no result and no log", words_of(section))

    def test_a_folder_without_target_json_is_qemu_and_takes_the_system_line_from_the_capture(self):
        header = json.loads(CANDIDATE.read_text(encoding="utf-8").splitlines()[0])
        view = self.report("--target", self.target())
        section = view.find("section", id="qemu")[0]
        self.assertIn(header["target"]["os_version"], words_of(section))
        self.assertIn(header["build"]["source_revision"], words_of(section))
        for binary in header["build"]["binaries"]:
            self.assertIn(binary["sha256"], words_of(section))

    def test_target_json_names_the_target_and_the_system(self):
        view = self.report("--target", self.target(target="rpi5"), "--expected", "rpi5", status=0)
        self.assertIn("QNX of rpi5", words_of(view.find("section", id="rpi5")[0]))
        self.assertEqual(view.find("section", id="qemu"), [])

    def test_the_build_comes_from_the_manifest_when_no_capture_is_valid(self):
        folder = self.target(verdicts=("missing",))
        (folder / "replay-0-output-capture.jsonl").unlink()
        view = self.report("--target", folder, status=3)
        self.assertIn("5ef65debedc8a2c4f32a057573ee50d97712d275", words_of(view.find("section", id="qemu")[0]))

    def test_the_link_to_a_page_is_relative_and_only_there_when_the_file_exists(self):
        folder = self.target(verdicts=("pass", "pass"))
        (folder / "pages" / "replay-1.html").unlink()
        view = self.report("--target", folder)
        links = [link["href"] for link in view.find("a") if not link["href"].startswith("#")]
        self.assertEqual(links, ["qnx-run-1/pages/replay-0.html"])
        self.assertTrue((self.page.parent / links[0]).is_file())
        self.assertIn("no page", words_of(view.find("tr", data_replay="replay-1")[0]))

    def test_a_page_written_inside_the_target_folder_links_to_pages(self):
        folder = self.target()
        view = self.report("--target", folder, page="qnx-run-1/report.html")
        self.assertEqual([link["href"] for link in view.find("a") if not link["href"].startswith("#")], ["pages/replay-0.html"])


class Drive(Case):
    def box(self, view):
        return words_of(view.find("div", class_="drive-box")[0])

    def test_without_a_drive_folder_the_drive_is_recorded(self):
        view = self.report("--target", self.target(), status=0)
        self.assertEqual(view.find("section", id="drive")[0]["data-drive"], "recorded")
        self.assertIn("recorded", self.box(view))
        self.assertIn("No simulation ran in this run", self.box(view))
        self.assertNotIn("live", self.box(view).lower())

    def test_a_live_drive_says_when_and_on_what_simulator(self):
        view = self.report("--target", self.target(), "--drive", self.drive("live"), status=0)
        self.assertEqual(view.find("section", id="drive")[0]["data-drive"], "live")
        box = self.box(view)
        self.assertTrue(box.startswith("live"), box)
        self.assertIn("The simulation ran in this run", box)
        self.assertIn("2026-12-13T10:02:11Z", box)
        self.assertIn("the simulator 1.2", box)
        self.assertNotIn("recordings committed", box)

    def test_a_drive_folder_that_says_recorded_is_recorded(self):
        view = self.report("--target", self.target(), "--drive", self.drive("recorded"), status=0)
        self.assertEqual(view.find("section", id="drive")[0]["data-drive"], "recorded")
        self.assertIn("No simulation ran in this run", self.box(view))

    def test_a_drive_folder_that_does_not_say_is_not_known_and_not_a_pass(self):
        for source in (None, "maybe"):
            with self.subTest(source):
                shutil.rmtree(str(self.dir / "drive"), ignore_errors=True)
                shutil.rmtree(str(self.dir / "qnx-run-1"), ignore_errors=True)
                view = self.report("--target", self.target(), "--drive", self.drive(source), page="report-%s.html" % source, status=3)
                self.assertEqual(view.find("section", id="drive")[0]["data-drive"], "unknown")
                self.assertIn("not known", self.box(view))

    def test_a_live_drive_that_the_results_do_not_rest_on_is_not_a_pass(self):
        other = self.dir / "other.jsonl"
        other.write_text(RECORDING.read_text(encoding="utf-8").replace(DRIVE, "live-drive-1"), encoding="utf-8")
        view = self.report("--target", self.target(), "--drive", self.drive("live", recording=other), status=3)
        self.assertIn("not a drive of this run", view.words())
        self.assertIn("There is no result of live-drive-1 in QEMU.", view.words())


class Page(Case):
    def everything(self):
        return self.report("--target", self.target(verdicts=("pass", "fail", "invalid", "missing", "broken")),
                           "--drive", self.drive("live"), "--expected", "qemu,rpi5", "--run-url", RUN_URL,
                           "--commit", "c3eed9d08b2184c2bb22bf36cac7915d58e57b5b")

    def test_the_page_names_its_language_and_has_landmarks(self):
        view = self.everything()
        self.assertEqual(view.find("html")[0]["lang"], "en")
        for tag in ("header", "main", "footer", "nav", "h1"):
            self.assertEqual(len(view.find(tag)), 1, tag)
        self.assertTrue(view.find("nav")[0]["aria-label"])
        for section in view.find("section"):
            self.assertEqual(len(view.find("h2", id=section["aria-labelledby"])), 1)
        for anchor in (link["href"][1:] for link in view.find("a") if link["href"].startswith("#")):
            self.assertEqual(len(view.find("section", id=anchor)), 1, anchor)
        for wrap in view.find("div", class_="table-wrap"):
            self.assertEqual((wrap["role"], wrap["tabindex"]), ("region", "0"))

    def test_the_page_loads_nothing_from_outside(self):
        text = self.page_text()
        self.assertEqual(text.count(RUN_URL), 2)   # the link and its text
        rest = text.replace(RUN_URL, "")
        for needle in ("http://", "https://", "//cdn", "<script", "<link", "<img", "<iframe", "@import", "url("):
            self.assertNotIn(needle, rest)

    def page_text(self):
        self.everything()
        return self.page.read_text(encoding="utf-8")

    def test_light_and_dark_and_print_come_with_the_page(self):
        text = self.page_text()
        for needle in ("prefers-color-scheme: dark", "@media print", "@media (max-width: 560px)"):
            self.assertIn(needle, text)

    def test_the_commit_and_the_run_link_are_shown_when_given(self):
        view = self.everything()
        self.assertIn("c3eed9d08b2184c2bb22bf36cac7915d58e57b5b", words_of(view.find("header")[0]))
        self.assertEqual([link["href"] for link in view.find("a") if link["href"].startswith("http")], [RUN_URL])
        plain = self.report("--target", self.dir / "qnx-run-1", page="plain.html")
        self.assertEqual(plain.find("dl", class_="about"), [])

    def test_what_the_run_does_not_show_claims_nothing_more(self):
        view = self.report("--target", self.target(), status=0)
        limits = words_of(view.find("section", id="limits")[0])
        for needle in ("Not a closed loop", "QEMU is an emulator", "tens of milliseconds", "Not a safety argument"):
            self.assertIn(needle, limits)
        words = view.words().lower().replace("not a safety argument", "")
        for claim in ("safe", "real-time", "real time", "certified", "identical", "proven", "guarantee"):
            self.assertNotIn(claim, words)

    def test_synthetic_files_are_named_as_made_up(self):
        view = self.report("--target", self.target())   # the sample files of the formats are synthetic
        self.assertIn("Synthetic data: made up, not a run", words_of(view.find("p", class_="banner synthetic")[0]))

    def test_texts_of_the_files_are_escaped(self):
        folder = self.target(target="qemu")
        (folder / "target.json").write_text(json.dumps({"target": "qemu", "system": "<script>alert(1)</script> & more"}), encoding="utf-8")
        got, said = self.run_main("--target", folder, "--summary", self.dir / "summary.md")
        text = self.page.read_text(encoding="utf-8")
        self.assertNotIn("<script", text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; more", text)
        self.assertNotIn("<script", (self.dir / "summary.md").read_text(encoding="utf-8"))


class Summary(Case):
    def test_the_summary_has_one_row_for_each_target_and_drive(self):
        got, said = self.run_main("--target", self.target(verdicts=("pass", "fail", "missing")), "--expected", "qemu,rpi5",
                                  "--summary", self.dir / "summary.md", "--run-url", RUN_URL, "--commit", "c3eed9d")
        self.assertEqual(got, 1, said)
        text = (self.dir / "summary.md").read_text(encoding="utf-8")
        rows = [line for line in text.splitlines() if line.startswith("| QNX")]
        self.assertEqual(len(rows), 4)
        self.assertEqual([row.split(" | ")[2] for row in rows], ["**pass**", "**fail**", "**no result**", "**did not run**"])
        self.assertTrue(rows[3].startswith("| QNX 8.0 on the Raspberry Pi 5 |"))
        self.assertEqual(len(set(row.count(" | ") for row in rows)), 1)
        self.assertIn("## Run report: ✕ FAIL", text)
        self.assertIn("**Drive: recorded.**", text)
        self.assertIn("The Raspberry Pi 5 did not run.", text)
        self.assertIn(RUN_URL, text)
        self.assertIn("Not a closed loop", text)

    def test_the_summary_says_live_for_a_live_drive(self):
        self.run_main("--target", self.target(), "--drive", self.drive("live"), "--summary", self.dir / "summary.md")
        text = (self.dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("**Drive: live.**", text)
        self.assertIn("✓ PASS", text)


class CommandLine(Case):
    def nothing_written(self, *argv):
        got, said = self.run_main(*argv)
        self.assertEqual(got, 3, said)
        self.assertFalse(self.page.exists(), said)
        return said

    def test_a_wrong_command_line_writes_nothing(self):
        folder = self.target()
        for argv in ((), ("--target", folder, "--expected", "qemu,moon"), ("--target", folder, "--expected", ""),
                     ("--target", folder, "--unknown"), ("--target", folder, "--run-url", "javascript:alert(1)"),
                     ("--target", folder, "--run-url", 'https://example.org/"><script>'),
                     ("--target", folder, "--commit", "not a revision"), ("--target",)):
            with self.subTest(argv):
                self.assertIn("make_report.py", self.nothing_written(*argv))

    def test_a_folder_that_is_not_there_writes_nothing(self):
        self.assertIn("nothing written", self.nothing_written("--target", self.dir / "absent"))
        self.assertIn("nothing written", self.nothing_written("--target", self.target(), "--drive", self.dir / "absent"))

    def test_two_folders_of_one_target_write_nothing(self):
        self.assertIn("two folders", self.nothing_written("--target", self.target("a"), "--target", self.target("b")))

    def test_a_target_json_that_names_no_target_writes_nothing(self):
        folder = self.target()
        (folder / "target.json").write_text('{"target": "moon", "system": "x"}', encoding="utf-8")
        self.assertIn("target.json", self.nothing_written("--target", folder))

    def test_a_page_is_never_written_over(self):
        folder = self.target()
        got, _ = self.run_main("--target", folder)
        self.assertEqual(got, 0)
        before = self.page.read_bytes()
        got, said = self.run_main("--target", folder, "--summary", self.dir / "summary.md")
        self.assertEqual(got, 3)
        self.assertIn("never written over", said)
        self.assertEqual(self.page.read_bytes(), before)
        self.assertFalse((self.dir / "summary.md").exists())

    def test_a_summary_is_never_written_over(self):
        (self.dir / "summary.md").write_text("mine", encoding="utf-8")
        self.nothing_written("--target", self.target(), "--summary", self.dir / "summary.md")
        self.assertEqual((self.dir / "summary.md").read_text(encoding="utf-8"), "mine")

    def test_the_statuses_as_a_program_with_closed_streams(self):
        """As the stage script calls it; a wrong command line must not fail on closed streams (Python 3.14)."""
        script = str(HERE / "make_report.py")
        for verdicts, status in ((("pass",), 0), (("fail",), 1), (("invalid",), 2), (("missing",), 3)):
            with self.subTest(verdicts):
                folder = self.target("run-%d" % status, verdicts=verdicts)
                done = subprocess.run([sys.executable, "-B", script, str(self.dir / ("page-%d.html" % status)), "--target", str(folder)],
                                      capture_output=True, text=True)
                self.assertEqual(done.returncode, status, done.stdout + done.stderr)
                self.assertIn("overall  " + {0: "PASS", 1: "FAIL", 2: "INVALID", 3: "INCOMPLETE"}[status], done.stdout)
        done = subprocess.run([sys.executable, "-B", script, str(self.dir / "no.html"), "--nonsense"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        self.assertEqual(done.returncode, 3)
        closed = subprocess.run("exec %s -B %s %s --nonsense >&- 2>&-" % (sys.executable, script, self.dir / "no.html"), shell=True)
        self.assertEqual(closed.returncode, 3)
        self.assertFalse((self.dir / "no.html").exists())


if __name__ == "__main__":
    unittest.main()
