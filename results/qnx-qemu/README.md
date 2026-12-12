# Results: the component on QNX 8.0 in QEMU against the Linux reference

Made on 2026-12-11 on one laptop. Target: QNX 8.0 guest in QEMU x86_64 with KVM. Candidate captures have the source `replay` and the target `qnx`; the reference in every row is `linux-reference.output-capture.jsonl` of the recording's folder under [`../../recordings/`](../../recordings/README.md).

## The criteria

| File | Used for | Time shift | `target_speed` | `acceleration_request` | `cancel` | Largest replay lateness |
|---|---|---|---|---|---|---|
| `criteria-tight.json` | **Judged:** engagement-only recording | 100 ms | 0.5 km/h | 0.25 | 100 ms, samples not required | 2 ms |
| `criteria-tight-cancel-required.json` | **Judged:** speed-loss recording | 100 ms | 0.5 km/h | 0.25 | 100 ms, samples required | 2 ms |
| `criteria-loose.json` | **Shown only:** nominal recording (with a speed key) | 100 ms | 20 km/h | 0.75 | 100 ms, samples not required | 2 ms |

Why the nominal recording is not judged: after a speed key the Linux build differs from itself by up to 20 km/h between two replays ([recordings page](../../recordings/README.md#what-the-linux-replays-showed)).

**These are the limits of 2026-12-11, kept with the results they judged.** New replays are judged with [`../../criteria/`](../../criteria/README.md), where the limit of the acceleration request is 0.35: more replays showed that a correct run can need more than 0.25.

## Results

Each result file was written by `comparator/compare.py` with `--recording` and is a valid result file. It lists the checksums of the recording, the reference and the candidate it compared.

| Result file | Recording | Candidate | Criteria | Verdict (exit status) | What the comparator said |
|---|---|---|---|---|---|
| `result-engage-only-tight.json` | engagement only | `qnx-qemu-engage-only-1` | tight | **pass** (0) | 181 and 178 target speeds, 181 and 178 acceleration requests, none unmatched |
| `result-engage-only-2-tight.json` | engagement only | `qnx-qemu-engage-only-2` | tight | **pass** (0) | 181 and 177 of each, none unmatched |
| `result-speed-loss-tight.json` | speed loss | `qnx-qemu-speed-loss-1` | tight, cancel required | **pass** (0) | 82 and 81, 82 and 81, `cancel` 3 and 2, none unmatched |
| `result-speed-loss-defect-tight.json` | speed loss | `qnx-qemu-speed-loss-defect-1` (deliberately broken build) | tight, cancel required | **fail** (1) | `cancel`: 3 reference samples unmatched, the candidate has none; one acceleration request unmatched |
| `result-nominal-1-loose.json` | nominal | `qnx-qemu-nominal-1` | loose | pass (0), shown only | 180 and 178, none unmatched |
| `result-nominal-2-loose.json` | nominal | `qnx-qemu-nominal-2` | loose | pass (0), shown only | 180 and 178, none unmatched |
| `result-nominal-1-tight.json` | nominal | `qnx-qemu-nominal-1` | tight | fail (1), for scale | 4 and 4 target speeds unmatched, 1 acceleration request; the Linux repeats fail the same way |
| `result-missing-capture-loose.json` | nominal | `qnx-qemu-nominal-1.one-sample-removed` | loose | **invalid** (2) | the candidate capture is invalid |
| `result-missing-recording-loose.json` | `recordings/missing-data-20261210-1/input-recording.one-sample-removed.jsonl` | `qnx-qemu-nominal-1` | loose | **invalid** (2) | the input recording is invalid |

Against the Linux reference, at a time shift of 100 ms, the engagement-only capture needed a difference of 0.0514 in the acceleration request and the speed-loss capture 0.2441, against the limit of 0.25.

## Same source commit, two build patches

Every result says `same_source: false`. The reference and the candidate were built from the same commit of the component (`5ef65de`, in [`../../component/`](../../component/)), but not with the same patch, and `same_source` asks for both:

| Build | Patch | Changes |
|---|---|---|
| Linux reference | [`cruise-control-build.linux-reference.patch`](../../qnx/cruise-control-build.linux-reference.patch), SHA-256 `b052d4c9…8b83` | Four build files |
| QNX candidate | [`cruise-control-build.patch`](../../qnx/cruise-control-build.patch), SHA-256 `dead5947…f3ce` | Seven build files: the same four, the build file of the component, and two patches for a build tool |

Neither changes a source file of the component. The Linux references were not made again with the later patch.

The notes of a capture name the commit of the adapter that made it; those are commits of the authors' development repository, not of this one.

## The fault in the raw data

| | Time in the run | |
|---|---|---|
| Last `vehicle_speed` value before the interruption (input recording) | 9.751967 s | |
| `cancel` `true` in `qnx-qemu-speed-loss-1` | 10.891418 s | 1,139 ms after the last speed value; the Linux replays gave 1,118 to 1,131 ms |
| `cancel` `false` | 10.942291 s | |
| Broken build, `qnx-qemu-speed-loss-defect-1` | no `cancel` sample | 83 target speeds and acceleration requests, the last at 10.919758 s |

The replay is open loop: the disengagement at 10.910 s is in the recording. The good QNX build asked for the cancel 19 ms before it.

## The deliberately broken build

[`../../qnx/defects/no-cancel-on-speed-loss.patch`](../../qnx/defects/no-cancel-on-speed-loss.patch) makes the component ignore the loss of the speed signal. It was applied on top of the build patch, the image was built again, and the speed-loss recording was replayed with `EXTRA_PATCH=…`, so the capture names both patches. Afterwards the patch was taken out and the image built again; `cruise_control_main` then had the checksum of the good captures again.

## The files on the target are not byte-identical to the build output

The checksums under `binaries` in a capture header are those of the programs as built. The QNX image tool keeps the code and data of each program byte for byte, rewrites its headers and leaves out what is not loaded (section table, symbols, debug information). [`guest-checksums.txt`](guest-checksums.txt) is what the guest itself read; [`../../qnx/qemu/compare_image_programs.py`](../../qnx/qemu/compare_image_programs.py) compared the loadable bytes:

| Program | Loadable bytes | Bytes that differ | Where |
|---|---|---|---|
| `cruise_control_main` | 6,609,878 + 58,848 | 30 | all inside the ELF header and the program header table |
| `gatewayd` | 7,561,422 + 63,304 | 30 | the same |
| `someipd` | 3,396,372 + 34,040 | 29 | the same |

From `qnx-qemu-engage-only-2` on, the guest prints the SHA-256 of its three programs before it starts them, and the capture's notes carry them beside those of the build output. The five shared libraries in the image were not compared this way.

## The output period: a difference inside the limits

The component sends its outputs once in each round of its control loop, and ends a round with a relative sleep of 50 ms (`component/score/cruise_control/src/cruise_control.cpp`, `std::this_thread::sleep_for(period)`; `kControlPeriodMs = 50`). So a round lasts 50 ms plus the work of the round plus whatever the sleep takes longer.

Time between two values of `target_speed`, as the adapter on the laptop received them (`tools/output_period.py`):

| Capture | Build | Values | Median | Smallest | Largest |
|---|---|---|---|---|---|
| `recordings/engage-only-20261210-1`, Linux reference | Linux | 181 | 50.26 ms | 49.12 | 51.83 |
| `recordings/speed-loss-20261210-1`, Linux reference | Linux | 82 | 50.33 ms | 49.46 | 51.26 |
| `recordings/nominal-20261210-1`, Linux reference | Linux | 180 | 50.30 ms | 49.37 | 51.77 |
| `results/live-20261212/drive/engage-only`, Linux reference | Linux | 181 | 50.17 ms | 49.57 | 51.17 |
| `results/live-20261212/drive/speed-loss`, Linux reference | Linux | 82 | 50.20 ms | 49.27 | 51.53 |
| `qnx-qemu-engage-only-1` | QNX 8.0 in QEMU | 178 | 51.04 ms | 49.49 | 52.63 |
| `qnx-qemu-engage-only-2` | QNX 8.0 in QEMU | 177 | 51.03 ms | 49.91 | 52.26 |
| `qnx-qemu-speed-loss-1` | QNX 8.0 in QEMU | 81 | 50.99 ms | 42.05 | 53.41 |
| `qnx-qemu-nominal-1` | QNX 8.0 in QEMU | 178 | 51.03 ms | 49.77 | 52.38 |
| `qnx-qemu-nominal-2` | QNX 8.0 in QEMU | 178 | 51.02 ms | 48.63 | 52.89 |
| `results/live-20261212/qnx-run-local`, engagement | QNX 8.0 in QEMU | 178 | 51.02 ms | 49.53 | 52.94 |
| `results/live-20261212/qnx-run-local`, speed loss | QNX 8.0 in QEMU | 81 | 51.03 ms | 49.65 | 52.29 |

**What this shows.** In all five Linux captures a round takes 50.2 to 50.3 ms; in all seven QNX captures 51.0 ms. That is why a QNX capture holds three or four values fewer than its Linux reference. The verdicts do not change: the limit between two matching values is 100 ms.

**What it does not show.** The times are taken on the laptop, behind the bridge and the router, so the smallest and largest figures include that path; only the median speaks about the component. The cause was not measured. A relative sleep that lasts about one millisecond longer fits a system clock that ticks once a millisecond, but nothing here proves it, and QEMU is not a board. A loop that must keep an exact period would wake at absolute times instead of sleeping for a length of time; the component was not changed.

## Which bridge image

The captures of this folder were made on 2026-12-11 through a bridge image with the original project's prebuilt libraries, which are not published. Replays through the image that `bridge/Dockerfile` builds, the only one a reader can build, passed as well; those of 2026-12-11 are not in this folder, but the runs of the workflow of 2026-12-12 were made on a machine set up with `make setup`, which builds that image ([`../workflow-20261212/`](../workflow-20261212/README.md)).

## Checksums

```sh
cd results/qnx-qemu && sha256sum -c SHA256SUMS
```

## Limits

- One or two QNX replays of each judged recording, on one machine. The criteria come from the Linux replays (thirteen captures are in `recordings/`) and these few QNX replays. On the speed-loss recording the margin is small: 0.2441 needed against a limit of 0.25. A later correct run may fail by a little.
- These captures were made through the bridge image with the original prebuilt libraries. Through the image built by `bridge/Dockerfile`, one replay of each judged recording was made afterwards and passed with the same criteria; those captures are not in this folder.
- The configuration in a capture header is what the start script sets; it was not read back from the running program.
- The broken build was replayed with the speed-loss recording only.
- The checksum of a program as the guest reads it can change from one image build to the next although the program as built is the same (seen once for `gatewayd`; not explained).
- Nothing here ran on a board. The component did not run on a Raspberry Pi 5.
