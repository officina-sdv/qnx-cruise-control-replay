# Troubleshooting

First: `make check`. It names most of what can be wrong, with the fix.

## Before a replay: the machine is not ready

| You see | It means | Do |
|---|---|---|
| `make check` says `MISSING QNX SDP archive` | The folder in `QNX_FILES` does not hold `installation_qnx_804_260520.tar.xz` | `export QNX_FILES=<the folder of your download>` in this shell |
| `… has another checksum` | Your archive is a different release than the one this was built with | Download the file named in [getting-started.md](getting-started.md), step 2. With a later release, change `archive` and `sha` at the top of `qnx/build.sh` and `scripts/check_host.sh`; that was not tried |
| `missing QNX licence file` | The licence was not activated | Getting started, step 2, point 3 |
| `Docker is installed but you cannot use it` | Your user is not in the group `docker` | `sudo usermod -aG docker $USER`, then log out and in |
| `FAILED: no tap-qnx` | The network device is not there (always after a reboot) | `sudo qnx/qemu/tap_setup.sh up` |
| The build stops with a network error | The first build downloads its dependencies | Run `make build` again |

## Starting a replay: something is left from an earlier one

| You see | It means | Do |
|---|---|---|
| `FAILED: something already listens on port 7447` | Another Zenoh router or an earlier replay is still running | Stop it. `docker ps` shows containers; a replay's own are named `replay-zenoh-router` and `bridge-e2e` |
| `FAILED: there already, and not started by this script: …` | A container of an earlier, interrupted replay is left | `docker rm -f replay-zenoh-router bridge-e2e` |
| `FAILED: a QNX guest is running already` | An earlier guest did not stop | `pkill -f officina_qnx_x86_64.ifs`, then check with `pgrep -a qemu` |
| `FAILED: … is there already; give the replay another name` | A replay name is used once | Use another name. `make replay` adds the time to the name by itself |
| `make fail-demo` was interrupted | The defect patch may still be in the working copy | `make build` starts from a fresh working copy |

## During a replay

| You see | It means | Do |
|---|---|---|
| A replay prints nothing for minutes after its line `3 QNX guest` | It is building the QNX image; normal after `make build` or `make fail-demo` | Wait. Later replays take about three minutes |
| `FAILED: the three programs were not launched` | The guest did not come up | Read the file named in the message. Without KVM the guest can be too slow: `test -w /dev/kvm && echo kvm` |
| `FAILED: no target speed or no acceleration request was captured` | The guest ran, but its outputs did not reach the laptop | Usually a firewall between containers and the host. The bridge container (`172.31.42.2`) must reach `172.31.42.1:7447`. With `ufw`: `sudo ufw allow in on br-+ to any port 7447 proto tcp`, then replay again |

## The verdict

| You see | It means | Do |
|---|---|---|
| The comparator says `invalid` | Data is missing or late, for example a replay on a loaded machine (lateness over 2 ms) | Close other work and replay again. `invalid` is never a pass and never a fail |
| The comparator says `fail` by a little on `acceleration_request` | A single value can differ between two replays (see getting started, "If a run fails by a little") | Replay again; report both runs |
| `no result: … is there already` | A result file is never written over | Give another `--result` name, or `make clean` |


The firewall rule and the two commands that stop a left-over guest or container were written from how the scripts work; they were not tried on a machine with that problem.

Still stuck: open an issue with the output of `make check` and the file `out/replays/<name>-steps.log`. Look through both first: they hold paths of your machine.
