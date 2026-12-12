# Tests

The bridge has two layers of tests. The **deterministic** layer (ctest) is the CI
gate and runs fully offline. The **networked** layer (a shell script) exercises
the live Zenoh + SOME/IP stacks and is run manually when a Zenoh router and
SOME/IP multicast are available.

See `docs/payload-typing-design.md` for the architecture the tests verify.

## 1. Deterministic tests (ctest) — the CI gate

These do not need Zenoh, SOME/IP, or a running router. They link only the pure
C++ payload engine and the mapping loader.

| ctest name | Source | What it checks |
|---|---|---|
| `payload_convert` | `tests/payload/test_convert.cpp` | The conversion engine: same-type zero-copy borrow (every type, under **both** byte orders), all z2S conversions (string→uint8/int32/float32/bool), all s2z conversions (float32/uint8/bool→string), float passthrough, round trip, `scale`, range/parse/trailing/bad-bool/size errors, and typed wire order under **both `ByteOrder::Native` and `ByteOrder::BigEndian`**. 213 checks. |
| `mapping_flow` | `tests/payload/test_mapping_flow.cpp` | Integration: loads the **real** `config/mapping.json` and runs the exact `convert_payload()` call each bridge makes per route, asserting the produced bytes match the route's configured byte order. With the shipped config (`byte_order: native`) z2S float32 routes produce native-LE bytes and s2Z routes convert float32/uint8→string for text-based VCU and Android consumers; also asserts `byte_order` loads as `Native` and that `BigEndian` changes the bytes. Checks also cover radar distance and warning-level routes. |

### Build & run inside Docker (Ubuntu x86_64 — the supported target)

```bash
git lfs pull                                      # fetch the real libzenohc.so
docker build -t zenoh-someip-bridge -f docker/Dockerfile .

# run only the deterministic gate
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure
```

Expected:
```
1: checks=213 failures=0
1/2 Test #1: payload_convert ..................   Passed
2: mapping_flow: checks=58 failures=0
2/2 Test #2: mapping_flow .....................   Passed
100% tests passed, 0 tests failed out of 2
```

### Build & run natively on an Ubuntu x86_64 host

```bash
git lfs pull
cmake -S . -B build && cmake --build build -j
ctest --test-dir build --output-on-failure
```

> Note: the engine uses floating-point `std::from_chars`, which Apple libc++ does
> not provide. The Mac cannot build/run these tests; use the Ubuntu Docker image
> or an Ubuntu host.

## 2. Networked end-to-end test (manual)

`tests/run_integration.sh` orchestrates a live run: a Zenoh router (`zenohd`),
the `gateway`, the `someip_test_service`, and the `zenoh_pub`/`zenoh_sub` tools,
then greps the output for the expected converted bytes/strings.

This is **environment-dependent** (requires a reachable `zenohd` and SOME/IP
multicast) and is **not** the CI gate — the two ctest cases above are. Use it for
a full stack smoke when the hardware/network is available.

```bash
# From the repo root, on an Ubuntu x86_64 host (or inside the Docker image):
ZENOH_CONNECT=tcp/127.0.0.1:7447 ./tests/run_integration.sh
```

Prerequisites the script expects on `PATH`:
- `zenohd` (the Zenoh router) — install from the Zenoh release, or run a
  container: `docker run --rm --net=host eclipse/zenohd zenohd`
- the built binaries under `build/`: `gateway`, `someip_test_service`,
  `zenoh_pub`, `zenoh_sub` (the script builds them if `build/` is missing).

What the networked test asserts (mirrors the deterministic cases):
- z2S `clock_status` string `"2.0"` → SOME/IP float32 with `scale 1000` →
  big-endian `44 fa 00 00` (2000.0 ms).
- z2S `velocity_status` string `"12.5"` → SOME/IP float32 → `41 48 00 00`.
- z2S `cc_engage_sts` string `"true"` → SOME/IP bool → `01`.
- s2Z SOME/IP float32 `41 48 00 00` → Zenoh string `"12.5"` at the subscriber.

If any expected byte/string is absent from the captured logs, the script prints
which assertion failed and exits non-zero.

## 3. What is NOT tested here

- `delta_speed` runtime behaviour (de-dup + delayed reset pulse) is intentionally
  special-cased in `someip_bridge.cpp::publish` and is covered by manual smoke,
  not by these automated cases (its configured types are exercised by
  `mapping_flow`).
- Performance / allocation profiling — the design doc (`§6`) documents the
  allocation budget; no benchmark harness is included.