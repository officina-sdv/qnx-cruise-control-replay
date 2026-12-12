# qnx

Everything that is specific to QNX 8.0: the build, the boot image, the run in QEMU.

| File or folder | What it is |
|---|---|
| `build.sh` | Builds the cruise control, its gateway (`gatewayd`) and the SOME/IP daemon (`someipd`) for QNX 8.0 from `../component/`, with your own QNX download and licence. `make build` runs `build.sh qnx-x86_64` |
| `cruise-control-build.patch` | What the build changes in the component: build files only, no source file |
| `cruise-control-build.linux-reference.patch` | The earlier version of that patch, with which the Linux reference captures were built. Kept so that the difference can be read |
| `defects/` | A patch that breaks the component on purpose, for `make fail-demo` |
| `qemu/` | The QNX guest, see below |

| In `qemu/` | What it is |
|---|---|
| `init_x86_64.build`, `BUILD.bazel`, `hello.c` | The description of the QNX boot image: the QNX system, the three programs, their libraries and configuration, and a trivial test program |
| `start_stack.sh` | Runs **inside the guest**: starts the three programs with the component's settings |
| `qemu.sh` | Builds the image and boots it in QEMU. `qemu.sh hello`, `checksums`, `stack` or `hold` |
| `replay_qnx.sh` | One replay of a recording into the guest: router, bridge, guest, adapter, and stopping all of it. `make replay` runs it twice |
| `watch_guest.sh` | Shows the guest's console live, in a second terminal |
| `tap_setup.sh` | The one root step: a network device for the guest on the Docker network |
| `route_check.sh` | Lists what is on the bus and who is connected during a replay |
| `console.py` | Types commands into the guest's serial console and reads the answers |
| `compare_image_programs.py` | Compares a program taken out of the image with the program as built |
| `score_rules_imagefs-license-env.patch` | Lets the image tool find your QNX licence without root |

Two names that show up in the scripts and logs:

| Name | What it is |
|---|---|
| `hackathon_qemu` | A folder that `qemu.sh` makes **inside the build's working copy** of the component (`out/qnx-build/work/hackathon_qemu/`). It holds the files of `qemu/` and what the image needs, so that the build tool can build the boot image there. It is made again on every build; nothing in it is kept in this repository |
| `/opt/officina` | The folder **inside the QNX guest** where the image puts the three programs, their libraries (`lib/`) and their configuration (`config/`). It exists only in the guest's memory while QEMU runs |

Every shell script that runs on your machine answers `--help` with what it does and what it takes (`start_stack.sh` runs inside the guest and takes the guest's address).

By hand, from the root of the repository (`QNX_FILES` is the folder of your QNX download):

```sh
qnx/build.sh qnx-x86_64
qnx/qemu/qemu.sh hello                 # boots the guest, runs a trivial program and the component alone
qnx/qemu/replay_qnx.sh my-run recordings/engage-only-20261210-1/input-recording.jsonl my-run-1
```

No QNX file is in this repository. The build reads your SDP archive from `QNX_FILES` and your licence from `~/.qnx/license/licenses`. What a running guest opens on your machine: [`../SECURITY.md`](../SECURITY.md).
