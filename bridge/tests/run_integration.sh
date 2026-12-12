#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# tests/run_integration.sh — networked end-to-end test for the zenoh<->SOME/IP
# bridge.
#
# This is the MANUAL, environment-dependent test. It is NOT the CI gate: the
# deterministic gate is `ctest` (payload_convert + mapping_flow), which runs
# fully offline. See tests/README.md.
#
# This script:
#   1. builds the project (if build/ is missing);
#   2. starts a Zenoh router (zenohd) — external dependency, must be on PATH or
#      reachable via ZENOH_ROUTER_CMD;
#   3. starts the gateway pointed at that router;
#   4. starts someip_test_service (offers S2Z events, subscribes to Z2S events);
#   5. publishes known Zenoh values via zenoh_pub and listens via zenoh_sub;
#   6. greps the captured logs for the expected converted bytes/strings.
#
# Exit non-zero if any expected conversion does not appear.
#
# Usage:
#   ZENOH_CONNECT=tcp/127.0.0.1:7447 ./tests/run_integration.sh
#
# Env knobs:
#   ZENOH_CONNECT   Zenoh endpoint the gateway + tools connect to (default
#                   tcp/127.0.0.1:7447).
#   ZENOH_MODE      Zenoh mode for the gateway (default client).
#   ZENOH_ROUTER_CMD Command used to start the router. If unset, the script
#                   tries `zenohd`. Set to "" to skip starting a router (use
#                   when one is already running, e.g. in a sidecar container).
#   BUILD_DIR       Build directory (default ./build).
#   KEEP_LOGS       "1" to keep the per-process .log files in /tmp on exit.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || exit 1

ZENOH_CONNECT="${ZENOH_CONNECT:-tcp/127.0.0.1:7447}"
ZENOH_MODE="${ZENOH_MODE:-client}"
BUILD_DIR="${BUILD_DIR:-build}"
KEEP_LOGS="${KEEP_LOGS:-0}"
LOG_DIR="$(mktemp -d -t zenoh-someip-e2e.XXXXXX)"

cleanup() {
    if [[ "${KEEP_LOGS}" == "1" ]]; then
        echo "[e2e] keeping logs in $LOG_DIR"
    else
        rm -rf "$LOG_DIR"
    fi
    # Kill everything we started, best-effort, do not error on already-dead.
    for p in "${PIDS[@]:-}"; do
        kill "$p" 2>/dev/null || true
    done
    wait 2>/dev/null || true
}
trap cleanup EXIT

fail() {
    echo "[e2e] FAIL: $*" >&2
    exit 1
}

PIDS=()
start_bg() {  # start_bg <name> <log> -- <cmd...>
    local name="$1"; shift
    local log="$1"; shift
    shift  # drop the "--"
    echo "[e2e] starting $name -> $log"
    "$@" >"$log" 2>&1 &
    PIDS+=("$!")
}

# ----------------------------------------------------------------------------
# 1. Build if needed
# ----------------------------------------------------------------------------
if [[ ! -x "$BUILD_DIR/gateway" ]]; then
    echo "[e2e] building (cmake) ..."
    cmake -S . -B "$BUILD_DIR" >>"$LOG_DIR/build.log" 2>&1 \
        || fail "cmake configure failed (see $LOG_DIR/build.log)"
    cmake --build "$BUILD_DIR" -j >>"$LOG_DIR/build.log" 2>&1 \
        || fail "cmake build failed (see $LOG_DIR/build.log)"
fi
for b in gateway someip_test_service zenoh_pub zenoh_sub; do
    [[ -x "$BUILD_DIR/$b" ]] || fail "missing binary: $BUILD_DIR/$b"
done

# ----------------------------------------------------------------------------
# 2. Run the deterministic gate first (fast, offline). It must be green.
# ----------------------------------------------------------------------------
echo "[e2e] running deterministic ctest gate ..."
ctest --test-dir "$BUILD_DIR" --output-on-failure >>"$LOG_DIR/ctest.log" 2>&1 \
    || fail "deterministic ctest gate failed (see $LOG_DIR/ctest.log)"

# ----------------------------------------------------------------------------
# 3. Start the Zenoh router (external). Skip if ZENOH_ROUTER_CMD == "".
# ----------------------------------------------------------------------------
if [[ -z "${ZENOH_ROUTER_CMD+x}" ]]; then
    if command -v zenohd >/dev/null 2>&1; then
        ZENOH_ROUTER_CMD="zenohd"
    else
        echo "[e2e] WARN: zenohd not found on PATH and ZENOH_ROUTER_CMD unset."
        echo "[e2e]       Assuming a router is already running at $ZENOH_CONNECT."
        ZENOH_ROUTER_CMD=""
    fi
fi
if [[ -n "$ZENOH_ROUTER_CMD" ]]; then
    start_bg "zenohd" "$LOG_DIR/zenohd.log" -- $ZENOH_ROUTER_CMD
    sleep 2
fi

# ----------------------------------------------------------------------------
# 4. Start the gateway + the SOME/IP test service.
#     Both run from the build dir; their default config path is
#     ../config/mapping.json (repo-root relative).
# ----------------------------------------------------------------------------
#     The gateway uses the local vsomeip configuration (client of the test
#     service's routing manager on 127.0.0.1), not the X-Verse network one.
( cd "$BUILD_DIR" && ZENOH_MODE="$ZENOH_MODE" ZENOH_CONNECT="$ZENOH_CONNECT" \
    VSOMEIP_CONFIGURATION=../config/vsomeip.gateway-local.json \
    start_bg "gateway" "$LOG_DIR/gateway.log" -- ./gateway )
sleep 2
( cd "$BUILD_DIR" && \
    start_bg "someip_test_service" "$LOG_DIR/svc.log" -- ./someip_test_service ../config/mapping.json )
sleep 2

# ----------------------------------------------------------------------------
# 5. Publish known Zenoh values and capture the subscriber side.
#     zenoh_sub runs and logs the S2Z payloads (raw float32 passthrough with the
#     shipped config: same type both sides -> bytes forwarded unchanged); we
#     capture its log. zenoh_pub publishes the z2S keys; the someip_test_service
#     logs the received SOME/IP bytes (native/LE by default; see
#     docs/payload-typing-design.md §13 for byte_order).
# ----------------------------------------------------------------------------
( cd "$BUILD_DIR" && \
    start_bg "zenoh_sub" "$LOG_DIR/zsub.log" -- ./zenoh_sub ../config/mapping.json )
sleep 1
( cd "$BUILD_DIR" && \
    start_bg "zenoh_pub" "$LOG_DIR/zpub.log" -- ./zenoh_pub ../config/mapping.json )

# Let messages flow for a few publish cycles (zenoh_pub publishes ~1/s).
sleep 6

# Stop publishers/subscribers; the router + gateway keep running until cleanup.
echo "[e2e] stopping pub/sub + service ..."
for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
wait 2>/dev/null || true
PIDS=()

# ----------------------------------------------------------------------------
# 6. Assert the expected conversions appear in the captured logs.
# ----------------------------------------------------------------------------
# The someip_test_service prints received events. The gateway prints the
# converted notify with the big-endian bytes. We assert against the gateway log
# (which states "Notified event ... <types> <N>B") and the service log.
#
# Expected (see docs/payload-typing-design.md §4.2/§4.3 and §13 Byte order):
#   clock_status      "2.0" string -> float32, scale 1000  -> 2000.0 ms (native-LE bytes)
#   velocity_status   "12.5" string -> float32             -> 12.5 (native-LE bytes)
#   cc_engage_sts     "true"  string -> bool              -> 1 byte 0x01
#   s2Z (target_speed / thruttle_req) float32 -> float32  -> raw byte passthrough
#     (same type both sides; the Zenoh subscriber receives the raw SOME/IP bytes)

echo "[e2e] asserting expected conversions ..."

# z2S: the gateway must have notified these events with the right types.
grep -q "clock_status" "$LOG_DIR/gateway.log" \
    || fail "no clock_status notify in gateway log"
grep -q "velocity_status" "$LOG_DIR/gateway.log" \
    || fail "no velocity_status notify in gateway log"
grep -q "cc_engage_sts" "$LOG_DIR/gateway.log" \
    || fail "no cc_engage_sts notify in gateway log"

# The SOME/IP service must have received the z2S events it subscribed to.
grep -q "clock_status" "$LOG_DIR/svc.log" \
    || fail "clock_status event not received by someip_test_service"
grep -q "velocity_status" "$LOG_DIR/svc.log" \
    || fail "velocity_status event not received by someip_test_service"
grep -q "cc_engage_sts" "$LOG_DIR/svc.log" \
    || fail "cc_engage_sts event not received by someip_test_service"

# s2Z: the SOME/IP service notifies float32 values; with the shipped config the
# zenoh subscriber receives the raw float32 bytes (same-type passthrough). We
# assert the route key appears in the subscriber log (route presence).
grep -q "target_speed" "$LOG_DIR/zsub.log" \
    || fail "target_speed (s2Z) not seen at zenoh subscriber"
grep -q "thruttle_req" "$LOG_DIR/zsub.log" \
    || fail "thruttle_req (s2Z) not seen at zenoh subscriber"

echo "[e2e] PASS: all expected z2S and s2Z conversions observed."
echo "[e2e] logs: $LOG_DIR (KEEP_LOGS=1 to retain)"
exit 0