# Replays into QNX 8.0 on a Raspberry Pi 5, 2026-12-13

The two judged recordings of [`recordings/`](../../recordings/README.md), replayed into the component built for QNX 8.0 on aarch64 and running on a Raspberry Pi 5, then compared with the Linux reference of each recording. Made by hand with [`qnx/rpi5/replay_pi.sh`](../../qnx/rpi5/replay_pi.sh), one replay of each recording, between 10:41 and 10:51 UTC; not by a run of the workflow.

| What ran | Where |
|---|---|
| `cruise_control_main`, `gatewayd`, `someipd`, built for QNX 8.0 aarch64 from the component at `5ef65de`, with `qnx/cruise-control-build.patch` | The Raspberry Pi 5 (8 GB, four Cortex-A76 processors), QNX 8.0 Quick Start Target Image, on Ethernet; the programs ran from files copied to the board, not from a boot image |
| The router, the bridge (on the laptop's host network) and the adapter that replays the recording and captures the outputs | A laptop, reaching the board's network over Wi-Fi |

The checksums of the three programs, read on the board before the start, are in each `-run-info.json` and in the header of each capture.

| File | What it is |
|---|---|
| `<name>-output-capture.jsonl` | What the component on the board sent, captured on the laptop |
| `<name>-run-info.json` | The build, the target and the notes that went into the capture's header |
| `result-<name>.json` | The comparator's result against the Linux reference |
| `<name>-steps.log` | What the replay script did, step by step |

## The two verdicts

Criteria: [`criteria/judged.json`](../../criteria/README.md) (engagement only) and `criteria/judged-cancel-required.json` (speed loss), acceleration request 0.35 at 100 ms. Both captures are `valid` (`interfaces/public/tools/validate.py`).

| Replay | Outputs captured (target speed, acceleration request, cancel) | Verdict | Compared, reference and board | Without a counterpart |
|---|---|---|---|---|
| `engage-only-pi-3` | 178, 178, 0 | **pass** | 181 and 178 | 0 and 0 |
| `speed-loss-pi-3c` | 81, 81, 3 | **pass** | 82 and 81; cancel 3 and 3 | 0 and 0 |

The speed loss replay is the third try of that morning. The two tries before it captured no output at all, and the comparator said `fail` for both: the component on the board had engaged and asked for the cancel, by its own log, but its outputs did not leave the board (open finding 3 below). Their files are not in this folder.

Compare again, from the root of the repository (no QNX and no board needed):

```sh
D=results/board-20261213
python3 comparator/compare.py --reference recordings/engage-only-20261210-1/linux-reference.output-capture.jsonl \
    --candidate $D/engage-only-pi-3-output-capture.jsonl \
    --recording recordings/engage-only-20261210-1/input-recording.jsonl \
    --criteria criteria/judged.json --result /tmp/board-engage.json; echo "status $?"   # pass, 0
python3 comparator/compare.py --reference recordings/speed-loss-20261210-1/linux-reference.output-capture.jsonl \
    --candidate $D/speed-loss-pi-3c-output-capture.jsonl \
    --recording recordings/speed-loss-20261210-1/input-recording.jsonl \
    --criteria criteria/judged-cancel-required.json --result /tmp/board-loss.json; echo "status $?"   # pass, 0
```

## How far apart the replays are

The figure is the smallest value difference at which every sample has a counterpart within the time shift; "none" means that some sample has no counterpart inside that shift. Measured with `tools/replay_margins.py --confirm` (the comparator confirmed every figure).

The Linux reference against the board replay of this folder (check it with `python3 tools/replay_margins.py --confirm <recording> <reference> <capture>`):

| Signal | Recording | 20 ms | 50 ms | 100 ms | Limit in the criteria (at 100 ms) |
|---|---|---|---|---|---|
| Target speed | engagement only | none | 0.0000 | 0.0000 | 0.5 |
| Acceleration request | engagement only | none | 0.2532 | 0.2037 | 0.35 |
| Target speed | speed loss | none | 0.0000 | 0.0000 | 0.5 |
| Acceleration request | speed loss | none | 0.1481 | 0.1481 | 0.35 |

Two earlier replays of each recording were made on 2026-12-12 with the same build and gave the same verdicts (pass and pass, twice). Against the Linux reference at 100 ms they needed 0.0969 and 0.0426 for the acceleration request in the later of the two. Against the Linux reference, the largest figure of the three board replays of a recording is 0.2532 at 50 ms (engagement only, the replay of this folder) and 0.2441 at 100 ms (speed loss, the first replay), the target speed 0.0000. Two board replays compared with each other are further apart: the first and the third replay of the engagement-only recording need 0.4881 at 50 ms and 0.3748 at 100 ms for the acceleration request. That is above the 0.35 that a replay must keep against the Linux reference; the criteria judge a replay against the Linux reference only, never two board replays against each other. These figures were measured over all six pairs of the reference and the three board replays of each recording (`--confirm`, 42 comparisons per recording, every figure confirmed). The files of those earlier replays are not published (the notes in their headers carried details of the set-up that are kept private), so these figures cannot be checked from this repository. Three replays of each recording are too few to speak of a spread: they say only that every replay that carried outputs is inside the limits against the Linux reference, with about 0.1 left for the acceleration request (largest 0.2441 at 100 ms).

## How regularly the component published

Measured with `tools/output_period.py` over the two captures of this folder; the times are those of the capture point on the laptop, behind the router and the bridge, not of the board's clock.

| Capture | Output | Samples | Median ms | Smallest ms | Largest ms | Standard deviation ms |
|---|---|---|---|---|---|---|
| `engage-only-pi-3` | acceleration request | 178 | 51.09 | 49.38 | 53.23 | 0.626 |
| `engage-only-pi-3` | target speed | 178 | 51.09 | 49.54 | 53.26 | 0.619 |
| `speed-loss-pi-3c` | acceleration request | 81 | 51.07 | 49.50 | 52.85 | 0.598 |
| `speed-loss-pi-3c` | target speed | 81 | 51.05 | 49.39 | 52.87 | 0.578 |

The component publishes about every 51 ms on the board, as in QEMU (median 51.03 to 51.04 ms in the two engagement replays of [`../qnx-qemu/`](../qnx-qemu/README.md)).

## Open findings, seen and not treated

1. **The component aborts when it is stopped.** After several replays and starts, the stop (signal TERM) ended `cruise_control_main` with status 134 and the text `terminate called after throwing an instance of 'std::__2::system_error' what(): thread::join failed: Resource busy`. It happens after the capture is complete and after the board's own check that the three programs still ran. The stop after `speed-loss-pi-3c` ended with status 0. Whether the same happens in QEMU was not looked at. Cause not looked for.
2. **The four vsomeip libraries are not built the same twice.** `cruise_control_main`, `gatewayd`, `someipd`, the serializer library and the configuration files had the same checksums in three builds. The four `libvsomeip3*.so.3` files had the same sizes and different checksums in each build. Which bytes differ was not looked at. The run information names the checksums of the three programs only.
3. **After many starts the board stopped handing the outputs on, without an error.** The middleware finds a service on the same machine by watching a folder on a small RAM disk, which had been made once and used by about thirty starts. From then on the gateway program on the board no longer learned that the component offers its outputs, and a replay captured nothing. Making a new RAM disk cured it at once (`qnx/rpi5/start_stack_pi.sh new-disk`); the replay `speed-loss-pi-3c` ran after it. Why the events stopped was not found. Until it is known, a replay on the board that captures no output may be this, and the comparator calls it `fail`.

## Limits

- One board, one replay of each recording in this folder; started by hand, not by a push.
- Nothing about timing on the board itself: every time here is taken on the laptop, behind the bridge, the router and the Wi-Fi.
- During the replays the bridge warned several times that service discovery messages of the board were lost; the captures of this folder were complete all the same.
- The defect run (the component broken on purpose) was not made on the board.
- The replay is open loop on the board too: the component gets the recorded inputs; it does not drive the vehicle. This is not a real-time or a safety proof.
- The board also ran as a stage of the workflow, in three runs started by hand: [`../workflow-20261212/`](../workflow-20261212/README.md) keeps the report of one and names another; the third, [run 49103044396](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49103044396) on `main`, was green on both targets.

Checksums: `sha256sum -c SHA256SUMS` in this folder.
