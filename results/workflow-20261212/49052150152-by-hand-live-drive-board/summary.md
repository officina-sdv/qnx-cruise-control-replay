## Run report: ✕ FAIL

- The result of live-speed-loss-20261213T013847Z-1 in QEMU is fail.

**Drive: live.** The simulation ran in this run and the drive was recorded from it, before the replays. It started at 2026-12-13T01:38:47Z. Simulator: CARLA 0.9.15, off screen. Machine: the simulation machine of the lab.

Commit `10c3d3a62ab09c004815a15468b61f4b32fa00ce` · [run](https://github.com/officina-sdv/qnx-cruise-control-replay/actions/runs/49052150152)

| Target | Recorded drive | Verdict | Outputs captured (target speed / acceleration request / cancel) | First reason if not pass |
|---|---|---|---|---|
| QNX 8.0 in QEMU | live-engage-only-20261213T013847Z-1 | **pass** | 175 / 175 / 0 |  |
| QNX 8.0 in QEMU | live-speed-loss-20261213T013847Z-1 | **fail** | 81 / 81 / 0 | cancel: 2 reference and 0 candidate sample(s) are unmatched; the first at 10810636613 ns |
| QNX 8.0 on the Raspberry Pi 5 | live-engage-only-20261213T013847Z-1 | **pass** | 177 / 177 / 0 |  |
| QNX 8.0 on the Raspberry Pi 5 | live-speed-loss-20261213T013847Z-1 | **pass** | 81 / 81 / 2 |  |

System lines. QEMU: `QNX qnx-score 8.0.0 2026/02/27-11:02:56EST x86pc x86_64`; The Raspberry Pi 5: `QNX 8.0.0 2025/07/30-19:17:34EDT RaspberryPi5 aarch64le`.

What this run does not show:

- Not a closed loop. The simulator ran before the replays, not during a replay, and the QNX component drives nothing: the recording does not react to what the component asks for.
- QEMU is an emulator, not a board. What is said about the board is in the section of the Raspberry Pi 5 only.
- Not a timing proof. The limits of the comparison are tens of milliseconds (here up to 100 ms between two matching values), as wide as the Linux build differs from itself between two replays; they are listed on the page of each replay.
- Not a safety argument for the component or for QNX.
