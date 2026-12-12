# Getting started

This guide takes you from a fresh clone to a verdict from your own QNX run. Each step says what to type and what you should see. If a step shows something else, look at [troubleshooting.md](troubleshooting.md).

There are two levels. **Level 1 needs no QNX** and takes a minute. **Level 2** builds the component for QNX 8.0 and runs it in QEMU.

## Level 1: check the recorded runs (1 minute)

You need: Linux or macOS, Python 3.10 or later, `make`, `git`.

```sh
git clone https://github.com/officina-sdv/qnx-cruise-control-replay.git
cd qnx-cruise-control-replay
make verify
```

You should see seven lines that end in `as expected`, then `Every recorded verdict is confirmed.` This ran the comparator again on the outputs that the QNX build produced on 2026-12-11.

```sh
make pages
```

It prints four addresses that start with `file://`. Open them in a browser: each page shows one run, with the signals over time and the verdict.

```sh
make test
```

Five lines that start with `OK`: the tests of the tools pass on your machine.

That is all of level 1. You have checked the evidence; you have not yet run anything on QNX.

## Level 2: run it on QNX 8.0 yourself

### What you need

| | |
|---|---|
| A machine | x86_64, Ubuntu 22.04 (what this ran on), with KVM. About 15 GB of free disk |
| Time | About 45 minutes the first time, most of it waiting for builds |
| A QNX account | Free, for non-commercial use. You download QNX yourself; it is not in this repository |
| Root | Once, for one network device |

### Step 1: host tools (5 minutes)

```sh
sudo apt install make qemu-system-x86 python3-venv patch file git curl openssl iproute2 build-essential
```

Docker: install Docker Engine as [docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu) says. Then let your user use Docker and KVM, and log out and in again:

```sh
sudo usermod -aG docker,kvm $USER
```

Bazelisk (it downloads the right Bazel by itself):

```sh
mkdir -p ~/.local/bin        # this folder must be on your PATH
curl -L -o ~/.local/bin/bazelisk https://github.com/bazelbuild/bazelisk/releases/download/v1.30.0/bazelisk-linux-amd64
chmod +x ~/.local/bin/bazelisk
```

This list was written from the machine where everything ran. It was not tried on a freshly installed Ubuntu; `make check` (step 3) tells you if something is still missing.

### Step 2: QNX licence and download (10 minutes)

1. Make a myQNX account and accept the free non-commercial licence at [qnx.com/getqnx](https://www.qnx.com/getqnx).
2. Signed in, download the archive `installation_qnx_804_260520.tar.xz` (QNX SDP 8.0.4) into a folder, for example `~/qnx-files`. On 2026-12-06 it was at `https://www.qnx.com/download/download/88447/installation_qnx_804_260520.tar.xz`.
3. Download the QNX Software Center installer for Linux from your myQNX downloads (`qnx-setup-2.0.4-…-linux.run`), run it as your own user (no `sudo`), start it and sign in. On the welcome screen: **Manage License Keys** → right-click your key → **Activate**. This writes the file `~/.qnx/license/licenses`, which the build needs. You do not need to install the SDP through QNX Software Center.
4. Tell the commands where the archive is, once in this shell:

```sh
export QNX_FILES=~/qnx-files
```

### Step 3: let the machine tell you what is missing

```sh
make check
```

It goes through six groups and prints `OK` or `MISSING` for each thing, with the command that fixes it. <details><summary>What it looks like (one thing missing)</summary>

```
1. Tools on this machine
  OK       git
  OK       python3
  ...
  OK       KVM (/dev/kvm is writable)
  OK       Bazelisk
  OK       Docker, usable without sudo

2. QNX (your own download and licence; neither is in this repository)
  MISSING  QNX SDP archive installation_qnx_804_260520.tar.xz in ~/Downloads
           -> download it (docs/getting-started.md, step 2) and run: make check QNX_FILES=<its folder>
  OK       QNX licence file ~/.qnx/license/licenses

3. Prepared by 'make setup' (no root)
  OK       Docker network xverse-someip
  ...
6. Free right now
  OK       port 7447

1 thing(s) missing. Do the first one, then run 'make check' again.
make: *** [Makefile:26: check] Error 1
```

</details>

At this point you should see `MISSING` only in groups 3, 4 and 5; the next steps make those. While something is missing, the last lines are `N thing(s) missing. Do the first one, then run 'make check' again.` and `make: *** [Makefile:26: check] Error 1`: that second line is `make` saying that the check found something, not a fault of its own.

### Step 4: prepare (5 minutes, no root)

```sh
make setup
```

It makes a Docker network, downloads the router image, builds the bridge image and makes a Python environment in `out/`. At the end it prints the one command that needs root:

```sh
sudo qnx/qemu/tap_setup.sh up
```

This gives the QNX guest a network device on the Docker network. Read the script first; it is short. You should see `tap-qnx is attached to br-… (xverse-someip) and owned by <you>`. The device is gone after a reboot: run the command again then.

Why this is needed: the component finds its partners with SOME/IP service discovery, which uses multicast, and QEMU's default network does not carry multicast.

### Step 5: build the component for QNX (about 7 minutes the first time)

```sh
make build
```

You should see `INFO: Build completed successfully` and a line `manifest: …`. The manifest names the source commit and the checksum of each program that was built.

Now `make check` should end with `Nothing is missing.`

### Step 6: replay and compare (about 8 minutes)

```sh
make replay
```

For each of two recordings it builds a QNX image, boots it in QEMU, starts the cruise control in the guest, plays the recorded drive into it, captures the outputs and compares them with the Linux build. Nothing is printed for a few minutes while the image is built the first time.

You should see, at the end:

```
Summary (expected: pass, pass)
  engage-only: pass   capture out/replays/…   result out/…
  speed-loss: pass   capture out/replays/…   result out/…
```

To watch the QNX guest boot and start the programs, run this in a second terminal before `make replay` (it follows the first of the two guests; start it again for the second):

```sh
qnx/qemu/watch_guest.sh
```

To see your run as a page (put the names that the summary printed in place of the two `…`):

```sh
python3 view/make_view.py out/my-page.html \
    --recording recordings/engage-only-20261210-1/input-recording.jsonl \
    --reference recordings/engage-only-20261210-1/linux-reference.output-capture.jsonl \
    --candidate out/replays/…-output-capture.jsonl --result out/result-….json
```

### Step 7: see it fail (about 5 minutes)

A check that cannot fail proves nothing.

```sh
make fail-demo
```

It shows a small patch that makes the component ignore the loss of the speed signal, builds that component for QNX, replays the fault into it and compares. You should see `fail` from the comparator and then `Verdict fail, as it must be`. The patch is taken out again by itself.

### When you are done

```sh
sudo qnx/qemu/tap_setup.sh down     # removes the network device
make clean                          # removes the folder out/
docker network rm xverse-someip
```

## If a run fails by a little

The limits are narrow. They come from a few replays on one machine: 100 ms in time, 0.5 km/h in target speed, 0.35 in the acceleration request ([where they come from](../criteria/README.md)). Of ten correct replays measured, the largest needed 0.279. If your run fails on that signal by a little, run `make replay` again, and say so if you report a result.

## What these steps do not do

- They do not remake the recordings or the Linux references: the simulator is not in this repository.
- They do not run on a board.
- The checksums that a capture names under `binaries` are those of the programs as built. The QNX image tool rewrites program headers, so the files in the guest have other checksums; the capture's notes carry those too, as the guest read them.

Every command behind the `make` targets, to run one by one: [by-hand.md](by-hand.md).
