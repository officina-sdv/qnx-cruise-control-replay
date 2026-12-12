# interfaces

The three file formats that everything else here reads and writes.

| In `public/` | What it is |
|---|---|
| `INTERFACES.md` | The description, version 1: the input recording, the output capture, the comparison result, and the rules each must keep |
| `samples/` | Small hand-made examples of each format, valid and invalid on purpose; its `README.md` says which is which |
| `tools/validate.py` | Says `valid` or `invalid` for any file of the three formats, with the rule that is broken |
| `tools/make_samples.py`, `tools/test_validate.py` | Write the samples again; 17 tests |

```sh
python3 interfaces/public/tools/validate.py recordings/engage-only-20261210-1/input-recording.jsonl
python3 interfaces/public/tools/validate.py interfaces/public/samples/*.jsonl interfaces/public/samples/*.json
```

The second command ends with status 1: three of the samples are invalid on purpose.

The formats name the component's signals by neutral names (`vehicle_speed`, `target_speed`, …). Which bus address carries which signal is the adapter's business.
