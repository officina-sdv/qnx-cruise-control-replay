## Run report: ✓ PASS

- Every expected target ran (QNX 8.0 in QEMU), and all 2 results are pass.

**Drive: live.** The simulation ran in this run and the drive was recorded from it, before the replays. It started at 2026-12-12T21:34:39Z. Simulator: CARLA 0.9.15, off screen. Machine: the simulation machine of the lab.

Commit `6859075f78bb34e29885ba1416d3c8d851ac2238` · [run](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49029101267)

| Target | Recorded drive | Verdict | Outputs captured (target speed / acceleration request / cancel) | First reason if not pass |
|---|---|---|---|---|
| QNX 8.0 in QEMU | live-engage-only-20261212T213439Z-1 | **pass** | 175 / 175 / 0 |  |
| QNX 8.0 in QEMU | live-speed-loss-20261212T213439Z-1 | **pass** | 80 / 80 / 2 |  |

System lines. QEMU: `QNX qnx-score 8.0.0 2026/02/27-11:02:56EST x86pc x86_64`.

What this run does not show:

- Not a closed loop. The simulator ran before the replays, not during a replay, and the QNX component drives nothing: the recording does not react to what the component asks for.
- QEMU is an emulator, not a board. In this run the component did not run on hardware.
- Not a timing proof. The limits of the comparison are tens of milliseconds (here up to 100 ms between two matching values), as wide as the Linux build differs from itself between two replays; they are listed on the page of each replay.
- Not a safety argument for the component or for QNX.
