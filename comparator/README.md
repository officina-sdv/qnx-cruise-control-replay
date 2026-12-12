# comparator

Says whether a candidate run gave the outputs of a reference run: **pass**, **fail** or **invalid**.

| File | What it is |
|---|---|
| `compare.py` | The comparator. Needs only Python 3.10 |
| `test_compare.py` | 99 tests |

```sh
python3 comparator/compare.py \
    --reference recordings/speed-loss-20261210-1/linux-reference.output-capture.jsonl \
    --candidate results/qnx-qemu/qnx-qemu-speed-loss-1.output-capture.jsonl \
    --criteria  results/qnx-qemu/criteria-tight-cancel-required.json \
    --recording recordings/speed-loss-20261210-1/input-recording.jsonl \
    --result /tmp/my-result.json; echo "status $?"
```

| Exit status | Verdict | Meaning |
|---|---|---|
| 0 | pass | Every output of each run has a counterpart in the other, within the limits |
| 1 | fail | Some output has none; the first one is named |
| 2 | invalid | Data is missing, cut, late, or the files do not belong together. Never a pass |
| 3 | no result | Nothing was written: wrong command line, a file that cannot be read, a result file that is there already |

Status 0 means pass and nothing else, so that a script can rely on it; the one exception is `--help`, which prints the usage and ends with status 0. A wrong command line prints the usage and ends with status 3.

The limits are in the criteria file, not in the program. A result file is never written over. How it decides, step by step: [`../interfaces/public/INTERFACES.md`](../interfaces/public/INTERFACES.md), section 6; in short: [`../docs/how-it-works.md`](../docs/how-it-works.md#how-the-comparator-decides).
