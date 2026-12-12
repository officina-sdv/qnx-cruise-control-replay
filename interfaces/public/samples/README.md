# Samples

Hand-made examples of the three [formats](../INTERFACES.md). They are **not** results of a real run, every file says `"synthetic": true`, and the criteria in them are **not** proposed values.

The files are written by [`tools/make_samples.py`](../tools/make_samples.py). Change the script and run it again; do not edit a sample by hand, because the checksums in the other samples would no longer match.

| File | Valid | What it shows |
|---|---|---|
| `input-recording.valid.jsonl` | yes | Four seconds: cruise control is engaged at 0.5 s, the driver asks for +5 km/h at 1.0 s, and the speed signal is lost from 2.0 s (declared in `signal_loss`). The vehicle side leaves cruise control at 3.5 s |
| `input-recording.invalid.jsonl` | **no** | The same recording with one `vehicle_speed` sample removed. Reason: **IR-6**, the `seq` of `vehicle_speed` jumps from 2 to 4, and **IR-7**, the file holds 7 `vehicle_speed` samples but `counts` says 8. It is missing data, so it must never be replayed |
| `output-capture.reference.valid.jsonl` | yes | The reference on Linux, captured live in the run of the input recording. Target speed and acceleration request while engaged, then the cancel request after the speed signal is lost |
| `output-capture.candidate.valid.jsonl` | yes | The candidate on QNX, captured in a replay of the same input recording. The same outputs, 20 ms later and with slightly different acceleration requests |
| `output-capture.invalid.jsonl` | **no** | The candidate capture cut after its tenth sample. Reason: **OC-3**, the last line is not an end record. A capture that stopped early is missing data, so a comparison with it gives `invalid` |
| `comparison-result.valid.json` | yes | The result of comparing the two valid captures with the example criteria: `pass` |
| `comparison-result.invalid.json` | **no** | A result that says `pass` although its `cancel` check is not met. Reason: **CR-2**, a `pass` needs every check met |

There are two valid output captures because a comparison needs a pair.

Check them:

```sh
python3 tools/validate.py samples/*.jsonl samples/*.json
```

The command prints one line for each file and ends with status 1, because three of the files are invalid on purpose.
