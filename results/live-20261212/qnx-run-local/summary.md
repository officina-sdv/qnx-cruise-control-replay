## QNX 8.0 in QEMU against the Linux reference

| Recorded drive | Verdict | Outputs captured on QNX |
|---|---|---|
| Cruise control engaged | **pass** | target_speed 178, acceleration_request 178, cancel 0 |
| Speed signal lost while engaged | **pass** | target_speed 81, acceleration_request 81, cancel 2 |

Target: QNX qnx-score 8.0.0 2026/02/27-11:02:56EST x86pc x86_64

Component source: `5ef65debedc8a2c4f32a057573ee50d97712d275`. The captures, the results and a page for each run are in the artifact of this run.
