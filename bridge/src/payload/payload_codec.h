// SPDX-License-Identifier: Apache-2.0
// payload_codec.h — bridge-facing facade over the conversion engine.
//
// The hot path calls `convert_payload(...)` and gets back a ByteView that either
// borrows the source (same-type passthrough) or the per-thread scratch buffer
// (cross-type conversion). Callers MUST consume the returned view before the
// next `convert_payload` call on the same thread (the scratch is reused) and
// before the source buffer is destroyed.
//
// The scratch is `thread_local` so the Zenoh-receive thread and the
// router/SOME/IP-send thread each own a private buffer with no locking
// (ISO [basic.stc.thread]; the queue already serializes per-thread work).
// One fixed-size buffer per thread = no per-message allocation (AUTOSAR A18-x:
// bounded, single allocation per thread, reused).
#pragma once

#include "byte_view.h"
#include "convert.h"
#include "signal_type.h"

#include <cstddef>
#include <cstdint>

// Per-thread scratch for cross-type conversion output. Max typed = 8 B,
// max string = 32 B; 32 B covers both.
inline constexpr std::size_t kPayloadScratchBytes = kConvertScratchBytes;

// Convert `src` (interpreted as `src_type`) to `dst_type`.
// `scale` multiplies float values (float routes; 1.0f otherwise).
// `order` selects the byte order for typed scalars (>=2 bytes); Str/Bool ignore it.
// Same type -> the result borrows `src` (zero copy).
// Different type -> the result borrows the thread-local scratch.
// Never throws; on error returns a ConvertResult with err != Ok and empty bytes.
[[nodiscard]] ConvertResult convert_payload(ByteView src, SignalType src_type,
                                             SignalType dst_type,
                                             float scale, ByteOrder order) noexcept;

// Direct access to the thread-local scratch for callers that pass it to
// `convert()` themselves. Returns a pointer to kPayloadScratchBytes bytes.
std::uint8_t* payload_scratch() noexcept;