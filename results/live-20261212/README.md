# One whole run with live drives, 2026-12-12

Everything one run of the chain produced on one laptop, from 18:30 to 19:00 UTC: two drives made in the simulation at that moment, their Linux references, the replays into QNX 8.0 in QEMU, the comparisons and the report. It was started by hand with one script; it did not come from a GitHub trigger.

Open [`report.html`](report.html) first (download the folder, or clone the repository, and open the file in a browser).

| Stage | What is here | Result |
|---|---|---|
| The drive | [`drive/`](drive/): for each of two drives the input recording, the Linux reference capture and a manifest; `drive.json` says `"source": "live"` | Both recordings valid; the Linux reference of the speed-loss drive holds cancel requests, so the fault can be judged |
| QNX 8.0 in QEMU | [`qnx-run-local/`](qnx-run-local/): two captures, two results, the step logs, a page for each replay, `target.json` | Engagement: **pass** (178 values of each output). Speed loss: **pass**, cancel requests 2 in the Linux reference and 2 on QNX |
| The report | `report.html`, `summary.md` | **PASS**; the drive is named **LIVE** |
| The same drives into a deliberately broken component | [`with-defect/`](with-defect/): two captures, two results | Speed loss: **fail**, cancel requests 2 and 0, as it must. Engagement: **fail** too, by one value: see below |

## The engagement replay that failed by a little

The patch that breaks the component changes only its reaction to the lost speed signal. Still, the engagement replay of the broken build failed: one value, the first acceleration request after the engagement, needed a difference of 0.279 against the limit of 0.25 that these results were judged with. The good build, on the same drive a few minutes earlier, needed 0.119.

That is the spread of this one value from replay to replay, not the defect. It showed that the limit of 0.25 was too narrow: of ten engagement replays measured, one was over it. New replays are judged with 0.35 ([`../../criteria/`](../../criteria/README.md)). Check it:

```sh
D=results/live-20261212
python3 comparator/compare.py --reference $D/drive/engage-only/linux-reference.output-capture.jsonl \
    --candidate $D/with-defect/engage-only-ci184855a1-output-capture.jsonl \
    --recording $D/drive/engage-only/input-recording.jsonl \
    --criteria criteria/judged.json --result /tmp/engage-new-limit.json; echo "status $?"        # pass, 0
python3 comparator/compare.py --reference $D/drive/speed-loss/linux-reference.output-capture.jsonl \
    --candidate $D/with-defect/speed-loss-ci184855a1-output-capture.jsonl \
    --recording $D/drive/speed-loss/input-recording.jsonl \
    --criteria criteria/judged-cancel-required.json --result /tmp/loss-defect.json; echo "status $?"   # fail, 1
```

The result files in this folder are as the run wrote them, with the limit of 0.25.

## A fault drive is not always judgeable

Earlier the same day another live speed-loss drive could not be judged at all. The replay is open loop: the recording holds the moment the vehicle left cruise control, here 1,113 ms after the last speed value. A replayed component asks to leave after 1,118 to 1,139 ms, so in that replay the recorded disengagement came first and neither the Linux nor the QNX build asked. The comparator said `invalid`, which is right. The drive stage now checks that the Linux reference of a fault drive holds the request, and makes the drive again when it does not. A recording is never edited.

## Limits

- One run, one machine. The simulation, the Linux reference and QEMU ran on the same laptop, one after the other.
- Started by hand, not by a push.
- The simulation itself and the scripts that drive it are not in this repository.
- The drives of this folder are new; they are not the committed recordings of `recordings/`.

Checksums: `sha256sum -c SHA256SUMS` in this folder.
