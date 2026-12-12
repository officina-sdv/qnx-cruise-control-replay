# Configurable typed payload conversion — design

## 1. Problem

The gateway ECU bridges two networks: **Zenoh** and **SOME/IP**. Payloads are not
always the same type on both sides. The motivating case: a Zenoh publisher sends
the ASCII string `"32"`, but a SOME/IP ECU expects a typed `uint8` — the byte
`0x20`. Sending the raw string bytes `0x33 0x32` (`"32"`) is wrong; the ECU reads
`0x33` as the value `51`. Likewise SOME/IP may emit a `float32` (e.g. `12.5`) and
a Zenoh consumer wants the string `"12.5"` — or, with matching types on both
sides, the raw float bytes pass through unchanged. The **byte order** of typed
scalars (≥2 bytes) is itself configurable per route: host-native
(little-endian on x86_64, the default — matches the original bridge) or
big-endian (network byte order, proper SOME/IP). See §13 *Byte order*.

Before this work, conversion was a chain of hardcoded `if (zenoh_key == ...)`
blocks in `someip_bridge.cpp::publish` (and a log-only string decode on the S2Z
side). It was implicit, duplicated, string-allocating, not configurable, and
asymmetric — raw bytes were forwarded on S2Z while z2S parsed strings.

## 2. Goal

Make conversion **fully configuration-driven on both networks**, with:

- **Exception safety at runtime** — no throw on the hot path.
- **Least possible allocation** while the bridge runs.
- **Zero-copy of data** where the types match.
- A **bridge-wide document** (this file) of the choices, architecture, and how to
  run the tests.
- **Unit tests** of the engine and **integration tests** of the config + engine.

## 3. Decisions

1. **Two signal types per route + a byte order.** Every route in
   `config/mapping.json` declares `someip_type` **and** `zenoh_type` (both a
   `SignalType`, default `string`), an optional `scale` (float routes, default
   `1.0`), and an optional `byte_order` (default `native`). Per message the bridge
   converts source-type → dest-type. **Same type on both sides → copy and send**
   (zero-copy passthrough); **different types → convert.** `byte_order` selects
   how typed scalars (≥2 bytes) are read/written on that route — orthogonal to the
   types; strings and same-type passthrough are untouched by it (see §13).

2. **Each bridge converts only to its own network's type.** A bridge owns the
   subscriber *and* the publisher on its own network. The **subscriber** enqueues
   **raw** bytes from its network (no conversion). The **publisher** converts from
   the other network's type **to its own network's type**. This is the
   single-responsibility model:

   | Direction | Subscriber (raw) | → queue | Publisher (converts to its own type) |
   |---|---|---|---|
   | z2S (Zenoh→SOME/IP) | zenoh_bridge Zenoh sub → raw `zenoh_type` | `Z2SMessage` | someip_bridge SOME/IP pub → `zenoh_type → someip_type` |
   | s2Z (SOME/IP→Zenoh) | someip_bridge SOME/IP handler → raw `someip_type` | `S2ZMessage` | zenoh_bridge Zenoh pub → `someip_type → zenoh_type` |

3. **C++17-safe codec.** The project is C++17 (`CMAKE_CXX_STANDARD 17`), so the
   engine uses only C++17 facilities: `std::from_chars` / `std::to_chars`
   (`<charconv>`), `std::string_view`, `std::memcpy` for float bit patterns. It
   deliberately does **not** use `std::span` / `std::expected` / `std::bit_cast` /
   `std::byteswap` (C++20/23), to avoid bumping the standard or risk to the
   zenoh/vsomeip headers. `ByteView {ptr,size}` substitutes for `std::span`;
   `ConvertResult {err,ByteView}` substitutes for `std::expected`.

4. **No per-message allocation on the hot path.** The engine is `noexcept` and
   returns errors (never throws). `std::from_chars` is `noexcept` (ISO
   `[charconv.from.chars]`: "Throws: Nothing."). Decoding builds a small tagged
   union (`DecodedValue`) **by value** — no heap. Cross-type output is written into
   a **thread-local scratch buffer** (≤8 typed bytes or ≤32 ASCII bytes), reused
   per thread. The z2S SOME/IP notify reuses **one** `vsomeip::payload` created at
   init. Same-type z2S **moves** the message vector into that payload (zero byte
   copy). The one unavoidable copy is Zenoh's `as_vector()` at the subscriber
   hand-off into the queue.

## 4. Architecture & lifecycle

The gateway is one process (`main.cpp`) with four cooperating components and a
single lock-free queue between the receive side and the publish side. **Two
independent feeders** put messages on the queue — the zenoh_bridge subscriber
(emits **only** `Z2SMessage`) and the someip_bridge subscriber (emits **only**
`S2ZMessage`) — and the **Router dispatches by message variant, never by
source**: a `Z2SMessage` always goes to the SOME/IP publisher, a `S2ZMessage`
always goes to the Zenoh publisher. A message never reaches the publisher of the
network it came from.

```mermaid
flowchart LR
    ZNET[(Zenoh network)]
    SNET[(SOME/IP network)]

    subgraph ZB[zenoh_bridge]
        ZBsub["subscriber (z2S)<br/>emits Z2SMessage ONLY<br/>raw zenoh_type bytes, NO convert"]
        ZBpub["publisher (s2Z)<br/>converts someip_type -> zenoh_type"]
    end

    subgraph SB[someip_bridge]
        SBsub["subscriber (s2z) handler<br/>emits S2ZMessage ONLY<br/>raw someip_type bytes, NO convert"]
        SBpub["publisher (z2S)<br/>converts zenoh_type -> someip_type<br/>reuses ONE vsomeip payload"]
    end

    Q[["BlockingConcurrentQueue<br/>variant&lt;Z2SMessage, S2ZMessage&gt;<br/>lock-free MPMC, 65536"]]
    R{{"Router (1 thread)<br/>std::visit by TYPE, not source<br/>Z2S -> SB.publish  |  S2Z -> ZB.publish"}}

    ZNET -->|"put(zenoh_key)"| ZBsub
    SNET -->|"notify svc,inst,evt"| SBsub

    ZBsub -->|Z2SMessage| Q
    SBsub -->|S2ZMessage| Q

    Q -->|wait_dequeue| R

    R -->|Z2SMessage| SBpub
    R -->|S2ZMessage| ZBpub

    SBpub -->|"notify (route byte order)"| SNET
    ZBpub -->|"put string / bytes"| ZNET
```

Key invariants the diagram enforces:

- Each bridge **subscriber** emits exactly **one** message type: zenoh_bridge
  sub → `Z2SMessage`; someip_bridge sub → `S2ZMessage`. Neither subscriber
  converts; both forward raw bytes + the route's resolved type tags.
- The **Router** is a pure dispatcher on the variant: `Z2SMessage` →
  `someip_bridge->publish` (the SOME/IP publisher); `S2ZMessage` →
  `zenoh_bridge->publish` (the Zenoh publisher). It never routes a message to the
  publisher of its origin network — so a Zenoh-origin message is dispatched to the
  SOME/IP publisher **only**, and a SOME/IP-origin message to the Zenoh publisher
  **only**.
- Each bridge **publisher** converts only to **its own** network's type:
  someip_bridge pub `zenoh_type→someip_type`; zenoh_bridge pub
  `someip_type→zenoh_type`.

Component responsibilities:

- **`main.cpp`** loads `config/mapping.json` (`load_mapping` → `parse_signal_type`
  resolves every route's `someip_type`/`zenoh_type`/`scale` once, at startup),
  creates the queue, starts both bridges, then starts the `Router`.
- **`zenoh_bridge`** owns the Zenoh session: a **subscriber** for every z2S key
  and a **publisher** for every s2Z key.
- **`someip_bridge`** owns the vsomeip application: a **subscriber** (message
  handler) for every s2Z event and a **publisher** (notifier) for every z2S
  event. It creates **one** `vsomeip::payload` at init and reuses it for every
  notify.
- **`Router`** is one thread that `wait_dequeue`s `GatewayMessage` (a
  `std::variant` of `Z2SMessage`/`S2ZMessage`) and `std::visit`s it to the right
  publisher. No route lookup on the hot path — the resolved type tags and scale
  ride the message.
- **`moodycamel::BlockingConcurrentQueue`** is the only crossing point between
  the receive thread(s) and the publish thread; it is lock-free and MPMC.

### 4.1 Startup & configuration (sequence)

```mermaid
sequenceDiagram
    autonumber
    participant main
    participant M as mapping.cpp
    participant ZB as zenoh_bridge
    participant SB as someip_bridge
    participant Q as queue (BCCQ)
    participant R as Router

    main->>M: load_mapping("../config/mapping.json")
    Note over M: For each route: parse_signal_type(someip_type),<br/>parse_signal_type(zenoh_type), scale, byte_order.<br/>Unknown string -> Str + warning. Never throws.
    M-->>main: Mapping { z2s[], s2z[] } (types resolved once)

    main->>Q: new BlockingConcurrentQueue(65536)

    main->>ZB: start_subscriptions(z2s, Q)
    Note over ZB: Open Zenoh session (ZENOH_MODE/ZENOH_CONNECT).<br/>For each z2s route: declare_subscriber(zenoh_key).<br/>Callback carries zenoh_type/someip_type/scale/byte_order on Z2SMessage.

    main->>SB: start(s2z, z2s, Q)
    Note over SB: init(): create vsomeip app + ONE reused payload_out_.<br/>For each s2z: register_message_handler (raw enqueue) +<br/>request_event, then subscribe later in the availability<br/>handler when the service becomes available.<br/>For each z2s: offer_service/offer_event.<br/>Start app_ on its own thread.

    main->>R: Router(zb, sb, Q) then R.start()
    Note over R: Spawn router thread:<br/>loop: wait_dequeue -> std::visit -> publish
    main->>main: idle loop (Ctrl+C to exit)
```

### 4.2 z2S flow — Zenoh -> SOME/IP (subscriber raw, publisher converts to SOME/IP)

The **zenoh_bridge subscriber** forwards the **raw** Zenoh bytes (no conversion)
as a `Z2SMessage`. The **Router** dispatches `Z2SMessage` to the
**someip_bridge publisher**, which converts `zenoh_type -> someip_type` because
SOME/IP is its own network.

```mermaid
sequenceDiagram
    autonumber
    participant ZP as Zenoh publisher
    participant ZB as zenoh_bridge (sub)
    participant Q as queue
    participant R as Router
    participant SB as someip_bridge (pub)
    participant ECU as SOME/IP ECU

    ZP->>ZB: put(zenoh_key, Bytes)            %% e.g. "12.5" (string)
    Note over ZB: as_vector() -> 1 copy (unavoidable).<br/>Build Z2SMessage: raw zenoh_type bytes,<br/>zenoh_type, someip_type, scale, ids. NO conversion here.
    ZB->>Q: enqueue(Z2SMessage)               %% lock-free

    R->>Q: wait_dequeue()                      %% blocks until ready
    Q-->>R: Z2SMessage
    Note over R: std::visit -> Z2SMessage branch<br/>(dispatch by TYPE, not by source)
    R->>SB: publish(svc, inst, evt, move(payload),<br/>zenoh_type, someip_type, scale, byte_order, zenoh_key)

    alt zenoh_key == "vehicle/control/delta_speed"
        Note over SB: Retained special-case:<br/>float parse + de-dup + delayed reset pulse.<br/>Returns before the generic path.
    else generic config-driven path
        alt zenoh_type == someip_type
            Note over SB: ZERO-COPY: payload_out_->set_data(move(data))<br/>steals the buffer (no byte copy).
        else zenoh_type != someip_type
            Note over SB: convert_payload(zenoh_type->someip_type) into<br/>thread-local scratch (up to 8 typed / 32 ASCII).<br/>set_data(scratch, n) - small copy into reused payload.
        end
        SB->>ECU: app_->notify(svc, inst, evt, payload_out_)  %% wire bytes in the route byte order
    end
```

### 4.3 s2Z flow — SOME/IP -> Zenoh (subscriber raw, publisher converts to Zenoh)

The **someip_bridge subscriber** (message handler) forwards the **raw** SOME/IP
bytes (no conversion) as an `S2ZMessage`. The **Router** dispatches `S2ZMessage`
to the **zenoh_bridge publisher**, which converts `someip_type -> zenoh_type`
because Zenoh is its own network. This is the correction to the earlier (wrong)
design that did both conversions in someip_bridge.

```mermaid
sequenceDiagram
    autonumber
    participant ECU as SOME/IP ECU
    participant SB as someip_bridge (sub)
    participant Q as queue
    participant R as Router
    participant ZB as zenoh_bridge (pub)
    participant ZS as Zenoh subscriber

    ECU->>SB: notify(svc, inst, evt, payload)   %% e.g. float32 raw bytes 00 00 48 41 (12.5f, native LE)
    Note over SB: Build S2ZMessage: raw someip_type bytes,<br/>someip_type, zenoh_type, scale, byte_order, ids. NO conversion here.
    SB->>Q: enqueue(S2ZMessage)                  %% lock-free

    R->>Q: wait_dequeue()
    Q-->>R: S2ZMessage
    Note over R: std::visit -> S2ZMessage branch<br/>(dispatch by TYPE, not by source)
    R->>ZB: publish(zenoh_key, move(payload),<br/>someip_type, zenoh_type, scale, byte_order)

    alt someip_type == zenoh_type
        Note over ZB: ZERO-COPY: Bytes(move(raw bytes))<br/>steals the buffer (no byte copy).<br/>Default config: float32 to float32 passthrough<br/>(matches the original bridge raw-byte forward).
    else someip_type != zenoh_type
        Note over ZB: convert_payload(someip_type->zenoh_type) into<br/>thread-local scratch, copy up to 8 typed / 32 ASCII into a vector,<br/>then Bytes(move(vector)). e.g. float32 -> string gives "12.5".
    end
    ZB->>ZS: session.put(zenoh_key, Bytes)        %% raw float32 bytes (passthrough) or "12.5" (string)
```

### 4.4 Why each conversion lives where it does

Each bridge's **publisher** is the only thing that emits onto its own network, so
it is the only place that must speak *that network's* type. The **subscriber**
just forwards whatever its network handed it — raw bytes plus the route's type
tags. This keeps one conversion per message, in exactly one place, owned by the
bridge responsible for the destination network:

| Message | Subscriber (raw) | Publisher (converts to its own type) |
|---|---|---|
| z2S | zenoh_bridge Zenoh sub | someip_bridge SOME/IP pub: `zenoh_type -> someip_type` |
| s2Z | someip_bridge SOME/IP handler | zenoh_bridge Zenoh pub: `someip_type -> zenoh_type` |

## 5. The conversion engine — `src/payload/`

Pure standard library, no zenoh/vsomeip dependency (so it unit-tests offline).

- **`signal_type.h`** — `enum class SignalType : std::uint8_t { Str, U8, U16, U32,
  U64, I16, I32, I64, F32, F64, Bool }`. Scoped enum (no implicit int, ISO
  `[dcl.enum]`; AUTOSAR A7-x); one-byte tag cheap to carry through the queue.
  `constexpr SignalType parse_signal_type(std::string_view) noexcept` runs only at
  config load; unknown strings → `Str` (passthrough) with a logged warning — a
  typo never crashes load. Accepts long (`uint32`/`float32`) and short (`u32`/
  `f32`) names plus `float`/`double` aliases.

- **`byte_view.h`** — `struct ByteView { const std::uint8_t* data; std::size_t
  size; }`, trivial non-owning view (C++17 substitute for `std::span<const
  uint8_t>`, ISO `[span.overview]`).

- **`decoded_value.h`** — `struct DecodedValue`, a tagged union by value: `Bool`,
  `UInt` (uint64), `SInt` (int64), `Float` (double; F32 widened losslessly),
  `StrView` (borrowed `std::string_view`, zero copy until a typed destination
  forces a parse). Never allocates.

- **`convert.{h,cpp}`** — the engine, all `[[nodiscard]] noexcept`:
  - `decode(src, src_type, order) -> ConvertErr` (out-param `DecodedValue&`): `Str`
    borrows the view; `Bool`/integers/floats are read in the route's `ByteOrder` —
    **Native** via `std::memcpy` (host, little-endian on x86_64; the default,
    matching the original bridge) or **BigEndian** via manual shifts (network byte
    order, no `htonl`). Float bits via `std::memcpy`. Returns `SrcSizeMismatch` if
    the length ≠ the type's wire size.
  - `encode(value, dst_type, scratch, scale, order) -> ConvertResult`: `Str`
    formats into scratch via `std::to_chars` (or borrows for `StrView→Str`);
    integers parse from a string source with `std::from_chars` into the **exact**
    destination width (range check for free — `errc::result_out_of_range` →
    `RangeError`) and write in `order`; `F32`/`F64` apply `scale`, reject
    non-finite, write the bit pattern in `order`.
  - `convert(src, src_type, dst_type, scratch, scale, order) -> ConvertResult`: if
    `src_type == dst_type` → **zero-copy borrow** of `src` (byte order is
    irrelevant — raw bytes untouched); else `decode → encode` into `scratch` using
    `order` on both sides.
  - **Byte order is orthogonal to type.** Both `Native` and `BigEndian` helpers
    (`put_native`/`get_native`, `put_be`/`get_be`) are always compiled in and
    dispatched by `put_order`/`get_order` from the route's `ByteOrder`. Selecting
    big-endian for a route is a config edit — no code change (see §13).

- **`payload_codec.{h,cpp}`** — thin facade: a `thread_local` scratch buffer (one
  per thread, reused) and `convert_payload(...)` that hides the scratch from
  callers. The zenoh-receive thread and the router/SOME/IP-send thread each own a
  private scratch with no locking.

### Error model

`enum class ConvertErr : std::uint8_t { Ok, ParseError, RangeError, TrailingChars,
SrcSizeMismatch, Truncation, BadBoolToken }`. Errors are returned, never thrown
(AUTOSAR A5-2). On the hot path an error is logged and the message is dropped.

## 6. Allocation budget & zero-copy

### 6.1 Allocation budget (hot path)

| Site | Alloc | Copy |
|---|---|---|
| Zenoh `as_vector()` (subscriber → queue hand-off) | 1 (unavoidable) | 1 |
| z2S same-type (move into reused payload) | 0 | 0 (buffer stolen) |
| z2S cross-type (≤8 B typed / ≤32 B ASCII → reused payload) | 0 (thread-local scratch) | 1 |
| s2z same-type (move raw bytes into `Zenoh::Bytes`) | 0 | 0 (buffer stolen) |
| s2z cross-type (≤8/32 B into a small buffer → `Zenoh::Bytes`) | 1 (bounded ≤32 B) | 1 |
| `vsomeip::payload` object (z2S) | one-time at init, reused | — |

`Zenoh::Bytes(std::vector<uint8_t>&&)` and `vsomeip::payload::set_data(vector&&)`
steal the buffer (true move, no byte copy) — that is the same-type zero-copy path.
The remaining per-message allocations are the one `as_vector()` copy and, for
cross-type s2z only, one ≤32-byte buffer — both bounded and documented.

### 6.2 How zero-copy is achieved

"Zero-copy" here means **no byte-level memcpy of the payload on the hot path**
when the source and destination types match. It is achieved in three places:

1. **Borrow on same-type convert.** `convert()` returns a `ByteView` that points
   straight at the *source* buffer when `src_type == dst_type` — it does not
   copy. The unit test asserts this: `res.bytes.data == src.data()`. The caller
   then hands that pointer/size to the network API.

2. **Move the owning buffer into the network object.** Both network APIs accept
   an owning `std::vector<uint8_t>&&` and **steal** its heap allocation:
   - z2S same-type: `payload_out_->set_data(std::move(data))` — vsomeip takes
     ownership of the vector's buffer. No byte copy; the vector's internal
     pointer simply moves into the reused payload.
   - s2z same-type: `zenoh::Bytes(std::move(bytes))` — the Zenoh `Bytes` takes
     ownership of the vector's buffer. No byte copy.
   This is a true C++ move (the source vector is left empty; the destination
   points at the same allocation), not a copy-then-destroy.

3. **Reused, single allocation for the SOME/IP payload.** `payload_out_` is
   created **once** at `init()` and reused for every notify. There is no
   `create_payload()` per message — the only object allocated per message is the
   message struct on the queue, and that moves through the lock-free queue.

The one unavoidable copy is Zenoh's `as_vector()` at the subscriber hand-off
into the queue — the Zenoh sample owns its buffer, so the bridge must take an
owned copy to put it on the queue. That copy is the receive-side boundary; from
the queue onward the buffer is moved, never re-copied.

### 6.3 Rules followed for zero-copy (and minimal allocation)

These are the doctrine rules applied throughout the hot path; each maps to the
constraint "least allocation at runtime + zero-copy of data":

1. **No `std::string` / no `std::stof` / no growing container on the hot path.**
   Parsing uses `std::from_chars` over a `std::string_view` (no allocation); the
   decoded value is a by-value tagged union (`DecodedValue`), not a heap object.
2. **No per-message heap allocation in the engine.** Cross-type output is written
   into a `thread_local` scratch buffer (≤8 typed bytes or ≤32 ASCII bytes),
   reused per thread. The engine returns a non-owning `ByteView` into that
   scratch, not an owning buffer.
3. **Same-type → borrow, never copy.** `convert()` returns a view of the source
   when types match; the caller moves the *owning* source buffer into the network
   object. No intermediate copy exists.
4. **Cross-type → one small, bounded copy into a reused object.** The converted
   bytes (≤8/≤32) are copied once into the reused `vsomeip::payload` (z2S) or a
   small `vector` moved into `zenoh::Bytes` (s2z). The bound is compile-time
   constant (`kMaxTypedBytes` / `kMaxStringChars`).
5. **One payload object, created at init, reused forever.** `payload_out_` is
   never re-created; `set_data` re-points/replaces its content. This removes the
   per-message `create_payload()` allocation the old code did.
6. **Move semantics across the only queue crossing.** The message's `payload`
   vector is `std::move`d into the queue and `std::move`d out to the publisher —
   one buffer, moved, not copied, across the receive→publish boundary.
7. **No throw on the hot path.** The engine is `noexcept` and returns
   `ConvertResult`; `std::from_chars` is `noexcept`. A conversion error is logged
   and the message dropped — never an exception (which would force unwind and
   leave the reused payload / scratch in a consistent-but-reallocated state).
8. **No locking on the convert path.** The scratch is `thread_local`, so the
   zenoh-receive thread and the router/SOME/IP-send thread each have a private
   scratch with no mutex contention.
9. **No route lookup on the hot path.** The resolved `someip_type`/`zenoh_type`/
   `scale` ride the message through the queue, so the publisher never re-parses
   or re-searches the config — the string→enum resolution happens exactly once,
   at startup (`parse_signal_type`).

## 7. Mapping config

`config/mapping.json` — each route declares `zenoh_type`, `someip_type`,
optional `scale`, and optional `byte_order` (default `native`). The shipped
routes:

- `clock_status` — `string → float32`, `scale 1000` (s → ms), `byte_order: native`.
- `velocity_status` — `string → float32`, `byte_order: native`.
- `cc_engage_sts` — `string → bool` (1 byte; byte order irrelevant), `byte_order: native`.
- `delta_speed` — `string → float32` (informational; see §8), `byte_order: native`.
- s2z `target_speed`, `thruttle_req` — `float32 → float32` (same type both sides →
  **raw byte passthrough**, matching the original bridge which forwarded raw
  SOME/IP bytes to Zenoh unchanged), `byte_order: native`.

`mapping.cpp` reads the optional keys with safe defaults; a bare legacy `"type"`
key aliases `someip_type` (z2s) / `zenoh_type` (s2z) so old configs still load.
Unknown type strings log a warning and fall back to `string`; unknown `byte_order`
values log a warning and fall back to `native` — never throw. Accepted
`byte_order` values (case-insensitive): `native`/`le`/`little`/`little-endian`
→ `Native`; `big`/`be`/`big-endian`/`network` → `BigEndian`.

**Changing the bytes an ECU receives is a config edit** — no recompile. See
§13 *Byte order* for the trade-offs, a worked big-endian-vs-native example, the
ECU impact table, and copy-paste config snippets.

## 8. Retained special case — `delta_speed`

`delta_speed` carries stateful business logic (de-duplication of repeated values
and a delayed reset pulse to `0.0`). That logic is intentionally kept out of the
generic engine and stays special-cased in `someip_bridge.cpp::publish`, which
returns before the generic conversion path. Its configured types are
informational. `NotifyFloatEvent` is left as-is (future cleanup). This limits the
blast radius of the change to one documented route.

## 9. AUTOSAR / ISO alignment

- **A5-2** — no exceptions on the hot path; `noexcept` + returned errors.
- **A0-1 / A4-5 / A5-0** — fixed-width `<cstdint>` types; no UB (float bits via
  `std::memcpy`, byte aliasing respected, ISO `[basic.lval]`).
- **A7-x** — scoped `enum class` with fixed underlying type.
- **A8-4 / A12-x** — `[[nodiscard]]` on encode/decode/convert; in/out parameters
  where a value is returned alongside a status.
- **A18-x** — bounded, reused allocation (thread-local scratch, one reused
  payload); the `as_vector()` copy is the one documented relaxation (sealed
  zenoh API boundary).
- **M0-x** — `[[nodiscard]]` on all engine entry points.

## 10. C++ knowledge base citations

The design was validated against the local `cpp_knowledge` RAG (C++ working draft
N5050, Core Guidelines):

- `28_text.md` `[charconv.from.chars]` — `from_chars` is `noexcept`, range via
  `errc::result_out_of_range`; used for integer/float parsing.
- `22_utilities.md` `[expected]` / `[bit]` — rationale for NOT using
  `std::expected`/`std::bit_cast` (C++23); `ConvertResult`/`std::memcpy` used
  instead for C++17.
- `23_containers.md` `[span]` — `ByteView` is the C++17 non-owning substitute.
- `17_support.md` `[cstdint.syn]` — fixed-width wire types.
- `09_dcl.md` `[dcl.enum]` / `[dcl.init.list]` — scoped enum, narrowing rules.
- `06_basic.md` — byte aliasing / `memcpy` for type punning.
- `27_strings.md` `[string.view]` — `std::string_view` borrow semantics.

## 11. Build & run

The bridge targets **Ubuntu x86_64** (Linux / glibc / libstdc++). The vendored
`third_party/{zenoh,vsomeip}` are prebuilt Linux x86-64 `.so`; `libzenohc.so` is
**git-lfs**-tracked, so run `git lfs pull` at the repo root before building.
A Docker image (`docker/Dockerfile`, `--platform=linux/amd64`) provides a
ready Ubuntu 22.04 toolchain + boost:

```bash
git lfs pull                                  # fetch the real libzenohc.so
docker build -t zenoh-someip-bridge -f docker/Dockerfile .
```

The Zenoh mode/connect endpoint are configurable via env (`ZENOH_MODE`,
`ZENOH_CONNECT`) so the gateway can target a local router in tests; defaults
preserve the production endpoint.

## 12. Tests

### Unit test — `tests/payload/test_convert.cpp` (ctest `payload_convert`)
Self-contained, no external framework, no zenoh/vsomeip. Covers same-type
zero-copy borrow (every type, under **both** byte orders), all z2S conversions
(string→uint8/int32/float32/bool), all s2z conversions (float32/uint8/bool→string),
float passthrough, round trip, `scale`, range/parse/trailing/bad-bool/size errors,
and the **typed wire order under both `ByteOrder::Native` and
`ByteOrder::BigEndian`** (e.g. 12.5f → `00 00 48 41` native vs `41 48 00 00`
big-endian). 213 checks.

### Integration test — `tests/payload/test_mapping_flow.cpp` (ctest `mapping_flow`)
Loads the **real** `config/mapping.json` and runs the exact `convert_payload()`
call each bridge makes per route, asserting the produced bytes match the route's
configured byte order. With the shipped config (`byte_order: native`) the z2S
float32 routes produce native-LE bytes and the s2Z `target_speed`/`thruttle_req`
routes are raw float32→float32 passthrough (borrow returns the input pointer). It
also asserts the `byte_order` field loads as `Native` for every route and that
switching to `BigEndian` actually changes the bytes. 60 checks. This catches
config↔engine wiring bugs (e.g. a type string the parser does not recognise
silently falling back to passthrough) that the pure unit test cannot.

Run both:
```bash
docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure
```

### Networked end-to-end — `tests/run_integration.sh`
Orchestrates a live `zenohd` router + `gateway` + `someip_test_service` +
`zenoh_pub`/`zenoh_sub` and asserts byte/string round trips. See
`tests/README.md`. This is environment-dependent (requires a Zenoh router and
SOME/IP multicast reachability) and is run manually; the two ctest cases above
are the deterministic CI gate.

See `tests/README.md` for full instructions. For the complete build → test → E2E →
Docker-deploy runbook see **`docs/operations-guide.md`**.

## 13. Byte order — native vs big-endian, ECU impact & how to change the config

`byte_order` is the third per-route knob (after `someip_type`/`zenoh_type` and
`scale`). It selects how **typed scalars of 2 bytes or more** are serialized on
the wire. It is **orthogonal to the signal type** and **irrelevant for strings
and same-type passthrough** (those forward raw bytes verbatim). Both orders are
always compiled into the engine, so switching is a **config edit — no recompile**.

### 13.1 What `byte_order` does and does not affect

| Payload kind | Affected by `byte_order`? | Why |
|---|---|---|
| `string` (either side) | No | ASCII bytes have no endianness; forwarded/format verbatim. |
| Same type both sides (passthrough) | No | Raw bytes are borrowed and forwarded untouched — no decode/encode. |
| `uint8` / `bool` | No | Single byte — no byte order to choose. |
| `uint16`/`uint32`/`uint64`, `int16`/`int32`/`int64`, `float32`/`float64` (cross-type) | **Yes** | The engine reads the source and writes the destination in this order. |

So `byte_order` only matters on a **cross-type** route where at least one side is
a multi-byte typed scalar. On the shipped config that is exactly the four z2S
routes (`string → float32`/`bool`); the two s2Z routes are same-type passthrough
and ignore it.

### 13.2 The two options

- **`native` (default).** Host byte order via `std::memcpy` — little-endian on the
  x86_64 target. **This matches the original bridge**, which wrote floats with
  `memcpy(&value)` and forwarded raw SOME/IP bytes on s2Z. Choosing `native`
  means **external ECUs receive the exact same bytes they did before this
  refactor** — zero behavioural change. This is why it is the default.
- **`big` (big-endian / network byte order).** Most-significant byte first, via
  manual shifts (C++17-safe; no `htonl`/`std::byteswap`). This is **proper SOME/IP
  wire order** — the SOME/IP specification serializes payload scalars in network
  byte order. Choose `big` for a route when the receiving ECU actually expects
  network-byte-order scalars (e.g. a standards-conformant SOME/IP stack, or an ECU
  ported from a big-endian platform).

> **Impact of the choice:** `native` = byte-for-byte compatibility with the
> existing ECUs (no migration). `big` = standards-conformant SOME/IP, but the ECU
> on that route must be changed/confirmed to read big-endian — otherwise it will
> misread every multi-byte scalar (e.g. `12.5f` read as `4.59e-41` instead of
> `12.5`). Pick per route; the two can coexist in one config.

### 13.3 Big-endian vs native — worked examples

Same value, two wire encodings (the IEEE-754 / two's-complement bit pattern is
identical; only the byte sequence differs):

| Signal type | Value | IEEE / bit pattern | `byte_order: big` (network) | `byte_order: native` (host LE on x86_64) |
|---|---|---|---|---|
| `float32` | `12.5` | `0x41480000` | `41 48 00 00` | `00 00 48 41` |
| `float32` | `2000.0` (clock_status `"2.0"` × 1000) | `0x44FA0000` | `44 FA 00 00` | `00 00 FA 44` |
| `float32` | `5.0` (delta_speed) | `0x40A00000` | `40 A0 00 00` | `00 00 A0 40` |
| `float32` | `50.0` (thruttle_req) | `0x42480000` | `42 48 00 00` | `00 00 48 42` |
| `int32` | `-123456` | `0xFFFE1DC0` | `FF FE 1D C0` | `C0 1D FE FF` |
| `uint32` | `16909060` | `0x01020304` | `01 02 03 04` | `04 03 02 01` |
| `uint16` | `4660` | `0x1234` | `12 34` | `34 12` |
| `uint8` / `bool` | `32` / `true` | `0x20` / `0x01` | `20` / `01` | `20` / `01` (single byte — order-independent) |

These exact pairs are asserted in `tests/payload/test_convert.cpp`
(`test_*_native` + `test_*_big`) so a regression in either order is caught.

### 13.4 ECU impact — what changes externally

The governing intent is *"nothing changes on the external bridges; data types are
kept as they were."* The default config achieves exactly that. This table states
what each knob changes **externally** (what the OTHER side receives), so you can
decide deliberately:

| Config change | z2S: what the SOME/IP ECU receives | s2Z: what the Zenoh consumer receives | vs. original bridge |
|---|---|---|---|
| **Default** (`byte_order: native`, s2Z `float32→float32`) | native-LE typed bytes (e.g. `00 00 48 41` for `12.5f`) — same as the original `memcpy(&value)` | raw `float32` bytes, unchanged (passthrough) — same as the original raw forward | **Identical. Zero external change.** |
| Set a z2S route `byte_order: "big"` | **big-endian** bytes (e.g. `41 48 00 00`) | unchanged | **Differs on that route** — the ECU must expect network-byte-order. |
| Set a s2Z route `zenoh_type: "string"` (instead of `float32`) | unchanged | **ASCII string** (e.g. `"12.5"`) instead of raw `float32` bytes | **Differs on that route** — the Zenoh consumer must parse a string, not read 4 bytes. |
| Set a s2Z route `byte_order: "big"` **and** `zenoh_type: "string"` | unchanged | string decoded from **big-endian** source bytes (e.g. `41 48 00 00` → `"12.5"`) | Differs — source bytes now read as big-endian before formatting. |

**Rule of thumb:** if you want byte-for-byte compatibility with the ECUs as they
are today, change nothing (the default). If an ECU was ported to expect proper
SOME/IP big-endian, flip only that route's `byte_order` to `"big"`. If a Zenoh
consumer would rather get a human-readable string than raw float bytes, flip only
that route's `zenoh_type` to `"string"`. Each is independent and per-route.

### 13.5 How to change the config (copy-paste)

All edits are in `config/mapping.json`. No recompile — the bridge reloads config at
startup; restart the gateway to apply.

**A. Keep the default (no change) — ECU sees the same bytes as the original bridge:**
```json
{
  "zenoh_key": "vehicle/status/velocity_status",
  "service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30501,
  "zenoh_type": "string", "someip_type": "float32",
  "byte_order": "native"
}
```
Result: Zenoh `"12.5"` → SOME/IP ECU receives `00 00 48 41` (native-LE float32).

**B. Make a z2S ECU receive big-endian float32 (proper SOME/IP network byte order):**
```json
{
  "zenoh_key": "vehicle/status/velocity_status",
  "service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30501,
  "zenoh_type": "string", "someip_type": "float32",
  "byte_order": "big"
}
```
Result: Zenoh `"12.5"` → SOME/IP ECU receives `41 48 00 00` (big-endian float32).
The ECU must be ready to read big-endian; otherwise it misreads the value.

**C. Make a s2Z Zenoh consumer receive a string instead of raw float bytes:**
```json
{
  "service_id": 3000, "instance_id": 1, "event_group": 1, "event_id": 30600,
  "zenoh_key": "adas/cruise_control/target_speed",
  "someip_type": "float32", "zenoh_type": "string",
  "byte_order": "native"
}
```
Result: SOME/IP ECU sends `00 00 48 41` (native-LE float32) → Zenoh consumer
receives the ASCII string `"12.5"`. (If the ECU actually sends big-endian
`41 48 00 00`, set `byte_order: "big"` so the bridge decodes it correctly before
formatting the string.)

**D. Mixed fleet — one ECU on big-endian, another on native, in the same config:**
```json
{ "zenoh_key": "vehicle/status/clock_status",        "someip_type": "float32", "zenoh_type": "string", "scale": 1000.0, "byte_order": "native" },
{ "zenoh_key": "vehicle/status/velocity_status",     "someip_type": "float32", "zenoh_type": "string",                  "byte_order": "big"    }
```
Each route is independent — `clock_status` stays native-LE, `velocity_status`
goes big-endian. Verify with `mapping_flow` after editing (it asserts the
configured order produces the expected bytes).

Accepted `byte_order` strings (case-insensitive): `native`, `le`, `little`,
`little-endian` → `Native`; `big`, `be`, `big-endian`, `network` → `BigEndian`.
Unknown values log a warning and fall back to `native` (never throw).