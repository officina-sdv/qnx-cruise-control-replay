# view

Turns a run into one HTML page that needs nothing from outside: no server, no network, no other file.

| File | What it is |
|---|---|
| `make_view.py` | Writes the page from a recording, a reference capture, a candidate capture and a result (any one of them is enough). Needs only Python 3.10 |
| `test_make_view.py` | 130 tests |
| `make_report.py` | Writes one page, and a Markdown summary, for a whole triggered run: every target with the verdict of each replay |
| `test_make_report.py` | 42 tests |

```sh
make pages       # the pages of the recorded runs, in out/pages/
```

or one page by hand:

```sh
python3 view/make_view.py /tmp/my-page.html \
    --recording recordings/speed-loss-20261210-1/input-recording.jsonl \
    --reference recordings/speed-loss-20261210-1/linux-reference.output-capture.jsonl \
    --candidate results/qnx-qemu/qnx-qemu-speed-loss-1.output-capture.jsonl \
    --result    results/qnx-qemu/result-speed-loss-tight.json
```

The page shows, from top to bottom: the verdict with its reasons and the limits used; the signals over time, with a grey band where a signal was declared lost and a mark at the first value without a counterpart; the events (cruise control engaged, cancel requests); and a table of who ran what, on which build and target.

The view shows; it judges nothing. The verdict is the one in the result file. A file that breaks a rule of its format is named and not drawn. A page is never written over.

## The report of a triggered run

`make_report.py` gathers what the stages of one triggered run kept. `scripts/ci_report.sh` calls it as the last stage.

```sh
python3 view/make_report.py /tmp/report.html --summary /tmp/summary.md \
    --target out/ci --expected qemu \
    --recording recordings/engage-only-20261210-1/input-recording.jsonl \
    --recording recordings/speed-loss-20261210-1/input-recording.jsonl
```

`--target` is the folder a target stage kept (`out/ci` after a run of `scripts/ci_qnx.sh`); give one for each target. `--drive` is the folder of a drive made in the run; without it the page says that the drive is the recordings of the repository. `--expected` names the targets that must have run: `qemu`, `rpi5`.

The page shows, from top to bottom: one line for the whole run; where the drive came from, **live** or **recorded**; one section for each target with the line its system printed, the source revision and the checksums of the programs as built, and a table of the replays with the verdict, the outputs captured, the first reason and a link to the page of the replay; and what the run does not show.

The report judges nothing either. Each verdict is the one in a result file. The line for the whole run follows one rule:

| Line | When | Status |
|---|---|---|
| pass | Every expected target ran and every result is `pass` | 0 |
| fail | A result is `fail` | 1 |
| invalid | No result is `fail`, and one is `invalid` | 2 |
| incomplete | An expected target did not run, or a result is missing, is not valid, or does not belong to the capture or the drive beside it | 3 |

A target that was expected and did not run is shown as "did not run"; it is never left out and the run is then never shown as a pass. Status 3 also when nothing was written. A page is never written over.
