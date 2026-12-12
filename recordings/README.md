# Recordings

Each folder is one drive in the simulator on Linux: the inputs that the cruise-control component received (`input-recording.jsonl`), and what the Linux build of the component gave when that recording was replayed into it (`linux-reference.output-capture.jsonl`, and `linux-repeat-N` for further replays of the same recording). The formats are in [`../interfaces/public/INTERFACES.md`](../interfaces/public/INTERFACES.md). `MANIFEST.json` lists every file with its checksum.

| Folder | The drive | Used for |
|---|---|---|
| `engage-only-20261210-1` | Cruise control engaged at 6.69 s at 14.96 km/h, no speed key, brake at 15.75 s | **Judged**, tight criteria |
| `speed-loss-20261210-1` | Engaged; the vehicle speed signal is withheld from 9.759 s to 12.776 s | **Judged**, tight criteria, a `cancel` is required |
| `nominal-20261210-1` | Engaged at 6.69 s; set speed raised at 9.73 s, lowered at 12.75 s; brake at 15.75 s | Shown only, loose criteria |
| `missing-data-20261210-1` | The nominal recording and a capture, each with one sample removed | Must give `invalid` |

Check a folder:

```sh
python3 tools/manifest.py check recordings/engage-only-20261210-1/MANIFEST.json
python3 interfaces/public/tools/validate.py recordings/engage-only-20261210-1/input-recording.jsonl
```

The files of `missing-data-20261210-1` are invalid on purpose.

## What the Linux replays showed

Two replays of one recording into the same Linux build do not give the same outputs. The limits of the comparison come from that.

Smallest value difference at which every sample of one capture has a counterpart in the other, largest over all pairs of Linux captures (measured with [`../tools/replay_margins.py`](../tools/replay_margins.py); three of the time shifts it prints):

| Recording | Signal | Time shift 20 ms | 50 ms | 100 ms |
|---|---|---|---|---|
| Nominal | target speed, km/h | no counterpart | 20.0 | 20.0 |
| Nominal | acceleration request | no counterpart | 0.743 | 0.743 |
| Engagement only | target speed, km/h | no counterpart | 0.0 | 0.0 |
| Engagement only | acceleration request | no counterpart | 0.235 | 0.138 |

The speed-loss recording has no row: its Linux captures were not measured pair by pair for this table. Against its Linux reference, the QNX capture needed 0.2441 at 100 ms ([results](../results/qnx-qemu/README.md)).

- The component writes its outputs every 50 ms. Where that cycle sits against the inputs differs from start to start, so a time shift below about 50 ms finds no counterpart.
- After a speed key the target speed climbs in steps whose sizes depend on timing. For about 100 ms two runs are up to 20 km/h apart, and in one replay of five the total was 75 km/h instead of 70.
- The first acceleration request after the engagement differs from run to run.

So the run with a speed key cannot be judged tightly: the Linux build would fail against itself. It is shown with loose criteria. The judged runs are the two without a speed key.

In the speed-loss recording the Linux replays asked to leave cruise control (`cancel` true) 1,118 to 1,131 ms after the last speed value.

## Limits

- One machine, one day, a few replays of each recording.
- The recordings and the Linux captures are given. The simulator, the recorder and the scripts named in their headers are not in this repository, so these files cannot be remade from it.
- The replay is open loop: the recording does not react to what the component asks for. The disengagement after the fault is in the recording.
- The Linux references were captured through the bridge with its original prebuilt libraries, not through the image built by `bridge/Dockerfile`.
