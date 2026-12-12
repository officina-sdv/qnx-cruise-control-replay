# How it works

## The idea in four steps

1. **Record.** During one drive in a simulator on Linux, the four inputs of the cruise-control component are written to a file, each value with the time it arrived: the simulation clock, the vehicle speed, the driver's speed adjustment, and whether cruise control is engaged.
2. **Replay.** The recording is played into a freshly started component, each value at its recorded time. The three outputs are written to a second file: target speed, acceleration request, cancel request. This is done for the Linux build (the reference) and for the QNX build (the candidate).
3. **Compare.** Every output of the reference must have a counterpart in the candidate: the same signal, within a time shift and a value difference that are given as input. If so: `pass`. If not: `fail`. If a file is cut, incomplete or late: `invalid`.
4. **Look.** One page shows the inputs and both sets of outputs over time, the fault if there was one, the verdict and its reasons, and which build ran where.

The replay is **open loop**: the recording does not react to what the component asks for. That is a limit, and it is also what makes two runs comparable.

## What runs during a replay into QNX

![What runs during a replay: on the laptop, the adapter talks Zenoh to a router container, which talks Zenoh to the bridge container at 172.31.42.2; the bridge talks SOME/IP over a TAP device on a Docker network to the QNX 8.0 guest in QEMU at 172.31.42.3, where someipd, gatewayd and cruise_control_main run; gatewayd and the component share memory.](images/what-runs-during-a-replay.png)

The drawings of this repository are pictures made from the text files beside them in [`images/`](images/) (`.mmd`: Mermaid; `.svg`).

| Part | What it does | Where |
|---|---|---|
| Adapter | Reads the recording, publishes each value on Zenoh at its time, measures how late it was, writes the outputs with the build, the configuration and the target that produced them | [`adapter/`](../adapter/README.md) |
| Zenoh router | Where the adapter and the bridge meet | the public image `eclipse/zenoh:1.3.4` |
| Bridge | Passes the inputs from Zenoh to SOME/IP and the outputs back | [`bridge/`](../bridge/README.md) |
| QNX guest | A QNX 8.0 boot image with the three programs, started in QEMU | [`qnx/qemu/`](../qnx/README.md) |
| `someipd`, `gatewayd` | The SOME/IP daemon and the gateway of the component's stack (Eclipse S-CORE). They carry the values between the network and the component | built from `component/` and its dependencies |
| `cruise_control_main` | The component under test | [`component/`](../component/) |

`qnx/qemu/replay_qnx.sh` starts all of this, waits until the three programs run in the guest, launches the adapter, and stops everything again.

## The three file formats

All three are plain text (JSON lines or JSON), versioned, and have a validator. The full description: [interfaces/public/INTERFACES.md](../interfaces/public/INTERFACES.md).

| File | Holds | Made by |
|---|---|---|
| Input recording | A header (what was recorded, with which revisions; a declared signal loss, if any) and one line for each value: time, signal, sequence number, value | the recorder, during the drive (not in this repository) |
| Output capture | A header (reference or candidate, live or replay, the build with checksums, the configuration, the target, the checksum of the recording it rests on) and one line for each output value; an end record with counts | the adapter |
| Comparison result | The verdict, the reasons, the limits used, counts for each signal, and the checksums of the three files it compared | the comparator |

## How the comparator decides

For each of the three signals and each sample of the reference, it looks in the candidate for a sample of that signal within the time shift whose value is within the difference; and the other way round. Samples in the first and the last moments of the run, where the other side may not have started or may have ended, need no counterpart.

- Everything has a counterpart → `pass`.
- Something has none → `fail`, with the first such sample named.
- A file breaks a rule of its format, the capture does not rest on the given recording, the replay was later than allowed, or a required signal has no sample at all in the reference → `invalid`.

The limits are an input file, not built in: [`criteria/judged.json`](../criteria/judged.json); [`criteria/`](../criteria/README.md) says where the numbers come from.

## Where the limits come from

Two replays of one recording into the **same** Linux build do not give the same outputs. The component writes every 50 ms, and where that cycle sits against the inputs differs from start to start. So before judging QNX, the Linux build was compared with itself, and the limits were set no tighter than that: [recordings](../recordings/README.md#what-the-linux-replays-showed).

## Things that were learned on the way

- **The file on the target is not the file you built.** The QNX image tool keeps the code and data of a program byte for byte but rewrites its headers and drops symbols. The guest now prints the checksums of what it runs, and each capture carries both.
- **A replay that ends well can have captured nothing.** With a bridge built against mismatched headers, everything started and not one output arrived. A replay now fails when it captured no output.
- **"Started" is not "running".** A container reports a start seconds before the component process exists. The wait before the replay is measured, and written into the capture.
- **The port changed the rhythm, a little.** The component waits 50 ms between two rounds with a relative sleep. On Linux a round comes every 50.2 to 50.3 ms; on QNX 8.0 in QEMU every 51.0 ms, in every capture. Both are inside the limits, and the comparison still shows it: the QNX run gives three or four values fewer over 9 seconds. Measured with `tools/output_period.py`; the table and what is not known about the cause are in [the results](../results/qnx-qemu/README.md#the-output-period-a-difference-inside-the-limits).
- **SOME/IP discovery needs multicast,** which QEMU's default network does not carry. The guest gets a TAP device on the bridge's Docker network.

## Changing things

| You want to | Look at |
|---|---|
| Use other limits | Copy a file of `criteria/`, change the numbers, pass it with `--criteria` |
| Break the component in another way | Write a patch like [`qnx/defects/no-cancel-on-speed-loss.patch`](../qnx/defects/no-cancel-on-speed-loss.patch), apply it to `out/qnx-build/work`, replay with `EXTRA_PATCH=<your patch>` |
| See what is on the bus during a replay | `qnx/qemu/route_check.sh` |
| Use this for another component | The formats and the comparator do not know the cruise control; the adapter's table of signals and bus addresses does (`adapter/replay_capture.py`, near the top). A recorder for your signals is the part you would write |
