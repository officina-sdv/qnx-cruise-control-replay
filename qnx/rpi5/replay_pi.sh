#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# One replay of an input recording into the QNX aarch64 build of the cruise control, running on
# the Raspberry Pi 5, through the target adapter, with the outputs captured. Variant of
# qnx/qemu/replay_qnx.sh: instead of booting QEMU it starts the stack on the board over ssh.
#
# Started on the laptop: the Zenoh router (127.0.0.1:7447 only) and the Zenoh to SOME/IP bridge,
# from its image, on the HOST network, with its SOME/IP unicast address set to the laptop's LAN
# address. Started on the board: gatewayd, someipd and the cruise control (start_stack_pi.sh).
# No TAP device and no Docker network. ROOT ON THE LAPTOP is needed once per network connection, for
# one multicast route (see the check below); this script does not add it. ROOT ON THE BOARD is needed
# for start and stop.
#
# It uses port 7447 like replay_qnx.sh: the two cannot run at the same time.
#
# Before: qnx/build.sh qnx-aarch64 and a staging folder STAGE with the layout
#           STAGE/officina/{cruise_control_main,gatewayd,someipd,start_stack_pi.sh,lib/*,config/*}
#           STAGE/SHA256SUMS          (sha256sum of every file under officina/, relative paths)
#           STAGE/manifest-qnx-aarch64-*.txt   (written by build.sh; first line: source revision)
#         key login to the board (ssh-copy-id), the bridge image and eclipse/zenoh:1.3.4.
# Usage: STAGE=<folder> replay_pi.sh <name> <recording> <run id> [seconds to wait, default 15]
# Variables: BOARD (the ssh name of the board, user@host; it must be given), BOARD_DIR (officina, relative to the board user's home),
#   BOARD_SUDO (how to become root on the board, default 'sudo -n'),
#   LAN_IF (the laptop interface on the board's network; default: the one of the default route),
#   BRIDGE_IMAGE, RUN (folder for the files, default out/replays-pi), PY, HOLD_S (seconds the
#   stack stays up after the adapter ends, default 5), ALLOW_NO_OUTPUT.
set -uo pipefail
NAME=${1:?a name for the files of this replay}
RECORDING=${2:?the input recording}
RUN_ID=${3:?the run identifier of this replay}
WAIT=${4:-15}
here="$(cd "$(dirname "$0")" && pwd)"; root="${ROOT:-$(cd "$here/../.." && pwd)}"
STAGE=${STAGE:?the staging folder with officina/, SHA256SUMS and the build manifest}
RUN=${RUN:-$root/out/replays-pi}
PY=${PY:-$root/out/replays/venv/bin/python}
BOARD=${BOARD:?the ssh name of the board, user@host}; BOARD_DIR=${BOARD_DIR:-officina}
# start and stop need root on the board (see start_stack_pi.sh). "sudo -n" works only after the
# owner allowed this one script without a password; with BOARD=root@... set BOARD_SUDO to nothing.
BOARD_SUDO=${BOARD_SUDO-sudo -n}
ROUTER=replay-pi-zenoh-router; ROUTER_IMAGE=eclipse/zenoh:1.3.4
BRIDGE=bridge-pi; BRIDGE_IMAGE=${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}
TOOLCHAIN=${TOOLCHAIN:-Bazel 8.7.0 with --config=score-qnx-aarch64 and QNX SDP 8.0}
# The keep-alive options turn a remote command that hangs into an error after 15 s of silence.
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 "$BOARD")
P="$RUN/$NAME"; CAPTURE="$P-output-capture.jsonl"
mkdir -p "$RUN"
# What is printed and what the step log keeps may be published: personal folders, addresses of the
# local network and names of network interfaces are taken out of every line.
clean() { sed -u -E 's#/home/[A-Za-z0-9_.-]+#~#g; s#_bazel_[A-Za-z0-9_.-]+#_bazel_USER#g; s#(^|[^0-9.])(10|192\.168|172\.(1[6-9]|2[0-9]|3[01])|169\.254)(\.[0-9]{1,3}){2,3}\b#\1LOCAL-ADDRESS#g; s#\b(wlp[0-9a-z]+|wlan[0-9]+|wlx[0-9a-f]+|enp[0-9a-z]+|enx[0-9a-f]+|eno[0-9]+|ens[0-9]+|eth[0-9]+)\b#INTERFACE#g'; }
say() { echo "$(date -u +%H:%M:%SZ) $*" | clean | tee -a "$P-steps.log"; }
clean_log() { clean < "$P-steps.log" > "$P-steps.log.tmp" && mv "$P-steps.log.tmp" "$P-steps.log"; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
STARTED=
stop_all() {
  say "stopping"
  if [[ -n "$STARTED" ]]; then
    "${SSH[@]}" "cd $BOARD_DIR/run && tail -n 25 gatewayd.log; tail -n 40 someipd.log; grep '^\[CRUI\]' cc.log | tail -n 25; cat cc.exit 2>/dev/null" > "$P-board-tail.log" 2>&1
    for f in gatewayd someipd cc; do "${SSH[@]}" "cat $BOARD_DIR/run/$f.log" > "$P-board-$f.log" 2>/dev/null; done
    "${SSH[@]}" "$BOARD_SUDO $BOARD_DIR/start_stack_pi.sh stop" >> "$P-steps.log" 2>&1
  fi
  docker logs "$BRIDGE" > "$P-bridge-container.log" 2>&1
  docker rm -f "$BRIDGE" "$ROUTER" > /dev/null 2>&1
  clean_log
}
fail() { say "FAILED: $*"; stop_all; exit 1; }
refuse() { say "FAILED: $*"; clean_log; mv "$P-steps.log" "$P-refused-$(date -u +%Y%m%dT%H%M%SZ).log"; exit 1; }

for old in "$CAPTURE" "$P-steps.log"; do
  [[ -e "$old" ]] && { echo "FAILED: $old is there already; give the replay another name" >&2; exit 1; }
done
: > "$P-steps.log"
say "replay $NAME of $RECORDING as candidate on QNX on the Raspberry Pi 5, run $RUN_ID, wait ${WAIT} s"
say "recording sha256 $(sha256sum "$RECORDING" | cut -d' ' -f1)"
python3 "$root/interfaces/public/tools/validate.py" "$RECORDING" >> "$P-steps.log" 2>&1 || refuse "the recording is not valid"
port_open 7447 && refuse "something already listens on port 7447 (a QEMU replay?)"
ALREADY=$(docker ps -a --format '{{.Names}}' | grep -xE "$BRIDGE|$ROUTER" | tr '\n' ' ')
[[ -n "$ALREADY" ]] && refuse "there already, and not started by this script: $ALREADY"
ss -lun | grep -qE ':(30490|30511)\s' && refuse "UDP port 30490 or 30511 is in use on the laptop (another SOME/IP program on the host network)"
SYSTEM=$("${SSH[@]}" uname -a) || refuse "no key login to the board (the owner runs ssh-copy-id with the board's ssh name)"
[[ "$SYSTEM" == QNX\ *aarch64* ]] || refuse "the board is not QNX on aarch64"
# The second word of "uname -a" is the board's host name: a name of the lab, not of the target. It is left out.
SYSTEM=$(echo "$SYSTEM" | awk '{$2 = ""; print}' | tr -s ' ')
# The board's interface: BOARD_IF, or the one of the board's default route (cable: cgem0; Wi-Fi: bcm0).
BOARD_IF=${BOARD_IF:-$("${SSH[@]}" "route -n get default 2> /dev/null | awk '\$1 == \"interface:\" {print \$2}'")}
[[ "$BOARD_IF" =~ ^[a-z0-9_]+$ ]] || refuse "the board has no default route; set BOARD_IF to its network interface"
BOARD_IP=$("${SSH[@]}" "ifconfig $BOARD_IF | sed -n 's/^[[:space:]]*inet \([0-9.]*\) .*/\1/p' | head -1")
[[ -n "$BOARD_IP" ]] || refuse "the board has no IPv4 address on $BOARD_IF"
# The owner's sudoers rule allows this one script, nothing else: so the script itself is asked ("status" changes nothing).
[[ -z "$BOARD_SUDO" ]] || ! "${SSH[@]}" "$BOARD_SUDO $BOARD_DIR/start_stack_pi.sh status" 2>&1 | grep -qiE "password|not allowed|sudo:" || refuse "no root on the board without a password for $BOARD_DIR/start_stack_pi.sh ($BOARD_SUDO); the three programs need root"
LAN_IP=$(ip -4 route get "$BOARD_IP" | sed -n 's/.* src \([0-9.]*\).*/\1/p')
LAN_IF=${LAN_IF:-$(ip -4 route get "$BOARD_IP" | sed -n 's/.* dev \([^ ]*\).*/\1/p')}
[[ -n "$LAN_IP" ]] || refuse "no laptop address on the board's network"
ip -4 route get "$BOARD_IP" | grep -q " via " && refuse "the board is not on the laptop's own network: service discovery (multicast 224.0.0.1) does not cross a router"
# The bridge (vsomeip 3.6.1) starts service discovery only when a route names the multicast group on
# the interface of its unicast address; the default route does not count. Seen 2026-12-12 without the
# route: the bridge logged "netlink: ... mc=0", opened no socket on port 30490, and the board's service
# stayed "not available". On the host network the route is the laptop's own, so it needs root, once per
# network connection (it is gone after a reconnect or a restart).
ip -4 route show root 224.0.0.0/4 | grep -q "dev $LAN_IF\b" || refuse "no multicast route on $LAN_IF; the owner runs: sudo ip route replace 224.0.0.1/32 dev $LAN_IF"
REVISION=$(awk '$1=="source"{print $3}' "$(ls -t "$STAGE"/manifest-qnx-aarch64-*.txt | head -1)")
[[ -n "$REVISION" ]] || refuse "no source revision in the build manifest in $STAGE"
PATCH_SHA=$(sha256sum "$root/qnx/cruise-control-build.patch" | cut -d' ' -f1)
# A second patch that the build held, such as a deliberate defect: stage.sh wrote it into the manifest.
EXTRA_SHA=$(awk '$1=="extra-patch"{print $2}' "$(ls -t "$STAGE"/manifest-qnx-aarch64-*.txt | head -1)")
[[ -z "$EXTRA_SHA" ]] || say "extra patch in the build: $(awk '$1=="extra-patch"{print $3}' "$(ls -t "$STAGE"/manifest-qnx-aarch64-*.txt | head -1)"), sha256 $EXTRA_SHA"
ADAPTER_REVISION=$(git -C "$root" rev-parse HEAD)
say "component source $REVISION, build patch $PATCH_SHA, adapter and scripts at $ADAPTER_REVISION"
# No address of the home network is written to the step log or to the run information: both may be published.
say "board: $SYSTEM"

say "0 files on the board: copied if missing or different, then checked there"
( cd "$STAGE/officina" && sha256sum -c --quiet ../SHA256SUMS ) >> "$P-steps.log" 2>&1 || refuse "the staging folder does not match its SHA256SUMS"
if ! "${SSH[@]}" "cd $BOARD_DIR 2>/dev/null && sha256sum -c -s -" < "$STAGE/SHA256SUMS" > /dev/null 2>&1; then
  "${SSH[@]}" "$BOARD_SUDO $BOARD_DIR/start_stack_pi.sh stop" > /dev/null 2>&1
  # Only the files that differ: a file in use cannot be replaced (devb-ram, "Resource busy", seen 2026-12-12).
  DIFFERENT=$("${SSH[@]}" "mkdir -p $BOARD_DIR && cd $BOARD_DIR && sha256sum -c - 2>/dev/null" < "$STAGE/SHA256SUMS" | sed -n 's/: FAILED.*$//p')
  for f in $DIFFERENT; do
    say "  copying $f"
    "${SSH[@]}" "mkdir -p $BOARD_DIR/$(dirname "$f")" && scp -q -p "$STAGE/officina/$f" "$BOARD:$BOARD_DIR/$f" || refuse "copy of $f to the board"
  done
  "${SSH[@]}" "cd $BOARD_DIR && sha256sum -c -s -" < "$STAGE/SHA256SUMS" >> "$P-steps.log" 2>&1 || refuse "the files on the board differ from the staging folder"
fi
"${SSH[@]}" "$BOARD_DIR/start_stack_pi.sh status" > /dev/null 2>&1 && refuse "the stack already runs on the board ($BOARD_DIR/start_stack_pi.sh stop)"
ON_TARGET=$("${SSH[@]}" "cd $BOARD_DIR && sha256sum cruise_control_main gatewayd someipd" | awk '{printf "%s%s sha256 %s", (n++ ? ", " : ""), $2, $1}')
say "on the target: $ON_TARGET"

say "1 Zenoh router, on this machine only"
docker run -d --init --rm --name "$ROUTER" --network host "$ROUTER_IMAGE" \
  -l tcp/127.0.0.1:7447 > "$P-router.log" 2>&1 || fail "router"
deadline=$((SECONDS + 30)); until port_open 7447; do (( SECONDS < deadline )) || fail "router does not listen on 7447"; sleep 1; done

say "2 Zenoh to SOME/IP bridge on the host network, with the laptop's address on the board's network"
# Host network: the bridge speaks SOME/IP with the laptop's own LAN address, so service discovery
# (224.0.0.1:30490) and the events (UDP 30511 out, the board's 30513 in) are on the board's network.
# No NET_ADMIN: the routing table is the host's, and the multicast route was checked above. The
# configuration is made inside the container from the one in the image; nothing is mounted.
docker run -d --name "$BRIDGE" --network host \
  -e ZENOH_MODE=client -e ZENOH_CONNECT="tcp/127.0.0.1:7447" -e LAN_IP="$LAN_IP" "$BRIDGE_IMAGE" \
  bash -c 'cd /opt/bridge/build && sed "s/\"unicast\": *\"[0-9.]*\"/\"unicast\": \"$LAN_IP\"/" ../config/vsomeip.gateway.json > /tmp/vsomeip.gateway-lan.json && VSOMEIP_CONFIGURATION=/tmp/vsomeip.gateway-lan.json exec ./gateway' > "$P-bridge.log" 2>&1 || fail "bridge"
sleep 2
[[ "$(docker inspect -f '{{.State.Running}}' "$BRIDGE" 2>/dev/null)" == true ]] || fail "the bridge ended at once (see $P-bridge-container.log)"

say "3 the three programs on the board"
# The output goes to a file on the board: read through the ssh pipe, the command did not return while
# the programs ran (seen 2026-12-12).
"${SSH[@]}" "cd $BOARD_DIR && $BOARD_SUDO ./start_stack_pi.sh start $BOARD_IP > run-start.log 2>&1 < /dev/null; rc=\$?; cat run-start.log; exit \$rc" > "$P-board-start.out" 2>&1; started=$?
STARTED=1
SEEN=$(date +%s.%N)
grep -q '^start_stack: launched' "$P-board-start.out" && [[ "$started" == 0 ]] || fail "the three programs were not launched (see $P-board-start.out)"
"${SSH[@]}" "$BOARD_DIR/start_stack_pi.sh status" >> "$P-steps.log" 2>&1 || fail "a program is not running on the board right after the start"

W="$STAGE/officina"
AGE=$(echo "$(date +%s.%N) $SEEN" | LC_ALL=C awk '{printf "%.2f", $1 - $2 + 5}')
ON_TARGET="$ON_TARGET" RUN_ID="$RUN_ID" REVISION="$REVISION" PATCH_SHA="$PATCH_SHA" EXTRA_SHA="$EXTRA_SHA" TOOLCHAIN="$TOOLCHAIN" SYSTEM="$SYSTEM" WAIT="$WAIT" AGE="$AGE" \
ADAPTER_REVISION="$ADAPTER_REVISION" ROUTER_IMAGE="$ROUTER_IMAGE" \
ROUTER_ID="$(docker inspect -f '{{.Image}}' "$ROUTER")" BRIDGE_ID="$(docker inspect -f '{{.Image}}' "$BRIDGE")" \
CC="$(sha256sum "$W/cruise_control_main" | cut -d' ' -f1)" GW="$(sha256sum "$W/gatewayd" | cut -d' ' -f1)" SD="$(sha256sum "$W/someipd" | cut -d' ' -f1)" \
python3 - > "$P-run-info.json" <<'INFO' || fail "run information"
import json, os
e = os.environ
print(json.dumps({
    "run_id": e["RUN_ID"], "role": "candidate", "synthetic": False,
    "build": {"component": "cruise_control_main", "source_revision": e["REVISION"], "patches": [e["PATCH_SHA"]] + ([e["EXTRA_SHA"]] if e["EXTRA_SHA"] else []),
              "toolchain": e["TOOLCHAIN"],
              "binaries": [{"name": "cruise_control_main", "sha256": e["CC"]}, {"name": "gatewayd", "sha256": e["GW"]},
                           {"name": "someipd", "sha256": e["SD"]}]},
    "configuration": {"CRUISE_DEBOUNCE_FAILED_MS": "100", "CRUISE_DEBOUNCE_PASSED_MS": "150",
                      "CRUISE_SIGNAL_BUDGET_MS": "1000", "CRUISE_STARTUP_GRACE_MS": "2000"},
    "target": {"os": "qnx", "os_version": e["SYSTEM"], "arch": "aarch64", "kind": "board",
               "machine": "Raspberry Pi 5, 8 GB, 4 Cortex-A76 processors, QNX Quick Start Target Image, Ethernet"},
    "notes": "Replayed by replay_capture.py at commit %s, launched with a wait of %s s when the component process "
             "(cruise_control_main) was about %s s old, by the laptop's clock and the 5 s that start_stack_pi.sh sleeps "
             "after it starts the component, plus the time the ssh session took to return: the time from the start of "
             "that process to time zero is started_before_zero_ns plus that age, within about one second. The "
             "configuration is what start_stack_pi.sh sets; it was not read back from the running process. The programs "
             "ran from files copied to the board, not from a boot image; read on the board before the start: %s. "
             "Router %s, image %s; bridge image %s, on the laptop's host network; board on the same network, Ethernet."
             % (e["ADAPTER_REVISION"], e["WAIT"], e["AGE"], e["ON_TARGET"], e["ROUTER_IMAGE"], e["ROUTER_ID"],
                e["BRIDGE_ID"]),
}, indent=1))
INFO
printf '{mode: "client", connect: {endpoints: ["tcp/127.0.0.1:7447"]}}\n' > "$P-zenoh.json5"
say "4 adapter, launched when the component process was about $AGE s old"
"$PY" "$root/adapter/replay_capture.py" "$RECORDING" "$CAPTURE" --run-info "$P-run-info.json" \
    --ready-wait-s "$WAIT" --component-started-at-launch --zenoh-config "$P-zenoh.json5" > "$P-adapter.log" 2>&1
replayed=$?
say "adapter: exit status $replayed (0 complete and valid)"
sed 's/^/    /' "$P-adapter.log" | clean | tee -a "$P-steps.log"

COUNTS=$(python3 -I - "$CAPTURE" <<'COUNT' 2>/dev/null
import json, sys
last = None
for line in open(sys.argv[1], encoding="utf-8"):
    if line.strip():
        last = line
counts = json.loads(last)["counts"]
print("target_speed %d, acceleration_request %d, cancel %d"
      % (counts["target_speed"], counts["acceleration_request"], counts["cancel"]))
sys.exit(0 if counts["target_speed"] > 0 and counts["acceleration_request"] > 0 else 4)
COUNT
)
counted=$?
say "outputs captured: ${COUNTS:-the capture has no readable end record}"
if [[ "$counted" != 0 && -z "${ALLOW_NO_OUTPUT:-}" ]]; then
  say "FAILED: no target speed or no acceleration request was captured; the component's outputs did not reach the adapter (ALLOW_NO_OUTPUT=1 lets such a replay end well)"
  replayed="no-output"
fi

say "5 the board's own check that the three programs still run"
sleep "${HOLD_S:-5}"
"${SSH[@]}" "$BOARD_DIR/start_stack_pi.sh status" > "$P-board-status.out" 2>&1; board=$?
say "board: exit status $board (0: the three programs ran to the end)"
sed 's/^/    /' "$P-board-status.out" | tee -a "$P-steps.log"
stop_all
[[ "$replayed" == 0 && "$board" == 0 ]] || exit 1
exit 0
