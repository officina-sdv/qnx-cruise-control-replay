// SPDX-License-Identifier: Apache-2.0
// convert.h — the payload conversion engine.
//
// Converts a source ByteView (interpreted as src_type) into destination bytes
// (interpreted as dst_type), with no per-message allocation and no exceptions.
//
//   convert(src, src_type, dst_type, scratch, scratch_size, scale) -> ConvertResult
//
//  - If src_type == dst_type: zero-copy — the result borrows `src` directly
//    (the caller "copies and sends" the same bytes; scratch is unused).
//  - Otherwise: decode(src, src_type) -> DecodedValue -> encode(value, dst_type)
//    into the caller-provided scratch buffer; the result borrows the scratch.
//
// The scratch is a single thread-local buffer owned by the caller (see
// payload_codec.h). For a typed destination at most 8 bytes are written; for a
// string destination at most kMaxStringChars are written. The caller must keep
// `src` (same-type path) or `scratch` (cross-type path) alive until the SOME/IP
// / Zenoh send completes.
//
// `scale` multiplies float values (Float kind) before encoding — used by routes
// such as clock_status (s -> ms, scale=1000). Applied in both directions; set
// 1.0f when unused.
//
// All functions are [[nodiscard]] and noexcept. Errors are returned, never
// thrown (ISO from_chars "Throws: Nothing." [charconv.from.chars]; AUTOSAR A5-2).
#pragma once

#include "byte_view.h"
#include "decoded_value.h"
#include "signal_type.h"

#include <cstddef>
#include <cstdint>

enum class ConvertErr : std::uint8_t {
    Ok = 0,
    ParseError,        // string is not a valid number / bool token
    RangeError,        // value out of range for the destination type
    TrailingChars,     // extra characters after the parsed token
    SrcSizeMismatch,   // source bytes length != expected wire size for src_type
    Truncation,        // scratch too small for the encoded output
    BadBoolToken,      // string is not a recognized bool literal
};

// Byte order used to read/write typed scalars on a given route. Orthogonal to
// SignalType: it only affects typed (non-string) scalars >= 2 bytes; strings and
// same-type passthrough are untouched (raw bytes copied verbatim).
//
//   Native     - host byte order via std::memcpy (little-endian on x86_64). This
//                is the DEFAULT and matches the original bridge's memcpy(&value),
//                so external ECUs receive the exact same bytes they did before.
//   BigEndian  - network byte order via manual shifts. Proper SOME/IP wire order
//                (SOME/IP payloads are big-endian per the spec). Selectable per
//                route when an ECU expects network-byte-order scalars.
//
// Both orders are always compiled in so the bridge can handle either without a
// code change — switching is a config edit (see docs/payload-typing-design.md
// "Byte order").
enum class ByteOrder : std::uint8_t {
    Native = 0,
    BigEndian = 1,
};

struct ConvertResult {
    ConvertErr err{ConvertErr::Ok};
    ByteView bytes{};   // same-type: borrows src; cross-type: borrows scratch
};

// Largest ASCII buffer a typed->string encode can produce:
//   uint64/int64 up to 20 digits + sign = 21; double up to ~25 ("1.7e+308"...).
inline constexpr std::size_t kMaxStringChars = 32;

// Largest buffer a typed destination needs (U64/I64/F64 = 8 bytes).
inline constexpr std::size_t kMaxTypedBytes = 8;

// Scratch a caller must provide to convert(): max(kMaxStringChars, kMaxTypedBytes).
inline constexpr std::size_t kConvertScratchBytes = kMaxStringChars;

// Decode source bytes per src_type into `out`. No allocation.
// `order` selects how typed scalars (>=2 bytes) are read; Str/Bool/StrView ignore it.
// Returns Ok, or SrcSizeMismatch if the source length != wire_size(src_type).
[[nodiscard]] ConvertErr decode(ByteView src, SignalType src_type,
                                DecodedValue& out, ByteOrder order) noexcept;

// Encode `value` per dst_type into `scratch` (size `scratch_size`).
// `scale` multiplies Float values before encoding.
// `order` selects how typed scalars (>=2 bytes) are written; Str ignores it.
// On success the result borrows `scratch` for the produced bytes.
[[nodiscard]] ConvertResult encode(const DecodedValue& value, SignalType dst_type,
                                   std::uint8_t* scratch, std::size_t scratch_size,
                                   float scale, ByteOrder order) noexcept;

// Top-level source->dest conversion. Same type -> zero-copy borrow of `src`.
// Different type -> decode + encode into `scratch`. `order` governs the byte
// order of typed scalars on both the decode and encode sides of this call.
[[nodiscard]] ConvertResult convert(ByteView src, SignalType src_type,
                                    SignalType dst_type,
                                    std::uint8_t* scratch, std::size_t scratch_size,
                                    float scale, ByteOrder order) noexcept;