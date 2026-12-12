## Run report: ✕ FAIL

- The result of speed-loss-20261210-1 in QEMU is fail.

**Drive: recorded.** No simulation ran in this run. The drive is the recordings committed in the repository, as the drive folder of the run says.

Commit `06f58d3df3391eae7ce3e8a6689174e586367489` · [run](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49019781116)

| Target | Recorded drive | Verdict | Outputs captured (target speed / acceleration request / cancel) | First reason if not pass |
|---|---|---|---|---|
| QNX 8.0 in QEMU | engage-only-20261210-1 | **pass** | 175 / 175 / 0 |  |
| QNX 8.0 in QEMU | speed-loss-20261210-1 | **fail** | 81 / 81 / 0 | cancel: 3 reference and 0 candidate sample(s) are unmatched; the first at 10870156071 ns |

System lines. QEMU: `QNX qnx-score 8.0.0 2026/02/27-11:02:56EST x86pc x86_64`.

What this run does not show:

- Not a closed loop. The simulator does not run during a replay, and the QNX component drives nothing: the recording does not react to what the component asks for.
- QEMU is an emulator, not a board. In this run the component did not run on hardware.
- Not a timing proof. The limits of the comparison are tens of milliseconds (here up to 100 ms between two matching values), as wide as the Linux build differs from itself between two replays; they are listed on the page of each replay.
- Not the same build on both sides. A result that says same_source: false compared two builds that do not have the same source revision and patches; the page of the replay names both.
- Not a new drive. The recordings and the Linux reference captures were made earlier and are given.
- Not a safety argument for the component or for QNX.
