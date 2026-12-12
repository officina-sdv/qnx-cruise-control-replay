# criteria

The limits that a replay is judged with today. The comparator reads them from the file it is given; nothing is built in.

| File | Used for | Time shift | `target_speed` | `acceleration_request` | `cancel` | Largest replay lateness |
|---|---|---|---|---|---|---|
| `judged.json` | The engagement drive | 100 ms | 0.5 km/h | **0.35** | equal within 100 ms, samples not required | 2 ms |
| `judged-cancel-required.json` | The speed-loss drive | 100 ms | 0.5 km/h | **0.35** | equal within 100 ms, **samples required** | 2 ms |

`make replay`, `make fail-demo` and the triggered run use these two files.

## Why 0.35, and not the 0.25 of the first results

The results of 2026-12-11 in [`../results/qnx-qemu/`](../results/qnx-qemu/README.md) were judged with 0.25 for the acceleration request (the files `criteria-tight*.json` there, kept as they were). That limit came from a few replays. On 2026-12-12 more engagement replays were measured, each against its Linux reference, with [`../tools/replay_margins.py`](../tools/replay_margins.py): the smallest acceleration difference at which every value has a counterpart within 100 ms.

| Replay of an engagement drive | Difference needed |
|---|---|
| Committed, QNX in QEMU, first and second | 0.051, 0.066 |
| Committed, Linux against Linux, three repeats | 0.138, 0.032, 0.138 |
| Live drive A, QNX in QEMU | 0.187 |
| Live drive B, QNX in QEMU, two replays | 0.082, 0.082 |
| Live drive C, QNX in QEMU, the good build | 0.119 |
| Live drive C, QNX in QEMU, the deliberately broken build (its defect does not touch the engagement) | **0.279** |

One replay in ten was over 0.25, by a single value, and it was a replay whose engagement behaviour is correct: the build with the deliberate defect, which changes only the reaction to a lost speed signal. The value is the first acceleration request after the engagement, whose size depends on where the component's 50 ms cycle sits against the inputs. The same drive gave 0.119 with the good build and 0.279 with the other. So the limit was widened to 0.35.

Where the files are: the committed replays in `recordings/` and `results/qnx-qemu/`; drive C in `results/live-20261212/` (the 0.279 capture under `with-defect/`); the captures of the live drives A and B are not in this repository.

What does not depend on this limit: the deliberately broken component fails because it never asks to leave cruise control, which is the `cancel` check.

Ten replays on one machine are still few. A correct run may fail by a little again; the page of each replay shows by how much.
