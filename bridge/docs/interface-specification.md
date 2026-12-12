# Interface specification — zenoh↔SOME/IP bridge

**Status:** contract for both integration teams. The bridge is fully
configuration-driven from `config/mapping.json`; this document mirrors it.
When the config and this doc disagree, **the config is the source of truth**.

The bridge connects two networks. Each signal has a **source** and a
**destination**, and a **direction**:

- **z2s (Zenoh → SOME/IP):** a Zenoh publisher sends → gateway converts → offers
  a SOME/IP event on service `4660`. The SOME/IP team subscribes.
- **s2z (SOME/IP → Zenoh):** a SOME/IP vECU offers service `3000` and notifies →
  gateway converts → publishes a Zenoh key. The Zenoh/app team subscribes.

**Message name:** the map names each signal by its `zenoh_key` (e.g.
`adas/adas_zone/distance`). That name leads every row below so both teams refer
to the same signal. `service_id` and `instance` are separate SOME/IP IDs:
`service_id` names *what* the service is, `instance` names *which copy* (a
service can run multiple instances). Here every service has a single instance,
`1`.

**Conversion rule:** same type both sides → raw-byte passthrough (zero-copy).
Different types → convert. Default byte order is `native` (host LE on x86_64);
set `"big"` per route in `config/mapping.json` if an ECU expects network order.

> Only **`adas/adas_zone/distance`** is proven end-to-end with the AAOS Android
> cluster (see `docs/e2e-android-adas-distance.md`). The others are configured
> contracts — confirm ranges/units against your ECUs.

**Transport:** all events are unreliable (`RT_UNRELIABLE`). Service discovery via
SD multicast `224.0.0.1:30490`. Gateway serves service `4660` on port `30511`,
vECU serves service `3000` on port `30513` (per `config/vsomeip.*.json`).

---

## 1. z2s — Zenoh → SOME/IP

Source = Zenoh key (a publisher). Destination = SOME/IP event the gateway offers.

> **Column groups:** Zenoh → `message`, `Zenoh type` · SOME/IP → `service_id`, `instance`, `event_group`, `event_id`, `SOME/IP type`

| message (Zenoh) | Zenoh type | service_id (SOME/IP) | instance (SOME/IP) | event_group (SOME/IP) | event_id (SOME/IP) | SOME/IP type | range / units |
|---|---|---|---|---|---|---|---|
| `vehicle/status/clock_status` | string | 4660 | 1 | 1 | 30500 | float32 | time in ms (input seconds ×1000) |
| `vehicle/status/velocity_status` | string | 4660 | 1 | 1 | 30501 | float32 | vehicle speed, km/h |
| `vehicle/control/delta_speed` | string | 4660 | 1 | 1 | 30502 | float32 | signed delta speed (special-cased in gateway) |
| `vcu/control/cc_engage_sts` | string | 4660 | 1 | 1 | 30503 | bool | 0 = disengaged, 1 = engaged |

## 2. s2z — SOME/IP → Zenoh

Source = SOME/IP event a vECU offers. Destination = Zenoh key the gateway publishes.

> **Column groups:** SOME/IP → `service_id`, `instance`, `event_group`, `event_id`, `SOME/IP type` · Zenoh → `message`, `Zenoh type`

| message (Zenoh) | service_id (SOME/IP) | instance (SOME/IP) | event_group (SOME/IP) | event_id (SOME/IP) | SOME/IP type | Zenoh type | range / units |
|---|---|---|---|---|---|---|---|
| `adas/cruise_control/target_speed` | 3000 | 1 | 1 | 30600 | float32 | float32 | cruise target speed, km/h (passthrough) |
| `adas/cruise_control/thruttle_req` | 3000 | 1 | 1 | 30601 | float32 | float32 | throttle request, 0.0..1.0 (passthrough) |
| `adas/adas_zone/distance` | 3000 | 1 | 1 | 30602 | **uint8** | **string** | **ADAS distance zone 0..3** |

---

## 3. Signal details (all messages)

One row per signal. `verified` marks whether the route has been proven
end-to-end with the AAOS Android cluster.

| message | dir | service_id | event_id | source type | dest type | range / units | semantics | verified |
|---|---|---|---|---|---|---|---|---|
| `vehicle/status/clock_status` | z2s | 4660 | 30500 | string | float32 | seconds → ms (×1000) | clock/uptime seconds | to verify |
| `vehicle/status/velocity_status` | z2s | 4660 | 30501 | string | float32 | km/h | vehicle speed | to verify |
| `vehicle/control/delta_speed` | z2s | 4660 | 30502 | string | float32 | signed delta speed | gateway special-cases dedup + reset | to verify |
| `vcu/control/cc_engage_sts` | z2s | 4660 | 30503 | string | bool | 0 / 1 | cruise-control engage state | to verify |
| `adas/cruise_control/target_speed` | s2z | 3000 | 30600 | float32 | float32 | km/h | cruise target speed (passthrough) | to verify |
| `adas/cruise_control/thruttle_req` | s2z | 3000 | 30601 | float32 | float32 | 0.0..1.0 | throttle request (passthrough) | to verify |
| `adas/adas_zone/distance` | s2z | 3000 | 30602 | uint8 | string | 0..3 | ADAS distance zone (0 = no obstacle, 1 = < 30 m, 2 = < 15 m, 3 = < 5 m) | **done** |

(All `instance = 1`, `event_group = 1`, `byte_order = native`.)

## 4. Proven signal — ADAS distance zone (deep dive)

| Field | Value |
|---|---|
| Message | `adas/adas_zone/distance` |
| Direction | s2z (SOME/IP → Zenoh) |
| service_id / instance / event_id | `3000` / `1` / `30602` |
| Source type (SOME/IP) | `uint8` (1 byte) |
| Dest type (Zenoh) | `string` (ASCII integer) |
| Valid range | 0, 1, 2, 3 → published as `"0"`, `"1"`, `"2"`, `"3"` |
| Semantics | 0 = no obstacle · 1 = obstacle < 30 m · 2 = < 15 m · 3 = < 5 m |
| Who classifies metres → zone | the vECU (the bridge converts types only) |
| App consumer | `ZenohClusterBinder`: `toIntOrNull()` → `WarningLevel::fromRaw(0..3)` → screen |
| Verified | done — E2E proven with AAOS cluster (`docs/e2e-android-adas-distance.md`) |

**Why not float32:** the app parses the payload with `toIntOrNull()` (a pure
integer parse). A float string like `"12.5"` returns `null` → the screen does not
update. The vECU must publish the **zone** (0..3), not raw metres.

---

## 5. Notes for the two teams

**SOME/IP team**
- **The gateway IS service `4660`** (instance 1) — it offers `4660` and notifies
  events 30500–30503 (z2s), and it **subscribes to service `3000`** (events
  30600–30602, s2z).
- **The ADAS ECU offers service `3000`** (instance 1, notifies events
  30600–30602) and **subscribes to service `4660`** (events 30500–30503).
- In short: gateway `4660` ⇄ ADAS ECU `3000` — each offers its own service and
  subscribes to the other's.
- Event `30602` is **1 byte uint8**, not 4 bytes.

**Zenoh / app team**
- Subscribe to the s2z messages in §2; publish to the z2s messages in §1.
- String messages carry ASCII. For `adas/adas_zone/distance` the payload is an
  ASCII integer `"0".."3"` — parse with an integer parse, not a float parse.
- `target_speed` / `thruttle_req` are raw float32 (4 bytes), NOT ASCII. Note:
  the AAOS cluster's `target_speed` handler does `toIntOrNull()`, so it expects
  an integer string — the current float32-passthrough contract does **not** match
  it. This is a known integration gap to resolve per deployment.

**Changing the contract**
- Edit `config/mapping.json` (types / `scale` / `byte_order` / IDs) and restart
  the gateway — no recompile. Then update this doc to match.