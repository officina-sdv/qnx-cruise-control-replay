#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# tests/run_e2e_android.sh — live E2E: SOME/IP vECU -> gateway -> Zenoh -> AAOS app.
#
# ADAS distance zone (uint8 0..3) is published by the bundled someip_test_service
# (acting as the vECU) over SOME/IP; the gateway converts uint8 -> string and
# publishes to Zenoh key "adas/adas_zone/distance"; the AAOS digital-cluster app
# (running in the emulator, Zenoh client of the host zenohd) receives "0".."3",
# parses toIntOrNull() + WarningLevel::fromRaw(0..3) and updates the ADAS screen.
#
# Topology (see docs/e2e-android-adas-distance.md for the full picture):
#   someip_test_service --SOME/IP SD (intra-container)--> gateway
#   gateway (Zenoh client) --tcp/host.docker.internal:7447--> host zenohd
#   host zenohd --Mac 127.0.0.1:7447 (10.0.2.2 alias)--> AAOS app (emulator)
#
# Prereqs on the Mac host:
#   - Docker Desktop running (for the gateway container; the Mac can't build/run
#     the bridge natively — Ubuntu only).
#   - `zenohd` on PATH (host router). Install from the Zenoh release if missing.
#   - Android SDK + an AAOS AVD; the app installed (docs/EMULATOR.md). If the
#     emulator isn't up, this script boots it (BOOT_EMULATOR=1, default).
#   - The bridge image built: docker build -t zenoh-someip-bridge -f docker/Dockerfile .
#
# Env knobs:
#   SDK            Android SDK path (default ~/Library/Android/sdk)
#   BOOT_EMULATOR  "1" boot the AVD if no device is attached (default), "0" skip
#   AVD            AVD name (default Automotive_1408p_landscape)
#   APP_PKG        app package (default com.example.digitalclusterapp)
#   APP_ACT        main activity (default .app.MainActivity)
#   IMAGE          bridge docker image (default zenoh-someip-bridge)
#   CONTAINER      bridge container name (default bridge-e2e)
#   WATCH_SECS     how long to tail the app log for zone updates (default 20)
set -u

SDK="${SDK:-$HOME/Library/Android/sdk}"
ADB="$SDK/platform-tools/adb"
EMU="$SDK/emulator/emulator"
AVD="${AVD:-Automotive_1408p_landscape}"
APP_PKG="${APP_PKG:-com.example.digitalclusterapp}"
APP_ACT="${APP_ACT:-.app.MainActivity}"
IMAGE="${IMAGE:-zenoh-someip-bridge}"
CONTAINER="${CONTAINER:-bridge-e2e}"
BOOT_EMULATOR="${BOOT_EMULATOR:-1}"
WATCH_SECS="${WATCH_SECS:-20}"

log() { echo "[e2e] $*"; }
fail() { echo "[e2e] FAIL: $*" >&2; exit 1; }

# --- 1. Host zenohd router (the meeting point) -----------------------------
if ! pgrep -f "zenohd" >/dev/null 2>&1; then
  log "starting host zenohd ..."
  mkdir -p ~/emulator-logs
  nohup zenohd > ~/emulator-logs/zenohd.log 2>&1 &
  sleep 2
fi
pgrep -f zenohd >/dev/null || fail "zenohd is not running (start it: zenohd)"
lsof -nP -iTCP:7447 -sTCP:LISTEN >/dev/null 2>&1 || fail "nothing listening on 7447 (zenohd)"
log "zenohd up on 7447"

# --- 2. Emulator + app ------------------------------------------------------
if [ "$("$ADB" devices | tail -n +2 | grep -c .)" -eq 0 ]; then
  if [ "$BOOT_EMULATOR" != "1" ]; then fail "no device attached and BOOT_EMULATOR=0"; fi
  log "booting AVD $AVD ..."
  mkdir -p ~/emulator-logs
  nohup "$EMU" -avd "$AVD" -no-snapshot-load -no-audio -gpu swiftshader_indirect \
      > ~/emulator-logs/automotive.log 2>&1 &
  "$ADB" wait-for-device
  until [ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do sleep 3; done
  log "emulator booted"
fi

# Make sure the app is installed and launched.
if ! "$ADB" shell pm list packages 2>/dev/null | grep -q "$APP_PKG"; then
  fail "app $APP_PKG not installed on the emulator; build+install it (docs/EMULATOR.md)"
fi
"$ADB" shell am force-stop "$APP_PKG"
"$ADB" shell am start -n "$APP_PKG/$APP_ACT"
sleep 4
"$ADB" logcat -c 2>/dev/null || true
log "app launched; waiting for Zenoh session ..."
# Give the app a moment to open its client session to tcp/10.0.2.2:7447 -> host zenohd.
"$ADB" logcat -s ZenohClusterBinder 2>/dev/null | grep -m1 "session established" &
SESS_PID=$!
sleep 6
kill "$SESS_PID" 2>/dev/null || true
log "app connected (check logcat if the screen did not update)"

# --- 3. Bridge container: gateway (Zenoh client) + someip_test_service -------
log "starting bridge container ($IMAGE) ..."
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" \
  -e ZENOH_MODE=client \
  -e ZENOH_CONNECT=tcp/host.docker.internal:7447 \
  -e VSOMEIP_CONFIGURATION=../config/vsomeip.gateway-local.json \
  "$IMAGE" \
  bash -c 'cd build && (./someip_test_service ../config/mapping.json >/tmp/svc.log 2>&1 &) && sleep 2 && ./gateway'
log "bridge container started; gateway connects to host zenohd via host.docker.internal:7447"

log "bridge log (first 15s) ..."
docker logs "$CONTAINER" 2>&1 | head -40

# --- 4. Watch the app receive the cycling ADAS zone -------------------------
log "tailing app log for ADAS distance zone updates (${WATCH_SECS}s) ..."
log "(expect: Received adas distance zone ... 0,1,2,3,0 ...)"
timeout "$WATCH_SECS" "$ADB" logcat -s ZenohClusterBinder 2>/dev/null \
  | grep -iE "adas distance zone|Received adas" | head -20 || true

echo
log "done. Inspect:"
log "  bridge:   docker logs $CONTAINER"
log "  service:  docker exec $CONTAINER cat /tmp/svc.log"
log "  app:      $ADB logcat -s ZenohClusterBinder | grep -i adas_zone"
log "stop:       docker rm -f $CONTAINER ; pkill -f zenohd ; $ADB emu kill"