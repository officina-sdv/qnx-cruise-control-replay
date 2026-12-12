# adapter

Plays a recording into the component and captures what the component answers.

| File | What it is |
|---|---|
| `replay_capture.py` | Reads an input recording, publishes each value on Zenoh at its recorded time, and writes the component's outputs to an output capture, with the build, the configuration and the target that produced them. It measures how late each value was published |
| `observe_bus.py` | Counts every value on the bus by address, to see what is there during a replay |
| `test_replay_capture.py` | 15 tests; they need no Zenoh and no component |

You rarely call it yourself: `qnx/qemu/replay_qnx.sh` (and so `make replay`) does. It needs the Python package `eclipse-zenoh` 1.3.4, which `make setup` installs into `out/replays/venv`.

```sh
out/replays/venv/bin/python adapter/replay_capture.py --help
python3 -B -m unittest discover -s adapter
```

The table of the seven signals and their bus addresses is near the top of `replay_capture.py`. The addresses are those of the simulation project the component comes from.
