# results

What the QNX build gave, and how it compares with the Linux build.

| Folder | What it is |
|---|---|
| [`workflow-20261212/`](workflow-20261212/README.md) | The reports and results of five runs of the workflow on GitHub: by hand green, with the defect red, by a push green, with a live drive green, and with a live drive and the board: red on a correct build, with the reason measured |
| [`board-20261213/`](board-20261213/README.md) | One replay of each judged recording into QNX 8.0 on a Raspberry Pi 5, made by hand on 2026-12-13: the captures, the results (pass and pass), the margins, the output period and three open findings |
| [`live-20261212/`](live-20261212/README.md) | One whole run of 2026-12-12 with drives made in the simulation at that moment: the drives, the Linux references, the replays into QNX in QEMU, the report, and the same drives into a deliberately broken component |
| [`qnx-qemu/`](qnx-qemu/README.md) | The runs of 2026-12-11 on QNX 8.0 in QEMU x86_64: the output captures, the three files of limits, the comparison results, and a page that explains each |

Check them without QNX, from the root of the repository:

```sh
make verify      # compares again and checks each verdict against the page
make pages       # one HTML page for each run
```
