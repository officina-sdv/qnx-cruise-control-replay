#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# What is on the bus during a replay into QNX, read from the running processes.
# It runs one replay with replay_qnx.sh and, while the adapter runs, writes down:
#   - the adapter's command line and every socket it holds;
#   - who is connected to the Zenoh router;
#   - every key seen on the bus, with the number of values (observe_bus.py, subscribes to "**");
#   - the containers and the programs on this machine that could drive a vehicle.
# It judges nothing: read the list.
# Usage: QNX_FILES=<folder> route_check.sh <name> <recording> <run id>
set -uo pipefail
NAME=${1:?a name}; RECORDING=${2:?the input recording}; RUN_ID=${3:?the run identifier}
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
RUN=${RUN:-$root/out/replays}; PY=${PY:-$RUN/venv/bin/python}
P="$RUN/$NAME"; OUT="$P-route-check.txt"
[[ -e "$OUT" ]] && { echo "FAILED: $OUT is there already" >&2; exit 1; }
printf '{mode: "client", connect: {endpoints: ["tcp/127.0.0.1:7447"]}}\n' > "$P-observer.json5"
"$here/replay_qnx.sh" "$NAME" "$RECORDING" "$RUN_ID" > "$P-replay.out" 2>&1 &
REPLAY=$!
"$PY" "$root/adapter/observe_bus.py" "$P-bus-keys.json" --zenoh-config "$P-observer.json5" > "$P-observer.log" 2>&1 &
OBSERVER=$!
ADAPTER=
while kill -0 "$REPLAY" 2>/dev/null; do
  ADAPTER=$(pgrep -f "replay_capture.py $RECORDING" | head -1); [[ -n "$ADAPTER" ]] && break; sleep 0.5
done
if [[ -z "$ADAPTER" ]]; then
  echo "FAILED: the adapter never ran (see $P-replay.out)" >&2; kill "$OBSERVER" 2>/dev/null; exit 1
fi
sleep 20   # the wait before time zero is 15 s: read while samples are being published
{
  echo "# Read at $(date -u +%Y-%m-%dT%H:%M:%SZ), about 20 s after the adapter started, during run $RUN_ID"
  echo; echo "## Adapter process $ADAPTER: command line"
  tr '\0' ' ' < "/proc/$ADAPTER/cmdline"; echo
  echo; echo "## Adapter process $ADAPTER: every socket it holds (ss -tuxnp)"
  ss -H -tuxnp 2>/dev/null | grep "pid=$ADAPTER," || echo "(none)"
  echo; echo "## Zenoh router, port 7447: who is connected (ss -tnp)"
  ss -H -tnp 2>/dev/null | grep ":7447 " || echo "(none)"
  echo; echo "## Observer process $OBSERVER (observe_bus.py) holds one of those connections"
  echo; echo "## Containers running (docker ps)"
  docker ps --format '{{.Names}}  {{.Image}}  {{.Networks}}'
  echo; echo "## Containers on the SOME/IP network ${SOMEIP_NETWORK:-xverse-someip}"
  docker network inspect -f '{{range .Containers}}{{.Name}} {{.IPv4Address}}{{"\n"}}{{end}}' "${SOMEIP_NETWORK:-xverse-someip}"
  echo "## Programs on this machine whose command line names a simulator, a VCU, manual control or a vehicle client"
  pgrep -af -i 'carla|vcu|manual_control|vehicle_client|autoverse' | grep -v -e "pgrep" -e "route_check.sh" -e "replay-zenoh-router" || echo "(none)"
  echo; echo "## QEMU guests"
  pgrep -af 'qemu-system' | cut -c1-200
} > "$OUT" 2>&1
wait "$REPLAY"; STATUS=$?
kill -TERM "$OBSERVER" 2>/dev/null; wait "$OBSERVER" 2>/dev/null
{
  echo; echo "## Every key seen on the bus from before the adapter started until the replay ended (observe_bus.py)"
  cat "$P-bus-keys.json" 2>/dev/null || echo "(the observer wrote nothing; see $P-observer.log)"
  echo; echo "## Replay: exit status $STATUS"
} >> "$OUT"
echo "written $OUT"
exit $STATUS
