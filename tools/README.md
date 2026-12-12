# tools

Three small helpers around the evidence files.

| File | What it is |
|---|---|
| `manifest.py` | Writes and checks a `MANIFEST.json`: every file of a folder with its checksum, and for a recording or a capture what it is and whether it is valid |
| `replay_margins.py` | Measures how far apart two or more captures of the same recording are. This is how the limits were found: the Linux build was first compared with itself |
| `output_period.py` | Says how regularly the component published its outputs in a capture: the median, smallest and largest time between two samples. This is how the 51 ms period of the QNX build was found ([results](../results/qnx-qemu/README.md#the-output-period-a-difference-inside-the-limits)) |
| `test_manifest.py`, `test_output_period.py` | 22 and 5 tests |

```sh
python3 tools/manifest.py check recordings/engage-only-20261210-1/MANIFEST.json
python3 tools/replay_margins.py recordings/engage-only-20261210-1/input-recording.jsonl \
    recordings/engage-only-20261210-1/linux-reference.output-capture.jsonl \
    results/qnx-qemu/qnx-qemu-engage-only-1.output-capture.jsonl
python3 tools/output_period.py recordings/engage-only-20261210-1/linux-reference.output-capture.jsonl \
    results/qnx-qemu/qnx-qemu-engage-only-1.output-capture.jsonl
```
