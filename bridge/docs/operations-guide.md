# Operations guide — build, test, run & deploy the zenoh↔SOME/IP bridge

This is the **runbook** for the gateway: how to build it, run the tests, run a
live end-to-end stack, and deploy it with Docker. It is the companion to
`docs/payload-typing-design.md` (which explains *what* the bridge does and *why*)
and `tests/README.md` (test details). If you only read one file to operate the
bridge, read this one.

> **Target platform:** Ubuntu x86_64 (Linux / glibc / libstdc++). The vendored
> `third_party/zenoh` and `third_party/vsomeip` are prebuilt Linux x86-64 `.so`.
> **macOS cannot build or run the tests** — Apple libc++ lacks floating-point
> `std::from_chars`. Use the Docker image (or a native Ubuntu host) for everything.

---

## 0. What the bridge is (30-second version)

One process (`gateway`) bridges two networks:

- **Zenoh** ↔ **SOME/IP**, bidirectionally, fully configuration-driven.
- Each route in `config/mapping.json` declares `someip_type` + `zenoh_type`
  (+ optional `scale` and `byte_order`). Same type both sides → raw-byte
  passthrough (zero-copy); different types → convert.
- A lock-free queue + a single-router-thread architecture; no per-message
  allocation on the hot path; no exceptions on the hot path.

See `docs/payload-typing-design.md` for the full architecture.

---

## 1. Prerequisites (host machine)

| Need | Why | Check |
|---|---|---|
| Docker | Build/run on a Mac or any host without an Ubuntu toolchain | `docker version` |
| `git-lfs` | `third_party/zenoh/lib/libzenohc.so` is an LFS-tracked 13 MB ELF; without LFS it is a ~130-byte pointer file and the link step fails | `git lfs install` once, then `git lfs pull` |
| (Optional) Ubuntu 22.04 + `build-essential` + `cmake` + `libboost-{system,thread,log}-dev` | Native build instead of Docker | — |
| (Optional) `zenohd` (Zenoh router) | Only for the networked E2E test and for running the gateway in `client` mode | `zenohd --version` |

**One-time LFS fetch (do this on the host before the first build):**
```bash
git lfs install        # once per machine
git lfs pull            # fetches the real libzenohc.so into the worktree
```

Verify the library is a real ELF (not an LFS pointer):
```bash
file third_party/zenoh/lib/libzenohc.so
# → ELF 64-bit LSB shared object, x86-64 ...
```
If you see `ASCII text` or the file is ~130 bytes starting with
`version https://git-lfs...`, LFS was not pulled — run `git lfs pull` and rebuild.

---

## 2. Build (Docker — recommended)

```bash
git lfs pull                                                  # once
docker build -t zenoh-someip-bridge -f docker/Dockerfile .
```

What this does: builds an `ubuntu:22.04` image (`--platform=linux/amd64`),
installs the toolchain + boost, copies the repo in, and runs
`cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo && cmake --build build -j`.
The image ends with the built binaries in `/opt/bridge/build/`:
`gateway`, `someip_test_service`, `zenoh_pub`, `zenoh_sub`, `test_convert`,
`test_mapping_flow`.

Build natively on Ubuntu instead:
```bash
git lfs pull
cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build -j"$(nproc)"
```

---

## 3. Run the tests

### 3.1 Deterministic gate (ctest) — the CI gate, fully offline

This needs **no** Zenoh router and **no** SOME/IP stack. It links only the pure
C++ payload engine and the mapping loader. **This is the gate that must be
green before any merge/deploy.**

```bash
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure
```

Expected:
```
    Start 1: payload_convert
1/2 Test #1: payload_convert ..................   Passed    0.01 sec
    Start 2: mapping_flow
2/2 Test #2: mapping_flow .....................   Passed    0.00 sec
100% tests passed, 0 tests failed out of 2
```

| ctest name | What it checks | Checks |
|---|---|---|
| `payload_convert` | Engine: same-type zero-copy borrow (every type, both byte orders); all z2S/s2Z conversions; `scale`; range/parse/trailing/bad-bool/size errors; typed wire order under **both** `Native` and `BigEndian`. | 213 |
| `mapping_flow` | Loads the **real** `config/mapping.json` and runs each route's exact `convert_payload()` call, asserting bytes match the route's configured `byte_order`; asserts `byte_order` loads as `Native` and that `BigEndian` changes the bytes. | 60 |

### 3.2 Run a single test binary directly (to see check counts)

```bash
docker run --rm zenoh-someip-bridge bash -c \
  'cd build && ./test_convert && ./test_mapping_flow ../config/mapping.json'
```
Expected last lines:
```
checks=213 failures=0
mapping_flow: checks=60 failures=0
```
`test_mapping_flow` takes the config path as `argv[1]` (ctest passes
`../config/mapping.json`, relative to the build dir where ctest runs).

### 3.3 Networked end-to-end (manual, environment-dependent)

`tests/run_integration.sh` orchestrates a live stack: a Zenoh router (`zenohd`),
the `gateway`, `someip_test_service`, and `zenoh_pub`/`zenoh_sub`, then greps the
captured logs for the expected conversions. It runs the ctest gate first.

This needs a reachable `zenohd` and SOME/IP multicast reachability. It is **not**
the CI gate — use it for a full-stack smoke when the network is available.

From the repo root:
```bash
ZENOH_CONNECT=tcp/127.0.0.1:7447 ./tests/run_integration.sh
```

Env knobs for the script:
| Var | Default | Meaning |
|---|---|---|
| `ZENOH_CONNECT` | `tcp/127.0.0.1:7447` | Zenoh endpoint the gateway + tools connect to |
| `ZENOH_MODE` | `client` | Zenoh mode for the gateway |
| `ZENOH_ROUTER_CMD` | `zenohd` (if on PATH) | How to start the router; set `""` to skip (use when one is already running) |
| `BUILD_DIR` | `build` | Build directory |
| `KEEP_LOGS` | `0` | `1` keeps the per-process `.log` files in a temp dir on exit |

The script asserts **route presence** in the logs (the bundled `zenoh_pub`/
`someip_test_service` publish `prefix:counter` strings, not the exact typed test
values). For exact-byte assertions, rely on the deterministic ctest gate (§3.1)
— that is what verifies the configured `byte_order` produces the expected bytes.

---

## 4. Run the gateway

### 4.1 Inside Docker (quick smoke)

The gateway loads `../config/mapping.json` relative to its CWD, and SOME/IP loads
`../config/vsomeip.gateway.json` (both are set relative to the build dir). So run
it **from the build dir**:

```bash
docker run --rm -it --network host \
  -e ZENOH_MODE=client \
  -e ZENOH_CONNECT=tcp/127.0.0.1:7447 \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'
```

`--network host` is required for SOME/IP service discovery (SD uses UDP multicast
`224.0.0.1:30490`, which does not traverse Docker's default bridge NAT).

Env knobs the gateway reads:
| Var | Default | Meaning |
|---|---|---|
| `ZENOH_MODE` | `client` | `client` (connect to a router), `peer`, or `router` |
| `ZENOH_CONNECT` | `tcp/192.168.1.102:7447` | Zenoh endpoint to connect to (client/peer mode) |

> `VSOMEIP_CONFIGURATION` is set in code to `../config/vsomeip.gateway.json`
> (relative to CWD). To use a different SOME/IP config (e.g. the `-router` or
> `-local` variant), edit `src/someip_bridge.cpp::init()` or copy your file over
> `config/vsomeip.gateway.json`.

### 4.2 Natively on Ubuntu

```bash
cd build
ZENOH_MODE=client ZENOH_CONNECT=tcp/127.0.0.1:7447 ./gateway
```
The runtime resolves `../config/mapping.json` and `../config/vsomeip.gateway.json`
relative to CWD, so always launch from the build directory (or adjust paths).

---

## 5. Configuration

All runtime behaviour is driven by `config/mapping.json` (payload types/order)
and `config/vsomeip.gateway.json` (SOME/IP networking). **Edits take effect on
gateway restart — no recompile.**

### 5.1 `config/mapping.json` — routes, types, scale, byte order

Each route (z2s and s2z) declares:
| Field | Required | Default | Meaning |
|---|---|---|---|
| `zenoh_key` (z2s) / `zenoh_key` (s2z) | yes | — | Zenoh key expression |
| `service_id`, `instance_id`, `event_group`, `event_id` | yes | — | SOME/IP service/instance/eventgroup/event ids |
| `someip_type` | no | `string` | Scalar type on the SOME/IP side |
| `zenoh_type` | no | `string` | Scalar type on the Zenoh side |
| `scale` | no | `1.0` | Multiplier applied to float values (e.g. `1000` for s→ms) |
| `byte_order` | no | `native` | `native` (host/LE) or `big` (network byte order) |
| `type` | no | — | Legacy alias for `someip_type` (z2s) / `zenoh_type` (s2z) |

Accepted `someip_type`/`zenoh_type` values: `string`/`str`, `uint8`/`u8`,
`uint16`/`u16`, `uint32`/`u32`, `uint64`/`u64`, `int16`/`i16`, `int32`/`i32`,
`int64`/`i64`, `float`/`f32`/`float32`, `double`/`f64`/`float64`, `bool`.

Accepted `byte_order` values (case-insensitive): `native`/`le`/`little`/
`little-endian` → `Native`; `big`/`be`/`big-endian`/`network` → `BigEndian`.
Unknown values log a warning and fall back to the default — never throw.

**Shipped routes:**
- z2s `clock_status` — `string → float32`, `scale 1000`, `byte_order: native`
- z2s `velocity_status` — `string → float32`, `byte_order: native`
- z2s `cc_engage_sts` — `string → bool`, `byte_order: native`
- z2s `delta_speed` — `string → float32` (special-cased at runtime; see design §8)
- s2z `target_speed`, `thruttle_req` — `float32 → float32` (raw passthrough)

For the **byte_order trade-offs, a big-endian-vs-native worked example, the ECU
impact table, and copy-paste config snippets** see
`docs/payload-typing-design.md` §13 *Byte order*. Short version: the default
(`native`) is byte-for-byte compatible with the existing ECUs; set `"big"` on a
route only when that ECU expects network-byte-order SOME/IP.

### 5.2 `config/vsomeip.gateway*.json` — SOME/IP networking

| File | `unicast` | Use when |
|---|---|---|
| `vsomeip.gateway.json` | `172.31.42.2` | Default: X-Verse SOME/IP network (`xverse-someip`), own routing manager, offers `4660` on unreliable `30511` (see `scripts/ctl.sh`) |
| `vsomeip.gateway-local.json` | `127.0.0.1` | Local testing as a client of a local routing manager (`tests/run_integration.sh`, `tests/run_e2e_android.sh` set `VSOMEIP_CONFIGURATION` to it) |
| `vsomeip.gateway-router.json` | `192.168.1.102` | Deploying on a real NIC — set `unicast` to the host's IP |

SOME/IP service discovery uses multicast `224.0.0.1`, UDP port `30490`; the gateway
offers service `4660` on unreliable `30511`. The gateway uses `VSOMEIP_CONFIGURATION`
when it is set, else `../config/vsomeip.gateway.json`. vsomeip reads `unreliable` only as
a plain value (`"30511"`), not as `{ "port": ... }`, and starts service discovery only when a
route with an explicit destination covers the SD multicast group through its unicast
interface (`scripts/ctl.sh` adds `224.0.0.1/32 dev eth0` in the container). For deployment,
set `unicast` to the bridge host's real IP and ensure multicast routing works.

---

## 6. Deploy the bridge with Docker

> For the multi-ECU fleet topology (Android ECU + vECUs on other hosts), the
> `--network host` rationale, and the Android emulator multicast caveat, see the
> dedicated **`docs/how-to-run-using-docker.md`**.

### 6.1 Minimal deploy (host network)

```bash
docker run -d --name bridge \
  --network host \
  --restart unless-stopped \
  -e ZENOH_MODE=client \
  -e ZENOH_CONNECT=tcp/<zenoh-router-ip>:7447 \
  zenoh-someip-bridge \
  bash -c 'cd build && ./gateway'
```

- `-d` detached; `--restart unless-stopped` survives reboots.
- `--network host` is **required** for SOME/IP SD multicast (UDP `224.0.0.1:30490`)
  and is the simplest way to reach a Zenoh router on the LAN.
- View logs: `docker logs -f bridge`. Stop: `docker stop bridge`. Restart after a
  config edit: `docker restart bridge`.

### 6.2 Deploy with a custom config (mount over the image's config)

To change routes/types/byte_order without rebuilding the image, mount your own
`config/` directory over the image's:

```bash
docker run -d --name bridge \
  --network host \
  --restart unless-stopped \
  -v "$PWD/config:/opt/bridge/config:ro" \
  -e ZENOH_MODE=client \
  -e ZENOH_CONNECT=tcp/<zenoh-router-ip>:7447 \
  zenoh-someip-bridge \
  bash -c 'cd build && ./gateway'
```

Edit `$PWD/config/mapping.json` (and `vsomeip.gateway.json` — set `unicast` to the
host IP), then `docker restart bridge`. No rebuild.

### 6.3 Deploy as a Zenoh router (peer/router mode)

To run the gateway itself as the Zenoh router instead of connecting to one, set
`ZENOH_MODE=router` (and omit/ignore `ZENOH_CONNECT`):

```bash
docker run -d --name bridge --network host --restart unless-stopped \
  -e ZENOH_MODE=router \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'
```

### 6.4 Health & logs

- The gateway prints `[Gateway]`, `[Zenoh]`, `[Router]` lines to stdout. Each
  conversion logs the route, the type pair, and the payload size, e.g.
  `[Gateway] Notified event 0x... [...] float32 -> float32 4B`.
- Conversion errors (parse/range/size) are logged to stderr and the message is
  dropped — never an exception.
- There is no built-in health endpoint; monitor via `docker logs` and whether the
  SOME/IP service appears available (`[Gateway] S2Z Service ... is available`).

---

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Docker link fails: `libzenohc.so: ... undefined symbol` or file too small | `libzenohc.so` is still an LFS pointer file | `git lfs pull` on the host, then rebuild |
| Build fails on Mac: `error: no member named 'from_chars'` for float | Apple libc++ lacks float `from_chars` | Use the Docker image (the supported target) |
| `Cannot open mapping file: ../config/mapping.json` at runtime | Gateway not launched from the build dir | `cd build && ./gateway` (paths are relative to CWD) |
| `error while loading shared libraries: libzenohc.so` / `libvsomeip3.so` | RPATH/`LD_LIBRARY_PATH` not set | The image sets RPATH `$ORIGIN/../third_party/...`; if running outside the image, export `LD_LIBRARY_PATH=$PWD/../third_party/zenoh/lib:$PWD/../third_party/vsomeip/lib` |
| Zenoh: `Failed to publish` / no subscriptions | Wrong endpoint or no router reachable | Check `ZENOH_CONNECT` and that `zenohd` is up; in `client` mode the router must be reachable |
| SOME/IP: `Service ... not available`, no events flow | Multicast/unicast mismatch; SD blocked | Use `--network host`; set `unicast` in `vsomeip.gateway.json` to the host IP; ensure UDP `30490` (multicast `224.0.0.1`) and ports `30510/30511` are open |
| `address already in use` on 30510/30511/30490 | Another vsomeip app on the same host | Stop the other app or change the ports in the vsomeip config |
| Conversion `range-error` / `parse-error` in logs | Source bytes don't match the configured `someip_type`/`zenoh_type` (e.g. route says `uint8` but payload is `"12.5"`) | Fix the route's types in `mapping.json` to match what the sender actually emits |
| ECU reads garbage floats after switching `byte_order` | Source/dest byte order mismatch between the bridge and the ECU | Set `byte_order` on that route to match what the ECU expects (`native` or `big`); see design §13 |

---

## 8. Repository layout (where things are)

```
zenoh-someip-bridge/
├── CMakeLists.txt              # gateway + test tools + 2 ctest targets
├── config/
│   ├── mapping.json            # routes: types, scale, byte_order  ← edit this
│   └── vsomeip.gateway*.json   # SOME/IP networking (unicast, ports, SD)
├── docker/Dockerfile           # Ubuntu 22.04 amd64 build/run image
├── docs/
│   ├── payload-typing-design.md  # architecture, decisions, byte order §13
│   └── operations-guide.md       # this file
├── src/
│   ├── main.cpp                # loads mapping, starts bridges + router
│   ├── mapping.{hpp,cpp}       # config loader (types/scale/byte_order)
│   ├── zenoh_bridge.{hpp,cpp}  # Zenoh sub (z2s) + pub (s2z)
│   ├── someip_bridge.{hpp,cpp}  # SOME/IP handler (s2z) + notify (z2s)
│   ├── router.{hpp,cpp}        # variant dispatch by message type
│   └── payload/                # the conversion engine (pure std-lib)
│       ├── signal_type.h  byte_view.h  decoded_value.h
│       └── convert.{h,cpp}  payload_codec.{h,cpp}
├── tests/
│   ├── payload/test_convert.cpp       # ctest: payload_convert (213 checks)
│   ├── payload/test_mapping_flow.cpp   # ctest: mapping_flow (60 checks)
│   ├── run_integration.sh              # networked E2E (manual)
│   └── README.md
├── tools/                      # zenoh_pub, zenoh_sub, someip_test_service
└── third_party/                # prebuilt zenoh-c + vsomeip .so (LFS-tracked)
```

---

## 9. Cheat-sheet

```bash
# 1. fetch the real zenoh .so (once)
git lfs pull

# 2. build the image
docker build -t zenoh-someip-bridge -f docker/Dockerfile .

# 3. run the deterministic test gate (must be green)
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure

# 4. run the gateway (needs a reachable zenohd for client mode)
docker run --rm -it --network host \
  -e ZENOH_MODE=client -e ZENOH_CONNECT=tcp/127.0.0.1:7447 \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'

# 5. deploy detached with a custom config
docker run -d --name bridge --network host --restart unless-stopped \
  -v "$PWD/config:/opt/bridge/config:ro" \
  -e ZENOH_MODE=client -e ZENOH_CONNECT=tcp/<router>:7447 \
  zenoh-someip-bridge bash -c 'cd build && ./gateway'

# after editing config/mapping.json:
docker restart bridge
```