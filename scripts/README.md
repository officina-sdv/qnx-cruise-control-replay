# scripts

What the `make` commands at the top of the repository run. Each can also be called by itself, from anywhere.

| Script | `make` | What it does |
|---|---|---|
| `verify_recorded.sh` | `make verify` | Compares the recorded QNX runs with the Linux references again and checks each verdict. No QNX needed |
| `test_tools.sh` | `make test` | Runs the tests of the tools |
| `make_pages.sh` | `make pages` | Writes a page for each recorded run to `out/pages/` |
| `check_host.sh` | `make check` | Says what this machine still needs for the QNX run. Changes nothing |
| `setup.sh` | `make setup` | Makes the Docker network, the two images and the Python environment. No root; safe to run again |
| `replay_and_compare.sh` | `make replay` | Replays the two judged recordings into QNX and compares each |
| `fail_demo.sh` | `make fail-demo` | Breaks the component on purpose, replays the fault, expects `fail`, and takes the patch out again |
| `ci_simulate.sh` | — | Stage "drive" of a triggered run: two live drives on a machine that has the simulation, or the committed recordings; writes the folder the QNX stages replay |
| `ci_qnx.sh` | — | What the lab machine runs for a triggered run (`.github/workflows/end-to-end.yml`): build, replay, compare, pages, summary |
| `ci_report.sh` | — | The last stage of a triggered run: one report of the whole run from the files the other stages kept, in `out/report/` ([what it shows](../view/README.md#the-report-of-a-triggered-run)) |
| `lib.sh` | — | Shared lines of the scripts above |

Everything they write goes to the folder `out/` at the top of the repository; `make clean` removes it.
