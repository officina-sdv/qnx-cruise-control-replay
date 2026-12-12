#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# One replay of an input recording into the QNX build of the cruise control, running in QEMU,
# through the target adapter, with the outputs captured.
#
# Started: the Zenoh router, the Zenoh to SOME/IP bridge (from its image, nothing mounted) and
# the QNX guest with gatewayd, someipd and the cruise control (qemu.sh hold, NET=tap).
# NOT started: the simulator, the VCU, manual control and the vehicle client.
#
# The adapter is launched when the guest prints that start_stack.sh has launched the three
# programs. start_stack.sh prints that line 5 s after it starts the cruise control, so the
# component is then about 5 s old; the exact age, by the laptop's clock, goes into the notes.
#
# Before: qnx/build.sh qnx-x86_64, the bridge image zenoh-someip-bridge:latest, the image
#         eclipse/zenoh:1.3.4, the Docker network xverse-someip and, as root, tap_setup.sh up.
# A name is used once. A replay that is refused before it starts anything keeps the name free (its log is
# put aside as <name>-refused-<time>.log); after a replay that started and failed, take another name.
# Other variables: BRIDGE_IMAGE (default zenoh-someip-bridge:latest), SOMEIP_NETWORK (xverse-someip), TAP (tap-qnx),
# HOLD_MIN (minutes the guest stays up, default 2), QNX_LICENSE, JOBS.
# The first replay after a build also builds the QNX image and takes about three minutes longer; nothing is printed meanwhile.
# Usage: QNX_FILES=<folder with the QNX archives> replay_qnx.sh <name> <recording> <run id> [seconds to wait, default 15]
# EXTRA_PATCH (optional) is a second patch held by the working copy; it is named in the capture.
# The replay ends with status 1 when no target speed or no acceleration request was captured, unless ALLOW_NO_OUTPUT=1.
# RUN (optional) is the folder for the files, default out/replays. PY is the Python with eclipse-zenoh 1.3.4.
set -uo pipefail
NAME=${1:?a name for the files of this replay}
RECORDING=${2:?the input recording}
RUN_ID=${3:?the run identifier of this replay}
WAIT=${4:-15}
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
RUN=${RUN:-$root/out/replays}
PY=${PY:-$RUN/venv/bin/python}
work="$root/out/qnx-build/work"
ROUTER=replay-zenoh-router; ROUTER_IMAGE=eclipse/zenoh:1.3.4
BRIDGE=bridge-e2e; BRIDGE_IMAGE=${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}
NETWORK=${SOMEIP_NETWORK:-xverse-someip}; TAP=${TAP:-tap-qnx}
TOOLCHAIN=${TOOLCHAIN:-Bazel 8.7.0 with --config=score-qnx-x86_64 and QNX SDP 8.0}
P="$RUN/$NAME"; CAPTURE="$P-output-capture.jsonl"
mkdir -p "$RUN"
say() { echo "$(date -u +%H:%M:%SZ) $*" | tee -a "$P-steps.log"; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
stop_all() {
  say "stopping"
  docker logs "$BRIDGE" > "$P-bridge-container.log" 2>&1
  docker rm -f "$BRIDGE" "$ROUTER" > /dev/null 2>&1
  [[ -n "${QEMU_JOB:-}" ]] && kill "$QEMU_JOB" 2>/dev/null
}
fail() { say "FAILED: $*"; stop_all; exit 1; }
# A refusal before anything was started: the step log is put aside, so that the name stays free.
refuse() { say "FAILED: $*"; mv "$P-steps.log" "$P-refused-$(date -u +%Y%m%dT%H%M%SZ).log"; exit 1; }

for old in "$CAPTURE" "$P-steps.log"; do
  [[ -e "$old" ]] && { echo "FAILED: $old is there already; give the replay another name" >&2; exit 1; }
done
: > "$P-steps.log"
say "replay $NAME of $RECORDING as candidate on QNX in QEMU, run $RUN_ID, wait ${WAIT} s"
say "recording sha256 $(sha256sum "$RECORDING" | cut -d' ' -f1)"
python3 "$root/interfaces/public/tools/validate.py" "$RECORDING" >> "$P-steps.log" 2>&1 || refuse "the recording is not valid"
ip link show "$TAP" > /dev/null 2>&1 || refuse "no $TAP; run sudo qnx/qemu/tap_setup.sh up"
port_open 7447 && refuse "something already listens on port 7447"
ALREADY=$(docker ps -a --format '{{.Names}}' | grep -xE "$BRIDGE|$ROUTER" | tr '\n' ' ')
[[ -n "$ALREADY" ]] && refuse "there already, and not started by this script: $ALREADY"
# Only QEMU processes are looked at (their name is cut to 15 characters), not every command line that holds the words.
pgrep -a -x qemu-system-x86 | grep -q officina_qnx && refuse "a QNX guest is running already"
# The source revision is the one build.sh wrote into its manifest.
REVISION=$(awk '$1=="source"{print $3}' "$(ls -t "$root"/out/qnx-build/manifest-qnx-x86_64-*.txt | head -1)")
[[ -n "$REVISION" ]] || refuse "no source revision in the build manifest; run qnx/build.sh qnx-x86_64"
PATCH_SHA=$(sha256sum "$root/qnx/cruise-control-build.patch" | cut -d' ' -f1)
# EXTRA_PATCH (optional): a second patch that the working copy holds, such as a deliberate defect.
# It is named in the capture; the replay stops when the working copy does not hold exactly it.
EXTRA_SHA=
if [[ -n "${EXTRA_PATCH:-}" ]]; then
  patch -R -s -f --dry-run -d "$work" -p1 < "$EXTRA_PATCH" > /dev/null 2>&1 || refuse "the working copy does not hold $EXTRA_PATCH"
  EXTRA_SHA=$(sha256sum "$EXTRA_PATCH" | cut -d' ' -f1)
  say "extra patch in the working copy: $EXTRA_PATCH, sha256 $EXTRA_SHA"
fi
ADAPTER_REVISION=$(git -C "$root" rev-parse HEAD)
say "component source $REVISION, build patch $PATCH_SHA, adapter and scripts at $ADAPTER_REVISION"
GATEWAY_IP=$(docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}' "$NETWORK") || refuse "no Docker network $NETWORK"

say "1 Zenoh router"
# The router listens only on this machine and on the bridge's network, not on every interface of the host.
docker run -d --init --rm --name "$ROUTER" --network host "$ROUTER_IMAGE" \
  -l tcp/127.0.0.1:7447 -l "tcp/$GATEWAY_IP:7447" > "$P-router.log" 2>&1 || fail "router"
deadline=$((SECONDS + 30)); until port_open 7447; do (( SECONDS < deadline )) || fail "router does not listen on 7447"; sleep 1; done

say "2 Zenoh to SOME/IP bridge at 172.31.42.2"
docker run -d --name "$BRIDGE" --network "$NETWORK" --ip 172.31.42.2 --cap-add NET_ADMIN \
  -e ZENOH_MODE=client -e ZENOH_CONNECT="tcp/$GATEWAY_IP:7447" "$BRIDGE_IMAGE" \
  bash -c 'ip route replace 224.0.0.1/32 dev eth0 && cd /opt/bridge/build && ./gateway' > "$P-bridge.log" 2>&1 || fail "bridge"

say "3 QNX guest with gatewayd, someipd and the cruise control (the image is built first; minutes after a new build)"
touch "$P-marker"
( NET=tap TAP="$TAP" HOLD_MIN="${HOLD_MIN:-2}" "$here/qemu.sh" hold > "$P-qemu.out" 2>&1; echo $? > "$P-qemu.status" ) &
QEMU_JOB=$!
deadline=$((SECONDS + 300)); LOG=
until LOG=$(find "$root/out/qnx-build" -maxdepth 1 -name 'qemu-x86_64-*.log' -newer "$P-marker" | head -1) && [[ -n "$LOG" ]]; do
  (( SECONDS < deadline )) && [[ ! -e "$P-qemu.status" ]] || fail "the guest did not start (see $P-qemu.out)"; sleep 1
done
until grep -a -q '^start_stack: launched' "$LOG"; do
  (( SECONDS < deadline )) && [[ ! -e "$P-qemu.status" ]] || fail "the three programs were not launched (see $LOG)"; sleep 0.2
done
SEEN=$(date +%s.%N)
SYSTEM=$(grep -a -m1 '^QNX ' "$LOG" | tr -d '\r'); [[ -n "$SYSTEM" ]] || fail "the guest did not say what system it is"
say "guest: $SYSTEM"

# The checksums of the three programs as the guest itself read them before it started them. The image
# tool rewrites program headers and drops what is not loaded, so they differ from the build output.
ON_TARGET=$(grep -a '^GUEST-SHA256 ' "$LOG" | tr -d '\r' | awk '{sub(/^\*/, "", $3); printf "%s%s sha256 %s", (n++ ? ", " : ""), $3, $2}')
[[ $(grep -a -c '^GUEST-SHA256 ' "$LOG") == 3 ]] || fail "the guest did not print the checksums of its three programs"
say "on the target: $ON_TARGET"
W="$work/bazel-bin"
AGE=$(echo "$(date +%s.%N) $SEEN" | awk '{printf "%.2f", $1 - $2 + 5}')
ON_TARGET="$ON_TARGET" RUN_ID="$RUN_ID" REVISION="$REVISION" PATCH_SHA="$PATCH_SHA" EXTRA_SHA="$EXTRA_SHA" TOOLCHAIN="$TOOLCHAIN" SYSTEM="$SYSTEM" WAIT="$WAIT" AGE="$AGE" \
ADAPTER_REVISION="$ADAPTER_REVISION" ROUTER_IMAGE="$ROUTER_IMAGE" \
ROUTER_ID="$(docker inspect -f '{{.Image}}' "$ROUTER")" BRIDGE_ID="$(docker inspect -f '{{.Image}}' "$BRIDGE")" \
IMAGE_SHA="$(sha256sum "$W/hackathon_qemu/officina_qnx_x86_64.ifs" | cut -d' ' -f1)" \
CC="$(sha256sum "$W/score/cruise_control/cruise_control_main" | cut -d' ' -f1)" \
GW="$(sha256sum "$W/external/score_someip_gateway+/score/gatewayd/gatewayd" | cut -d' ' -f1)" \
SD="$(sha256sum "$W/external/score_someip_gateway+/score/someipd/someipd" | cut -d' ' -f1)" \
QEMU="$(qemu-system-x86_64 --version | head -1)" KVM="$([ -w /dev/kvm ] && echo with KVM || echo without KVM)" \
CPU="$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | sed 's/^ *//')" python3 - > "$P-run-info.json" <<'INFO' || fail "run information"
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
    "target": {"os": "qnx", "os_version": e["SYSTEM"], "arch": "x86_64", "kind": "emulator",
               "machine": "%s %s, 2 processors, 1 GB, on a laptop, %s" % (e["QEMU"], e["KVM"], e["CPU"])},
    "notes": "Replayed by replay_capture.py at commit %s, launched with a wait of %s s when the component process "
             "(cruise_control_main) was about %s s old, by the laptop's clock and the 5 s that start_stack.sh sleeps "
             "after it starts the component: the time from the start of that process to time zero is "
             "started_before_zero_ns plus that age, within about one second. The configuration is what start_stack.sh "
             "sets; it was not read back from the running process. The binaries named in the header are those of the "
             "build output that the image was made from; QNX image sha256 %s. Read inside the guest before the "
             "programs were started, the files that ran are: %s (the image tool rewrites the headers of a program "
             "and leaves out what is not loaded). Router %s, image %s; bridge image %s. The guest reaches "
             "the bridge through a TAP device on the Docker network of the bridge."
             % (e["ADAPTER_REVISION"], e["WAIT"], e["AGE"], e["IMAGE_SHA"], e["ON_TARGET"], e["ROUTER_IMAGE"], e["ROUTER_ID"], e["BRIDGE_ID"]),
}, indent=1))
INFO
printf '{mode: "client", connect: {endpoints: ["tcp/127.0.0.1:7447"]}}\n' > "$P-zenoh.json5"
say "4 adapter, launched when the component process was about $AGE s old"
"$PY" "$root/adapter/replay_capture.py" "$RECORDING" "$CAPTURE" --run-info "$P-run-info.json" \
    --ready-wait-s "$WAIT" --component-started-at-launch --zenoh-config "$P-zenoh.json5" > "$P-adapter.log" 2>&1
replayed=$?
say "adapter: exit status $replayed (0 complete and valid)"
sed 's/^/    /' "$P-adapter.log" | tee -a "$P-steps.log"

# A replay that ends well and captured nothing is not a run of the component (it happened: a bridge
# that passed nothing on). The counts are those of the capture's end record.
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

say "5 waiting for the guest's own check that the three programs still run"
wait "$QEMU_JOB"; QEMU_JOB=
guest=$(cat "$P-qemu.status" 2>/dev/null || echo missing)
say "guest: exit status $guest (0: the three programs ran to the end); log $LOG"
cp "$LOG" "$P-guest.log"
rm -f "$P-marker"
stop_all
[[ "$replayed" == 0 && "$guest" == 0 ]] || exit 1
exit 0
