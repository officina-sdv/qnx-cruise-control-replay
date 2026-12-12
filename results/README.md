# results

What the QNX build gave, and how it compares with the Linux build.

| Folder | What it is |
|---|---|
| [`qnx-qemu/`](qnx-qemu/README.md) | The runs of 2026-12-11 on QNX 8.0 in QEMU x86_64: the output captures, the three files of limits, the comparison results, and a page that explains each |

Check them without QNX, from the root of the repository:

```sh
make verify      # compares again and checks each verdict against the page
make pages       # one HTML page for each run
```
