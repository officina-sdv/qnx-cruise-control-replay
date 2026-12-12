# Security

This is a demonstration for a developer's own machine. It is not hardened and must not be run on a machine that others depend on.

## What a run opens on your machine

| What | While | Reachable from | Why |
|---|---|---|---|
| A Zenoh router on port 7447 | a replay runs (about three minutes) | this machine (`127.0.0.1`) and the Docker network `xverse-someip` (`172.31.42.1`) only | The adapter and the bridge meet there. It has no authentication |
| A QNX guest at `172.31.42.3` with a **passwordless root login over SSH** and a **host key that is public** (it is the test key of Eclipse S-CORE, in `qnx/qemu/init_x86_64.build`) | a replay runs | the Docker network `xverse-someip` | The image is the test image of the component's project. Do not attach that network or the device `tap-qnx` to anything else |
| With `qnx/qemu/qemu.sh hello` or `checksums` only (not during a replay): the guest's **passwordless root login over SSH on `127.0.0.1:2222`** | that command runs (under a minute) | every user of this machine | QEMU's user-mode network forwards the port so that the script can read the guest. Do not run these two on a machine you share |
| The bridge container, with the capability `NET_ADMIN` | a replay runs | the Docker network `xverse-someip` | It sets one multicast route for SOME/IP discovery |
| The device `tap-qnx`, owned by your user | until `sudo qnx/qemu/tap_setup.sh down` or a reboot | — | The only root step. Read `qnx/qemu/tap_setup.sh` before you run it: it is about 30 lines |

Everything a replay starts, it stops when it ends, also when it fails.

## The workflow and the lab machine

The workflow `.github/workflows/end-to-end.yml` runs one stage on a machine of ours (a self-hosted runner with the label `qnx-lab`), because QNX needs a licence that a machine of GitHub does not have. A second label, `sim-lab`, is for a machine that has the simulation; it is used only when a run is started by hand with a live drive. A self-hosted runner on a public repository runs what the repository tells it to run, so:

The repository settings named below were read back on 2026-12-12; a reader cannot see them, so take them as our statement.

| Rule | How it is kept |
|---|---|
| Code from a fork never runs on the lab machine | The workflow starts only on a push to `main` and by hand ("Run workflow"); it has no `pull_request` trigger. Both need write access to this repository. A pull request from a fork could bring a workflow of its own that asks for the lab machine: it runs only when a maintainer approves it, so **a pull request that touches `.github/` is never approved to run** |
| A workflow from an outside contributor needs approval | Repository setting: approval required for all external contributors |
| The run can read the repository and nothing more | `permissions: contents: read` in the workflow, and the repository's default token is read-only. The workflow uses no secret, and the checkout does not leave its token on the machine (`persist-credentials: false`) |
| The actions the workflow uses cannot change under it | Each is named by its commit, not by a tag |
| What stays on the lab machine between runs | The folder `out/` of the checkout (the QNX build and a Python environment), so that a run takes ten minutes and not thirty. A run executes programs from it: only runs of this repository's own `main` write there |
| `main` cannot be deleted or have its history replaced | A repository rule on the default branch |
| Secrets pushed by mistake are stopped | Secret scanning with push protection is on |
| The run's public log names no person | The runner works in a folder and with a home folder that name nobody; the scripts replace home folders in what they print; each published log was searched by us (2026-12-12). What a capture publishes on purpose: the processor model, the QEMU version and the identifiers of the Docker images used |

If you fork this repository and register your own runner: keep these rules, start the runner only while you want it to take jobs, and never add a `pull_request` trigger to a workflow that uses it.

## What is not in this repository

No QNX Software Development Platform, no QNX licence file, no program built for QNX, no password, no token, no private key other than the public test key named above. A scan for these (`scan_public.py` of our private tooling: file names, file types and text patterns, over every commit) ran before each publication; this is our statement, a reader cannot repeat it.

## What the checks do not protect against

The recordings, captures and results are plain files with checksums, not signed. Anyone who can change the files can change the checksums too. The comparison shows that files agree; it does not show who made them.

## Reporting a problem

Open an issue in this repository. If it should not be public, use GitHub's "Report a vulnerability" on the Security tab.
