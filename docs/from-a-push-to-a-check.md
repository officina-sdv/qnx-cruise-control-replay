# From a push to a check

The same check that you can run by hand with `make` also runs by itself when the repository changes. This page says what happens, on which machine, and what you get.

![A push to main, or "Run workflow", starts four stages. Stage 1, recorded evidence, and stage 2, the drive, run on machines of GitHub. Stage 3, QNX 8.0 in QEMU, runs on a lab machine with a QNX licence and gets the drive folder. Stage 4, the report of the run, runs on a machine of GitHub and gets the captures, results and pages. The commit gets a green or a red check.](images/from-a-push-to-a-check.png)

## The four stages

The workflow is [`.github/workflows/end-to-end.yml`](../.github/workflows/end-to-end.yml). Each stage is one script that you can also run yourself.

| Stage | Where it runs | What it does | Script |
|---|---|---|---|
| 1. Recorded evidence | A machine of GitHub | Compares the recorded QNX runs with the Linux references again and runs the tests of the tools. Needs no QNX | `make verify`, `make test` |
| 2. The drive | A machine of GitHub; or, for a live drive, a machine that has the simulation | Provides two drives, each with its Linux reference: the committed recordings, or two drives made in the simulation at that moment | `scripts/ci_simulate.sh` |
| 3. QNX 8.0 in QEMU | A lab machine with a QNX licence | Builds the component for QNX 8.0, boots QNX in QEMU, replays both drives into it and compares the outputs with the Linux references | `scripts/ci_qnx.sh` |
| 4. Report of the run | A machine of GitHub | Gathers what the stages kept into one page and one line for the whole run | `scripts/ci_report.sh` |

What each stage keeps:

- **1. Recorded evidence:** nothing.
- **2. The drive:** the artifact `drive`; its `drive.json` says `recorded` or `live`.
- **3. QNX 8.0 in QEMU:** the artifact `qnx-run-…`: captures, results, a page for each replay, `target.json`.
- **4. Report of the run:** the artifact `report-…`: `report.html`, `summary.md`.

The run is green only when every expected stage ran and every result is `pass`. A `fail`, an `invalid` or a missing stage makes it red, and the report says which.

## What starts it

- **A push to `main`.** The commit then carries the checks of the four stages.
- **By hand:** *Actions* → *End to end on QNX* → *Run workflow*. Two choices: where the drive comes from (`recorded` or `live`), and `defect`, which breaks the component on purpose so that you can see a red run.

Nothing else starts it: no pull request does. Why, and the other rules for the lab machine: [`SECURITY.md`](../SECURITY.md#the-workflow-and-the-lab-machine).

## Runs you can open

| Run | Started by | Result |
|---|---|---|
| [49018586565](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49018586565) | hand | Green: pass and pass; report PASS |
| [49019781116](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49019781116) | hand, `defect` on | **Red, as it must be**: engagement pass, speed loss fail (the broken component never asks to leave cruise control); report FAIL |
| [49021084094](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49021084094) | a push | Green: pass and pass; four green checks on the commit |
| [49026706456](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49026706456) | a push (commit `6859075`, the workflow as it is now: actions named by commit) | Green: pass and pass |

| [49029101267](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49029101267) | hand, with `drive: live` | Green: **two drives made in the simulation during the run**, replayed into QNX on the lab machine: pass and pass; the report says "Drive: live" |

The first four used the committed recordings. The reports of four of them are kept as files in [`results/workflow-20261212`](../results/workflow-20261212/README.md). GitHub keeps the logs and artifacts of a run for a limited time; the pages of the runs stay.

## What was done with a live drive, and how

The same four steps were run on one laptop with two drives made in the simulation at that moment, started with one command instead of a push: [`results/live-20261212`](../results/live-20261212/README.md). The simulation and the scripts that drive it are not in this repository, so stage 2 of the workflow uses the committed recordings unless a machine with the simulation is registered for it.

## What it does not do yet

- **No board.** Stage 3 runs QNX in QEMU. A stage for a Raspberry Pi 5 is not in the workflow.
- **A push never starts the simulation.** A push uses the committed recordings; a live drive is asked for by hand ("Run workflow", `drive: live`) and needs the simulation machine to be on. It was done twice, once on `main`.
- **One lab machine.** When it is off, stage 3 waits and the run does not finish.

## Run the stages yourself

```sh
scripts/ci_simulate.sh out/drive                 # stage 2 with the committed recordings
DRIVE_DIR=out/drive scripts/ci_qnx.sh            # stage 3; needs your QNX licence (see getting-started)
mkdir -p out/artifacts && cp -r out/drive out/artifacts/drive && cp -r out/ci out/artifacts/qnx-run-local
scripts/ci_report.sh out/artifacts               # stage 4; open out/report/report.html
DEFECT=1 DRIVE_DIR=out/drive scripts/ci_qnx.sh   # see it fail
```

To use the workflow in your own fork you need a self-hosted runner with the label `qnx-lab` on a machine that passes `make check`. For `drive: live` you need a second runner with the label `sim-lab`, started with the variable `SIM_LAB_DRIVE` set to a command of yours that takes one folder and fills it as [`scripts/ci_simulate.sh`](../scripts/ci_simulate.sh) describes; without that variable a run asked for a live drive fails and says so.

A commit whose message holds `[skip ci]` starts no run; changes to pages only are pushed that way here, so not every commit of `main` carries checks.
