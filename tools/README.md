# tools

Two small helpers around the evidence files.

| File | What it is |
|---|---|
| `manifest.py` | Writes and checks a `MANIFEST.json`: every file of a folder with its checksum, and for a recording or a capture what it is and whether it is valid |
| `replay_margins.py` | Measures how far apart two or more captures of the same recording are. This is how the limits were found: the Linux build was first compared with itself |
| `test_manifest.py` | 22 tests |

```sh
python3 tools/manifest.py check recordings/engage-only-20261210-1/MANIFEST.json
python3 tools/replay_margins.py recordings/engage-only-20261210-1/input-recording.jsonl \
    recordings/engage-only-20261210-1/linux-reference.output-capture.jsonl \
    results/qnx-qemu/qnx-qemu-engage-only-1.output-capture.jsonl
```
