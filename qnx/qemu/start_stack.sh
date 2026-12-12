#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Runs inside the QNX guest. Starts gatewayd, someipd and the cruise control, in that order,
# with the settings of the Linux reference run. Logs go to /tmp/*.log.
# Usage: start_stack.sh [SOME/IP address of this guest]
IP="${1:-172.31.42.3}"
O=/opt/officina
C=$O/config

# someipd starts service discovery only if a route with an explicit destination covers the
# multicast group through the interface that holds its unicast address.
ifconfig vtnet0 alias "$IP" netmask 255.255.255.0
route delete -net 224.0.0.0/4 > /dev/null 2>&1
route add -net 224.0.0.0/4 "$IP"

export LD_LIBRARY_PATH="$O/lib:/proc/boot:${LD_LIBRARY_PATH:-}"
export MW_LOG_CONFIG_FILE=$C/logging.json
export CRUISE_SIGNAL_BUDGET_MS="${CRUISE_SIGNAL_BUDGET_MS:-1000}"
export CRUISE_DEBOUNCE_FAILED_MS="${CRUISE_DEBOUNCE_FAILED_MS:-100}"
export CRUISE_DEBOUNCE_PASSED_MS="${CRUISE_DEBOUNCE_PASSED_MS:-150}"
export CRUISE_STARTUP_GRACE_MS="${CRUISE_STARTUP_GRACE_MS:-2000}"
sed "s/\"unicast\": *\"[0-9.]*\"/\"unicast\": \"$IP\"/" $C/vsomeip.json.in > /tmp/vsomeip.json
export VSOMEIP_CONFIGURATION=/tmp/vsomeip.json

cd $C || exit 1
if $O/gatewayd --help 2>&1 | grep -q -- '--gatewayd_config'; then
  $O/gatewayd --service_instance_manifest $C/mw_com_config.json --gatewayd_config $C/someip_config.bin > /tmp/gatewayd.log 2>&1 &
else
  $O/gatewayd --configuration $C/someip_config.bin --service_instance_manifest $C/mw_com_config.json > /tmp/gatewayd.log 2>&1 &
fi
sleep 5
if $O/someipd --help 2>&1 | grep -q -- '--service_instance_manifest'; then
  $O/someipd --configuration $C/someip_config.bin --service_instance_manifest $C/mw_com_config.json > /tmp/someipd.log 2>&1 &
else
  $O/someipd --configuration $C/someip_config.bin > /tmp/someipd.log 2>&1 &
fi
sleep 5
( $O/cruise_control_main --service_instance_manifest $C/mw_com_config.json > /tmp/cc.log 2>&1; echo "cruise_control_main ended with status $?" > /tmp/cc.exit ) &
sleep 5
echo "start_stack: launched gatewayd, someipd and cruise_control_main on $IP"
