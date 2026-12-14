# adapter

Plays a recording into the component and captures what the component answers.

| File | What it is |
|---|---|
| `replay_capture.py` | Reads an input recording, publishes each value on Zenoh at its recorded time, and writes the component's outputs to an output capture, with the build, the configuration and the target that produced them. It measures how late each value was published |
| `observe_bus.py` | Counts every value on the bus by address, to see what is there during a replay |
| `test_replay_capture.py` | 29 tests; they need no Zenoh and no component |

You rarely call it yourself: `qnx/qemu/replay_qnx.sh` (and so `make replay`) does. It needs the Python package `eclipse-zenoh` 1.3.4, which `make setup` installs into `out/replays/venv`.

```sh
out/replays/venv/bin/python adapter/replay_capture.py --help
python3 -B -m unittest discover -s adapter
```

## Timing

Each value must leave within a small part of a millisecond of its recorded time, also when the machine is busy. A normal program cannot promise that, so `replay_capture.py` asks for real-time scheduling for all its threads: with its own right when the machine gives one, otherwise from RealtimeKit (`rtkit-daemon`, part of desktop Linux). It locks its memory, stops the garbage collector while it replays, and prints what it was granted on a line that starts with `scheduling:`; that line is in the step log of every replay.

| Lab machine, 2,327 values in 18.6 s | Largest lateness before | With real time |
|---|---|---|
| Idle | 1.00 ms | 0.03 ms |
| 16 busy processes | 0.86 ms | 0.01 ms |
| 40 busy processes (more than its 32 processors) | 6.94 ms | 0.02 ms |

Measured on 2026-12-14 with the real bus library and no component. When real time is refused the replay still runs, and the line says `NOT real time`. The largest lateness is measured and written into every capture, and the comparison refuses a replay above its limit, so a late replay is never hidden.

The table of the seven signals and their bus addresses is near the top of `replay_capture.py`. The addresses are those of the simulation project the component comes from.
