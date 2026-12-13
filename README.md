# Cruise control on QNX 8.0, checked by replay

**When a vehicle function moves to QNX, does it still behave as it did?**
This repository answers that for one function, with evidence that you can repeat on a laptop.

A cruise-control component (built on Eclipse S-CORE, from the X-Verse simulation project) is built from the same source commit for Linux and for **QNX 8.0**. One drive in a simulator is recorded on Linux. The recording is replayed into the QNX build, which runs in a QNX 8.0 guest in QEMU. The outputs are compared with those of the Linux build, and a comparator says **pass**, **fail** or **invalid**.

![From one recorded drive to a verdict: the drive in a simulator on Linux is recorded once; the recording is replayed into the Linux build and into the QNX 8.0 build in QEMU; the reference outputs and the candidate outputs go to the comparator, which says pass, fail or invalid, with one page that shows why.](docs/images/from-drive-to-verdict.png)

## Try it in one minute (no QNX needed)

You need Python 3.10 and `make`.

```sh
git clone https://github.com/officina-sdv/qnx-cruise-control-replay.git
cd qnx-cruise-control-replay
make verify     # compares the recorded QNX runs with the Linux reference again
make pages      # writes the result pages; open them in a browser
```

`make verify` prints seven lines, each with the verdict that was recorded and the verdict now. `make` alone lists every command.

## Run it on QNX yourself (about 45 minutes the first time)

You need an x86_64 Linux machine with KVM, Docker, and **your own free QNX licence and QNX SDP 8.0 download**. Neither is in this repository.

```sh
make check      # says what your machine still needs, and how to get it
make setup      # prepares what needs no root
make build      # builds the component for QNX 8.0
make replay     # replays two recordings into QNX and compares: pass, pass
make fail-demo  # breaks the component on purpose: fail
```

The guide with every step explained: [docs/getting-started.md](docs/getting-started.md).

## What was shown

On QNX 8.0 in QEMU x86_64 unless a row names the Raspberry Pi 5. The results kept in this repository were made on one laptop; the runs of the workflow and the replays into the board on a second one. Files and checksums: [results/qnx-qemu](results/qnx-qemu/README.md); the board: [results/board-20261213](results/board-20261213/README.md).

| Run | Verdict |
|---|---|
| Cruise control engaged and held (two replays) | **pass**, within 100 ms and 0.5 km/h of the Linux build |
| The vehicle speed signal stops while engaged | **pass**: the QNX build asks to leave cruise control 1,139 ms after the last speed value (Linux: 1,118 to 1,131 ms) |
| The same fault, with a component deliberately broken by a patch | **fail**: it never asks to leave cruise control |
| A capture or a recording with one sample removed | **invalid**, never a pass |
| A drive with speed keys | pass with loose limits; shown only, not judged |
| **The workflow on GitHub** (four stages, QNX on a lab machine, committed recordings; [the reports](results/workflow-20261212/README.md)): started by hand, [run 49018586565](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49018586565) | **green**: pass and pass |
| The same with the deliberately broken component, [run 49019781116](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49019781116) | **red, as it must be**: pass and fail |
| The same started by a push, [run 49021084094](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49021084094) | **green**, with the checks on the commit |
| **The two judged recordings replayed by hand into QNX 8.0 on a Raspberry Pi 5**, once each ([files](results/board-20261213/README.md)) | **pass** and **pass**; the speed-loss replay asks to leave cruise control, as the Linux build does |
| **With a Raspberry Pi 5 as a second target**, asked for by hand: [run 49033766683](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49033766683) on a test branch, committed recordings | **green**: QEMU pass and pass, Raspberry Pi 5 pass and pass |
| **The same on `main`**, asked for by hand, committed recordings: [run 49103044396](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49103044396) | **green**: QEMU pass and pass, Raspberry Pi 5 pass and pass |
| Live drive, QEMU and Raspberry Pi 5 together, [run 49052150152](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49052150152) | **red on a correct build**: the board pass and pass, QEMU pass and one fail that is a race of the replay, not a defect ([measured](results/workflow-20261212/README.md#the-red-run-of-2026-12-13-a-race-not-a-defect)) |
| **Started on GitHub with a live drive**, [run 49029101267](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49029101267): two drives made in the simulation during the run on one laptop, replayed into QNX on another | **green**: pass and pass; the report says "Drive: live" |
| **Two drives made live in the simulation on 2026-12-12**, replayed the same hour ([files](results/live-20261212/README.md)) | **pass** and **pass**; with the broken component the fault drive fails |

## From a push to a check

The check also runs by itself. A push to `main` starts four stages: the recorded evidence, the drive, QNX 8.0 in QEMU on a lab machine, and one report. The commit gets a green or a red check, and the report says why.

![A push starts four stages: recorded evidence and the drive on machines of GitHub, QNX 8.0 in QEMU on a lab machine, then the report; the commit gets a green or a red check.](docs/images/from-a-push-to-a-check.png)

What each stage does, the runs you can open, and what it does not do yet: [docs/from-a-push-to-a-check.md](docs/from-a-push-to-a-check.md).

## Who are you?

| You | Start here |
|---|---|
| I set up machines and want it running | [docs/getting-started.md](docs/getting-started.md), then [docs/troubleshooting.md](docs/troubleshooting.md) |
| I write software and want to know how it works | [docs/how-it-works.md](docs/how-it-works.md), [docs/from-a-push-to-a-check.md](docs/from-a-push-to-a-check.md), then the README of each folder |
| I decide whether my company should work this way | [docs/for-decision-makers.md](docs/for-decision-makers.md) |

## What this is not

- **Not a closed loop.** The simulator does not run during a replay and the QNX component drives nothing. The recording does not react to what the component asks for.
- **One board, a few replays.** A Raspberry Pi 5 ran the component in three runs of the workflow and in one replay by hand of each judged recording (rows above): each recording once per run, one board, reached over Wi-Fi. The captures of the replays by hand are in [results/board-20261213](results/board-20261213/README.md); those of the three runs are in the runs' artifacts while GitHub keeps them. Every time is taken on the laptop, so nothing here measures timing on the board itself.
- **Not a timing proof.** The limits (100 ms, 0.5 km/h, 0.35 for the acceleration request) are at least as wide as the Linux build differs from itself between two replays (0.138 for the acceleration request), and were widened after one QNX replay needed 0.279; all of it measured on a few runs. The first results were judged with 0.25; one correct replay in ten then needed more, so the limit was widened ([why](criteria/README.md)).
- **Not the same build patch on both sides.** Both builds come from the same source commit. Each has a patch that changes build files only, and the Linux references were built with an earlier version of it, so every result of 2026-12-11 says `same_source: false`; the results of the live drives of 2026-12-12 say `true`, because their Linux references were built with the same patch ([why](results/qnx-qemu/README.md#same-source-commit-two-build-patches)).
- **Not a way to remake the recordings.** The recordings and the Linux reference captures are given. The simulator, the recorder and the Linux replay are not in this repository.
- **Not the same bridge image as you will build.** The captures here went through the bridge with its original prebuilt libraries, which are not published; `bridge/Dockerfile` builds it from public ones ([limits](results/qnx-qemu/README.md#limits)).
- **Not a source you can trace upstream.** The component and the bridge come from the X-Verse simulation project, whose repository is not public: the commits named here cannot be opened by a reader. The files in `component/` and `bridge/` are those commits' files.
- **Not free of false alarms on a live fault drive.** In an open-loop replay the request to leave cruise control is a race against the recorded reaction of the vehicle; with a drive made live, a correct build loses it now and then and the run is red ([one such run, measured](results/workflow-20261212/README.md#the-red-run-of-2026-12-13-a-race-not-a-defect)).
- **Not a safety argument** for the component or for QNX.

## Evidence of QNX use

| What | Where |
|---|---|
| The component is built with the QNX toolchain (`qcc` of SDP 8.0) through Bazel, configuration `score-qnx-x86_64` | [`qnx/build.sh`](qnx/build.sh); `component/score.bazelrc/score_toolchain.bazelrc`; the patch that makes the build work with a user's own SDP download and licence: [`qnx/cruise-control-build.patch`](qnx/cruise-control-build.patch) |
| A QNX 8.0 boot image with the cruise control, its gateway and the SOME/IP daemon, made with `mkifs` | [`qnx/qemu/init_x86_64.build`](qnx/qemu/init_x86_64.build), [`qnx/qemu/BUILD.bazel`](qnx/qemu/BUILD.bazel), [`qnx/qemu/qemu.sh`](qnx/qemu/qemu.sh) |
| The three programs start and are checked inside the QNX guest (`pidin`, checksums with `openssl`) | [`qnx/qemu/start_stack.sh`](qnx/qemu/start_stack.sh), the guest commands in `qnx/qemu/qemu.sh` |
| A recorded drive is replayed into the component while it runs on QNX | [`qnx/qemu/replay_qnx.sh`](qnx/qemu/replay_qnx.sh) |
| Output of runs on QNX 8.0 | Every capture in [`results/qnx-qemu/`](results/qnx-qemu/README.md) carries the line the guest printed, `QNX qnx-score 8.0.0 … x86pc x86_64`, the checksums of the programs, and the QEMU version; [`guest-checksums.txt`](results/qnx-qemu/guest-checksums.txt) was read inside the guest |
| What the port taught about QNX | The image tool rewrites program headers, so a checksum taken on the host does not name the file on the target ([results page](results/qnx-qemu/README.md#the-files-on-the-target-are-not-byte-identical-to-the-build-output)); SOME/IP discovery needs multicast, so the guest gets a TAP device ([`qnx/qemu/tap_setup.sh`](qnx/qemu/tap_setup.sh)) |

## What is where

| Folder | What it holds |
|---|---|
| [`docs/`](docs/README.md) | The guides |
| [`scripts/`](scripts/README.md) | What the `make` commands run |
| [`component/`](component/ABOUT.md) | The cruise-control component, source only, as exported from its repository; `ABOUT.md` says what is used here |
| [`qnx/`](qnx/README.md) | Building for QNX 8.0, the QNX image for QEMU, the replay into the guest, the deliberate defect |
| [`bridge/`](bridge/README.md) | The bridge between Zenoh and SOME/IP that carries the values to and from the component |
| [`adapter/`](adapter/README.md) | Publishes a recording and captures the outputs |
| [`interfaces/`](interfaces/README.md) | The three file formats, samples and a validator |
| [`comparator/`](comparator/README.md) | Pass, fail or invalid |
| [`criteria/`](criteria/README.md) | The limits a replay is judged with, and where they come from |
| [`view/`](view/README.md) | One HTML page of a run |
| [`tools/`](tools/README.md) | Checksum manifests; how far apart two captures are |
| [`recordings/`](recordings/README.md) | The recorded drives and the Linux reference captures |
| [`results/`](results/README.md) | The QNX captures, the limits and the results |

## Licence and security

Apache-2.0: [LICENSE](LICENSE), [NOTICE](NOTICE). Third-party code of the bridge: [bridge/THIRD_PARTY_NOTICES.md](bridge/THIRD_PARTY_NOTICES.md). The component and the bridge come from the X-Verse project under the same licence.

What the demo opens on your machine, and how to report a problem: [SECURITY.md](SECURITY.md).
