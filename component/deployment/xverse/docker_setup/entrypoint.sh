#!/bin/bash

# *******************************************************************************
# Copyright (c) 2025 Contributors to the Eclipse Foundation
#
# See the NOTICE file(s) distributed with this work for additional
# information regarding copyright ownership.
#
# This program and the accompanying materials are made available under the
# terms of the Apache License Version 2.0 which is available at
# https://www.apache.org/licenses/LICENSE-2.0
#
# SPDX-License-Identifier: Apache-2.0
# *******************************************************************************

set -Eeuo pipefail

rm -rf /tmp/mw_com_lola/

cd /home/source

# vsomeip (someipd) starts SOME/IP service discovery only when a route with an
# explicit destination covers the SD multicast group through the interface of
# its unicast address; the default route does not count. Add it in this
# container's own network namespace (the compose file grants NET_ADMIN).
VSOMEIP_SOURCE_CONFIG=/home/source/deployment/xverse/docker_setup/vsomeip.json
SD_MULTICAST="$(sed -n 's/.*"multicast": *"\([0-9.]*\)".*/\1/p' "$VSOMEIP_SOURCE_CONFIG")"
SD_UNICAST="$(sed -n 's/.*"unicast": *"\([0-9.]*\)".*/\1/p' "$VSOMEIP_SOURCE_CONFIG")"
SD_DEV="$(ip -o -4 addr show | awk -v ip="$SD_UNICAST" 'index($4, ip "/") == 1 {print $2; exit}')"
if [[ -z "$SD_DEV" ]]; then
  echo "ERROR: no interface has the vsomeip unicast address $SD_UNICAST (is the container on the SOME/IP network?)" >&2
  exit 1
fi
ip route replace "$SD_MULTICAST/32" dev "$SD_DEV"
echo "SOME/IP: unicast $SD_UNICAST on $SD_DEV, SD multicast route $SD_MULTICAST/32"

echo "Starting gatewayd, someipd, and cruise_control"

CONFIG_BIN="/home/source/bazel-bin/tests/integration/cruise_control_someip_config.bin"
GATEWAY_LAUNCHER="/home/source/tests/integration/run_gateway.sh"
GATEWAYD_BIN="/home/source/bazel-bin/tests/integration/gatewayd/gatewayd.exe"
SOMEIPD_BIN="/home/source/bazel-bin/tests/integration/someipd/someipd.exe"
CRUISE_CONTROL_BIN="/home/source/bazel-bin/score/cruise_control/cruise_control_main"
FAULT_STORAGE="/home/fault-storage"
MANIFEST="/home/source/score/cruise_control/config/mw_com_config.json"
VSOMEIP_CONFIGURATION_PATH=/home/source/deployment/xverse/docker_setup/vsomeip.json

# SDV_DIAG_APP selects the SOVD provider:
#   eclipse - cruise-control-diag (.local/cruise-gateway): the application's
#             SOVD server built on Eclipse inc_diagnostics (diag_api +
#             sovd_adapter + opensovd server), qualifies DTC CC.LostCommunication
#   legacy  - the standalone sdv-receiver-diagnostics binary (previous stack)
SDV_DIAG_APP="${SDV_DIAG_APP:-eclipse}"
if [[ "$SDV_DIAG_APP" == "eclipse" ]]; then
  SOVD_BIN="/home/source/.local/cruise-gateway/cruise-control-diag"
else
  SOVD_BIN="/home/diagnostics/debug/sdv-receiver-diagnostics"
fi

for required_file in \
  "$CONFIG_BIN" \
  "$GATEWAY_LAUNCHER" \
  "$GATEWAYD_BIN" \
  "$SOMEIPD_BIN" \
  "$CRUISE_CONTROL_BIN" \
  "$SOVD_BIN" \
  "$MANIFEST"; do
  if [[ ! -f "$required_file" ]]; then
    echo "ERROR: required file not found: $required_file" >&2
    exit 1
  fi
done

if [[ ! -x "$GATEWAY_LAUNCHER" ]]; then
  echo "ERROR: gateway launcher is not executable: $GATEWAY_LAUNCHER" >&2
  exit 1
fi

mkdir -p /tmp/score-xverse
cp -f "$CONFIG_BIN" /tmp/score-xverse/gatewayd_config.bin
cp -f "$MANIFEST" /tmp/score-xverse/gatewayd_mw_com_config.json
cp -f "$MANIFEST" /tmp/score-xverse/someipd_mw_com_config.json
cp -f "$VSOMEIP_CONFIGURATION_PATH" /tmp/score-xverse/vsomeip.json

export SCORE_GATEWAY_CONFIG=/tmp/score-xverse/gatewayd_config.bin
export SCORE_GATEWAY_MANIFEST=/tmp/score-xverse/gatewayd_mw_com_config.json
export SCORE_SOMEIP_MANIFEST=/tmp/score-xverse/someipd_mw_com_config.json
export SCORE_GATEWAYD_BIN="$GATEWAYD_BIN"
export SCORE_SOMEIPD_BIN="$SOMEIPD_BIN"
export VSOMEIP_CONFIGURATION=/tmp/score-xverse/vsomeip.json

export SCORE_DIAGNOSTIC_SOCKET=/tmp/score-xverse/diagnostics.sock

# Speed-signal contract, declared once and consumed by both sides:
#   cruise_control  - cancels cruise when no speed sample was accepted for
#                     BUDGET + DEBOUNCE_FAILED (functional reaction)
#   cruise-control-diag - qualifies DTC CC.LostCommunication with the same values
export CRUISE_SIGNAL_BUDGET_MS="${CRUISE_SIGNAL_BUDGET_MS:-1000}"
export CRUISE_DEBOUNCE_FAILED_MS="${CRUISE_DEBOUNCE_FAILED_MS:-100}"
export SCORE_BUILD_IDENTITY="sha256:$(sha256sum "$CRUISE_CONTROL_BIN" | cut -d' ' -f1)"
rm -f "$SCORE_DIAGNOSTIC_SOCKET"   # never bind over a stale socket

if [[ "$SDV_DIAG_APP" == "eclipse" ]]; then
  # The diagnostics server binds $SCORE_DIAGNOSTIC_SOCKET itself and derives its
  # base URI from the listen address; the signal contract comes from the env.
  export SCORE_GATEWAY_ADDRESS="${SDV_DIAGNOSTIC_LISTEN:-0.0.0.0:7691}"
  export CRUISE_STARTUP_GRACE_MS="${CRUISE_STARTUP_GRACE_MS:-2000}"
  export CRUISE_DEBOUNCE_PASSED_MS="${CRUISE_DEBOUNCE_PASSED_MS:-150}"
  "$SOVD_BIN" &
  PROVIDER_PID=$!
  echo "Started cruise-control-diag (PID: $PROVIDER_PID)"
else
  "$SOVD_BIN" --socket "$SCORE_DIAGNOSTIC_SOCKET" \
    --listen "${SDV_DIAGNOSTIC_LISTEN:-0.0.0.0:7691}" \
    --base-uri "${SDV_DIAGNOSTIC_BASE_URI:-http://127.0.0.1:7691/sovd}" \
    --fault-storage "$FAULT_STORAGE" &
  PROVIDER_PID=$!
  echo "Started receiver diagnostics (PID: $PROVIDER_PID)"
fi

for attempt in {1..5}; do
  if [[ -S "$SCORE_DIAGNOSTIC_SOCKET" ]]; then
    break
  fi
  if ! kill -0 "$PROVIDER_PID" 2>/dev/null; then
    echo "ERROR: receiver diagnostics exited during startup" >&2
    exit 1
  fi
  sleep 1
done
if [[ ! -S "$SCORE_DIAGNOSTIC_SOCKET" ]]; then
  echo "ERROR: diagnostics socket never appeared: $SCORE_DIAGNOSTIC_SOCKET" >&2
  exit 1
fi

"$GATEWAY_LAUNCHER" gatewayd &
GATEWAYD_PID=$!
echo "Started gatewayd (PID: $GATEWAYD_PID)"

for attempt in {1..5}; do
  if ! kill -0 "$GATEWAYD_PID" 2>/dev/null; then
    echo "ERROR: gatewayd exited during startup" >&2
    exit 1
  fi
  sleep 1
done

"$GATEWAY_LAUNCHER" someipd &
SOMEIPD_PID=$!
echo "Started someipd (PID: $SOMEIPD_PID)"

for attempt in {1..5}; do
  if ! kill -0 "$SOMEIPD_PID" 2>/dev/null; then
    echo "ERROR: someipd exited during startup" >&2
    exit 1
  fi
  sleep 1
done

export MW_LOG_CONFIG_FILE=/home/source/score/cruise_control/config/logging.json
"$CRUISE_CONTROL_BIN" --service_instance_manifest "$MANIFEST" &
CRUISE_CONTROL_PID=$!
echo "Started cruise_control (PID: $CRUISE_CONTROL_PID)"

cleanup() {
  trap - EXIT INT TERM
  for pid in "$CRUISE_CONTROL_PID" "$SOMEIPD_PID" "$GATEWAYD_PID" "$PROVIDER_PID"; do
    kill -TERM "$pid" 2>/dev/null || true
  done
  wait "$CRUISE_CONTROL_PID" "$SOMEIPD_PID" "$GATEWAYD_PID" "$PROVIDER_PID" 2>/dev/null || true
}

trap cleanup EXIT
trap 'exit 0' INT TERM

echo "X-Verse container services are running"
wait -n "$GATEWAYD_PID" "$SOMEIPD_PID" "$CRUISE_CONTROL_PID" "$PROVIDER_PID"
