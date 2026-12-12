# Every step by hand

The `make` targets of [getting-started.md](getting-started.md) run the commands below. This page is for those who want to run each one themselves. Every command is run from the root of this repository.

## What was used

| | Version on the machine where this ran |
|---|---|
| Host | Ubuntu 22.04 on x86_64, with KVM (`/dev/kvm` writable by your user) |
| QNX | Software Development Platform 8.0, archive `installation_qnx_804_260520.tar.xz`, SHA-256 `146312c0bf22aab66e8294a06403f2ec6cfeeb074d8fa11549faffd84b7fe778`; free non-commercial licence |
| Target | QNX 8.0 guest in QEMU 6.2.0, x86_64, 2 processors, 1 GB |
| Toolchain | Bazel 8.7.0 through Bazelisk 1.30.0, configuration `score-qnx-x86_64` |
| Others | Docker 29.4, Python 3.10, `eclipse-zenoh` 1.3.4, the image `eclipse/zenoh:1.3.4`, `patch`, `git`, `file` |

The judged runs are those in QEMU. Nothing here ran on a board.

"SDP 8.0.4" is the release of the development platform in the archive; the system it builds for, and the one the guest reports, is QNX 8.0.0.

You need your own QNX licence and your own download of the SDP. Neither is in this repository, and no file built for QNX is.

These steps build and run the QNX side and compare it with the Linux captures that are in [`recordings/`](../recordings/README.md). They do not remake the recordings or the Linux captures: the simulator and the Linux replay are not here.

## 0. Host tools

What was installed on the machine where this ran. The package list was not tried on a fresh Ubuntu; a tool may be missing from it.

```sh
sudo apt install qemu-system-x86 python3-venv patch file git curl openssl iproute2 build-essential
# Docker Engine from docs.docker.com/engine/install/ubuntu, then:
sudo usermod -aG docker,kvm $USER        # log out and in again
# Bazelisk 1.30.0 from github.com/bazelbuild/bazelisk/releases, as "bazelisk" on your PATH:
mkdir -p ~/.local/bin   # must be on your PATH
curl -L -o ~/.local/bin/bazelisk https://github.com/bazelbuild/bazelisk/releases/download/v1.30.0/bazelisk-linux-amd64 && chmod +x ~/.local/bin/bazelisk
```

Check: `bazelisk version`, `qemu-system-x86_64 --version`, `test -w /dev/kvm && echo kvm`, `docker run --rm hello-world`. Outside the build folder `bazelisk version` names the newest Bazel, not 8.7.0; the build itself uses the version the component pins.

## 1. QNX licence and SDP

1. Make a myQNX account and accept the free non-commercial licence at [qnx.com/getqnx](https://www.qnx.com/getqnx).
2. Signed in, download the SDP 8.0.4 archive `installation_qnx_804_260520.tar.xz` (on 2026-12-06 it was at `https://www.qnx.com/download/download/88447/installation_qnx_804_260520.tar.xz`) into a folder, and name that folder once:

   ```sh
   export QNX_FILES=$HOME/qnx-files
   sha256sum $QNX_FILES/installation_qnx_804_260520.tar.xz      # the value in the table above
   ```

   The build stops when the archive has another name or checksum. With a later archive, change `archive` and `sha` at the top of `qnx/build.sh`; that was not tried.
3. QNX Software Center is needed only to activate the licence, which writes `~/.qnx/license/licenses`. Download its Linux installer from your myQNX downloads (`qnx-setup-2.0.4-…-linux.run`), run it as your own user (no `sudo`), keep the default folder, start it and sign in. Then: welcome screen → **Manage License Keys** → right-click your key → **Activate**.
4. Check that `~/.qnx/license/licenses` exists. If yours is elsewhere, `export QNX_LICENSE=<that file>`.

The SDP need not be installed through QNX Software Center: the build unpacks the archive itself.

## 2. Build the component for QNX

```sh
qnx/build.sh qnx-x86_64
```

Expected: `INFO: Build completed successfully`, then `manifest: …/out/qnx-build/manifest-qnx-x86_64-<date>.txt`. It copies [`component/`](../component/) to `out/qnx-build/work`, applies [`qnx/cruise-control-build.patch`](../qnx/cruise-control-build.patch) (build files only) and builds the cruise control, the gateway (`gatewayd`) and the SOME/IP daemon (`someipd`). The first build downloads its dependencies; on the laptop a build from an empty working copy with a warm download cache took about six minutes. Running `qnx/build.sh` again starts from a fresh working copy.

## 3. The network between the laptop and the QNX guest

The component talks SOME/IP, and its service discovery uses multicast. QEMU's default network does not carry it, so the guest gets a TAP device on a Docker network.

```sh
docker network create --subnet 172.31.42.0/24 xverse-someip
sudo qnx/qemu/tap_setup.sh up      # the only root step; read the script first
```

Expected: `tap-qnx is attached to br-… (xverse-someip) and owned by <you>`. The device is gone after a reboot; run the second line again. To remove it: `sudo qnx/qemu/tap_setup.sh down`.

Addresses: the bridge container is `172.31.42.2`, the guest `172.31.42.3`, and the bridge reaches the Zenoh router on the host at `172.31.42.1:7447`. A host firewall that drops traffic from containers to the host gives a replay with no output.

## 4. The bridge image and the Python environment

The replay publishes the recorded inputs on Zenoh. The bridge passes them to SOME/IP and brings the outputs back. Its image builds vsomeip 3.6.1 from its public source and takes zenoh-c 1.7.2 from its official release.

```sh
docker build -t zenoh-someip-bridge:latest -f bridge/Dockerfile bridge
docker run --rm zenoh-someip-bridge:latest ctest --test-dir build --output-on-failure   # 2 of 2 pass
docker pull eclipse/zenoh:1.3.4
python3 -m venv out/replays/venv && out/replays/venv/bin/pip install eclipse-zenoh==1.3.4
```

`bridge/docker/Dockerfile`, `bridge/docs/` and `bridge/scripts/` are the bridge's own material; they expect prebuilt libraries that are not in this repository. Use only `bridge/Dockerfile`.

## 5. Replay a recording into QNX

```sh
qnx/qemu/replay_qnx.sh engage-only-1 recordings/engage-only-20261210-1/input-recording.jsonl my-engage-only-r1
qnx/qemu/replay_qnx.sh speed-loss-1  recordings/speed-loss-20261210-1/input-recording.jsonl  my-speed-loss-r1
```

The arguments are a name for the files, the recording, and a run identifier of your choice that goes into the capture. In the second recording the speed signal is withheld for three seconds.

Each builds the QNX image, starts the Zenoh router, the bridge and the QNX guest, waits until the three programs run in the guest, replays the recording, and stops everything it started. About three minutes each; the first one after a build takes about six, because it builds the image, and prints nothing for minutes at step 3. `QNX_FILES` of step 1 must be set in this shell. Expected near the end of `out/replays/engage-only-1-steps.log`, each line after a time of day, with the adapter's own lines between them and `stopping` as the last line:

```
adapter: exit status 0 (0 complete and valid)
outputs captured: target_speed 177, acceleration_request 177, cancel 0
guest: exit status 0 (0: the three programs ran to the end); log …
```

The counts differ by a few from run to run. The captures are `out/replays/engage-only-1-output-capture.jsonl` and `out/replays/speed-loss-1-output-capture.jsonl`. The recording is validated and the guest's console is read with the system `python3`; only the adapter uses the environment of step 4.

The script refuses to start when port 7447 is in use, when containers named `replay-zenoh-router` or `bridge-e2e` exist, when a QNX guest already runs, or when files of that name are there already. **A name is used once.** A replay that is refused before it starts anything keeps the name free; after a replay that started and failed, remove `out/replays/<name>-*` or take another name. It ends with status 1 when no output was captured.

Variables the script reads, all optional:

| Variable | Default | For |
|---|---|---|
| `BRIDGE_IMAGE` | `zenoh-someip-bridge:latest` | Another tag for the bridge image |
| `RUN` | `out/replays` | The folder of the replay's files |
| `PY` | `$RUN/venv/bin/python` | The Python with `eclipse-zenoh` |
| `SOMEIP_NETWORK`, `TAP` | `xverse-someip`, `tap-qnx` | Other names for the network and the device |
| `HOLD_MIN` | `2` | Minutes the guest stays up |
| `ALLOW_NO_OUTPUT` | unset | `1` lets a replay without outputs end well |
| `QNX_LICENSE`, `JOBS` | `~/.qnx/license/licenses`, `8` | The licence file; parallel build jobs |

To see what is on the bus during a replay, and that nothing else is: `qnx/qemu/route_check.sh <name> <recording> <run id>` writes `out/replays/<name>-route-check.txt`.

## 6. Compare with the Linux reference

```sh
C=results/qnx-qemu
R=recordings/engage-only-20261210-1
python3 comparator/compare.py --reference $R/linux-reference.output-capture.jsonl \
    --candidate out/replays/engage-only-1-output-capture.jsonl --criteria criteria/judged.json \
    --recording $R/input-recording.jsonl --result out/result-engage-only.json; echo "status $?"

S=recordings/speed-loss-20261210-1
python3 comparator/compare.py --reference $S/linux-reference.output-capture.jsonl \
    --candidate out/replays/speed-loss-1-output-capture.jsonl --criteria criteria/judged-cancel-required.json \
    --recording $S/input-recording.jsonl --result out/result-speed-loss.json; echo "status $?"
```

Expected, twice: a line `pass` with the result file, one line for each of the three signals with `met` and `unmatched 0 and 0` (in the first, `cancel` has `compared 0 and 0`: there is none to compare), then `status 0`. In the second, `cancel` is compared too (3 reference samples); the QNX build asks for the cancel about 1.1 s after the last speed value. A result file is never written over: give a new name, or the answer is "no result", status 3.

| Status | Meaning |
|---|---|
| 0 | pass |
| 1 | fail |
| 2 | invalid: data is missing or broken. Never a pass |
| 3 | no result was written |

**Which run is judged.** The engagement-only and the speed-loss recordings are judged with the tight criteria. The recording with a speed key (`nominal-20261210-1`) is only shown, with `criteria-loose.json`: after a speed key the Linux build differs from itself by up to 20 km/h between two replays, so tight criteria can never pass there.

**The limits are narrow.** They come from a few replays on one machine ([where they come from](../criteria/README.md)). Of ten correct replays measured, the largest needed 0.279 against the limit of 0.35 for the acceleration request. If your run fails by a little on that signal, replay again and say so.

## 7. See it fail

```sh
patch -d out/qnx-build/work -p1 < qnx/defects/no-cancel-on-speed-loss.patch
EXTRA_PATCH=qnx/defects/no-cancel-on-speed-loss.patch \
  qnx/qemu/replay_qnx.sh speed-loss-defect-1 recordings/speed-loss-20261210-1/input-recording.jsonl my-speed-loss-defect-r1
patch -R -d out/qnx-build/work -p1 < qnx/defects/no-cancel-on-speed-loss.patch

python3 comparator/compare.py --reference $S/linux-reference.output-capture.jsonl \
    --candidate out/replays/speed-loss-defect-1-output-capture.jsonl --criteria criteria/judged-cancel-required.json \
    --recording $S/input-recording.jsonl --result out/result-speed-loss-defect.json; echo "status $?"
```

The patch makes the component ignore the loss of the speed signal. It is applied to the build working copy; the replay builds the component and the image again from that copy before it starts the guest, so no separate build step is needed. After `patch -R` the next replay builds the good component again. (`qnx/build.sh` would also undo the patch: it starts from a fresh working copy.)

Expected: `fail`, `status 1`: `cancel` not met, with the 3 reference samples unmatched and no candidate sample. Sometimes one acceleration request is unmatched too.

`$S` and `$C` are those of step 6; set them again in a new shell. If the replay is refused or fails, the comparison says "no result", status 3: the patch was taken out by the third line, so apply it again before you replay again.

## 8. Look at a result

```sh
R=recordings/engage-only-20261210-1
python3 view/make_view.py out/page.html --recording $R/input-recording.jsonl \
    --reference $R/linux-reference.output-capture.jsonl --candidate out/replays/engage-only-1-output-capture.jsonl \
    --result out/result-engage-only.json
```

One HTML file that needs nothing from outside: the inputs and the outputs over time, and the verdict of the result file.

## What these steps do not show

- The checksums under `binaries` in a capture are those of the programs as built. The image tool keeps the code and data of each program byte for byte but rewrites its headers and leaves out symbols and debug information, so the files in the guest have other checksums; the capture's notes carry those too, as the guest read them. `qnx/qemu/qemu.sh checksums` builds the image, boots a guest and prints them.
- The configuration named in a capture is what the start script sets; it is not read back from the running program.
- The image file is not the same byte for byte from build to build. In one repeat the guest read another checksum for `gatewayd` in the image of the broken build than in the image of the good build, although the patch changes only the cruise control and the checksum of `gatewayd` as built was the same. Why was not looked into.
