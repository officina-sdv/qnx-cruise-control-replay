# Three runs of the workflow on GitHub, 2026-12-12

GitHub keeps the logs and the artifacts of a run only for a limited time. So that the outcome stays readable, the report and the comparison results of the first three runs on `main` are kept here, as the runs wrote them. What the workflow is: [docs/from-a-push-to-a-check.md](../../docs/from-a-push-to-a-check.md).

| Folder | Run | Started by | Outcome |
|---|---|---|---|
| [`49018586565-by-hand/`](49018586565-by-hand/) | [49018586565](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49018586565) | hand ("Run workflow") | Green. Engagement **pass** (175 / 175 / 0), speed loss **pass** (80 / 80 / 3). Report: PASS |
| [`49019781116-by-hand-defect/`](49019781116-by-hand-defect/) | [49019781116](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49019781116) | hand, with `defect` | **Red, as it must be.** Engagement **pass**, speed loss **fail**: cancel requests 3 in the Linux reference and 0 from the broken component. Report: FAIL |
| [`49021084094-by-push/`](49021084094-by-push/) | [49021084094](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49021084094) | a push to `main` (commit `5eaf07a`) | Green. Engagement **pass** (175 / 175 / 0), speed loss **pass** (80 / 80 / 2). Report: PASS |

The three figures are the values captured on QNX: target speed, acceleration request, cancel.

In each folder: `report.html` (open it in a browser after downloading or cloning), `summary.md`, the two comparison results and `target.json`. The captures and the page of each replay are in the artifacts of the run on GitHub while GitHub keeps them; they are not copied here.

## What these runs are, and are not

- All three replayed the **committed recordings** (`recordings/`). No simulation ran. A run with drives made at that moment, started by command, is in [`../live-20261212/`](../live-20261212/README.md).
- The QNX stage ran on our second laptop, in QEMU; the other stages on machines of GitHub. The bridge image there was built by `make setup` from [`bridge/Dockerfile`](../../bridge/Dockerfile).
- The result files hold the limits they were judged with (`criteria/judged*.json`, acceleration request 0.35).
- Checksums: `sha256sum -c SHA256SUMS` in this folder.
