# view

Turns a run into one HTML page that needs nothing from outside: no server, no network, no other file.

| File | What it is |
|---|---|
| `make_view.py` | Writes the page from a recording, a reference capture, a candidate capture and a result (any one of them is enough). Needs only Python 3.10 |
| `test_make_view.py` | 130 tests |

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
