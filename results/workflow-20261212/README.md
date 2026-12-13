# Runs of the workflow on GitHub, 2026-12-12 and 2026-12-13

GitHub keeps the logs and the artifacts of a run only for a limited time. So that the outcome stays readable, the report and the comparison results of five runs on `main` are kept here, as the runs wrote them. What the workflow is: [docs/from-a-push-to-a-check.md](../../docs/from-a-push-to-a-check.md).

| Folder | Run | Started by | Outcome |
|---|---|---|---|
| [`49018586565-by-hand/`](49018586565-by-hand/) | [49018586565](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49018586565) | hand ("Run workflow") | Green. Engagement **pass** (175 / 175 / 0), speed loss **pass** (80 / 80 / 3). Report: PASS |
| [`49019781116-by-hand-defect/`](49019781116-by-hand-defect/) | [49019781116](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49019781116) | hand, with `defect` | **Red, as it must be.** Engagement **pass**, speed loss **fail**: cancel requests 3 in the Linux reference and 0 from the broken component. Report: FAIL |
| [`49021084094-by-push/`](49021084094-by-push/) | [49021084094](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49021084094) | a push to `main` (commit `5eaf07a`) | Green. Engagement **pass** (175 / 175 / 0), speed loss **pass** (80 / 80 / 2). Report: PASS |
| [`49029101267-by-hand-live-drive/`](49029101267-by-hand-live-drive/) | [49029101267](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49029101267) | hand, with `drive: live` (commit `6859075`) | Green. **The two drives were made in the simulation during the run**, on one laptop; QNX ran on another. Engagement **pass** (175 / 175 / 0), speed loss **pass** (80 / 80 / 2). Report: PASS, "Drive: live"; `drive.json` is kept too |
| [`49052150152-by-hand-live-drive-board/`](49052150152-by-hand-live-drive-board/) | [49052150152](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49052150152) | hand, with `drive: live` and `board` (commit `10c3d3a`, 2026-12-13) | **Red, on a correct build: read the section below.** Raspberry Pi 5: engagement **pass** (177 / 177 / 0), speed loss **pass** (81 / 81 / 2). QEMU: engagement **pass** (175 / 175 / 0), speed loss **fail** (81 / 81 / 0). Report: FAIL |

The three figures are the values captured on QNX: target speed, acceleration request, cancel.

In each folder: `report.html` (open it in a browser after downloading or cloning), `summary.md`, the two comparison results and `target.json`. The captures and the page of each replay are in the artifacts of the run on GitHub while GitHub keeps them; they are not copied here.

## The red run of 2026-12-13: a race, not a defect

In run 49052150152 nothing was broken on purpose. The two drives were made live; on the fault drive the Raspberry Pi 5 asked to leave cruise control as the Linux reference did, and the QEMU replay did not ask at all. Measured from the recording and the captures of that run, in milliseconds after the last speed value:

| | When |
|---|---|
| The Linux reference asks to leave cruise control | 1,123.5 |
| The Raspberry Pi 5 asks | 1,120.2 |
| The recording says the vehicle has left cruise control | 1,136.0 |
| The rounds of the QEMU replay | 1,103.7, then about 1,155 |

The component decides once in each round of its loop, about every 51 ms. A replay is open loop: the recording holds the moment the vehicle left cruise control, and in a drive made live that moment comes only 10 to 20 ms after the component of the live drive asked. A replayed component asks only when one of its rounds falls after the signal's time budget ran out and before it sees that the vehicle has already left. Here one round came too early and the next too late. On the four earlier fault drives the QEMU replay did ask (between 1,118 and 1,151 ms).

So this `fail` says that the drive left this replay no time; it says nothing about the build. The comparator cannot tell the two apart yet, and we did not start the run again until it was green. It is the same limit as in ["A fault drive is not always judgeable"](../live-20261212/README.md#a-fault-drive-is-not-always-judgeable), seen from the other side.

## What these runs are, and are not

- The run with the board is the only one of these that used the Raspberry Pi 5; two others passed on both targets with the committed recordings: a first one on a test branch ([49033766683](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49033766683)) and a later one on `main` ([49103044396](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49103044396)).
- The first three replayed the **committed recordings** (`recordings/`); no simulation ran. In the fourth the stage "The drive" ran on a machine that has the simulation and made two new drives; those recordings are in the run's artifact `drive` on GitHub, not here. A whole run with live drives whose files are all kept, started by command, is in [`../live-20261212/`](../live-20261212/README.md).
- The QNX stage ran on our second laptop, in QEMU; the other stages on machines of GitHub. The bridge image there was built by `make setup` from [`bridge/Dockerfile`](../../bridge/Dockerfile).
- The result files hold the limits they were judged with (`criteria/judged*.json`, acceleration request 0.35).
- Checksums: `sha256sum -c SHA256SUMS` in this folder.
