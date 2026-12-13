#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Runs ON the Raspberry Pi 5 (QNX 8.0 Quick Start Target Image). "start" and "stop" need ROOT:
# someipd and the cruise control register a path under /mw_com/message_passing (resmgr_attach),
# which QNX refuses to a normal user ("Operation not permitted", seen 2026-12-12: someipd ended
# with "Failed to start IPC server", cruise_control_main aborted with status 134). "status" needs no root.
# Board variant of qnx/qemu/start_stack.sh: starts gatewayd, someipd and the cruise control, in
# that order, with the settings of the Linux reference run. Logs go to $O/run/*.log.
# Usage: start_stack_pi.sh [start [SOME/IP address of this board] | stop | status | new-disk]
# Over ssh, send the output of "start" to a file or to /dev/null (start > start.log 2>&1 < /dev/null):
# read through a pipe, the ssh command did not return while the programs ran (seen 2026-12-12).
# Differences from the QEMU guest:
#   - the files are in the folder of this script ($O), not /opt/officina; libraries in $O/lib, the
#     system ones (libc++, libsocket, ...) come from the image's own /proc/boot and /system/lib;
#   - the board already holds its address on cgem0 (DHCP), so no "ifconfig alias";
#   - the RAM disk for /tmp_discovery is made here, not by the image's start-up (see below);
#   - the explicit multicast route is added (as root) like in the guest; whether the board's
#     default route alone would do was not tested.
O="${OFFICINA_DIR:-$(cd "$(dirname "$0")" && pwd)}"
C=$O/config
R=$O/run
IF="${SOMEIP_IF:-cgem0}"
names="gatewayd someipd cruise_control_main"

# pidin shows only the name of a program, and at most 18 characters of it.
running() { pidin -F "%a %N" | grep -E " (gatewayd|someipd|c?ruise_control_main)[[:space:]]*$"; }

# Takes the RAM disk of /tmp_discovery away: unmounts it and ends its driver. 0 when none is left.
remove_disk() {
  mount | grep -q " on /tmp_discovery " && umount /tmp_discovery
  slay -f devb-ram > /dev/null 2>&1
  i=0; while [ -e /dev/ram0 ] && [ $i -lt 10 ]; do sleep 1; i=$((i+1)); done
  ! mount | grep -q " on /tmp_discovery " && [ ! -e /dev/ram0 ]
}

case "${1:-start}" in
  stop)
    for n in cruise_control_main someipd gatewayd; do slay -f -s TERM "$n" > /dev/null 2>&1; done
    sleep 2
    for n in $names; do slay -f -s KILL "$n" > /dev/null 2>&1; done
    if running; then echo "start_stack_pi: STILL RUNNING"; exit 1; fi
    echo "start_stack_pi: stopped"; exit 0 ;;
  status)
    running; rc=0
    for p in gatewayd someipd ruise_control_main; do pidin -F "%N" | grep -q "$p" || { echo "NOT RUNNING: $p"; rc=1; }; done
    [ -f "$R/cc.exit" ] && { cat "$R/cc.exit"; rc=1; }
    exit $rc ;;
  new-disk)
    # Only removes the RAM disk; "start" does the same and then makes a new one. Needs root.
    if running > /dev/null; then echo "start_stack_pi: running; run '$0 stop' first" >&2; exit 1; fi
    remove_disk || { echo "start_stack_pi: the RAM disk is still there"; exit 1; }
    echo "start_stack_pi: RAM disk removed; the next start makes a new one"; exit 0 ;;
  start) [ "$(id -u)" = 0 ] || echo "start_stack_pi: WARNING: not root; someipd and cruise_control_main will end with 'Operation not permitted'" >&2 ;;
  *) echo "usage: start_stack_pi.sh [start [address] | stop | status | new-disk]" >&2; exit 2 ;;
esac

IP="${2:-$(ifconfig "$IF" | sed -n 's/^[[:space:]]*inet \([0-9.]*\) .*/\1/p' | head -1)}"
[ -n "$IP" ] || { echo "start_stack_pi: no IPv4 address on $IF" >&2; exit 1; }
if running > /dev/null; then echo "start_stack_pi: already running; run '$0 stop' first" >&2; exit 1; fi
mkdir -p "$R" && rm -f "$R"/*.log "$R/cc.exit" "$R/vsomeip.json"

# someipd starts service discovery only if a route covers the multicast group through the
# interface that holds its unicast address. In the QEMU guest an explicit route was needed.
if [ "$(id -u)" = 0 ]; then
  route delete -net 224.0.0.0/4 > /dev/null 2>&1
  route add -net 224.0.0.0/4 "$IP"
fi
echo "start_stack_pi: multicast route: $(route -n get 224.0.0.1 2>&1 | grep -E 'destination|interface' | tr -s ' \n' ' ')"

# The middleware keeps its service discovery flag files and its restart markers under /tmp_discovery
# (a fixed path in its QNX build) and watches them with inotify. Two things were missing on the board
# (seen 2026-12-12):
#   1. the folder: the board's root is a read-only image, "mkdir /tmp_discovery" answers "Function not
#      implemented", and no program could create a skeleton ("Could not create partial restart directory");
#   2. the watch: a folder on /data does not do, because the image starts the SD card driver before
#      fsevmgr, so that file system sends no events ("Could not add watch ...: Function not implemented").
# So, like the QEMU guest, a small RAM disk is started now (after fsevmgr) and mounted there. devb-ram
# and mkqnx6fs are not in the board's image: they are copied from the QNX SDP into $O/bin (never
# committed). Nothing of the stack runs here.
# EVERY start makes a NEW RAM disk, as the QEMU guest gets one at every boot. Seen 2026-12-13: a RAM
# disk that had served about thirty starts still took a watch and sent no event any more; gatewayd
# then never found the component's service and no output left the board, without any error. A new RAM
# disk cured it; why the events stopped was not found.
if [ "$(id -u)" = 0 ]; then
  remove_disk || echo "start_stack_pi: WARNING: the RAM disk of the start before could not be removed" >&2
fi
if [ "$(id -u)" = 0 ] && ! mount | grep -q " on /tmp_discovery "; then
  [ -L /tmp_discovery ] && rm /tmp_discovery
  if [ ! -e /dev/ram0 ]; then
    "$O/bin/devb-ram" ram capacity=1 blk ramdisk=10m,cache=512k,vnode=256 > /dev/null 2>&1 < /dev/null
    waitfor /dev/ram0 10
  fi
  "$O/bin/mkqnx6fs" -q -b 512 -i 4096 /dev/ram0 && mount -t qnx6 /dev/ram0 /tmp_discovery && chmod 777 /tmp_discovery &&
    echo "start_stack_pi: new RAM disk on /tmp_discovery"
fi
if mount | grep -q " on /tmp_discovery "; then
  [ "$(id -u)" = 0 ] && rm -rf /tmp_discovery/mw_com_lola
else
  echo "start_stack_pi: WARNING: no RAM disk on /tmp_discovery; no program will be able to offer or find a service" >&2
fi

export LD_LIBRARY_PATH="$O/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MW_LOG_CONFIG_FILE=$C/logging.json
export CRUISE_SIGNAL_BUDGET_MS="${CRUISE_SIGNAL_BUDGET_MS:-1000}"
export CRUISE_DEBOUNCE_FAILED_MS="${CRUISE_DEBOUNCE_FAILED_MS:-100}"
export CRUISE_DEBOUNCE_PASSED_MS="${CRUISE_DEBOUNCE_PASSED_MS:-150}"
export CRUISE_STARTUP_GRACE_MS="${CRUISE_STARTUP_GRACE_MS:-2000}"
sed "s/\"unicast\": *\"[0-9.]*\"/\"unicast\": \"$IP\"/" "$C/vsomeip.json.in" > "$R/vsomeip.json"
export VSOMEIP_CONFIGURATION=$R/vsomeip.json

cd "$C" || exit 1
# nohup and no terminal: the programs must outlive the ssh session that starts them.
if "$O/gatewayd" --help 2>&1 | grep -q -- '--gatewayd_config'; then
  nohup "$O/gatewayd" --service_instance_manifest "$C/mw_com_config.json" --gatewayd_config "$C/someip_config.bin" > "$R/gatewayd.log" 2>&1 < /dev/null &
else
  nohup "$O/gatewayd" --configuration "$C/someip_config.bin" --service_instance_manifest "$C/mw_com_config.json" > "$R/gatewayd.log" 2>&1 < /dev/null &
fi
sleep 5
if "$O/someipd" --help 2>&1 | grep -q -- '--service_instance_manifest'; then
  nohup "$O/someipd" --configuration "$C/someip_config.bin" --service_instance_manifest "$C/mw_com_config.json" > "$R/someipd.log" 2>&1 < /dev/null &
else
  nohup "$O/someipd" --configuration "$C/someip_config.bin" > "$R/someipd.log" 2>&1 < /dev/null &
fi
sleep 5
( nohup "$O/cruise_control_main" --service_instance_manifest "$C/mw_com_config.json" > "$R/cc.log" 2>&1 < /dev/null; echo "cruise_control_main ended with status $?" > "$R/cc.exit" ) > /dev/null 2>&1 < /dev/null &
sleep 5
echo "start_stack: launched gatewayd, someipd and cruise_control_main on $IP"
