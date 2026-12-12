# How to build & run the bridge using Docker — deploy guide for a multi-ECU fleet

> **Update 2026-10-14 — X-Verse SOME/IP topology changed.** The bridge, S-CORE and the
> Adaptive AUTOSAR ECU no longer share the host `/tmp` as one vsomeip domain. Each is its
> own SOME/IP ECU on the Docker network `xverse-someip` (172.31.42.0/24): bridge
> 172.31.42.2, S-CORE 172.31.42.3, Adaptive AUTOSAR ECU 172.31.42.10; they find each other
> with SOME/IP-SD (224.0.0.1:30490). The `/tmp`-based description below is historical. Current
> description: `autoverse/external_hackathon_ecus/adaptive_autosar/KNOWLEDGE_TRANSFER.md`
> (section "SOME/IP network").


This is the focused Docker build + run/deploy guide, including the multi-ECU
topology (Android ECU + vECUs on other hosts on the same LAN) and the networking
caveats that decide whether it "just works." For the deterministic test gate and
native (non-Docker) build details, see `docs/operations-guide.md`; for
architecture and config semantics, see `docs/payload-typing-design.md`.

> **Bottom line:** build the image once (`docker build`), then run it with
> `--network host` **on Linux**, set `unicast` in the vsomeip config to the
> host's real LAN IP, and a physical Android ECU + LAN vECUs discover and talk to
> the gateway with **no changes on the remote ECUs**. The two things that do
> *not* "just work": an Android *emulator* (multicast blocked by its NAT) and
> `--network host` on Mac/Windows (Docker Desktop VM).

---

## 1. Prerequisites & build the image

### 1.1 Prerequisites (host)

- **Docker** (Engine 20.10+ or Docker Desktop). On Mac/Windows, Docker Desktop
  builds the `linux/amd64` image via emulation — the **build** works on Mac, but
  **running** the bridge needs Linux (see §7).
- **`git-lfs`** at the repo root. The vendored `third_party/.../libzenohc.so`
  is an LFS-tracked file. Pull it **before** building, or the image link step
  fails (`not a valid ELF`):
  ```bash
  git lfs install        # once per machine
  git lfs pull           # at repo root, before docker build
  git lfs ls-files       # confirm libzenohc.so is listed/checked-out
  ```
- Confirm the `.so` is the real ELF, not an LFS pointer:
  ```bash
  file $(find third_party -name 'libzenohc.so' | head -1)   # → ... ELF 64-bit LSB ...
  ```

### 1.2 Build the image

From the repo root (`zenoh-someip-bridge/`):

```bash
docker build -t zenoh-someip-bridge -f docker/Dockerfile .
```

What the `Dockerfile` does (so you know what you're shipping):
- Base `ubuntu:22.04` (`linux/amd64`), installs `build-essential`, `cmake`, `g++`,
  and the `libboost-*-dev` packages (vsomeip links boost).
- `COPY . /opt/bridge`, then `cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo`
  and `cmake --build build -j$(nproc)` — builds the `gateway`, the test tools
  (`someip_test_service`, `zenoh_pub`, `zenoh_sub`), and the payload unit test.

On a Mac the first build is slow (Rosetta/qemu emulation of `linux/amd64`); it's a
one-time cost. Rebuilds after a code/config change reuse the Docker layer cache
only above the `COPY .` line, so any source edit re-runs `cmake --build`.

### 1.3 Verify the build (run the test gate inside the image)

```bash
# Unit + integration tests, deterministic, no network:
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure

# Or a shell to inspect the built artifacts:
docker run --rm -it zenoh-someip-bridge
  # inside: ls build/   → gateway, someip_test_service, zenoh_pub, zenoh_sub
```

Expected: `payload_convert` + `mapping_flow` pass (213 + 60 checks). If a test
fails, the image is bad — fix and rebuild before deploying.

### 1.4 Rebuild after a code change

```bash
# edit source under src/ or tools/, then:
docker build -t zenoh-someip-bridge -f docker/Dockerfile .
# config-only changes do NOT need a rebuild — mount config (§3) and restart.
```

---

## 2. Why `--network host` is mandatory for SOME/IP

SOME/IP service discovery (SD) uses **UDP multicast `224.0.0.1:30490`**, and the
gateway offers service `4660` on reliable `30510` / unreliable `30511`. The two
Docker networking modes behave very differently:

| Mode | How it works | SOME/IP SD multicast | Verdict |
|---|---|---|---|
| Default bridge (NAT) | Container gets a private `172.x` IP; Docker port-forwards `-p` TCP. | **Not forwarded.** Peers never discover offered services; the gateway never sees subscriptions. You'd have to manually configure every peer. | ✗ Avoid. |
| `--network host` | No NAT, no bridge, no port translation. The container binds directly to the host's NIC. Multicast `224.0.0.1:30490` goes out on the real LAN; `30510/30511` are the host's ports. | **Works** — SD reaches the LAN like a native process. | ✓ Use this. |

So for this bridge there is effectively one mode: `--network host`. (TCP-only
point-to-point apps can use the bridge + `-p`, but SOME/IP SD cannot.)

---

## 3. The one config change you MUST make (not a Docker change)

`config/vsomeip.gateway.json` ships with `"unicast": "127.0.0.1"`. That only works
for same-host loopback. For any peer on **another host** to address the gateway,
`unicast` must be the **host's real LAN IP**. `config/vsomeip.gateway-router.json`
already has `"unicast": "192.168.1.102"` — use that as your template and set it to
the deploy host's actual IP.

Mount your edited config over the image's (no rebuild):
```bash
-v "$PWD/config:/opt/bridge/config:ro"
```

### 3.1 Docker gotcha — `unicast` must NOT be `127.0.0.1` (even on the same host)

In Docker this is not optional. vsomeip connects a proxy app to its local routing
manager over a **Unix socket at `/tmp/vsomeip-0`**. The container's `/tmp` is
**isolated** from the host's `/tmp`, so if the gateway and a host-native vsomeip
app (e.g. `someip_test_service`) both use `unicast: 127.0.0.1`, vsomeip treats
them as co-located and the container gateway tries to reach the host's
`/tmp/vsomeip-0` → it isn't there → a reconnect storm:

```
[warning] local_client_endpoint::connect: Couldn't connect to: /tmp/vsomeip-0 (No such file or directory / 2)
[warning] on_disconnect: Resetting state to ST_DEREGISTERED
```

This is **noise, not fatal** — SOME/IP events still flow over SD multicast +
TCP (the shared network namespace via `--network host`), so data is received.
But the log is unusable. Fix: give the gateway a **non-loopback unicast** (the
host's LAN/WSL IP, e.g. `172.30.77.231`) so the gateway is its own routing
manager and treats the host app as a **remote peer** (TCP only, no `/tmp`
socket). Keep the host app on its own unicast (e.g. `127.0.0.1`); just don't
share `127.0.0.1` with the container. Then `docker restart bridge` — the
`ST_DEREGISTERED`/`/tmp/vsomeip-0` spam stops and events keep flowing.

---

## 4. Deploy command (Linux, host network)

The Zenoh side has two modes — pick one:

- **`ZENOH_MODE=router` (simplest single-host):** the bridge **is** the Zenoh
  router. It listens on `tcp/[::]:7447`; Zenoh peers (the Android ECU app, other
  clients) connect to **`<this-host-LAN-IP>:7447`**. No `ZENOH_CONNECT` needed —
  don't point it at a router, it *is* one. Use this when the bridge should serve
  peers directly with no separate `zenohd`.

  ```bash
  docker run -d --name bridge \
    --network host --restart unless-stopped \
    -v "$PWD/config:/opt/bridge/config:ro" \
    -e ZENOH_MODE=router \
    zenoh-someip-bridge \
    bash -c 'cd build && ./gateway'
  ```
  → Android app / Zenoh clients then connect to `tcp/<Host-A-LAN-IP>:7447`.

- **`ZENOH_MODE=client` (separate router):** the bridge connects to a Zenoh
  router you run elsewhere. Set `ZENOH_CONNECT` to that router:
  - Router (`zenohd`) **on the same host** → `tcp/127.0.0.1:7447` (with
    `--network host`, the container's `127.0.0.1` is the host's loopback, so it
    reaches the host's `zenohd`). Start it first: `zenohd` (listens on 7447).
  - Router **on another host** → `tcp/<router-host-IP>:7447`.

  ```bash
  # start the router on the same host first:  zenohd
  docker run -d --name bridge \
    --network host --restart unless-stopped \
    -v "$PWD/config:/opt/bridge/config:ro" \
    -e ZENOH_MODE=client \
    -e ZENOH_CONNECT=tcp/127.0.0.1:7447 \
    zenoh-someip-bridge \
    bash -c 'cd build && ./gateway'
  ```
  Use this when you already run a `zenohd` (e.g. the verified Android E2E used a
  host `zenohd` as the meeting point because the app is *also* a client — two
  clients need a router between them).

Common flags:
- `-d` detached; `--restart unless-stopped` survives reboots.
- `--network host` is **required** (SOME/IP SD multicast, §2).
- Mount config to edit routes/types/`byte_order`/`unicast` without rebuilding.
- Logs: `docker logs -f bridge`. Restart after a config edit: `docker restart bridge`.

---

## 5. End-to-end run — central Zenoh router serving multiple ECUs

**Intent:** one bridge serves **many** ECUs (Android cluster app + several
vECUs/clients) through a **central Zenoh router** (hub-and-spoke). The router is
the meeting point; the bridge and every ECU are *clients* of it. This scales to N
ECUs with no direct peer-to-peer wiring, and you can even run several bridges
(one per SOME/IP sub-network) as clients of the same router so their keyspaces
merge.

Why a router: Zenoh **clients don't talk directly to each other** — the router
routes by key. So one bridge publish (e.g. `adas/adas_zone/distance`) is fanned
out by the router to *every* ECU subscribed to that key.

```mermaid
flowchart TB
    R(("Zenoh router<br/>zenohd on Host R<br/>tcp &lt;Host-R-IP&gt;:7447"))

    BR["Bridge — Host A<br/>Docker --network host<br/>ZENOH_MODE=client<br/>ZENOH_CONNECT=tcp/&lt;Host-R-IP&gt;:7447<br/>SOME/IP svc 4660 ⇄ 3000 on LAN"]
    E1["ECU 1 — Android cluster app<br/>Zenoh client<br/>connect tcp/&lt;Host-R-IP&gt;:7447"]
    E2["ECU 2 — vECU (Zenoh client)<br/>connect tcp/&lt;Host-R-IP&gt;:7447"]
    E3["ECU N — ...<br/>connect tcp/&lt;Host-R-IP&gt;:7447"]

    BR -->|"subscribe / publish keys"| R
    E1 -->|"subscribe / publish keys"| R
    E2 -->|"subscribe / publish keys"| R
    E3 -->|"subscribe / publish keys"| R
    R -.->|"fan-out by key"| E1
    R -.->|"fan-out by key"| E2
    R -.->|"fan-out by key"| E3
```

### 5.1 Step-by-step

**Step 1 — Deploy the Zenoh router on a host (native `zenohd`).** Put it on a
host reachable from the bridge host and every ECU (a stable central box is best).
The router runs **natively on the host, not in Docker.** Note its LAN IP — call
it `<Host-R-IP>`.

Install `zenohd` (a single binary) from the Zenoh release for your platform
(`eclipse-zenoh/zenoh` GitHub releases — pick the version that matches the
`zenoh-c` the bridge links, here 1.9.x). On a Debian-like host it's often
easiest to install the `.deb`/`.rpm` asset; otherwise download the `zenohd`
binary, make it executable, and put it on `PATH`.

Run it — the default needs no config file and listens on `tcp/[::]:7447`:

```bash
# Foreground (good for a first check — you see the startup log):
zenohd

# Background (so it survives logout) — logs to a file:
nohup zenohd > ~/zenohd.log 2>&1 &
echo $! > ~/zenohd.pid        # save the PID for later `kill $(cat ~/zenohd.pid)`

# For a long-lived hub, prefer a systemd unit / supervisor instead of nohup.
```

**See client connections:** by default `zenohd` logs at INFO, which does **not**
show per-client connect/disconnect. To see the bridge and every ECU connecting —
`Accepted TCP connection on …:7447`, `New transport opened … whatami: client`,
and each `declare_subscriber` for the Zenoh keys — run it with debug logging:

```bash
export RUST_LOG=debug
zenohd                           # or: RUST_LOG=debug nohup zenohd > ~/zenohd.log 2>&1 &
```
(If `zenohd` is a snap and the env isn't picked up, prefix inline:
`RUST_LOG=debug zenohd`. Drop back to `export RUST_LOG=info` for normal running —
debug is verbose.)

Verify it's up and reachable on the LAN:
```bash
ss -lnt | grep 7447            # on Host R — listening? (or: lsof -iTCP:7447 -sTCP:LISTEN)
ping <Host-R-IP>               # from the bridge host / an ECU — host reachable?
nc -zv <Host-R-IP> 7447        # from the bridge host / an ECU — port 7447 open?
```
If `nc`/`ss` is missing, a quick reachability check from any client is enough.
If 7447 isn't reachable, check the host firewall (e.g. `sudo ufw allow 7447/tcp`)
before continuing — every ECU and the bridge must reach this port.

**Step 2 — Put the router IP into the bridge, then start it.** The bridge runs in
`client` mode pointing at the router from Step 1. On the bridge host (Linux,
`--network host`), set vsomeip `unicast` to the bridge host's LAN IP (§3). Set
`ZENOH_CONNECT` to:
- `tcp/127.0.0.1:7447` if the bridge is on the **same host** as the router (with
  `--network host`, the container's `127.0.0.1` is the host's loopback, so it
  reaches the host's native `zenohd`).
- `tcp/<Host-R-IP>:7447` if the router is on **another host** (the router's LAN
  IP).

```bash
# router on the SAME host as the bridge:
docker run -d --name bridge --network host --restart unless-stopped \
  -v "$PWD/config:/opt/bridge/config:ro" \
  -e ZENOH_MODE=client -e ZENOH_CONNECT=tcp/127.0.0.1:7447 \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'

# router on ANOTHER host (use the router's LAN IP):
#   -e ZENOH_CONNECT=tcp/<Host-R-IP>:7447
```
Confirm the bridge joined the router: `docker logs -f bridge` → look for the
Zenoh session being established (no `Failed to connect`).

**Step 3 — Point each ECU's Zenoh client at the same router.** Every ECU connects
to `tcp/<Host-R-IP>:7447` — the same address the bridge uses.
- Android cluster app: set its Zenoh connect endpoint to `tcp/<Host-R-IP>:7447`
  (the verified E2E used `tcp/10.0.2.2:7447` only because the router was on the
  Mac host and the emulator's NAT aliases the host to `10.0.2.2`; on a real LAN
  use the router's real IP).
- vECUs that expose a Zenoh client: same `tcp/<Host-R-IP>:7447`.

**Step 4 — SOME/IP side (independent of the router).** On the LAN:
- vECU(s) **offer** SOME/IP service `3000` (events 30600–30602) → the bridge
  subscribes, converts, publishes to Zenoh keys → the router fans those keys out
  to every subscribed ECU.
- The bridge **offers** service `4660` (events 30500–30503) → SOME/IP subscribers
  on the LAN consume the z2s direction (fed by any ECU publishing to those Zenoh
  keys).

**Step 5 — Verify end-to-end.**
- Publish from one ECU (or the bundled `someip_test_service`) and watch the others
  receive it.
- `docker logs -f bridge` shows `convert ... -> ...` and Zenoh pub/sub per
  message.
- Each ECU's log shows the received payload (e.g. the Android app:
  `adb logcat -s ZenohClusterBinder | grep -i adas_zone` →
  `Received adas distance zone: N`).

### 5.2 Router-vs-bridge-as-router choice

- **Separate router (above):** preferred when the router should live on a
  stable central host independent of any one bridge, or when you run **multiple
  bridges** (e.g. one per vehicle sub-network) that must share one Zenoh
  keyspace — all bridges + all ECUs are clients of the same router.
- **Bridge as router (`ZENOH_MODE=router`, §4):** fine for a single-bridge,
  single-host deploy where the bridge host *is* the hub — then ECUs connect to
  `<Host-A-LAN-IP>:7447` and there's no separate `zenohd`. But every ECU then
  depends on that one bridge process; if the bridge restarts, all Zenoh sessions
  drop.

### 5.3 Verify the flow with a native SOME/IP vECU + Zenoh observer on the host

Once the Docker `bridge` (gateway, `--network host`, `client` of `zenohd`) and
`zenohd` are up (§5.1–5.2), add two **native** processes on the same host to see
the data flowing end-to-end. Both are built in your local `build/` dir (the
`someip_test_service` and `zenoh_sub` tools). This works because the Docker
gateway's `--network host` shares the host netns, so SOME/IP SD multicast
`224.0.0.1:30490` reaches the native test service on the same host.

- `someip_test_service` — a pure SOME/IP app (`config/vsomeip.service.json`,
  unicast `127.0.0.1`): offers service `3000`, notifies events `30600–30602`
  (the distance zone cycles `0,1,2,3`), and subscribes to `4660`. No Zenoh.
- `zenoh_sub` — connects to `zenohd` and subscribes to the s2z Zenoh keys; prints
  what flows. Your observer.

**0. Clean slate** — keep `zenohd` and the Docker `bridge` running, but kill any
stray **native** vsomeip apps so the SOME/IP routing manager / ports are clean:
```bash
pkill -f someip_test_service 2>/dev/null; pkill -f 'build/gateway' 2>/dev/null
# do NOT kill zenohd; leave the docker `bridge` container up
```

**1. Start the native SOME/IP test service (terminal 1)** — offers `3000`,
notifies the distance zone:
```bash
cd build
./someip_test_service ../config/mapping.json
```
Expect `[svc] Service offered: 0xbb8`, then cycling
`[svc] → Notifying event 0x778a (30602) uint8 zone=0 → adas/adas_zone/distance`
… `zone=1` … `2` … `3`.

**2. Start the native Zenoh subscriber (terminal 2)** — observer on the Zenoh
side:
```bash
cd build
./zenoh_sub ../config/mapping.json
```
`zenoh_sub` uses `zenoh::Config::create_default()`, so it **scouts** (multicast
`224.0.0.224:7446`) to find `zenohd` — it does **not** read `ZENOH_CONNECT`.
Expect `[zsub] Zenoh session opened`, `Subscribed to: adas/adas_zone/distance`,
then per cycle:
```
[zsub] ← adas/adas_zone/distance
[zsub]   Message: 0          ← then 1, 2, 3
[zsub]   Hex (1 bytes): 30   ← ASCII '0'
```
That `Message: 0..3` proves the s2z chain: **test service (SOME/IP 3000, uint8)
→ Docker gateway (uint8→string) → zenohd → native zenoh_sub**.

**3. Watch the middle hop (terminal 3):**
```bash
docker logs -f bridge
```
After the test service offers `3000`: `[Gateway] S2Z Service 0xbb8 (3000).1 is
available`, `Subscribed to S2Z eventgroup …`, then per notify
`-> enqueue raw someip bytes (1B) [adas/adas_zone/distance] uint8 -> string` and
`[Router] Forwarding SOME/IP -> Zenoh adas/adas_zone/distance`. In `zenohd`'s log
you'll also see a second client (`zenoh_sub`) connect + `declare_subscriber` for
the `adas/*` keys.

**4. (Optional) the other direction — z2s:**
```bash
cd build && ./zenoh_pub ../config/mapping.json     # terminal 4
```
→ gateway receives on Zenoh, converts, offers SOME/IP `4660` → the **same**
`someip_test_service` (subscribed to `4660`) prints the received bytes. So
terminal 1 shows both directions.

**Caveats:**
- **Don't run `tests/run_integration.sh` while the Docker `bridge` is up** — it
  starts its *own* native gateway, which collides with the Docker gateway on
  SOME/IP ports `30510–30513` and the routing-manager role. The setup above
  (Docker gateway + native test service + native `zenoh_sub`) is the right way.
- **Scouting, not env:** `zenoh_sub`/`zenoh_pub` discover `zenohd` via multicast
  scouting, not `ZENOH_CONNECT`. On the same host it works because `zenohd` is in
  the same netns and listens for scouts. If `[zsub] Zenoh session opened` never
  appears, suspect WSL multicast being blocked (§8).
- **`adas/adas_zone/distance` is the clean signal** to watch (`uint8→string`,
  prints `0..3`). `target_speed`/`thruttle_req` are `float32→float32` passthrough
  and the test service emits a legacy string for them, so they show as raw bytes
  in `zenoh_sub` — expected, not a bug.

---

## 6. Multi-ECU fleet topology

You want, on one LAN: the Dockerized gateway, an Android ECU, and vECUs on other
hosts. Here is what each peer needs.

```mermaid
flowchart LR
    LAN{{"LAN — SD multicast 224.0.0.1:30490<br/>plus TCP 30510 / 30511"}}

    HA["Host A — gateway<br/>Docker --network host<br/>unicast: Host A LAN IP<br/>offers svc 4660 on 30510 / 30511"]
    HB["Host B<br/>vECU — vsomeip app<br/>no change on B"]
    AND["Android ECU<br/>physical device on LAN<br/>vsomeip app — no change"]
    ZR["Zenoh router<br/>tcp / router-ip : 7447<br/>or ZENOH_MODE=router on Host A"]

    HA <-->|"SOME/IP SD multicast"| LAN
    HB <-->|"SOME/IP SD multicast"| LAN
    AND <-->|"SOME/IP SD multicast"| LAN
    HA <-->|"Zenoh TCP"| ZR
```

- **Gateway (Host A, Docker, `--network host`):** `unicast` = Host A's LAN IP.
  Offers service `4660` on `30510/30511`; emits SD on `224.0.0.1:30490`.
- **vECU on Host B (same LAN, native vsomeip):** sees the gateway's SD multicast,
  subscribes/connects to `HostA-IP:30510/30511`. **No config change on B** beyond
  its own vsomeip `unicast` = B's IP (standard vsomeip requirement for any node).
- **Android ECU (physical device on the LAN):** sees the SD multicast directly,
  talks to `HostA-IP:30510/30511`. **No change on the device.**

### 6.1 The Android caveat — physical device vs emulator

Multicast is the catch, not TCP reachability:

- **Physical Android ECU on the LAN (WiFi/Ethernet):** receives SD multicast →
  discovers the gateway → works. This is the "Android ECU on the same network"
  case. ✓
- **Android *emulator* (AVD):** the emulator sits behind a virtual NAT. The host
  is reachable for *unicast* TCP at `10.0.2.2` from the guest, but **NAT does not
  forward multicast** → the emulator will never discover the gateway via SD. To
  use an emulator you must either (a) use bridged networking so the guest is on
  the real LAN, or (b) bypass SD and manually configure the unicast endpoint of
  the gateway into the emulator's vsomeip config (and vice versa). ✗ via SD.

> Rule of thumb: a real Android device on the LAN = fine. An Android emulator =
> no SD discovery; use a real device or bridged networking.

---

## 7. Platform & network caveats

- **`--network host` is Linux-only for this bridge.** On Mac/Windows, Docker
  Desktop runs a hidden VM; `--network host` is the *VM's* host, not your real
  machine, so multicast does not escape to the LAN. Deploy on a **Linux box/VM**.
  (Building the image on Mac is fine — only *running* it needs Linux.)
- **One gateway per host.** Ports `30510`/`30511`/`30490` cannot be shared with
  another vsomeip app on the same host (port conflict). One bridge per host.
- **Multicast must be routable on the LAN.** Most switches allow `224.0.0.1` by
  default; some managed switches or captive/enterprise WiFi block it. Symptom:
  `[Gateway] S2Z Service ... not available` and no events flowing → suspect
  multicast filtering.
- **Zenoh side is independent of SOME/IP SD.** Zenoh uses TCP/`ZENOH_CONNECT`,
  not multicast, so the Zenoh router can be anywhere reachable (Host A, another
  host, or `ZENOH_MODE=router` on the gateway itself). For the multi-ECU
  hub-and-spoke pattern, see §5.

---

## 8. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `not a valid ELF` / link fail at `docker build` | `libzenohc.so` is an LFS pointer | `git lfs pull` at repo root, then rebuild (§1.1) |
| `Service ... not available`, no events | SD multicast blocked / `unicast` wrong / not `--network host` | Linux + `--network host`; set `unicast` = host LAN IP; ensure `224.0.0.1:30490` routable |
| Android emulator can't discover the gateway | AVD NAT blocks multicast | Use a physical device, bridged networking, or manual unicast config (bypass SD) |
| Remote vECU can't address the gateway | `unicast` still `127.0.0.1` | Set `unicast` to the gateway host's LAN IP (`vsomeip.gateway-router.json`) |
| `--network host` does nothing on Mac/Windows | Docker Desktop VM | Deploy on a Linux host/VM |
| `address already in use` 30510/30511/30490 | Another vsomeip app on same host | One gateway per host; stop the other app or change ports |
| Bridge `Failed to connect` to Zenoh router | Wrong `ZENOH_CONNECT` / router down / router unreachable | Start `zenohd` first (§5.1); use the router's reachable IP; check `ss -lnt \| grep 7447` |
| ECU connects but no messages arrive | ECU subscribed to wrong key, or bridge not joined to router | Confirm bridge log shows Zenoh session; confirm ECU subscribes to the same `zenoh_key` as the route |
| `zenoh_sub`/`zenoh_pub` never opens a session / no data | WSL multicast scouting blocked (`224.0.0.224:7446`) | These tools scout (not `ZENOH_CONNECT`); ensure multicast is reachable on the host; check `zenohd` logs for scout/listen activity |
| Zenoh `Failed to publish` | Router down / bridge not in client mode correctly | Check router reachable; or run `ZENOH_MODE=router` |
| `ctest` fails in the image | bad build | Fix source, rebuild (§1.4); don't deploy a red image |
| `ST_DEREGISTERED` / `Couldn't connect to /tmp/vsomeip-0` storm (but data flows) | gateway `unicast` is `127.0.0.1`, shared with a host vsomeip app; container `/tmp` can't see the host routing-manager socket | Set gateway `unicast` to a non-loopback LAN IP (§3.1); `docker restart bridge`. Noise only — events flow over TCP regardless |

---

## 9. Cheat-sheet

```bash
# 1. Build (once, repo root; git lfs pull first):
git lfs pull
docker build -t zenoh-someip-bridge -f docker/Dockerfile .

# 2. Verify:
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure

# 3. End-to-end serving multiple ECUs (central router hub):
#    a) Deploy the router natively on a host (note <Host-R-IP>):
zenohd                       # on Host R; listens tcp/[::]:7447
#    b) Start the bridge as a client of that router (Linux, --network host):
#       same host as router  -> ZENOH_CONNECT=tcp/127.0.0.1:7447
#       router on other host -> ZENOH_CONNECT=tcp/<Host-R-IP>:7447
docker run -d --name bridge --network host --restart unless-stopped \
  -v "$PWD/config:/opt/bridge/config:ro" \
  -e ZENOH_MODE=client -e ZENOH_CONNECT=tcp/127.0.0.1:7447 \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'
#    c) Point every ECU's Zenoh client at the same tcp/<Host-R-IP>:7447.

# 4. After editing config/mapping.json or vsomeip.gateway*.json (no rebuild):
docker restart bridge

# 5. After editing source (rebuild + restart):
docker build -t zenoh-someip-bridge -f docker/Dockerfile . && docker restart bridge
```
Physical Android ECU + LAN vECUs: no changes on their side. Android emulator:
use a real device or bridged networking (multicast).