#!/usr/bin/env python3
"""Tests of manifest.py, on the sample files of the formats."""
import contextlib
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SAMPLES = HERE.parent / "interfaces" / "public" / "samples"
sys.path.insert(0, str(HERE))
import manifest  # noqa: E402

RECORDING = "input-recording.valid.jsonl"
REFERENCE = "output-capture.reference.valid.jsonl"


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name in (RECORDING, REFERENCE, "output-capture.invalid.jsonl"):
            shutil.copy(SAMPLES / name, self.dir / name)
        (self.dir / "notes.txt").write_text("How the files were made.\n", encoding="utf-8")
        self.out = self.dir / "MANIFEST.json"

    def make(self, *names, status=0):
        self.assertEqual(manifest.main(["make", str(self.out)] + [str(self.dir / n) for n in names]), status)
        return json.loads(self.out.read_text(encoding="utf-8")) if self.out.exists() else None

    def check(self):
        return manifest.main(["check", str(self.out)])

    def keep(self, *names):
        """Only these files stay beside the manifest."""
        for path in self.dir.iterdir():
            if path.name not in names + (self.out.name,):
                path.unlink()

    def said(self, *argv):
        """(status, what was printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = manifest.main(list(argv))
        return status, out.getvalue()


class Make(Case):
    def test_each_file_has_its_checksum_and_size(self):
        made = self.make(RECORDING, REFERENCE, "notes.txt")
        self.assertEqual([f["name"] for f in made["files"]], [RECORDING, REFERENCE, "notes.txt"])
        for entry in made["files"]:
            data = (self.dir / entry["name"]).read_bytes()
            self.assertEqual(entry["sha256"], manifest.hashlib.sha256(data).hexdigest())
            self.assertEqual(entry["bytes"], len(data))

    def test_a_recording_says_what_it_is(self):
        entry = self.make(RECORDING)["files"][0]
        header = json.loads((self.dir / RECORDING).read_text().splitlines()[0])
        self.assertEqual(entry["format"], "input-recording")
        self.assertIs(entry["valid"], True)
        self.assertEqual(entry["run_id"], header["run_id"])
        self.assertEqual(entry["synthetic"], header["synthetic"])
        self.assertEqual(entry["revisions"], header["revisions"])
        self.assertEqual(entry["settings"], header["settings"])
        self.assertEqual(entry["end_ns"], 4000000000)
        self.assertEqual(sum(entry["counts"].values()), 27)

    def test_a_capture_says_live_or_replay_and_what_it_rests_on(self):
        entry = self.make(REFERENCE)["files"][0]
        header = json.loads((self.dir / REFERENCE).read_text().splitlines()[0])
        self.assertEqual(entry["format"], "output-capture")
        self.assertEqual((entry["role"], entry["source"]), ("reference", "live"))
        self.assertEqual(entry["input_recording_sha256"], header["input_recording"]["sha256"])
        self.assertEqual(entry["build"], header["build"])
        self.assertEqual(entry["target"], header["target"])

    def test_the_capture_and_its_recording_are_tied_together(self):
        made = self.make(RECORDING, REFERENCE)
        self.assertIs(made["files"][1]["input_recording_in_this_manifest"], True)
        made = self.make_again(REFERENCE)
        self.assertIs(made["files"][0]["input_recording_in_this_manifest"], False)

    def make_again(self, *names):
        self.out.unlink()
        return self.make(*names)

    def test_an_invalid_file_is_listed_as_invalid_and_the_status_says_so(self):
        made = self.make(RECORDING, "output-capture.invalid.jsonl", status=1)
        entry = made["files"][1]
        self.assertIs(entry["valid"], False)
        self.assertTrue(entry["faults"])

    def test_a_replay_says_what_it_published(self):
        name = "output-capture.candidate.valid.jsonl"
        shutil.copy(SAMPLES / name, self.dir / name)
        entry = self.make(name)["files"][0]
        end = json.loads((self.dir / name).read_text().splitlines()[-1])
        self.assertEqual(entry["source"], "replay")
        self.assertEqual(entry["replay"], end["replay"])
        self.assertNotIn("replay", self.make_again(REFERENCE)["files"][0])

    def test_a_jsonl_file_that_is_no_recording_and_no_capture_is_listed_as_invalid(self):
        whole = (self.dir / RECORDING).read_bytes()
        for number, data in enumerate((b"", whole[:40], b"{}\n", b"[1, 2]\n")):
            with self.subTest(data=data[:20]):
                if self.out.exists():
                    self.out.unlink()
                name = "cut-%d.jsonl" % number
                (self.dir / name).write_bytes(data)
                entry = self.make(name, status=1)["files"][0]
                self.assertIs(entry["valid"], False)
                self.assertTrue(entry["faults"])

    def test_another_file_is_listed_with_its_checksum_only(self):
        entry = self.make("notes.txt")["files"][0]
        self.assertEqual(sorted(entry), ["bytes", "name", "sha256"])

    def test_a_manifest_is_never_written_over(self):
        self.make(RECORDING)
        before = self.out.read_bytes()
        self.assertEqual(manifest.main(["make", str(self.out), str(self.dir / REFERENCE)]), 2)
        self.assertEqual(self.out.read_bytes(), before)

    def test_a_file_that_is_not_there_or_in_another_folder_gives_no_manifest(self):
        self.make("not-there.jsonl", status=2)
        self.assertFalse(self.out.exists())
        self.assertEqual(manifest.main(["make", str(self.out), str(SAMPLES / RECORDING)]), 2)
        self.assertEqual(manifest.main(["make", str(self.out)]), 2)
        self.assertFalse(self.out.exists())


class Check(Case):
    def test_unchanged_files_match(self):
        self.make(RECORDING, REFERENCE, "notes.txt")
        self.keep(RECORDING, REFERENCE, "notes.txt")
        self.assertEqual(self.check(), 0)

    def test_a_file_that_the_manifest_does_not_list_does_not_match(self):
        self.make(RECORDING, REFERENCE)
        self.keep(RECORDING, REFERENCE, "notes.txt")
        status, said = self.said("check", str(self.out))
        self.assertEqual(status, 1)
        self.assertIn("NOT LISTED notes.txt", said)
        self.keep(RECORDING, REFERENCE)
        self.assertEqual(self.check(), 0)

    def test_a_manifest_that_lists_nothing_is_status_2(self):
        self.out.write_text('{"manifest": 1, "files": []}', encoding="utf-8")
        self.assertEqual(self.check(), 2)

    def test_a_statement_of_the_manifest_that_the_file_does_not_bear_out_does_not_match(self):
        self.make(RECORDING, REFERENCE, "output-capture.invalid.jsonl", status=1)
        self.keep(RECORDING, REFERENCE, "output-capture.invalid.jsonl")
        self.assertEqual(self.check(), 0)
        made = json.loads(self.out.read_text(encoding="utf-8"))
        changes = (("valid", 2, lambda e: e.update(valid=True)), ("faults", 2, lambda e: e.pop("faults")),
                   ("run_id", 0, lambda e: e.update(run_id="another-run")), ("counts", 0, lambda e: e["counts"].update(sim_time=1)),
                   ("source", 1, lambda e: e.update(source="replay")),
                   ("input_recording_in_this_manifest", 1, lambda e: e.update(input_recording_in_this_manifest=False)),
                   ("added", 0, lambda e: e.update(added="by hand")))
        for member, index, change in changes:
            with self.subTest(member):
                edited = json.loads(json.dumps(made))
                change(edited["files"][index])
                self.out.write_text(json.dumps(edited, indent=1) + "\n", encoding="utf-8")
                status, said = self.said("check", str(self.out))
                self.assertEqual(status, 1, said)
                self.assertIn("STATED OTHERWISE", said)
                self.assertIn(member, said)

    def test_a_changed_file_does_not_match(self):
        self.make(RECORDING, REFERENCE)
        self.keep(RECORDING, REFERENCE)
        with open(self.dir / REFERENCE, "ab") as out:
            out.write(b"\n")
        status, said = self.said("check", str(self.out))
        self.assertEqual(status, 1)
        self.assertEqual(said.splitlines(), ["ok        " + RECORDING, "DIFFERENT " + REFERENCE])

    def test_a_file_changed_without_another_size_does_not_match(self):
        self.make(RECORDING, "notes.txt")
        self.keep(RECORDING, "notes.txt")
        (self.dir / "notes.txt").write_text("How the files were MADE.\n", encoding="utf-8")
        self.assertEqual(self.check(), 1)

    def test_a_missing_file_does_not_match(self):
        self.make(RECORDING, "notes.txt")
        self.keep(RECORDING)
        status, said = self.said("check", str(self.out))
        self.assertEqual(status, 1)
        self.assertEqual(said.splitlines(), ["ok        " + RECORDING, "MISSING   notes.txt"])

    def test_a_capture_whose_recording_is_gone_is_no_longer_tied_to_it(self):
        self.make(RECORDING, REFERENCE)
        self.keep(REFERENCE)
        status, said = self.said("check", str(self.out))
        self.assertEqual(status, 1)
        self.assertEqual(said.splitlines(), ["MISSING   " + RECORDING,
                                             "STATED OTHERWISE %s: input_recording_in_this_manifest" % REFERENCE])

    def test_a_tie_to_a_recording_that_is_not_listed_does_not_match(self):
        made = self.make(REFERENCE)
        self.keep(REFERENCE)
        self.assertEqual(self.check(), 0)
        made["files"][0]["input_recording_in_this_manifest"] = True
        self.out.write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")
        status, said = self.said("check", str(self.out))
        self.assertEqual((status, said.strip()), (1, "STATED OTHERWISE %s: input_recording_in_this_manifest" % REFERENCE))

    def test_a_file_listed_twice_is_status_2(self):
        made = self.make(RECORDING)
        self.keep(RECORDING)
        made["files"].append(made["files"][0])
        self.out.write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")
        self.assertEqual(self.check(), 2)

    def test_a_manifest_that_cannot_be_read_is_status_2(self):
        self.assertEqual(self.check(), 2)
        self.out.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.check(), 2)
        self.out.write_text('{"files": [{"name": "../outside", "sha256": "0", "bytes": 1}]}', encoding="utf-8")
        self.assertEqual(self.check(), 2)

    def test_the_files_are_looked_for_beside_the_manifest(self):
        self.make(RECORDING)
        moved = self.dir / "moved"
        moved.mkdir()
        shutil.copy(self.out, moved / "MANIFEST.json")
        shutil.copy(self.dir / RECORDING, moved / RECORDING)
        self.assertEqual(manifest.main(["check", str(moved / "MANIFEST.json")]), 0)


if __name__ == "__main__":
    unittest.main()
