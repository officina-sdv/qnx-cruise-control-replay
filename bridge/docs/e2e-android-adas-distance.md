# E2E — ADAS distance zone: SOME/IP vECU → gateway → Zenoh → AAOS Android cluster

This is the end-to-end runbook and architecture for one signal: the **ADAS distance
zone** (`adas/adas_zone/distance`, an integer 0..3) flowing from a SOME/IP vECU,
through the gateway, over Zenoh, into the AAOS digital-cluster app running in the
Android emulator, and onto the cluster screen.

It is the concrete, runnable instance of the topology in
`docs/how-to-run-using-docker.md` and `docs/operations-guide.md`, specialised to
the **Mac + AAOS emulator** dev setup (which has two hard constraints the deploy
guide assumes away: the Mac cannot build/run the gateway, and the emulator sits
behind a NAT).

> **TL;DR of the data path:** the vECU notifies a 1-byte `uint8` zone (0..3) over
> SOME/IP → the gateway decodes `uint8` and re-encodes to an ASCII `string`
> (`"0".."3"`) → it publishes that string to Zenoh key `adas/adas_zone/distance`
> → a host `zenohd` router forwards it to the AAOS app (a Zenoh client) → the
> app does `payload.toIntOrNull()` + `WarningLevel::fromRaw(0..3)` → the Compose
> ADAS zone UI updates. The gateway does **type conversion only**; the
> metres→0..3 threshold step is the vECU's job (same as the app's own Python
> simulator).

---

## 1. Why these types (the one decision that matters)

The Android app's production Zenoh path is `ZenohClusterBinder`
(`app/.../core/data/zenoh/ZenohClusterBinder.kt`). For the distance topic it does:

```kotlin
// subscriber callback
val payload = sample.payload.toString()           // payload -> ASCII string
val message = "$ADAS_DISTANCE_ZONE_TOPIC:$payload"   // "adas/adas_zone/distance:<p>"
...
// processBatchByTopic
val zoneValue = payload.trim().toIntOrNull()     // PURE INTEGER parse
val warningLevel = zoneValue?.let(WarningLevel::fromRaw)   // 0..3 only
```

Two facts follow and fix every type choice:

1. **The app expects an ASCII integer `"0".."3"`.** `toIntOrNull()` is a *pure*
   integer parse — `"12.5"` returns `null`, the app logs
   `Invalid ADAS distance zone value` and the screen does **not** update. So the
   Zenoh payload must be an integer string, not a float string and not raw bytes.
2. **The bridge converts types, it does not classify.** The configurable engine
   does `src_type → dst_type` only (e.g. `uint8 → string`, `float32 → string`).
   It has no metres→zone threshold logic. So the vECU must publish the **zone**
   (0..3), already classified — exactly what the app's own
   `adas_fusion_simulator.py --mode distance` does (it computes metres, applies
   the 30/15/5 m Fusion thresholds, and publishes the 0..3 zone).

**Therefore** the route is:

| Side | Type | Value | Why |
|---|---|---|---|
| SOME/IP (vECU → gateway) | `uint8` | 0..3 as 1 byte | Smallest width that holds a 0..3 zone; the vECU owns the metres→zone threshold. |
| Zenoh (gateway → app) | `string` | `"0".."3"` (1 ASCII byte) | The app does `toString()` then `toIntOrNull()`. |
| `byte_order` | `native` | — | Irrelevant for a 1-byte value (no byte ordering applies). |

`std::to_chars` of a `uint8` value `3` yields the 1-byte string `"3"`, which is
exactly what the app parses. The same path works for `0/1/2`.

> If a real vECU only ever has **metres**, the metres→0..3 step must live in the
> vECU (or a future bridge feature) — the configurable converter cannot do it,
> and the app (which we do not modify) cannot parse a float string.

---

## 2. The actors

```mermaid
flowchart LR
    VECU["vECU<br/>someip_test_service<br/>offers svc 3000.1<br/>notifies event 30602<br/>payload: 1-byte uint8 zone 0..3"]
    GW["Gateway<br/>in Docker<br/>Zenoh client<br/>S2Z: uint8 to string"]
    ROUTER["host zenohd<br/>Mac, tcp 0.0.0.0:7447<br/>the meeting point"]
    EMU["AAOS emulator<br/>QEMU NAT 10.0.2.0/24"]
    APP["digital-cluster app<br/>ZenohClusterBinder client<br/>subs adas/adas_zone/distance"]
    SCREEN["Cluster screen<br/>ADAS zone lanes<br/>rangeADAS 0..3"]

    VECU -->|"SOME/IP SD multicast<br/>224.0.0.1:30490<br/>then event 30602"| GW
    GW -->|"Zenoh client TCP<br/>host.docker.internal:7447"| ROUTER
    ROUTER -->|"Mac 127.0.0.1:7447<br/>reached by emulator as 10.0.2.2"| EMU
    EMU --> APP
    APP --> SCREEN
```

1. **vECU** — the bundled `tools/someip_test_service` (built into the bridge
   image), acting as the AUTOSAR Fusion ECU. It offers SOME/IP service
   `3000.1` and, for the distance route (`event 30602`), notifies a **1-byte
   `uint8`** zone cycling `0→1→2→3→0` every 2 s. (For the legacy `float32` s2z
   routes `30600/30601` it keeps emitting its `prefix:counter` string — gated on
   `SignalType::U8`, so existing behaviour is untouched.)
2. **Gateway** — the bridge process, running **in Docker** (`zenoh-someip-bridge`
   image, linux/amd64 via Docker Desktop on the Mac). The Mac cannot build/run it
   natively (Ubuntu only; Apple libc++ lacks float `from_chars`). It runs as a
   Zenoh **client** of the host `zenohd`, subscribes to SOME/IP s2z service
   `3000.1` event `30602`, and on each notification converts `uint8 → string` and
   publishes to Zenoh `adas/adas_zone/distance`.
3. **`zenohd`** — the Zenoh router, running **natively on the Mac host** (already
   installed, v1.9.0). It listens on `tcp/[::]:7447` (dual-stack, covers the Mac
   `127.0.0.1`). It is the *only* meeting point both the gateway (in Docker) and
   the emulator app (behind NAT) can reach — this is the app's own ADR
   (`docs/ARCH-zentoh-router-emulator.md`) topology, with the bridge-in-Docker
   replacing the Python simulator as the "second client".
4. **AAOS emulator** — QEMU virtual device `Automotive_1408p_landscape`, on a
   NATed `10.0.2.0/24` network. The guest's `10.0.2.2` is the magic alias to the
   **host's `127.0.0.1`** — the only host address that survives the NAT.
5. **App** — `com.example.digitalclusterapp`, already built in emulator
   `client` mode connecting to `tcp/10.0.2.2:7447`. Its `ZenohClusterBinder`
   subscribes to `adas/adas_zone/distance` (and the other cluster topics).
6. **Screen** — the Compose cluster UI; `ClusterState.rangeADAS` (a
   `WarningLevel` 0..3) drives the ADAS zone lanes.

---

## 3. The networking — why each hop is the way it is

### 3.1 SOME/IP (vECU ↔ gateway) — intra-container, no `--network host`

SOME/IP service discovery (SD) uses UDP multicast `224.0.0.1:30490`. Docker's
default bridge NAT does **not** forward multicast between containers, and
`--network host` on the Mac is the Docker Desktop *VM*'s host, not the real
machine — so the deploy-guide's `--network host` trick does not apply on the Mac.

The fix: run the **vECU and the gateway in the same container**. Two vsomeip apps
in one network namespace are effectively two processes on one host — SD multicast
loops back to both via `IP_MULTICAST_LOOP`, so they discover each other without
any host networking. The gateway subscribes to s2z service `3000.1`; the vECU
offers it; events flow. No `--network host`, no port publishing for SOME/IP.

### 3.2 Zenoh (gateway ↔ router ↔ app) — the router is the meeting point

Zenoh uses plain TCP (no multicast), so it crosses Docker's NAT and QEMU's NAT
fine, **provided both sides connect out to the same router**:

- **Gateway → router:** the gateway is a Zenoh client with
  `ZENOH_CONNECT=tcp/host.docker.internal:7447`. On Docker Desktop for Mac,
  `host.docker.internal` resolves to the Mac host, so the container reaches the
  host `zenohd` listening on `127.0.0.1:7447` / `[::]:7447`.
- **App → router:** the app is a Zenoh client to `tcp/10.0.2.2:7447`, which QEMU
  maps to the host's `127.0.0.1:7447` — the same `zenohd`. (This is the app's
  documented emulator path; no app change needed.)

The router holds the routing tables: the gateway publishes
`adas/adas_zone/distance`, the app subscribes to it, the router matches them.

### 3.3 What does NOT cross the NATs

- The host cannot dial *into* the emulator (`10.0.2.15`) — symmetric NAT. We never
  need to: the app connects *out* to `10.0.2.2`.
- The emulator cannot do Zenoh `peer`/UDP multicast discovery — QEMU user-mode
  networking does not forward multicast. That is why the app is forced to
  `client` mode in the emulator (see the app ADR §3). On real hardware it
  reverts to `peer`/`udp/0.0.0.0:7447` and no router is needed.

---

## 4. End-to-end data path (one zone value, e.g. zone = 2)

```
vECU                  gateway (Docker)               zenohd (Mac)            AAOS app (emulator)        screen
notify event 30602     S2Z handler                    router                  ZenohClusterBinder         Compose
  payload = [0x02]      decode uint8 = 2                                       subs adas/adas_zone/...
                        encode string = "2"           put key=adas_zone/...    callback: payload="2"
                        Zenoh put "2" ──────────────►  route to subscriber ───► "adas/adas_zone/distance:2"
                                                                                toIntOrNull() = 2
                                                                                WarningLevel::fromRaw(2)
                                                                                ClusterState.rangeADAS = LEVEL_2 ──► ADAS zone lanes update
```

Step by step:

1. `someip_test_service` notifies event `30602` with a 1-byte payload `0x02`
   (zone 2). (Service `3000.1`, unreliable event, eventgroup 1.)
2. The gateway's S2Z message handler (`src/someip_bridge.cpp`) receives the 1 byte,
   builds an `S2ZMessage{someip_type=uint8, zenoh_type=string, byte_order=native,
   payload=[0x02], zenoh_key="adas/adas_zone/distance"}` and enqueues it on the
   lock-free queue. (The SOME/IP side forwards **raw bytes**; it does not convert.)
3. The router thread dispatches by message type → `zenoh_bridge->publish(...)`.
4. `zenoh_bridge.cpp::publish` calls `convert_payload(src=[0x02], someip_type=uint8,
   zenoh_type=string, scale=1, byte_order=native)`:
   - `decode`: 1 byte → `DecodedValue{UInt, 2}`.
   - `encode`: `uint8 2` → ASCII `"2"` into the thread-local scratch (no heap alloc).
5. `zenoh_bridge` does `session.put("adas/adas_zone/distance", "2")` to `zenohd`.
6. `zenohd` matches the app's subscription and forwards `"2"` over the app's
   client TCP connection (`10.0.2.2:7447` → host `127.0.0.1:7447` → router).
7. The app's `subscribeToAdasDistanceZone` callback runs: `payload.toString()` →
   `"2"`; enqueues `"adas/adas_zone/distance:2"`.
8. `processBatchByTopic` → `ADAS_DISTANCE_ZONE_TOPIC` case:
   `zoneValue = "2".trim().toIntOrNull() = 2`; `warningLevel = WarningLevel::fromRaw(2)`;
   `next = next.copy(rangeADAS = warningLevel)`.
9. `ClusterState` flows to the Compose UI; the ADAS zone lanes reflect level 2.

As the vECU cycles `0→1→2→3→0` every 2 s, the screen's ADAS zone lanes fill/clear
accordingly. Watch with:
```bash
adb logcat -s ZenohClusterBinder | grep -i "adas distance zone"
# expect: Received adas distance zone: ... 0, 1, 2, 3, 0, ...
```

---

## 5. The mapping route (config)

Added to `config/mapping.json` → `someip_to_zenoh`:
```json
{
  "service_id": 3000, "instance_id": 1, "event_group": 1, "event_id": 30602,
  "zenoh_key": "adas/adas_zone/distance",
  "someip_type": "uint8",
  "zenoh_type": "string",
  "byte_order": "native",
  "_note": "ADAS distance zone 0..3 ... vECU publishes uint8 zone; bridge converts uint8 -> string ..."
}
```
The S2Z subscription path is fully config-driven (`someip_bridge.cpp::start` loops
`mapping_.s2z` and registers/requests each route), so adding event `30602` needs no
code change — only the notifier had to learn to emit a 1-byte `uint8` for `U8`
routes (`tools/someip_test_service.cpp`), gated on `SignalType::U8` so the legacy
`float32` string routes are untouched.

---

## 6. How to run it

One script does it: `tests/run_e2e_android.sh`. It
1. starts the host `zenohd` (if not running) and verifies `7447`;
2. boots the AAOS AVD (if no device is attached) and launches the app;
3. starts the bridge container (gateway client + `someip_test_service`), pointed
   at `host.docker.internal:7447`;
4. tails `adb logcat` for `Received adas distance zone` (expect 0,1,2,3,0…).

```bash
# from the repo root, on the Mac:
docker build -t zenoh-someip-bridge -f docker/Dockerfile .   # once
./tests/run_e2e_android.sh
```

Env knobs: `SDK`, `AVD`, `APP_PKG`, `IMAGE`, `CONTAINER`, `WATCH_SECS`,
`BOOT_EMULATOR` (set `0` if the emulator is already up).

Stop everything:
```bash
docker rm -f bridge-e2e
pkill -f zenohd
adb emu kill
```

---

## 7. What is verified vs not

- **Verified (deterministic, offline):** the engine converts `uint8 → string`
  (`0x03 → "3"`) and the mapping loads with `someip_type=uint8,
  zenoh_type=string, byte_order=native` — both in the `ctest` gate (213 + 60
  checks, green). This is the CI gate and does not need the emulator.
- **Verified live (this E2E, Mac + AAOS emulator):** bytes leave the vECU as a
  1-byte `uint8`; the gateway logs `Received event 0x778a (30602) with 1 bytes ...
  uint8 -> string` and `Forwarding SOME/IP -> Zenoh adas/adas_zone/distance`;
  `zenohd` routes them; and the app logcat shows the zone cycling and the state
  updating, e.g. `Received adas distance zone: 3` → `Updated ADAS distance zone
  to LEVEL_3 (3)` with `rangeADAS: LEVEL_2 -> LEVEL_3`, then `0 -> NONE`, `1 ->
  LEVEL_1`, … The `currentCentralScreen=ADAS_ZONE` lanes update live. (See §8
  for the two environment gotchas that had to be solved to get here.)
- **Not changed:** the Android app source (`ZenohClusterBinder` is already in
  emulator `client` mode per its own ADR). The bridge's external behaviour for
  the existing routes is unchanged (the notifier's `U8` branch is additive).

---

## 8. Troubleshooting & diagnostics — the two emulator gotchas we hit

The bridge side worked first try (ctest green, gateway `uint8 -> string`
converting and publishing). The two failures were both **emulator environment**,
not bridge logic. This section records exactly what we hit, the symptoms, the
logs to grep, and how to check the network — so the next run is fast.

### 8.1 Gotcha A — boot "loop" that was really a slow/hung boot animation

**Symptom:** the emulator window opened, `adb` attached (`emulator-5554 device`),
but `sys.boot_completed` stayed empty for 10+ minutes and the boot animation
never cleared (looked like a boot loop).

**Root cause:** the AVD was launched with `-gpu swiftshader_indirect` (software
rendering). The AAOS car launcher is GPU-heavy, so under software GL the boot
animation crawls and effectively hangs — `init.svc.bootanim` stays `running` long
past `boot_completed`, and on a cold first boot `boot_completed` itself is late.

**Check (was the boot anim stuck?):**
```bash
adb shell getprop sys.boot_completed     # want "1"
adb shell getprop init.svc.bootanim       # "running" long after boot = stuck on anim
```

**Fix:** launch with the host GPU and no boot animation (the app's own ADR uses
`-no-boot-anim` with the default/host GPU):
```bash
$SDK/emulator/emulator -avd Automotive_1408p_landscape \
  -no-snapshot-load -no-boot-anim -no-audio -gpu host
```
After this, boot completed in ~30 s and `init.svc.bootanim` went `stopped`.

### 8.2 Gotcha B — emulator `eth0` down / `10.0.2.2` unreachable (the real one)

**Symptom:** the app launched the instant `sys.boot_completed=1` and immediately
logged, with no retry:
```
E ZenohClusterBinder: Error initializing Zenoh session
  io.zenoh.exceptions.ZError: Unable to connect to any of [tcp/10.0.2.2:7447]
E ZenohPublisherService: Unable to connect to any of [tcp/10.0.2.2:7447]
```
The host `zenohd` was up and listening on `*:7447` (verified with `lsof`), and the
bridge was publishing to it — so this was **not** a router problem.

**Root cause:** two compounding things.
1. The emulator's `eth0` (the QEMU user-mode NIC, MAC `52:54:00:12:34:56`) came
   up **DOWN** and never ran DHCP, so it had no IP and no routes:
   ```
   15: eth0: <BROADCAST,MULTICAST> ... state DOWN group default
   $ adb shell ip route        # (empty)
   $ adb shell ping -c1 10.0.2.2   # connect: Network is unreachable
   ```
   `boot_completed=1` fires *before* the network stack is ready (the app's ADR
   calls this the "boot-race gotcha"). The binder's session open is one-shot and
   does not retry, so it failed once and gave up — no subscribers were declared,
   so nothing reached the screen even though the bridge kept publishing.
2. On one cold boot (`-no-snapshot`) the network never auto-configured at all and
   even a manual `ip addr add` left `10.0.2.2` unreachable; on a `-no-snapshot-load`
   relaunch it came up by itself in ~27 s.

**How to check the network (the order that actually localises the fault):**
```bash
# 1. Is the host router actually listening?
lsof -nP -iTCP:7447 -sTCP:LISTEN        # want zenohd on *:7447

# 2. Is the emulator's NIC up and configured?
adb shell ip addr show eth0             # want: state UP, an inet 10.0.2.x
adb shell ip route                      # want: 10.0.2.0/24 dev eth0 + default via 10.0.2.2

# 3. Can the emulator actually reach the host alias + the router port?
adb shell 'ping -c1 -W2 10.0.2.2'        # 10.0.2.2 == host 127.0.0.1; "Network is unreachable" = eth0 down
adb shell 'nc -w3 10.0.2.2 7447 && echo router-port-OK || echo router-port-FAIL'

# 4. Did the app's Zenoh session come up?
adb logcat -d -s ZenohClusterBinder | grep -i "session established"
#   "Unable to connect to any of [tcp/10.0.2.2:7447]" = session open raced the network
```
The decision tree: if (2) shows eth0 DOWN/unconfigured → network not up yet
(boot-race) or DHCP never ran. If (2) is fine but (3) ping fails → eth0 is up
but unrouted / mis-wired (rare; restart the emulator). If (3) is fine but (4)
shows the "Unable to connect" error → just relaunch the app (the network was
ready a moment after the one-shot session open).

**Fix that worked:** relaunch the emulator with the §8.1 flags, then **wait for
the network** (not just `boot_completed`) before starting the app, and only then
`am start` the app. With `-no-snapshot-load` the network came up by itself in
~27 s and the app's session established ~16 s later. The fallback if auto-DHCP
never runs (we saw this once):
```bash
adb root
adb shell ip link set eth0 up
adb shell ip addr add 10.0.2.15/24 dev eth0      # QEMU guest default
adb shell ip route add default via 10.0.2.2        # 10.0.2.2 = QEMU host alias
```
Note: this AAOS image has **no `dhclient`** (`/system/bin/sh: dhclient: not
found`), so static config is the only manual path; prefer a clean relaunch so
DHCP runs normally.

### 8.3 Scripts created to work around this

- **`tests/run_e2e_android.sh`** — the main orchestrator: starts the host
  `zenohd` (if down), boots the AVD if no device is attached, launches the app,
  starts the bridge container (gateway client + `someip_test_service`) pointed
  at `host.docker.internal:7447`, and tails `adb logcat` for
  `Received adas distance zone`. It is the single-command runner. Env knobs:
  `BOOT_EMULATOR=0` (skip boot if the emulator is already up), `WATCH_SECS`,
  `AVD`, `APP_PKG`, `IMAGE`, `CONTAINER`.
- **The restart helper** (`restart-emu.sh`, kept in the session tmp dir, not in
  the repo) — used once to recover from Gotcha A+B: kills the emulator, relaunches
  with `-no-snapshot-load -no-boot-anim -gpu host`, **waits for `10.0.2.2`
  reachability** (not just `boot_completed`), with the §8.2 manual-eth0 fallback,
  then relaunches the app and captures the ADAS zone. The wait-for-network step
  is the part worth keeping: `boot_completed=1` is not a sufficient readiness
  signal on AAOS; `ping 10.0.2.2` succeeding is.

### 8.4 Logs to grep when something does not flow

| Where | Command | What you are looking for |
|---|---|---|
| vECU (publisher) | `docker exec bridge-e2e cat /tmp/svc.log` | `Notifying event 0x778a (30602) ... uint8 zone=N` — confirms the vECU emits 1-byte uint8 |
| Gateway | `docker logs bridge-e2e` | `Received event 0x778a (30602) with 1 bytes ... uint8 -> string` and `Forwarding SOME/IP -> Zenoh adas/adas_zone/distance` — confirms the convert + Zenoh put |
| Zenoh router | `~/emulator-logs/zenohd.log` (or `pkill zenohd; zenohd` in foreground) | router started, `reached at tcp/...:7447` — confirms the meeting point is up |
| App | `adb logcat -s ZenohClusterBinder` | `session established`, `Received adas distance zone: N`, `Updated ADAS distance zone to LEVEL_N` and `rangeADAS=LEVEL_N` — confirms end-to-end delivery + UI state |
| Emulator | `~/emulator-logs/automotive.log` | `ERROR ... EGL/GL` (GPU), boot/reboot lines — only relevant for Gotcha A |

If the gateway log shows the `uint8 -> string` notify and the `Forwarding ...`
line but the app log shows nothing: the break is at the router or the emulator
network (§8.2 checks). If the app shows `session established` but no `Received
adas distance zone`: the subscriber declaration raced or the key expression does
not match — confirm `adas/adas_zone/distance` is identical on both sides (it is
here).